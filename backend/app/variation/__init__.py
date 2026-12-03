"""Variation engine: seeded planning, coverage matrix, deduplication, variants, and diversity."""

from app.variation.dedup import (
    BaseEmbeddingProvider,
    OpenAIEmbeddingProvider,
    TfidfLocalEmbeddingProvider,
    build_similarity_matrix,
    check_duplicate,
    compute_patch_fingerprint,
)
from app.variation.metrics import compute_diversity_score
from app.variation.planner import CoveragePlanner, SeedPlan, plan_from_seed
from app.variation.variants import VariantGenerator, VariantStrategy

__all__ = [
    "BaseEmbeddingProvider",
    "CoveragePlanner",
    "OpenAIEmbeddingProvider",
    "SeedPlan",
    "TfidfLocalEmbeddingProvider",
    "VariantGenerator",
    "VariantStrategy",
    "build_similarity_matrix",
    "check_duplicate",
    "compute_diversity_score",
    "compute_patch_fingerprint",
    "plan_from_seed",
]
