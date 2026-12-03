"""Orchestrated LLMClient with prompt-hash caching, Pydantic validation, retries, and cost cap."""

import hashlib
import json
import re
from typing import TypeVar
from pydantic import BaseModel, ValidationError
from sqlmodel import Session, select

from app.config import Settings, get_settings
from app.llm.base import BaseLLMProvider, BudgetExceededError, LLMResult, LLMValidationError
from app.llm.providers import FakeLLMClient, GeminiProvider, OpenAIProvider
from app.logging_config import get_logger
from app.models import LLMCache, LLMCall, Run

T = TypeVar("T", bound=BaseModel)
logger = get_logger(__name__)

_CODE_FENCE_RE = re.compile(r"^```(?:json)?\s*(.*?)\s*```$", re.DOTALL)


def strip_json_fences(raw: str) -> str:
    """Remove optional markdown code fences around JSON output."""
    text = raw.strip()
    match = _CODE_FENCE_RE.match(text)
    return match.group(1).strip() if match else text


def compute_prompt_hash(
    provider: str,
    model: str,
    temperature: float,
    system_prompt: str | None,
    prompt: str,
    schema_name: str,
) -> str:
    """Compute deterministic SHA-256 hash for caching LLM responses."""
    canonical = json.dumps(
        {
            "provider": provider,
            "model": model,
            "temperature": temperature,
            "system_prompt": system_prompt or "",
            "prompt": prompt,
            "schema": schema_name,
        },
        sort_keys=True,
    )
    return hashlib.sha256(canonical.encode("utf-8")).hexdigest()


def build_provider(settings: Settings) -> BaseLLMProvider:
    """Instantiate the configured BaseLLMProvider from settings."""
    name = settings.llm_provider.lower().strip()
    if name == "openai":
        return OpenAIProvider(settings.llm_api_key, settings.llm_model, settings.llm_base_url)
    if name == "gemini":
        return GeminiProvider(settings.llm_api_key, settings.llm_model)
    if name == "fake":
        return FakeLLMClient()
    raise ValueError(f"Unsupported LLM_PROVIDER: {settings.llm_provider}")


