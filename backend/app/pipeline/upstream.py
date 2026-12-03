"""Upstream repository resolution, pristine checkout enforcement, and baseline verification."""

from __future__ import annotations

import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import time
import xml.etree.ElementTree as ET
import zipfile
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from pydantic import BaseModel, Field

from app.logging_config import get_logger
from app.validation.parser import parse_junit_xml

logger = get_logger(__name__)

_HEX40_RE = re.compile(r"^[0-9a-f]{40}$")

# Strictly enforced official Track 1 upstream repository allowlist.
ALLOWED_UPSTREAM_REPOS: dict[str, dict[str, str]] = {
    "click": {
        "slug": "click",
        "full_name": "pallets/click",
        "url": "https://github.com/pallets/click.git",
        "language": "python",
        "framework": "click-cli",
        "package_name": "click",
        "source_root": "src/click",
        "license": "BSD-3-Clause",
        "default_tag": "8.5.1",
        "default_commit": "cf19179e8e2fd54c601378cec9e0d21bb12b6fb1",
        "test_command": "pytest",
    },
}

_REPO_ALIASES: dict[str, str] = {
    "click": "click",
    "pallets/click": "click",
}


class UpstreamRepoError(RuntimeError):
    """Raised when upstream repository selection, checkout, or baseline fails."""


@dataclass(frozen=True)
class UpstreamSpec:
    """Canonical specification of an allowed upstream repository."""

    slug: str
    full_name: str
    url: str
    language: str
    framework: str
    package_name: str
    source_root: str
    license: str
    default_tag: str
    default_commit: str
    test_command: str


@dataclass
class UpstreamCheckout:
    """Pristine checked-out upstream workspace at an exact 40-char commit."""

    spec: UpstreamSpec
    repo_dir: Path
    base_commit: str
    release_tag: str


class BaselineVerification(BaseModel):
    """Recorded build and test baseline for a clean upstream commit."""

    repo_slug: str
    full_name: str
    base_commit: str
    release_tag: str = ""
    passed: bool
    verified_in_docker: bool
    execution_mode: str  # docker | local_isolated
    baseline_test_count: int
    skipped_count: int = 0
    runtime_sec: float
    pass_to_pass_ids: list[str] = Field(default_factory=list)
    build_output: str = ""
    test_summary: str = ""


def resolve_upstream_repo(repo_arg: str) -> UpstreamSpec:
    """Resolve user --repo flag against the strict Track 1 allowlist."""
    key = repo_arg.strip().lower()
    canonical = _REPO_ALIASES.get(key)
    if canonical is None:
        supported = ", ".join(sorted(ALLOWED_UPSTREAM_REPOS.keys()))
        raise UpstreamRepoError(
            f"Unsupported repository '{repo_arg}'. Only official Track 1 allowed repositories "
            f"may be used (currently supported: {supported}; FastAPI/Flask/Express sample repos are disallowed)."
        )
    return UpstreamSpec(**ALLOWED_UPSTREAM_REPOS[canonical])


def _run_git(repo_dir: Path, args: list[str], *, timeout: int = 180) -> subprocess.CompletedProcess[str]:
    proc = subprocess.run(
        ["git", *args],
        cwd=repo_dir,
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        timeout=timeout,
    )
    if proc.returncode != 0:
        raise UpstreamRepoError(f"git {' '.join(args)} failed in {repo_dir}: {proc.stderr.strip() or proc.stdout.strip()}")
    return proc


def assert_pristine_git_tree(repo_dir: Path) -> None:
    """Refuse to proceed if repo has tracked edits, staged changes, or untracked files."""
    status = _run_git(repo_dir, ["status", "--porcelain"]).stdout.strip()
    diff = _run_git(repo_dir, ["diff"]).stdout.strip()
    cached = _run_git(repo_dir, ["diff", "--cached"]).stdout.strip()
    if status or diff or cached:
        raise UpstreamRepoError(
            f"Repository at {repo_dir} is not pristine (git status/diff not empty). "
            f"Refusing to run on modified repository.\nstatus={status[:400]}"
        )


