"""Repository ingestion service: sample, GitHub clone, zip extract, detect & baseline."""

import json
import re
import shutil
import subprocess
import uuid
import zipfile
from pathlib import Path
from typing import Optional
from sqlmodel import Session

from app.config import Settings, get_settings
from app.logging_config import get_logger
from app.models import Repo
from app.pipeline.analyzer import analyze_repository
from app.sandbox.base import BaseSandboxRunner, SandboxConfig, SandboxError, sandbox_image_for_language
from app.sandbox.docker_runner import DockerSandboxRunner
from app.schemas import RepoCreateRequest
from app.validation.parser import parse_jest_json, parse_junit_xml

logger = get_logger(__name__)

_SAFE_SLUG_RE = re.compile(r"[^a-zA-Z0-9_-]+")


class IngestionError(Exception):
    """Raised when repository ingestion fails validation or cloning."""


def _slugify(value: str) -> str:
    cleaned = _SAFE_SLUG_RE.sub("-", value.strip().lower()).strip("-")
    return cleaned or "repo"


def detect_stack(repo_dir: Path) -> tuple[str, str, str]:
    """Auto-detect (language, framework, test_command) from repository files."""
    pkg_json = repo_dir / "package.json"
    has_ts = (repo_dir / "tsconfig.json").exists() or any(repo_dir.rglob("*.ts"))
    has_py = any(repo_dir.rglob("*.py"))

    if pkg_json.is_file() and (has_ts or not has_py):
        try:
            pkg = json.loads(pkg_json.read_text(encoding="utf-8"))
        except json.JSONDecodeError:
            pkg = {}
        deps = {**pkg.get("dependencies", {}), **pkg.get("devDependencies", {})}
        lang = "typescript" if has_ts else "javascript"
        framework = "unknown"
        if "next" in deps:
            framework = "nextjs"
        elif "express" in deps:
            framework = "express"
        elif "fastify" in deps:
            framework = "fastify"
        test_cmd = "npm test" if "test" in pkg.get("scripts", {}) else "npx jest"
        return lang, framework, test_cmd

    # Default Python detection
    combined_reqs = ""
    for req_name in ("requirements.txt", "pyproject.toml"):
        req_file = repo_dir / req_name
        if req_file.is_file():
            combined_reqs += req_file.read_text(encoding="utf-8", errors="replace").lower() + "\n"

    framework = "unknown"
    if "fastapi" in combined_reqs:
        framework = "fastapi"
    elif "flask" in combined_reqs:
        framework = "flask"
    elif "django" in combined_reqs:
        framework = "django"
    elif 'name = "click"' in combined_reqs or "pallets/click" in combined_reqs:
        framework = "click-cli"

    test_cmd = "pytest"
    if (repo_dir / "manage.py").exists() and "pytest" not in combined_reqs:
        test_cmd = "python manage.py test"
    return "python", framework, test_cmd


def _read_git_commit(repo_dir: Path) -> str:
    if not (repo_dir / ".git").exists():
        return "workspace"
    proc = subprocess.run(
        ["git", "rev-parse", "HEAD"],
        cwd=repo_dir,
        capture_output=True,
        text=True,
    )
    return proc.stdout.strip() if proc.returncode == 0 and proc.stdout.strip() else "workspace"


def _safe_extract_zip(zip_path: Path, dest_dir: Path) -> None:
    """Extract a zip archive while rejecting path traversal (ZipSlip)."""
    if not zip_path.is_file():
        raise IngestionError(f"Zip file not found: {zip_path}")
    dest_resolved = dest_dir.resolve()
    with zipfile.ZipFile(zip_path, "r") as zf:
        for member in zf.infolist():
            target = (dest_resolved / member.filename).resolve()
            if not str(target).startswith(str(dest_resolved)):
                raise IngestionError(f"Unsafe zip path detected: {member.filename}")
        zf.extractall(dest_resolved)

    # Flatten single top-level directory if zip wrapped everything in one folder
    entries = [p for p in dest_resolved.iterdir()]
    if len(entries) == 1 and entries[0].is_dir():
        inner = entries[0]
        for child in list(inner.iterdir()):
            shutil.move(str(child), str(dest_resolved / child.name))
        inner.rmdir()


