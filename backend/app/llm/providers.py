"""Concrete LLM provider implementations (OpenAI-compatible, Gemini, Fake)."""

from collections import deque
from typing import Any, Callable
import httpx

from app.llm.base import BaseLLMProvider, LLMAuthError, LLMError, LLMResult

# Approximate per-1M-token USD pricing for cost estimation when provider omits cost.
_MODEL_PRICING_PER_1M: dict[str, tuple[float, float]] = {
    "gpt-4o-mini": (0.15, 0.60),
    "gpt-4o": (2.50, 10.00),
    "gemini-2.5-flash": (0.15, 0.60),
    "gemini-2.5-pro": (1.25, 10.00),
    "fake-model": (0.00, 0.00),
}


def estimate_cost_usd(model: str, input_tokens: int, output_tokens: int) -> float:
    """Estimate USD cost from token counts."""
    in_rate, out_rate = _MODEL_PRICING_PER_1M.get(model, (0.50, 1.50))
    return round((input_tokens * in_rate + output_tokens * out_rate) / 1_000_000, 6)


class OpenAIProvider(BaseLLMProvider):
    """OpenAI and OpenAI-compatible Chat Completions provider."""

    provider_name = "openai"

    def __init__(self, api_key: str, default_model: str = "gpt-4o-mini", base_url: str = "") -> None:
        self.api_key = api_key
        self.default_model = default_model
        self.base_url = (base_url or "https://api.openai.com/v1").rstrip("/")

    def generate(
        self,
        prompt: str,
        *,
        system_prompt: str | None = None,
        model: str | None = None,
        temperature: float = 0.2,
        json_schema: dict[str, Any] | None = None,
    ) -> LLMResult:
        if not self.api_key:
            raise LLMError("LLM_API_KEY is required for OpenAIProvider.")
        target_model = model or self.default_model
        messages = []
        if system_prompt:
            messages.append({"role": "system", "content": system_prompt})
        messages.append({"role": "user", "content": prompt})

        payload: dict[str, Any] = {
            "model": target_model,
            "messages": messages,
            "temperature": temperature,
        }
        if json_schema is not None:
            payload["response_format"] = {"type": "json_object"}

        headers = {"Authorization": f"Bearer {self.api_key}", "Content-Type": "application/json"}
        with httpx.Client(timeout=60.0) as client:
            resp = client.post(f"{self.base_url}/chat/completions", json=payload, headers=headers)
        if resp.status_code in (401, 403):
            raise LLMAuthError(
                f"OpenAIProvider authentication failed (HTTP {resp.status_code}): check LLM_API_KEY / OPENAI_API_KEY."
            )
        if resp.status_code >= 400:
            raise LLMError(f"OpenAIProvider HTTP {resp.status_code}: {resp.text[:300]}")

        data = resp.json()
        content = data["choices"][0]["message"]["content"]
        usage = data.get("usage", {})
        in_tok = int(usage.get("prompt_tokens", 0))
        out_tok = int(usage.get("completion_tokens", 0))
        return LLMResult(
            content=content,
            input_tokens=in_tok,
            output_tokens=out_tok,
            cost_usd=estimate_cost_usd(target_model, in_tok, out_tok),
            model=target_model,
            provider=self.provider_name,
        )


class GeminiProvider(BaseLLMProvider):
    """Google Gemini Generative Language API provider."""

    provider_name = "gemini"

    def __init__(self, api_key: str, default_model: str = "gemini-2.5-flash") -> None:
        self.api_key = api_key
        self.default_model = default_model

    def generate(
        self,
        prompt: str,
        *,
        system_prompt: str | None = None,
        model: str | None = None,
        temperature: float = 0.2,
        json_schema: dict[str, Any] | None = None,
    ) -> LLMResult:
        if not self.api_key:
            raise LLMError("LLM_API_KEY is required for GeminiProvider.")
        target_model = model or self.default_model
        url = f"https://generativelanguage.googleapis.com/v1beta/models/{target_model}:generateContent"

        body: dict[str, Any] = {
            "contents": [{"role": "user", "parts": [{"text": prompt}]}],
            "generationConfig": {"temperature": temperature},
        }
        if system_prompt:
            body["systemInstruction"] = {"parts": [{"text": system_prompt}]}
        if json_schema is not None:
            body["generationConfig"]["responseMimeType"] = "application/json"

        with httpx.Client(timeout=60.0) as client:
            resp = client.post(url, params={"key": self.api_key}, json=body)
        if resp.status_code in (401, 403) or (resp.status_code >= 400 and "API_KEY_INVALID" in resp.text):
            raise LLMAuthError(
                f"GeminiProvider authentication failed (HTTP {resp.status_code}): check LLM_API_KEY / GEMINI_API_KEY."
            )
        if resp.status_code >= 400:
            raise LLMError(f"GeminiProvider HTTP {resp.status_code}: {resp.text[:300]}")

        data = resp.json()
        parts = data["candidates"][0]["content"]["parts"]
        content = "".join(part.get("text", "") for part in parts)
        usage = data.get("usageMetadata", {})
        in_tok = int(usage.get("promptTokenCount", 0))
        out_tok = int(usage.get("candidatesTokenCount", 0))
        return LLMResult(
            content=content,
            input_tokens=in_tok,
            output_tokens=out_tok,
            cost_usd=estimate_cost_usd(target_model, in_tok, out_tok),
            model=target_model,
            provider=self.provider_name,
        )


class FakeLLMClient(BaseLLMProvider):
    """Deterministic fake provider for offline unit and integration tests."""

    provider_name = "fake"

    def __init__(
        self,
        responses: list[str | LLMResult] | None = None,
        responder: Callable[[str], str | LLMResult] | None = None,
        default_cost_usd: float = 0.01,
    ) -> None:
        self._queue: deque[str | LLMResult] = deque(responses or [])
        self._responder = responder
        self.default_cost_usd = default_cost_usd
        self.calls: list[dict[str, Any]] = []

    def generate(
        self,
        prompt: str,
        *,
        system_prompt: str | None = None,
        model: str | None = None,
        temperature: float = 0.2,
        json_schema: dict[str, Any] | None = None,
    ) -> LLMResult:
        target_model = model or "fake-model"
        self.calls.append({
            "prompt": prompt,
            "system_prompt": system_prompt,
            "model": target_model,
            "temperature": temperature,
            "json_schema": json_schema,
        })
        if self._queue:
            item = self._queue.popleft()
        elif self._responder is not None:
            item = self._responder(prompt)
        else:
            item = '{"ok": true}'

        if isinstance(item, LLMResult):
            return item
        return LLMResult(
            content=item,
            input_tokens=max(1, len(prompt) // 4),
            output_tokens=max(1, len(item) // 4),
            cost_usd=self.default_cost_usd,
            model=target_model,
            provider=self.provider_name,
        )