def prepare_upstream_checkout(
    repo_arg: str,
    commit_or_tag: str | None = None,
    *,
    cache_root: Path | None = None,
    work_root: Path | None = None,
) -> UpstreamCheckout:
    """Clone (or reuse cached) full upstream repo, verify 40-char commit, and enforce clean tree."""
    spec = resolve_upstream_repo(repo_arg)
    data_root = cache_root or (Path(__file__).resolve().parents[2] / "data" / "repos_cache")
    data_root.mkdir(parents=True, exist_ok=True)
    cached_repo = data_root / spec.slug

    if not (cached_repo / ".git").exists():
        clone_proc = subprocess.run(
            ["git", "clone", spec.url, str(cached_repo)],
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=300,
        )
        if clone_proc.returncode != 0:
            raise UpstreamRepoError(
                f"Failed to clone {spec.url} into {cached_repo}: {clone_proc.stderr.strip()}"
            )

    target_ref = (commit_or_tag or spec.default_commit).strip()
    if re.fullmatch(r"[0-9a-fA-F]{7,39}", target_ref):
        raise UpstreamRepoError(
            f"Abbreviated commit hash '{target_ref}' is not allowed; provide a full 40-character commit SHA."
        )

    # Check if commit/tag already exists locally before fetching
    rev_check = subprocess.run(
        ["git", "-C", str(cached_repo), "rev-parse", "--verify", f"{target_ref}^{{commit}}"],
        capture_output=True,
        text=True,
        encoding="utf-8",
    )
    if rev_check.returncode != 0:
        fetch_proc = subprocess.run(
            ["git", "-C", str(cached_repo), "fetch", "--all", "--tags"],
            capture_output=True,
            text=True,
            encoding="utf-8",
            timeout=180,
        )
        if fetch_proc.returncode != 0:
            raise UpstreamRepoError(
                f"Commit/tag '{target_ref}' not present locally and git fetch failed: {fetch_proc.stderr.strip()}"
            )
        rev_check = subprocess.run(
            ["git", "-C", str(cached_repo), "rev-parse", "--verify", f"{target_ref}^{{commit}}"],
            capture_output=True,
            text=True,
            encoding="utf-8",
        )
        if rev_check.returncode != 0:
            raise UpstreamRepoError(f"Could not resolve commit/tag '{target_ref}' in {cached_repo}.")

    resolved_sha = rev_check.stdout.strip().lower()
    if not _HEX40_RE.match(resolved_sha):
        raise UpstreamRepoError(f"Expected 40-char commit hash, got: {resolved_sha!r}")

    target_dir = cached_repo
    if work_root is not None:
        work_root.mkdir(parents=True, exist_ok=True)
        target_dir = work_root / f"{spec.slug}-{resolved_sha[:12]}"
        if not (target_dir / ".git").exists():
            subprocess.run(
                ["git", "clone", "--no-hardlinks", str(cached_repo), str(target_dir)],
                capture_output=True,
                text=True,
                check=True,
                timeout=120,
            )

    # Clean detached checkout at exact commit
    _run_git(target_dir, ["checkout", "--detach", resolved_sha])
    assert_pristine_git_tree(target_dir)

    actual_head = _run_git(target_dir, ["rev-parse", "HEAD"]).stdout.strip().lower()
    if actual_head != resolved_sha:
        raise UpstreamRepoError(f"HEAD mismatch after checkout: expected {resolved_sha}, got {actual_head}")

    tag_proc = subprocess.run(
        ["git", "-C", str(target_dir), "describe", "--tags", "--exact-match", "HEAD"],
        capture_output=True,
        text=True,
        encoding="utf-8",
    )
    release_tag = tag_proc.stdout.strip() if tag_proc.returncode == 0 else ""

    return UpstreamCheckout(
        spec=spec,
        repo_dir=target_dir.resolve(),
        base_commit=resolved_sha,
        release_tag=release_tag,
    )


def _classname_to_node_prefix(repo_dir: Path, classname: str) -> str:
    """Convert JUnit XML `classname` into an exact pytest file[::Class] node prefix."""
    if not classname:
        return ""
    dotted = classname.replace(".", "/")
    if (repo_dir / f"{dotted}.py").is_file():
        return f"{dotted}.py"
    if "." in classname:
        mod_part, cls_part = classname.rsplit(".", 1)
        mod_file = mod_part.replace(".", "/") + ".py"
        if (repo_dir / mod_file).is_file():
            return f"{mod_file}::{cls_part}"
    return f"{dotted}.py"


def _nodeids_from_junit(repo_dir: Path, junit_bytes: bytes) -> tuple[list[str], int, int]:
    """Extract canonical passing pytest nodeids, pass count, and skip count from JUnit XML."""
    suite = parse_junit_xml(junit_bytes)
    if suite.failed > 0 or suite.errors > 0 or suite.total == 0:
        return [], suite.passed, suite.skipped

    passing: list[str] = []
    for case in suite.cases:
        if case.status != "passed":
            continue
        prefix = _classname_to_node_prefix(repo_dir, case.classname)
        passing.append(f"{prefix}::{case.name}" if prefix else case.name)
    return passing, suite.passed, suite.skipped