def _materialize_source(
    payload: RepoCreateRequest,
    settings: Settings,
    managed_root: Path,
) -> tuple[str, Path]:
    """Resolve or copy/clone target repository into a local directory."""
    if payload.source_type == "sample":
        candidate = Path(payload.source_uri)
        if not candidate.is_absolute():
            rel_candidate = settings.sample_repos_dir / payload.source_uri
            fixture_candidate = Path(__file__).resolve().parents[2] / "tests" / "fixtures" / payload.source_uri
            candidate = rel_candidate if rel_candidate.is_dir() else fixture_candidate
        if not candidate.is_dir():
            raise IngestionError(f"Sample repository fixture not found: {candidate}")
        name = payload.name or candidate.name
        return name, candidate.resolve()

    repo_slug = _slugify(payload.name or Path(payload.source_uri).stem)
    dest_dir = managed_root / f"{repo_slug}-{uuid.uuid4().hex[:8]}"
    dest_dir.parent.mkdir(parents=True, exist_ok=True)

    if payload.source_type == "github":
        if not payload.source_uri.startswith(("https://", "http://", "git@")):
            raise IngestionError("GitHub source_uri must be a valid git URL.")
        proc = subprocess.run(
            ["git", "clone", payload.source_uri, str(dest_dir)],
            capture_output=True,
            text=True,
            timeout=180,
        )
        if proc.returncode != 0:
            raise IngestionError(f"git clone failed: {proc.stderr.strip()}")
        return payload.name or repo_slug, dest_dir.resolve()

    if payload.source_type == "zip":
        dest_dir.mkdir(parents=True, exist_ok=True)
        _safe_extract_zip(Path(payload.source_uri), dest_dir)
        return payload.name or repo_slug, dest_dir.resolve()

    raise IngestionError(f"Unsupported source_type: {payload.source_type}")


