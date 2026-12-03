"""Feature taxonomy (PRD Section 6) and computed difficulty rubric."""

from dataclasses import dataclass


@dataclass(frozen=True)
class TaxonomyCategory:
    """Single category in the TaskForge variation taxonomy."""

    id: str
    label: str
    description: str
    example: str


FEATURE_TAXONOMY: list[TaxonomyCategory] = [
    TaxonomyCategory("new_feature", "New feature (additive)", "Add a cohesive user-facing capability.", "Discount codes or wishlist"),
    TaxonomyCategory("business_rule_change", "Business-rule change", "Modify pricing, threshold, or eligibility rules.", "Tiered shipping thresholds"),
    TaxonomyCategory("validation_error_handling", "Validation and error handling", "Enforce strict input bounds and clean HTTP error responses.", "Reject negative quantities"),
    TaxonomyCategory("refactor_behavior_preserved", "Refactor with behavior preserved", "Restructure internal code while keeping API contracts intact.", "Extract pricing strategy"),
    TaxonomyCategory("bug_fix", "Bug fix from a seeded bug", "Fix an existing defect in calculation, validation, or state handling.", "Fix tax rounding precision"),
    TaxonomyCategory("api_extension", "API extension", "Extend endpoints with filtering, sorting, pagination, or bulk ops.", "Filter and paginate orders"),
    TaxonomyCategory("data_persistence", "Data and persistence", "Add model fields, metadata, or soft-delete lifecycle.", "Soft delete products"),
    TaxonomyCategory("performance", "Performance", "Optimize repeated lookups or add deterministic caching.", "Cache catalog queries"),
    TaxonomyCategory("security", "Security", "Add rate limiting, input sanitization, or access checks.", "Rate-limit checkout calls"),
    TaxonomyCategory("concurrency_idempotency", "Concurrency and idempotency", "Ensure idempotent mutations and safe concurrent updates.", "Idempotent order checkout"),
    TaxonomyCategory("integration", "Integration", "Add pluggable provider/webhook interface with deterministic fake.", "Order webhook notifier"),
]

TAXONOMY_BY_ID: dict[str, TaxonomyCategory] = {c.id: c for c in FEATURE_TAXONOMY}
REQUIREMENT_STYLES: list[str] = ["user_story", "technical_ticket", "bug_report"]
TEST_STYLES: list[str] = ["unit", "integration", "api"]


def compute_difficulty(
    *,
    lines_changed: int,
    files_touched: int,
    distinct_modules: int,
    new_abstraction: bool,
    edge_cases_count: int,
    solver_pass_rate: float | None = None,
) -> int:
    """Compute objective 1-5 difficulty score from patch and spec complexity."""
    score = 1.0
    if lines_changed >= 40:
        score += 0.7
    if lines_changed >= 120:
        score += 0.8
    if files_touched >= 3:
        score += 0.6
    if files_touched >= 6:
        score += 0.6
    if distinct_modules >= 2:
        score += 0.5
    if new_abstraction:
        score += 0.6
    if edge_cases_count >= 4:
        score += 0.4
    if solver_pass_rate is not None:
        if solver_pass_rate < 0.3:
            score += 0.8
        elif solver_pass_rate > 0.9:
            score -= 0.4
    return max(1, min(5, round(score)))