class LLMClient:
    """High-level LLM adapter handling caching, schema validation, retries, and run budgets."""

    def __init__(
        self,
        provider: BaseLLMProvider,
        session: Session,
        settings: Settings | None = None,
    ) -> None:
        self.provider = provider
        self.session = session
        self.settings = settings or get_settings()

    def _check_budget(self, run_id: str | None) -> Run | None:
        """Verify the run has not already reached its USD budget cap."""
        if run_id is None:
            return None
        run = self.session.get(Run, run_id)
        if run is None:
            return None
        cap = run.budget_cap_usd if run.budget_cap_usd is not None else self.settings.run_budget_cap_usd
        if run.total_cost_usd >= cap:
            raise BudgetExceededError(
                f"Run {run_id} reached budget cap (${run.total_cost_usd:.4f} >= ${cap:.4f})."
            )
        return run

    def _log_call(
        self,
        *,
        run_id: str | None,
        task_id: str | None,
        stage: str,
        model: str,
        seed: int | None = None,
        prompt_hash: str,
        prompt: str,
        result: LLMResult | None,
        success: bool,
        error_message: str = "",
    ) -> None:
        """Persist an LLMCall audit row (including model, prompt_hash, seed) and update Run spend."""
        cost = 0.0 if (result is None or result.cache_hit) else result.cost_usd
        in_tok = result.input_tokens if result else 0
        out_tok = result.output_tokens if result else 0

        if seed is None and run_id is not None:
            run_row = self.session.get(Run, run_id)
            if run_row is not None:
                seed = run_row.seed

        logger.info(
            "LLM call recorded",
            extra={
                "model": model,
                "prompt_hash": prompt_hash,
                "seed": seed,
                "stage": stage,
                "cache_hit": bool(result and result.cache_hit),
                "success": success,
            },
        )

        entry = LLMCall(
            run_id=run_id,
            task_id=task_id,
            stage=stage,
            provider=self.provider.provider_name,
            model=model,
            seed=seed,
            prompt_hash=prompt_hash,
            prompt_preview=prompt[:240],
            response_text=(result.content if result else "")[:4000],
            input_tokens=in_tok,
            output_tokens=out_tok,
            cost_usd=cost,
            cache_hit=result.cache_hit if result else False,
            success=success,
            error_message=error_message[:500],
        )
        self.session.add(entry)

        if run_id is not None and result is not None and not result.cache_hit:
            run = self.session.get(Run, run_id)
            if run is not None:
                run.total_cost_usd = round(run.total_cost_usd + cost, 6)
                run.total_tokens += in_tok + out_tok
                self.session.add(run)

        self.session.commit()

    def complete_json(
        self,
        prompt: str,
        response_model: type[T],
        *,
        system_prompt: str | None = None,
        model: str | None = None,
        temperature: float = 0.2,
        run_id: str | None = None,
        task_id: str | None = None,
        stage: str = "general",
        seed: int | None = None,
        use_cache: bool = True,
        max_retries: int = 2,
    ) -> T:
        """Call provider (or cache) and validate response against a Pydantic model."""
        target_model = model or self.settings.llm_model
        schema = response_model.model_json_schema()
        prompt_hash = compute_prompt_hash(
            self.provider.provider_name,
            target_model,
            temperature,
            system_prompt,
            prompt,
            response_model.__name__,
        )

        if use_cache:
            cached = self.session.exec(
                select(LLMCache).where(LLMCache.prompt_hash == prompt_hash)
            ).first()
            if cached is not None:
                parsed = response_model.model_validate_json(strip_json_fences(cached.response_text))
                hit_result = LLMResult(
                    content=cached.response_text,
                    input_tokens=cached.input_tokens,
                    output_tokens=cached.output_tokens,
                    cost_usd=0.0,
                    model=cached.model,
                    provider=cached.provider,
                    cache_hit=True,
                )
                self._log_call(
                    run_id=run_id,
                    task_id=task_id,
                    stage=stage,
                    model=target_model,
                    seed=seed,
                    prompt_hash=prompt_hash,
                    prompt=prompt,
                    result=hit_result,
                    success=True,
                )
                return parsed

        last_error = ""
        current_prompt = prompt
        for attempt in range(max_retries + 1):
            self._check_budget(run_id)
            result = self.provider.generate(
                current_prompt,
                system_prompt=system_prompt,
                model=target_model,
                temperature=temperature,
                json_schema=schema,
            )
            cleaned = strip_json_fences(result.content)
            try:
                parsed = response_model.model_validate_json(cleaned)
                self._log_call(
                    run_id=run_id,
                    task_id=task_id,
                    stage=stage,
                    model=result.model or target_model,
                    seed=seed,
                    prompt_hash=prompt_hash,
                    prompt=prompt,
                    result=result,
                    success=True,
                )
                if use_cache:
                    self.session.merge(
                        LLMCache(
                            prompt_hash=prompt_hash,
                            provider=self.provider.provider_name,
                            model=result.model or target_model,
                            temperature=temperature,
                            response_text=cleaned,
                            input_tokens=result.input_tokens,
                            output_tokens=result.output_tokens,
                            cost_usd=result.cost_usd,
                        )
                    )
                    self.session.commit()
                return parsed
            except (ValidationError, json.JSONDecodeError, ValueError) as exc:
                last_error = str(exc)
                logger.warning(
                    "LLM JSON validation failed",
                    extra={"stage": stage, "attempt": attempt + 1, "error": last_error[:200]},
                )
                self._log_call(
                    run_id=run_id,
                    task_id=task_id,
                    stage=stage,
                    model=result.model or target_model,
                    seed=seed,
                    prompt_hash=prompt_hash,
                    prompt=prompt,
                    result=result,
                    success=False,
                    error_message=last_error,
                )
                current_prompt = (
                    f"{prompt}\n\nYour previous output was invalid JSON/schema ({last_error}). "
                    f"Return ONLY valid JSON matching schema: {json.dumps(schema)}"
                )

        raise LLMValidationError(
            f"LLM output failed schema {response_model.__name__} after {max_retries + 1} attempts: {last_error}"
        )
