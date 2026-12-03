"""Seeded generation planning and coverage-driven (category x module x difficulty) matrix."""

import hashlib
import json
import random
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from app.pipeline.taxonomy import FEATURE_TAXONOMY, REQUIREMENT_STYLES, TEST_STYLES


@dataclass(frozen=True)
class SeedPlan:
    """Deterministic generation target derived from a seed or coverage cell."""

    seed: int
    category: str
    target_module: str
    target_difficulty: int
    requirement_style: str
    test_style: str


def extract_candidate_modules(repo_map: dict[str, Any]) -> list[str]:
    """Extract non-test source module paths from a RepoMap dict."""
    modules = []
    for mod in repo_map.get("modules", []):
        path = str(mod.get("path") or mod.get("module") or "")
        if (
            not path
            or path.startswith(("tests/", "docs/", "examples/"))
            or path.endswith(("__init__.py", "setup.py", "conftest.py"))
        ):
            continue
        modules.append(path)
    src_modules = [
        m
        for m in modules
        if m.startswith(("src/", "app/")) and not Path(m).name.startswith("_")
    ]
    chosen = src_modules or [m for m in modules if not Path(m).name.startswith("_")] or modules
    return sorted(set(chosen)) or ["src/click/core.py"]


def plan_from_seed(
    seed: int,
    repo_map: dict[str, Any],
    *,
    allowed_categories: list[str] | None = None,
    difficulty_min: int = 1,
    difficulty_max: int = 5,
) -> SeedPlan:
    """Deterministically map (seed, repo_map_hash) to category, module, difficulty, and styles."""
    cats = allowed_categories or [c.id for c in FEATURE_TAXONOMY]
    modules = extract_candidate_modules(repo_map)
    repo_hash = hashlib.sha256(
        json.dumps(modules, sort_keys=True).encode("utf-8")
    ).hexdigest()[:8]
    rng = random.Random(f"{seed}:{repo_hash}")

    diffs = list(range(max(1, difficulty_min), min(5, difficulty_max) + 1))
    return SeedPlan(
        seed=seed,
        category=rng.choice(cats),
        target_module=rng.choice(modules),
        target_difficulty=rng.choice(diffs),
        requirement_style=rng.choice(REQUIREMENT_STYLES),
        test_style=rng.choice(TEST_STYLES),
    )


class CoveragePlanner:
    """Tracks category x module x difficulty coverage and picks the least-covered cell next."""

    def __init__(
        self,
        repo_map: dict[str, Any],
        *,
        allowed_categories: list[str] | None = None,
        difficulty_levels: list[int] | None = None,
    ) -> None:
        self.categories = allowed_categories or [c.id for c in FEATURE_TAXONOMY]
        self.modules = extract_candidate_modules(repo_map)
        self.difficulties = difficulty_levels or [1, 2, 3, 4, 5]
        self.counts: dict[tuple[str, str, int], int] = {
            (cat, mod, diff): 0
            for cat in self.categories
            for mod in self.modules
            for diff in self.difficulties
        }
        self.category_counts: dict[str, int] = {cat: 0 for cat in self.categories}
        self.module_counts: dict[str, int] = {mod: 0 for mod in self.modules}
        self.difficulty_counts: dict[int, int] = {diff: 0 for diff in self.difficulties}

    def record_task(self, *, category: str, module: str, difficulty: int) -> None:
        """Increment coverage counts for an existing or newly generated task."""
        diff_clamped = max(1, min(5, int(difficulty)))
        if category in self.category_counts:
            self.category_counts[category] += 1
        if diff_clamped in self.difficulty_counts:
            self.difficulty_counts[diff_clamped] += 1
        matched_mod = next((m for m in self.modules if module in m or m in module), self.modules[0])
        if matched_mod in self.module_counts:
            self.module_counts[matched_mod] += 1
        key = (category, matched_mod, diff_clamped)
        if key in self.counts:
            self.counts[key] += 1

    def pick_next(self, seed: int) -> SeedPlan:
        """Pick the least-covered (category, module, difficulty) cell, using seed to break ties."""
        rng = random.Random(seed)
        # Prioritize cells whose category, module, difficulty, and 3D cell have lowest counts.
        min_score = min(
            (
                self.category_counts[cat] * 1000
                + self.module_counts[mod] * 100
                + self.difficulty_counts[diff] * 10
                + cnt
            )
            for (cat, mod, diff), cnt in self.counts.items()
        )
        candidates = [
            cell
            for cell, cnt in sorted(self.counts.items())
            if (
                self.category_counts[cell[0]] * 1000
                + self.module_counts[cell[1]] * 100
                + self.difficulty_counts[cell[2]] * 10
                + cnt
            )
            == min_score
        ]
        chosen_cat, chosen_mod, chosen_diff = rng.choice(candidates)
        return SeedPlan(
            seed=seed,
            category=chosen_cat,
            target_module=chosen_mod,
            target_difficulty=chosen_diff,
            requirement_style=rng.choice(REQUIREMENT_STYLES),
            test_style=rng.choice(TEST_STYLES),
        )

    def to_heatmap_matrix(self) -> dict[str, Any]:
        """Return category x difficulty 2D matrix and coverage summary."""
        heatmap: dict[str, dict[str, int]] = {
            cat: {str(d): 0 for d in self.difficulties} for cat in self.categories
        }
        for (cat, _mod, diff), cnt in self.counts.items():
            heatmap[cat][str(diff)] += cnt

        covered_cells = sum(1 for c in self.counts.values() if c > 0)
        return {
            "categories": self.categories,
            "difficulties": self.difficulties,
            "modules": self.modules,
            "heatmap": heatmap,
            "total_cells_3d": len(self.counts),
            "covered_cells_3d": covered_cells,
        }
