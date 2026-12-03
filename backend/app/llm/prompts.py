"""Loader and formatter for prompt template files."""

from functools import lru_cache
from pathlib import Path

_TEMPLATE_DIR = Path(__file__).resolve().parent / "prompt_templates"


@lru_cache
def load_template(name: str) -> str:
    """Load a prompt template file from app/llm/prompt_templates/."""
    path = _TEMPLATE_DIR / name
    if not path.is_file():
        raise FileNotFoundError(f"Prompt template not found: {path}")
    return path.read_text(encoding="utf-8")


def render_template(name: str, **kwargs: object) -> str:
    """Format a named prompt template with keyword arguments."""
    return load_template(name).format(**kwargs)
