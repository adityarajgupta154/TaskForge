"""Quality Scorer combining hard gates and S1-S6 soft gates into a 0-100 score and decision."""

from typing import Any
from pydantic import BaseModel

from app.config import Settings, get_settings
from app.validation.gates import GateOutcome


class QualityVerdict(BaseModel):
    """Aggregated 0-100 quality score and publication decision."""

    quality_score: float
    decision: str  # validated | needs_review | rejected
    reasons: list[str]
    breakdown: dict[str, float]


class QualityScorer:
    """Computes a weighted 0-100 quality score from soft gates S1-S6 and hard gates."""

    def __init__(self, settings: Settings | None = None) -> None:
        self.settings = settings or get_settings()

    def score(
        self,
        *,
        hard_gates_passed: bool,
        soft_outcomes: list[GateOutcome],
        mutation_score: float,
        coverage_pct: float,
        wrong_solutions_rejected: int,
        wrong_solutions_total: int,
        clarity_status: str,
        anti_leak_passed: bool,
        pass_at_k: float,
    ) -> QualityVerdict:
        """Calculate 0-100 score and decision using configurable Settings thresholds."""
        reasons: list[str] = []
        if not hard_gates_passed:
            reasons.append("One or more hard validation gates (H1-H8) failed.")

        # S1 Mutation score: 25 pts max
        mut_target = max(1.0, self.settings.mutation_target_pct)
        s1_pts = round(25.0 * min(1.0, mutation_score / mut_target), 2)
        if mutation_score < self.settings.mutation_target_pct:
            reasons.append(f"Mutation score {mutation_score:.1f}% < target {self.settings.mutation_target_pct:.1f}%.")

        # S2 Coverage: 20 pts max
        cov_target = max(1.0, self.settings.coverage_target_pct)
        s2_pts = round(20.0 * min(1.0, coverage_pct / cov_target), 2)
        if coverage_pct < self.settings.coverage_target_pct:
            reasons.append(f"Changed-line coverage {coverage_pct:.1f}% < target {self.settings.coverage_target_pct:.1f}%.")

        # S6 Wrong-solution rejection: 20 pts max
        ws_ratio = (wrong_solutions_rejected / wrong_solutions_total) if wrong_solutions_total > 0 else 0.0
        s6_pts = round(20.0 * ws_ratio, 2)
        if wrong_solutions_rejected < wrong_solutions_total:
            reasons.append(f"Hidden tests rejected only {wrong_solutions_rejected}/{wrong_solutions_total} wrong implementations.")

        # S3 Spec clarity: 15 pts max
        if clarity_status == "clear":
            s3_pts = 15.0
        elif clarity_status == "hard_task":
            s3_pts = 12.0
        else:
            s3_pts = 3.0
            reasons.append("S3 clarity analyzer flagged specification ambiguity.")

        # S5 Anti-leak: 10 pts max
        s5_pts = 10.0 if anti_leak_passed else 0.0
        if not anti_leak_passed:
            reasons.append("S5 anti-leak check detected solution/test code leaked in requirements.md.")

        # S4 Solvability calibration: 10 pts max
        if pass_at_k >= 1.0:
            s4_pts = 10.0
        elif pass_at_k > 0.0:
            s4_pts = 8.0
        else:
            s4_pts = 4.0
            reasons.append("S4 baseline solver achieved 0% pass@k.")

        total = round(s1_pts + s2_pts + s6_pts + s3_pts + s5_pts + s4_pts, 2)
        breakdown = {
            "S1_mutation": s1_pts,
            "S2_coverage": s2_pts,
            "S6_wrong_solutions": s6_pts,
            "S3_clarity": s3_pts,
            "S5_anti_leak": s5_pts,
            "S4_calibration": s4_pts,
        }

        if not hard_gates_passed:
            decision = "rejected"
        elif not anti_leak_passed or clarity_status == "ambiguous_spec" or total < self.settings.min_quality_score:
            decision = "needs_review"
        else:
            decision = "validated"

        return QualityVerdict(
            quality_score=total,
            decision=decision,
            reasons=reasons,
            breakdown=breakdown,
        )