def _run_baseline_in_sandbox(
    repo_dir: Path,
    *,
    language: str,
    test_command: str,
    runner: BaseSandboxRunner,
    settings: Settings,
) -> tuple[str, int, str, dict[str, float]]:
    """Run repository baseline tests inside sandbox and collect coverage if available."""
    cov_by_file: dict[str, float] = {}
    is_js = language in ("javascript", "typescript", "js", "ts")
    if language == "python" and test_command.startswith("pytest"):
        cov_target = "src" if (repo_dir / "src").is_dir() else "app"
        cmd = (
            f"{test_command} -o cache_dir=/tmp/pytest_cache "
            f"--junitxml=/tmp/junit.xml --cov={cov_target} --cov-report=json:/tmp/coverage.json"
        )
        collect = ["/tmp/junit.xml", "/tmp/coverage.json"]
    elif is_js:
        cmd = (
            "npx jest --runInBand --json --outputFile=/tmp/jest-results.json "
            "--coverage --coverageReporters=json-summary --coverageDirectory=/tmp/jest_cov"
        )
        collect = ["/tmp/jest-results.json", "/tmp/jest_cov/coverage-summary.json"]
    else:
        cmd = test_command
        collect = []

    cfg = SandboxConfig(
        image=sandbox_image_for_language(language),
        timeout_sec=settings.sandbox_timeout_sec,
        memory_limit=settings.sandbox_memory_limit,
        cpu_limit=settings.sandbox_cpu_limit,
    )
    try:
        res = runner.run(repo_dir, cmd, config=cfg, collect_paths=collect)
    except SandboxError as exc:
        logger.warning("Baseline sandbox unavailable", extra={"error": str(exc)})
        return "error", 0, str(exc), cov_by_file

    output = f"$ {res.command}\n{res.stdout}\n{res.stderr}".strip()[:8000]
    test_count = 0
    if res.collected_files and "/tmp/jest-results.json" in res.collected_files:
        try:
            suite = parse_jest_json(
                res.collected_files["/tmp/jest-results.json"], stdout=res.stdout, stderr=res.stderr
            )
            test_count = suite.total
        except ValueError:
            test_count = 0
    elif res.collected_files and "/tmp/junit.xml" in res.collected_files:
        try:
            suite = parse_junit_xml(res.collected_files["/tmp/junit.xml"], stdout=res.stdout, stderr=res.stderr)
            test_count = suite.total
        except ValueError:
            test_count = 0

    if res.collected_files and "/tmp/coverage.json" in res.collected_files:
        try:
            cov_json = json.loads(res.collected_files["/tmp/coverage.json"].decode("utf-8"))
            for file_key, meta in cov_json.get("files", {}).items():
                summary = meta.get("summary", {})
                if "percent_covered" in summary:
                    cov_by_file[file_key.replace("\\", "/")] = round(float(summary["percent_covered"]), 2)
        except Exception:
            pass
    elif res.collected_files and "/tmp/jest_cov/coverage-summary.json" in res.collected_files:
        try:
            cov_json = json.loads(res.collected_files["/tmp/jest_cov/coverage-summary.json"].decode("utf-8"))
            root_norm = str(repo_dir).replace("\\", "/").rstrip("/") + "/"
            for file_key, meta in cov_json.items():
                if file_key == "total":
                    continue
                norm_k = file_key.replace("\\", "/")
                if norm_k.startswith(root_norm):
                    norm_k = norm_k[len(root_norm) :]
                elif "/src/" in norm_k:
                    norm_k = "src/" + norm_k.split("/src/", 1)[1]
                lines_meta = meta.get("lines", {})
                if "pct" in lines_meta and isinstance(lines_meta["pct"], (int, float)):
                    cov_by_file[norm_k] = round(float(lines_meta["pct"]), 2)
        except Exception:
            pass

    status = "passed" if res.exit_code == 0 else "failed"
    return status, test_count, output, cov_by_file


def ingest_repository(
    session: Session,
    payload: RepoCreateRequest,
    *,
    settings: Optional[Settings] = None,
    runner: Optional[BaseSandboxRunner] = None,
) -> Repo:
    """Ingest a repository, detect stack, run sandbox baseline, and store its AST repo map."""
    cfg = settings or get_settings()
    sbx = runner or DockerSandboxRunner()
    managed_root = Path("./data/repos")

    name, repo_dir = _materialize_source(payload, cfg, managed_root)
    detected_lang, detected_fw, detected_cmd = detect_stack(repo_dir)
    language = (payload.language or detected_lang).lower().strip()
    framework = (payload.framework or detected_fw).lower().strip()
    test_command = (payload.test_command or detected_cmd).strip()
    base_commit = _read_git_commit(repo_dir)

    baseline_status = "pending"
    baseline_test_count = 0
    baseline_output = ""
    cov_by_file: dict[str, float] = {}

    if payload.run_baseline:
        baseline_status, baseline_test_count, baseline_output, cov_by_file = _run_baseline_in_sandbox(
            repo_dir,
            language=language,
            test_command=test_command,
            runner=sbx,
            settings=cfg,
        )

    repo_map = analyze_repository(
        repo_dir,
        repo_name=name,
        language=language,
        framework=framework,
        coverage_by_file=cov_by_file,
    )

    repo = Repo(
        id=f"repo-{uuid.uuid4().hex[:8]}",
        name=name,
        source_type=payload.source_type,
        source_uri=payload.source_uri,
        local_path=str(repo_dir),
        base_commit=base_commit,
        language=language,
        framework=framework,
        test_command=test_command,
        baseline_status=baseline_status,
        baseline_test_count=baseline_test_count,
        baseline_output=baseline_output,
        repo_map_json=repo_map.model_dump_json(),
        loc_count=repo_map.total_loc,
    )
    session.add(repo)
    session.commit()
    session.refresh(repo)
    return repo
