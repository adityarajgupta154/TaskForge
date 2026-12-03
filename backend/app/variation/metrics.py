"""Quantitative diversity score calculation for a task collection."""

import json
import math
from collections import Counter
from typing import Any

from app.pipeline.taxonomy import FEATURE_TAXONOMY


def _normalized_entropy(counts: Counter[str], total_buckets: int) -> float:
    total = sum(counts.values())
    if total == 0 or total_buckets <= 1:
        return 0.0
    entropy = -sum((c / total) * math.log(c / total) for c in counts.values() if c > 0)
    max_entropy = math.log(total_buckets)
    return min(1.0, entropy / max_entropy) if max_entropy > 0 else 0.0


def compute_diversity_score(
    tasks: list[dict[str, Any]],
    *,
    similarity_matrix: list[list[float]] | None = None,
) -> dict[str, Any]:
    """Compute diversity metrics (0..1 composite score + breakdowns) for a set of tasks."""
    if not tasks:
        return {
            "task_count": 0,
            "diversity_score": 0.0,
            "unique_categories": 0,
            "unique_difficulties": 0,
            "unique_modules": 0,
            "mean_pairwise_similarity": 0.0,
            "category_distribution": {},
            "difficulty_distribution": {},
        }

    cat_counts = Counter(str(t.get("feature_category", "unknown")) for t in tasks)
    diff_counts = Counter(str(t.get("difficulty", 1)) for t in tasks)
    modules: set[str] = set()
    for t in tasks:
        tags = t.get("variation_tags") or {}
        if isinstance(tags, str):
            try:
                tags = json.loads(tags)
            except json.JSONDecodeError:
                tags = {}
        area = tags.get("code_area")
        if area:
            modules.add(str(area))

    cat_entropy = _normalized_entropy(cat_counts, len(FEATURE_TAXONOMY))
    diff_spread = len(diff_counts) / 5.0
    mod_spread = min(1.0, len(modules) / max(1, min(len(tasks), 5)))

    mean_sim = 0.0
    if similarity_matrix and len(similarity_matrix) > 1:
        pair_vals = [
            similarity_matrix[i][j]
            for i in range(len(similarity_matrix))
            for j in range(i + 1, len(similarity_matrix))
        ]
        mean_sim = round(sum(pair_vals) / len(pair_vals), 4) if pair_vals else 0.0

    novelty = max(0.0, 1.0 - mean_sim)
    composite = round(0.35 * cat_entropy + 0.25 * diff_spread + 0.20 * mod_spread + 0.20 * novelty, 4)

    return {
        "task_count": len(tasks),
        "diversity_score": composite,
        "unique_categories": len(cat_counts),
        "unique_difficulties": len(diff_counts),
        "unique_modules": len(modules),
        "mean_pairwise_similarity": mean_sim,
        "category_distribution": dict(sorted(cat_counts.items())),
        "difficulty_distribution": dict(sorted(diff_counts.items())),
    }
