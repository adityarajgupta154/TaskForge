"""Provider-agnostic LLM adapter interfaces and exceptions."""

from abc import ABC, abstractmethod
from dataclasses import dataclass
from typing import Any


class LLMError(Exception):
    """Base exception for LLM adapter failures."""


class LLMAuthError(LLMError):
    """Raised when the LLM provider rejects credentials (HTTP 401/403 or invalid key)."""


class LLMValidationError(LLMError):
    """Raised when LLM output fails JSON or Pydantic schema validation after retries."""


class BudgetExceededError(LLMError):
    """Raised when a run exceeds its configured USD budget cap."""


@dataclass
class LLMResult:
    """Raw completion result returned by an LLM provider."""

    content: str
    input_tokens: int = 0
    output_tokens: int = 0
    cost_usd: float = 0.0
    model: str = ""
    provider: str = ""
    cache_hit: bool = False


class BaseLLMProvider(ABC):
    """Provider-agnostic interface for text/JSON generation."""

    provider_name: str = "base"

    @abstractmethod
    def generate(
        self,
        prompt: str,
        *,
        system_prompt: str | None = None,
        model: str | None = None,
        temperature: float = 0.2,
        json_schema: dict[str, Any] | None = None,
    ) -> LLMResult:
        """Generate a completion from the underlying model provider."""
