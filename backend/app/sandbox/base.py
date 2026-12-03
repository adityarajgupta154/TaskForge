"""Base abstractions for isolated sandbox execution."""

from abc import ABC, abstractmethod
from dataclasses import dataclass
from pathlib import Path


class SandboxError(Exception):
    """Raised when the sandbox runtime itself cannot start or execute."""


PYTHON_SANDBOX_IMAGE = "taskforge-sandbox-py:3.11"
NODE_SANDBOX_IMAGE = "taskforge-sandbox-node:20"


def sandbox_image_for_language(language: str | None) -> str:
    """Return the prebuilt sandbox Docker image matching a repository language."""
    lang = (language or "python").lower().strip()
    if lang in ("javascript", "typescript", "js", "ts", "node"):
        return NODE_SANDBOX_IMAGE
    return PYTHON_SANDBOX_IMAGE


@dataclass(frozen=True)
class SandboxConfig:
    """Resource, isolation, and determinism limits for a sandbox run."""

    image: str = PYTHON_SANDBOX_IMAGE
    timeout_sec: int = 60
    memory_limit: str = "512m"
    cpu_limit: float = 1.0
    timezone: str = "UTC"
    random_seed: int = 42
    user: str = "10001:10001"
    network: str = "none"


@dataclass
class SandboxResult:
    """Captured output and metadata from a sandboxed command."""

    command: str
    stdout: str
    stderr: str
    exit_code: int
    duration_sec: float
    timed_out: bool = False
    collected_files: dict[str, bytes] | None = None
    config: SandboxConfig | None = None


class BaseSandboxRunner(ABC):
    """Interface for executing repository checks inside an isolated container."""

    @abstractmethod
    def run(
        self,
        workspace_dir: Path,
        command: str,
        *,
        config: SandboxConfig | None = None,
        extra_files: dict[str, bytes] | None = None,
        collect_paths: list[str] | None = None,
    ) -> SandboxResult:
        """Copy workspace into sandbox, run command, collect artifacts, and clean up."""
