"""Variant generator mutating validated tasks into harder or altered variants."""

import json
from enum import Enum
from pathlib import Path
from typing import Any

from app.llm.client import LLMClient
from app.llm.prompts import render_template
from app.pipeline.agent_schemas import TaskSpec
from app.pipeline.agents import render_requirements_md
from app.pipeline.analyzer import trim_repo_map_to_budget


class VariantStrategy(str, Enum):
    """Supported mutation strategies for generating task variants."""

    EXTRA_CONSTRAINT = "extra_constraint"
    CHANGED_BUSINESS_RULE = "changed_business_rule"
    BACKWARD_COMPATIBILITY = "backward_compatibility"
    DIFFERENT_API_SHAPE = "different_api_shape"


_STRATEGY_DESCRIPTIONS: dict[VariantStrategy, str] = {
    VariantStrategy.EXTRA_CONSTRAINT: "Add a strict operational constraint (e.g., idempotency key, max cap, or rate limit).",
    VariantStrategy.CHANGED_BUSINESS_RULE: "Alter the core business rule (e.g., tiered calculation, stackable rules, or threshold inversion).",
    VariantStrategy.BACKWARD_COMPATIBILITY: "Require preserving legacy request/response fields and behavior while supporting the new contract.",
    VariantStrategy.DIFFERENT_API_SHAPE: "Expose the capability through a different API shape (e.g., batch endpoint, query filter, or header-driven mode).",
}


class VariantGenerator:
    """Produces mutated TaskSpec variants from an existing validated task package."""

    def __init__(self, llm: LLMClient) -> None:
        self.llm = llm

    def generate_variant_spec(
        self,
        *,
        base_task_dir: Path,
        repo_map: dict[str, Any],
        strategy: VariantStrategy,
        seed: int,
        run_id: str | None = None,
        task_id: str | None = None,
        model: str | None = None,
    ) -> tuple[TaskSpec, str]:
        """Generate a mutated TaskSpec and rendered requirements.md from a validated task."""
        req_path = base_task_dir / "requirements.md"
        if not req_path.is_file():
            raise FileNotFoundError(f"Base task requirements.md not found: {req_path}")
        base_req = req_path.read_text(encoding="utf-8")
        trimmed_map, _, _ = trim_repo_map_to_budget(repo_map, max_tokens=2000)

        prompt = render_template(
            "variant.txt",
            base_requirements_md=base_req,
            strategy=strategy.value,
            strategy_description=_STRATEGY_DESCRIPTIONS[strategy],
            seed=seed,
            repo_map_json=json.dumps(trimmed_map, indent=2),
        )
        spec = self.llm.complete_json(
            prompt,
            TaskSpec,
            model=model,
            temperature=0.2,
            run_id=run_id,
            task_id=task_id,
            stage="variant_generator",
        )
        return spec, render_requirements_md(spec)
