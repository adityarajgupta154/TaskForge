"""Runtime settings endpoints with masked API keys."""

from fastapi import APIRouter

from app.config import get_settings
from app.schemas import SettingsResponse, SettingsUpdateRequest

router = APIRouter(prefix="/settings", tags=["settings"])


def mask_secret(secret: str) -> str:
    """Return a masked representation of an API key without leaking plaintext."""
    cleaned = (secret or "").strip()
    if not cleaned or cleaned == "your-api-key-here":
        return ""
    if len(cleaned) <= 6:
        return "****"
    return f"{cleaned[:3]}****{cleaned[-4:]}"


@router.get("", response_model=SettingsResponse)
def get_settings_endpoint() -> SettingsResponse:
    """Return active provider, models, and validation thresholds (API key masked)."""
    s = get_settings()
    return SettingsResponse(
        llm_provider=s.llm_provider,
        llm_api_key_masked=mask_secret(s.llm_api_key),
        llm_base_url=s.llm_base_url,
        llm_model=s.llm_model,
        llm_fast_model=s.llm_fast_model,
        llm_strong_model=s.llm_strong_model,
        run_budget_cap_usd=s.run_budget_cap_usd,
        sandbox_timeout_sec=s.sandbox_timeout_sec,
        sandbox_memory_limit=s.sandbox_memory_limit,
        sandbox_cpu_limit=s.sandbox_cpu_limit,
        flakiness_runs=s.flakiness_runs,
        similarity_threshold=s.similarity_threshold,
        mutation_target_pct=s.mutation_target_pct,
        coverage_target_pct=s.coverage_target_pct,
        min_quality_score=s.min_quality_score,
        calibration_k=s.calibration_k,
        pipeline_concurrency=s.pipeline_concurrency,
    )


@router.put("", response_model=SettingsResponse)
def update_settings_endpoint(payload: SettingsUpdateRequest) -> SettingsResponse:
    """Update active provider, model names, or quality thresholds in memory."""
    s = get_settings()
    updates = payload.model_dump(exclude_unset=True)
    for key, val in updates.items():
        if hasattr(s, key) and val is not None:
            setattr(s, key, val)
    return get_settings_endpoint()
