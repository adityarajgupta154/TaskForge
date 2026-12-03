"""Docker-backed isolated sandbox runner with copy-in/copy-out."""

import shutil
import subprocess
import tempfile
import time
from pathlib import Path

from app.sandbox.base import BaseSandboxRunner, SandboxConfig, SandboxError, SandboxResult


class DockerSandboxRunner(BaseSandboxRunner):
    """Executes commands inside ephemeral `--network none` Docker containers."""

    def __init__(self, docker_bin: str = "docker") -> None:
        self.docker_bin = docker_bin

    def _run_docker(self, args: list[str], *, timeout: int = 30) -> subprocess.CompletedProcess[str]:
        """Execute a docker CLI command and convert missing binary errors cleanly."""
        try:
            return subprocess.run(
                [self.docker_bin, *args],
                capture_output=True,
                text=True,
                encoding="utf-8",
                errors="replace",
                timeout=timeout,
            )
        except FileNotFoundError as exc:
            raise SandboxError(
                f"Docker CLI '{self.docker_bin}' not found. Install and start Docker Desktop."
            ) from exc

    def ensure_image(self, image: str, dockerfile_path: Path | None = None) -> None:
        """Verify the sandbox image exists locally, building it if a Dockerfile is given."""
        inspect = self._run_docker(["image", "inspect", image], timeout=15)
        if inspect.returncode == 0:
            return
        if dockerfile_path is None or not dockerfile_path.exists():
            raise SandboxError(f"Sandbox Docker image '{image}' not found and no Dockerfile provided.")
        build = self._run_docker(
            ["build", "-t", image, "-f", str(dockerfile_path), str(dockerfile_path.parent)],
            timeout=300,
        )
        if build.returncode != 0:
            raise SandboxError(f"Failed to build sandbox image '{image}': {build.stderr}")

    def run(
        self,
        workspace_dir: Path,
        command: str,
        *,
        config: SandboxConfig | None = None,
        extra_files: dict[str, bytes] | None = None,
        collect_paths: list[str] | None = None,
    ) -> SandboxResult:
        """Run a shell command inside a fresh container using copy-in/copy-out."""
        cfg = config or SandboxConfig()
        if not workspace_dir.exists():
            raise SandboxError(f"Workspace directory does not exist: {workspace_dir}")

        with tempfile.TemporaryDirectory(prefix="taskforge_sbx_") as tmp_dir:
            tmp_path = Path(tmp_dir)
            staged = tmp_path / "work"
            shutil.copytree(
                workspace_dir,
                staged,
                ignore=shutil.ignore_patterns(".venv", "__pycache__", ".pytest_cache", "node_modules"),
            )
            if extra_files:
                for rel_path, content in extra_files.items():
                    target = staged / rel_path
                    target.parent.mkdir(parents=True, exist_ok=True)
                    target.write_bytes(content)

            wrapped_cmd = f"mkdir -p /tmp/work && cp -r /workspace/. /tmp/work/ && cd /tmp/work && ({command})"
            create_args = [
                "create",
                "--network", cfg.network,
                "--cpus", str(cfg.cpu_limit),
                "--memory", cfg.memory_limit,
                "--pids-limit", "128",
                "--cap-drop", "ALL",
                "--security-opt", "no-new-privileges",
                "--user", cfg.user,
                "-e", f"TZ={cfg.timezone}",
                "-e", f"PYTHONHASHSEED={cfg.random_seed}",
                "-e", f"TASKFORGE_SEED={cfg.random_seed}",
                "-w", "/workspace",
                cfg.image,
                "sh", "-c", wrapped_cmd,
            ]
            created = self._run_docker(create_args, timeout=20)
            if created.returncode != 0:
                raise SandboxError(f"docker create failed: {created.stderr.strip()}")
            cid = created.stdout.strip()

            try:
                cp_in = self._run_docker(["cp", f"{staged}/.", f"{cid}:/workspace"], timeout=60)
                if cp_in.returncode != 0:
                    raise SandboxError(f"docker cp into container failed: {cp_in.stderr.strip()}")

                start_ts = time.monotonic()
                timed_out = False
                try:
                    proc = subprocess.run(
                        [self.docker_bin, "start", "-a", cid],
                        capture_output=True,
                        text=True,
                        encoding="utf-8",
                        errors="replace",
                        timeout=cfg.timeout_sec,
                    )
                    stdout, stderr, exit_code = proc.stdout, proc.stderr, proc.returncode
                except subprocess.TimeoutExpired as exc:
                    timed_out = True
                    self._run_docker(["kill", cid], timeout=10)
                    stdout = (exc.stdout or "") if isinstance(exc.stdout, str) else ""
                    stderr = ((exc.stderr or "") if isinstance(exc.stderr, str) else "") + "\nSandbox timeout exceeded."
                    exit_code = 124
                duration = round(time.monotonic() - start_ts, 3)

                collected: dict[str, bytes] = {}
                for container_path in collect_paths or []:
                    out_file = tmp_path / Path(container_path).name
                    cp_out = self._run_docker(["cp", f"{cid}:{container_path}", str(out_file)], timeout=20)
                    if cp_out.returncode == 0 and out_file.is_file():
                        collected[container_path] = out_file.read_bytes()

                return SandboxResult(
                    command=command,
                    stdout=stdout,
                    stderr=stderr,
                    exit_code=exit_code,
                    duration_sec=duration,
                    timed_out=timed_out,
                    collected_files=collected,
                    config=cfg,
                )
            finally:
                self._run_docker(["rm", "-f", cid], timeout=15)