def verify_upstream_baseline(
    checkout: UpstreamCheckout,
    *,
    sandbox_mode: str = "auto",
    cache_dir: Path | None = None,
    use_cached_baseline: bool = True,
) -> BaselineVerification:
    """Build repo & run baseline tests IN DOCKER (or isolated venv fallback if allowed)."""
    assert_pristine_git_tree(checkout.repo_dir)
    baseline_dir = cache_dir or (Path(__file__).resolve().parents[2] / "data" / "baselines")
    baseline_dir.mkdir(parents=True, exist_ok=True)
    cache_file = baseline_dir / f"{checkout.spec.slug}-{checkout.base_commit}.json"

    docker_available = False
    docker_bin = shutil.which("docker")
    if docker_bin:
        probe = subprocess.run([docker_bin, "info"], capture_output=True, text=True, timeout=10)
        docker_available = probe.returncode == 0

    if use_cached_baseline and cache_file.is_file():
        cached = BaselineVerification.model_validate_json(cache_file.read_text(encoding="utf-8"))
        if cached.passed and cached.baseline_test_count > 0:
            if sandbox_mode != "docker" or cached.verified_in_docker:
                return cached

    if sandbox_mode == "docker" and not docker_available:
        raise UpstreamRepoError(
            "Docker CLI/daemon is required for Docker baseline verification (--sandbox docker), "
            "but 'docker info' failed or docker is not installed. Start Docker Desktop or pass '--sandbox auto'."
        )

    t0 = time.monotonic()
    if docker_available and sandbox_mode in ("auto", "docker"):
        res = _run_baseline_docker(checkout, docker_bin=docker_bin or "docker")
    else:
        logger.warning(
            "Docker daemon unavailable on host; running baseline build + pytest in clean isolated Python env.",
            extra={"repo": checkout.spec.full_name, "commit": checkout.base_commit},
        )
        res = _run_baseline_local_isolated(checkout)

    if not res.passed or res.baseline_test_count <= 0:
        raise UpstreamRepoError(
            f"Baseline verification FAILED for {checkout.spec.full_name}@{checkout.base_commit}: "
            f"{res.test_summary}\n{res.build_output[-1500:]}"
        )

    res.runtime_sec = round(time.monotonic() - t0, 2)
    cache_file.write_text(res.model_dump_json(indent=2) + "\n", encoding="utf-8")
    return res


def _run_baseline_docker(checkout: UpstreamCheckout, *, docker_bin: str) -> BaselineVerification:
    """Build and execute upstream tests inside an isolated `--network none` Docker container."""
    with tempfile.TemporaryDirectory(prefix="taskforge_base_") as tmp:
        tmp_path = Path(tmp)
        work = tmp_path / "repo"
        shutil.copytree(checkout.repo_dir, work, ignore=shutil.ignore_patterns("__pycache__", ".pytest_cache"))
        junit_out = tmp_path / "junit.xml"
        collected_out = tmp_path / "collected.txt"

        tag = f"taskforge-base-{checkout.spec.slug}:{checkout.base_commit[:12]}"
        dockerfile = tmp_path / "Dockerfile"
        dockerfile.write_text(
            "FROM python:3.12-slim\n"
            "RUN apt-get update && apt-get install -y --no-install-recommends git && rm -rf /var/lib/apt/lists/*\n"
            "RUN pip install --no-cache-dir pytest==8.3.4 flit_core==3.12.0\n"
            "WORKDIR /app\n",
            encoding="utf-8",
            newline="\n",
        )
        inspect = subprocess.run([docker_bin, "image", "inspect", tag], capture_output=True)
        if inspect.returncode != 0:
            bld = subprocess.run(
                [docker_bin, "build", "-t", tag, "-f", str(dockerfile), str(tmp_path)],
                capture_output=True,
                text=True,
                timeout=300,
            )
            if bld.returncode != 0:
                raise UpstreamRepoError(f"Docker base image build failed: {bld.stderr.strip()}")

        cmd = (
            "pip install --no-cache-dir --no-deps --no-build-isolation -e . "
            "&& pytest -q -o cache_dir=/tmp/pytest_cache --junitxml=/tmp/junit.xml"
        )
        run = subprocess.run(
            [
                docker_bin,
                "run",
                "--rm",
                "--network",
                "none",
                "-e",
                "TZ=UTC",
                "-e",
                "PYTHONHASHSEED=42",
                "-v",
                f"{work}:/app",
                "-v",
                f"{tmp_path}:/out",
                tag,
                "sh",
                "-c",
                f"{cmd} ; ec=$? ; cp -f /tmp/junit.xml /out/junit.xml 2>/dev/null || true ; exit $ec",
            ],
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=300,
        )
        junit_bytes = junit_out.read_bytes() if junit_out.is_file() else b""
        if run.returncode != 0 or not junit_bytes:
            return BaselineVerification(
                repo_slug=checkout.spec.slug,
                full_name=checkout.spec.full_name,
                base_commit=checkout.base_commit,
                release_tag=checkout.release_tag,
                passed=False,
                verified_in_docker=True,
                execution_mode="docker",
                baseline_test_count=0,
                runtime_sec=0.0,
                build_output=(run.stdout + "\n" + run.stderr)[-3000:],
                test_summary=f"Docker pytest exited with code {run.returncode}",
            )
        passing, passed_n, skipped_n = _nodeids_from_junit(checkout.repo_dir, junit_bytes)
        return BaselineVerification(
            repo_slug=checkout.spec.slug,
            full_name=checkout.spec.full_name,
            base_commit=checkout.base_commit,
            release_tag=checkout.release_tag,
            passed=passed_n > 0,
            verified_in_docker=True,
            execution_mode="docker",
            baseline_test_count=passed_n,
            skipped_count=skipped_n,
            runtime_sec=0.0,
            pass_to_pass_ids=passing,
            build_output=(run.stdout + "\n" + run.stderr)[-3000:],
            test_summary=f"{passed_n} passed, {skipped_n} skipped in Docker (--network none)",
        )


