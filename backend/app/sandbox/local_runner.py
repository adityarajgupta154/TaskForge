"""Isolated subprocess sandbox runner used when Docker daemon is unavailable on host."""

from __future__ import annotations

import os
import shutil
import subprocess
import sys
import tempfile
import time
from pathlib import Path

from app.pipeline.packager import _rmtree_force
from app.sandbox.base import BaseSandboxRunner, SandboxConfig, SandboxResult


class LocalIsolatedSandboxRunner(BaseSandboxRunner):
    """Runs commands inside an isolated temp copy with git/bash-compatible substeps (Windows/Linux)."""

    is_docker: bool = False

    def __init__(self, python_exe: str | None = None) -> None:
        self.python_exe = python_exe or sys.executable

    def run(
        self,
        workspace_dir: Path,
        command: str,
        *,
        config: SandboxConfig | None = None,
        extra_files: dict[str, bytes] | None = None,
        collect_paths: list[str] | None = None,
    ) -> SandboxResult:
        cfg = config or SandboxConfig()
        tmp_dir = Path(tempfile.mkdtemp(prefix="taskforge_local_sbx_"))
        try:
            staged = tmp_dir / "work"
            shutil.copytree(
                workspace_dir,
                staged,
                ignore=shutil.ignore_patterns(".git", ".venv", "__pycache__", ".pytest_cache", "node_modules", "dist"),
            )
            if extra_files:
                for rel_path, content in extra_files.items():
                    target = staged / rel_path
                    target.parent.mkdir(parents=True, exist_ok=True)
                    target.write_bytes(content)

            local_tmp = tmp_dir / "tmp"
            local_tmp.mkdir(parents=True, exist_ok=True)

            # Execute sub-commands separated by && cleanly without requiring bash
            subcmds = [part.strip() for part in command.split("&&") if part.strip()]
            env = {
                **os.environ,
                "PYTHONDONTWRITEBYTECODE": "1",
                "TZ": cfg.timezone,
                "PYTHONHASHSEED": str(cfg.random_seed),
                "TASKFORGE_SEED": str(cfg.random_seed),
            }
            if (staged / "src").is_dir():
                prev_pp = env.get("PYTHONPATH", "")
                env["PYTHONPATH"] = f"{staged / 'src'}{os.pathsep}{prev_pp}" if prev_pp else str(staged / "src")

            t0 = time.monotonic()
            stdout_parts: list[str] = []
            stderr_parts: list[str] = []
            exit_code = 0
            timed_out = False

            for sub in subcmds:
                # Rewrite leading inline VAR=VAL prefix before command
                sub_env = dict(env)
                while True:
                    m = sub.split(None, 1)
                    if m and "=" in m[0] and not m[0].startswith("-"):
                        k, v = m[0].split("=", 1)
                        if k == "PYTHONPATH":
                            p_val = staged / v if not os.path.isabs(v) else Path(v)
                            sub_env[k] = str(p_val)
                        else:
                            sub_env[k] = v
                        sub = m[1] if len(m) > 1 else ""
                    else:
                        break
                if not sub:
                    continue

                rewritten = (
                    sub.replace("/tmp/junit.xml", str(local_tmp / "junit.xml"))
                    .replace("/tmp/coverage.json", str(local_tmp / "coverage.json"))
                    .replace("/tmp/pytest_cache", str(local_tmp / "pytest_cache"))
                    .replace("/tmp/jest-results.json", str(local_tmp / "jest-results.json"))
                    .replace("/tmp/jest_cov", str(local_tmp / "jest_cov"))
                )
                if rewritten.startswith("pytest ") or rewritten == "pytest":
                    args = [self.python_exe, "-m", *rewritten.split()]
                    shell = False
                else:
                    args = rewritten
                    shell = True

                try:
                    proc = subprocess.run(
                        args,
                        cwd=staged,
                        env=sub_env,
                        capture_output=True,
                        text=True,
                        encoding="utf-8",
                        errors="replace",
                        timeout=cfg.timeout_sec,
                        shell=shell,
                    )
                    if proc.stdout:
                        stdout_parts.append(proc.stdout)
                    if proc.stderr:
                        stderr_parts.append(proc.stderr)
                    exit_code = proc.returncode
                    if exit_code != 0:
                        break
                except subprocess.TimeoutExpired as exc:
                    timed_out = True
                    exit_code = 124
                    if exc.stdout:
                        stdout_parts.append(exc.stdout if isinstance(exc.stdout, str) else exc.stdout.decode("utf-8", errors="replace"))
                    stderr_parts.append("Local isolated sandbox timeout exceeded.")
                    break

            duration = round(time.monotonic() - t0, 3)
            collected: dict[str, bytes] = {}
            for cpath in collect_paths or []:
                mapped = local_tmp / Path(cpath).name
                if cpath == "/tmp/jest_cov/coverage-summary.json":
                    mapped = local_tmp / "jest_cov" / "coverage-summary.json"
                if mapped.is_file():
                    collected[cpath] = mapped.read_bytes()

            return SandboxResult(
                command=command,
                stdout="\n".join(stdout_parts),
                stderr="\n".join(stderr_parts),
                exit_code=exit_code,
                duration_sec=duration,
                timed_out=timed_out,
                collected_files=collected,
                config=cfg,
            )
        finally:
            _rmtree_force(tmp_dir)
