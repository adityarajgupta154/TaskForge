"""Feature taxonomy aligned to Track 1 Official Spec (new features & behavior changes only)."""

from dataclasses import dataclass


@dataclass(frozen=True)
class TaxonomyCategory:
    """Single category in the TaskForge variation taxonomy."""

    id: str
    label: str
    description: str
    example: str


# Strictly non-bug-fix feature and behavior-change categories per Official Spec.
FEATURE_TAXONOMY: list[TaxonomyCategory] = [
    TaxonomyCategory(
        "parameter_type",
        "New parameter type",
        "Add a new ParamType subclass or extend type parsing/conversion rules.",
        "Add a DurationParamType or KeyValueParamType supporting typed CLI parsing",
    ),
    TaxonomyCategory(
        "option_command_behavior",
        "Option or command behavior",
        "Add a new option flag, command/group option behavior, or execution rule.",
        "Support mutually exclusive option groups or conditional option prompts",
    ),
    TaxonomyCategory(
        "help_formatting",
        "Help & usage formatting",
        "Extend HelpFormatter, usage rendering, option grouping, or suggestion output.",
        "Support categorized option sections and structured JSON/compact help formatting",
    ),
    TaxonomyCategory(
        "shell_completion",
        "Shell completion behavior",
        "Extend CompletionItem metadata, completion script generation, or filtering.",
        "Support dynamic completion sorting, group headers, or zsh/fish descriptions",
    ),
    TaxonomyCategory(
        "validation_callback",
        "Validation & callback behavior",
        "Add eager/deferred validation hooks, constraint checks, or callback contracts.",
        "Support cross-parameter validation callbacks or bounded repeat count checks",
    ),
    TaxonomyCategory(
        "env_config",
        "Config & envvar handling",
        "Extend envvar precedence, auto_envvar_prefix, default_map resolution, or Context settings.",
        "Support structured delimiter-split envvar overrides or nested default_map key lookup",
    ),
    TaxonomyCategory(
        "api_extension",
        "Public API extension",
        "Extend Context, Command, Group, decorators, or CliRunner programmatic APIs.",
        "Add Context resource lifecycle hooks or structured CliRunner invocation tracing",
    ),
    TaxonomyCategory(
        "security_hardening",
        "Security-hardening feature",
        "Add safe secret/redaction controls, size bounds, or path containment checks (never exploits).",
        "Support bounded File/Path traversal confinement or auto-masked secret env echoes",
    ),
]

TAXONOMY_BY_ID: dict[str, TaxonomyCategory] = {c.id: c for c in FEATURE_TAXONOMY}
REQUIREMENT_STYLES: list[str] = ["feature_spec", "technical_rfc", "user_story"]
TEST_STYLES: list[str] = ["unit", "cli_runner", "integration"]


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