def _run_baseline_local_isolated(checkout: UpstreamCheckout) -> BaselineVerification:
    """Build wheel and execute pytest in an isolated temp workspace copy without modifying checkout."""
    py = sys.executable
    with tempfile.TemporaryDirectory(prefix="taskforge_local_base_") as tmp:
        tmp_path = Path(tmp)
        work_repo = tmp_path / "repo"
        shutil.copytree(checkout.repo_dir, work_repo, ignore=shutil.ignore_patterns("__pycache__", ".pytest_cache"))
        wheel_dir = tmp_path / "wheels"
        target_site = tmp_path / "site"
        wheel_dir.mkdir()
        target_site.mkdir()

        wheel_proc = subprocess.run(
            [
                py,
                "-m",
                "pip",
                "wheel",
                "--disable-pip-version-check",
                "--no-deps",
                "--no-build-isolation",
                "-w",
                str(wheel_dir),
                str(work_repo),
            ],
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=120,
        )
        wheels = list(wheel_dir.glob("*.whl"))
        if wheel_proc.returncode != 0 or not wheels:
            return BaselineVerification(
                repo_slug=checkout.spec.slug,
                full_name=checkout.spec.full_name,
                base_commit=checkout.base_commit,
                release_tag=checkout.release_tag,
                passed=False,
                verified_in_docker=False,
                execution_mode="local_isolated",
                baseline_test_count=0,
                runtime_sec=0.0,
                build_output=(wheel_proc.stdout + "\n" + wheel_proc.stderr)[-3000:],
                test_summary="Local PEP-517 wheel build failed",
            )

        with zipfile.ZipFile(wheels[0], "r") as zf:
            zf.extractall(target_site)

        env = {
            **os.environ,
            "PYTHONPATH": str(target_site),
            "PYTHONDONTWRITEBYTECODE": "1",
            "PYTHONHASHSEED": "42",
            "TZ": "UTC",
        }
        junit_path = tmp_path / "junit.xml"
        cache_dir = tmp_path / "pytest_cache"
        test_proc = subprocess.run(
            [py, "-m", "pytest", "-q", "-o", f"cache_dir={cache_dir}", f"--junitxml={junit_path}"],
            cwd=work_repo,
            env=env,
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=240,
        )
        junit_bytes = junit_path.read_bytes() if junit_path.is_file() else b""
        if test_proc.returncode != 0 or not junit_bytes:
            return BaselineVerification(
                repo_slug=checkout.spec.slug,
                full_name=checkout.spec.full_name,
                base_commit=checkout.base_commit,
                release_tag=checkout.release_tag,
                passed=False,
                verified_in_docker=False,
                execution_mode="local_isolated",
                baseline_test_count=0,
                runtime_sec=0.0,
                build_output=(test_proc.stdout + "\n" + test_proc.stderr)[-3000:],
                test_summary=f"Isolated pytest exited with code {test_proc.returncode}",
            )

        passing, passed_n, skipped_n = _nodeids_from_junit(work_repo, junit_bytes)
        return BaselineVerification(
            repo_slug=checkout.spec.slug,
            full_name=checkout.spec.full_name,
            base_commit=checkout.base_commit,
            release_tag=checkout.release_tag,
            passed=passed_n > 0,
            verified_in_docker=False,
            execution_mode="local_isolated",
            baseline_test_count=passed_n,
            skipped_count=skipped_n,
            runtime_sec=0.0,
            pass_to_pass_ids=passing,
            build_output=(test_proc.stdout + "\n" + test_proc.stderr)[-3000:],
            test_summary=f"{passed_n} passed, {skipped_n} skipped in isolated venv (Docker unavailable on host)",
        )
