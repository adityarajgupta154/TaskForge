"""Unit and integration tests for variation, repeatability, dedup, variants, and analytics."""

import json
from pathlib import Path

from fastapi.testclient import TestClient
from sqlmodel import Session

from app.config import Settings
from app.db import get_session
from app.llm import FakeLLMClient, LLMClient
from app.main import app
from app.pipeline.agent_schemas import (
    AcceptanceCriterion,
    PinnedInterface,
    TaskSpec,
)
from app.pipeline.analyzer import analyze_repository
from app.pipeline.ingestion import ingest_repository
from app.pipeline.orchestrator import PipelineOrchestrator
from app.schemas import RepoCreateRequest
from app.variation.dedup import (
    BaseEmbeddingProvider,
    TfidfLocalEmbeddingProvider,
    build_similarity_matrix,
    check_duplicate,
    compute_patch_fingerprint,
)
from app.variation.metrics import compute_diversity_score
from app.variation.planner import CoveragePlanner, plan_from_seed
from app.variation.variants import VariantGenerator, VariantStrategy
from scripts.repeatability_experiment import (
    _OfflineExperimentSandbox,
    _make_offline_responder,
    run_experiment,
)

_SHOP_API_DIR = Path(__file__).resolve().parents[2] / "sample_repos" / "shop-api"


def test_same_seed_gives_identical_plan_and_spec_different_seeds_differ(
    session: Session, tmp_path: Path
) -> None:
    """Same seed produces identical plan, requirements.md, and gate results; different seeds differ."""
    repo_map = analyze_repository(_SHOP_API_DIR, repo_name="shop-api", language="python", framework="fastapi").model_dump()
    assert plan_from_seed(42, repo_map) == plan_from_seed(42, repo_map)
    assert plan_from_seed(42, repo_map) != plan_from_seed(99, repo_map)

    repo = ingest_repository(
        session,
        RepoCreateRequest(source_type="sample", source_uri="shop-api", run_baseline=False),
        runner=_OfflineExperimentSandbox(),
    )
    settings = Settings(_env_file=None, llm_provider="fake", flakiness_runs=2, tasks_dir=tmp_path)
    llm = LLMClient(FakeLLMClient(responder=_make_offline_responder()), session, settings)
    orch = PipelineOrchestrator(session=session, llm=llm, sandbox=_OfflineExperimentSandbox(), settings=settings)

    _, run1 = orch.generate_batch(repo, count=1, seed=42, flakiness_runs=2, tasks_root=tmp_path / "r1", planner_mode="seeded", deduplicate=False, run_soft_gates=False)
    _, run2 = orch.generate_batch(repo, count=1, seed=42, flakiness_runs=2, tasks_root=tmp_path / "r2", planner_mode="seeded", deduplicate=False, run_soft_gates=False)
    _, run3 = orch.generate_batch(repo, count=1, seed=77, flakiness_runs=2, tasks_root=tmp_path / "r3", planner_mode="seeded", deduplicate=False, run_soft_gates=False)

    req1 = (Path(run1[0].package_dir) / "requirements.md").read_text(encoding="utf-8")
    req2 = (Path(run2[0].package_dir) / "requirements.md").read_text(encoding="utf-8")
    req3 = (Path(run3[0].package_dir) / "requirements.md").read_text(encoding="utf-8")
    assert req1 == req2
    assert req1 != req3

    gates1 = json.loads((Path(run1[0].package_dir) / "task.json").read_text(encoding="utf-8"))["gates"]
    gates2 = json.loads((Path(run2[0].package_dir) / "task.json").read_text(encoding="utf-8"))["gates"]
    assert gates1 == gates2


def test_coverage_planner_picks_least_covered_cell() -> None:
    """CoveragePlanner fills unvisited categories and difficulties before repeating."""
    repo_map = analyze_repository(_SHOP_API_DIR, repo_name="shop-api", language="python", framework="fastapi").model_dump()
    planner = CoveragePlanner(repo_map)

    seen_categories = set()
    seen_diffs = set()
    for i in range(8):
        plan = planner.pick_next(seed=100 + i)
        planner.record_task(category=plan.category, module=plan.target_module, difficulty=plan.target_difficulty)
        seen_categories.add(plan.category)
        seen_diffs.add(plan.target_difficulty)

    assert len(seen_categories) == 8
    assert len(seen_diffs) == 5


def test_duplicate_detection_rejects_near_duplicate_and_swaps_embedder() -> None:
    """Dedup catches near-duplicate requirements+patch while allowing distinct tasks."""
    req_a = "# Add Discount Codes\nApply promo discount codes to shopping cart and checkout."
    patch_a = "+++ b/app/services/discount.py\n+def apply_discount(code: str) -> float:\n+    return 0.1\n"

    req_dup = "# Add Discount Code Support\nApply promotional discount codes to cart and checkout."
    patch_dup = "+++ b/app/services/discount.py\n+def apply_discount(code: str) -> float:\n+    return 0.15\n"

    req_diff = "# Rate Limit Checkout Endpoint\nEnforce sliding-window rate limits per user IP on checkout."
    patch_diff = "+++ b/app/routers/orders.py\n+def enforce_rate_limit(ip: str) -> None:\n+    pass\n"

    is_dup, sim_dup, nearest = check_duplicate(req_dup, patch_dup, [("t1", req_a, patch_a)], threshold=0.75)
    assert is_dup is True
    assert sim_dup >= 0.75
    assert nearest == "t1"

    is_not_dup, sim_diff, _ = check_duplicate(req_diff, patch_diff, [("t1", req_a, patch_a)], threshold=0.75)
    assert is_not_dup is False
    assert sim_diff < 0.75

    fp = compute_patch_fingerprint(patch_a)
    assert "app/services/discount.py" in fp.files_touched
    assert "apply_discount" in fp.symbols_changed

    # Verify custom BaseEmbeddingProvider swap works cleanly
    class _FixedEmbedder(BaseEmbeddingProvider):
        def embed_texts(self, texts: list[str]) -> list[list[float]]:
            return [[1.0, 0.0] for _ in texts]

    mat = build_similarity_matrix([("t1", "A", req_a, patch_a), ("t2", "B", req_diff, patch_diff)], embedder=_FixedEmbedder())
    assert len(mat["matrix"]) == 2
    assert mat["matrix"][0][0] == 1.0


def test_variant_generator_mutates_validated_task(session: Session) -> None:
    """VariantGenerator produces a mutated TaskSpec and requirements.md from golden task."""
    golden_dir = Path(__file__).resolve().parents[2] / "tasks" / "shop-discount-golden"
    repo_map = analyze_repository(_SHOP_API_DIR, repo_name="shop-api", language="python", framework="fastapi").model_dump()

    mutated_spec = TaskSpec(
        title="Idempotent Discount Codes with Legacy Header Compatibility",
        background="Extends discount codes with idempotency and backward compatibility.",
        user_story="As an API caller, I need discount application to remain backward compatible.",
        functional_requirements=["Support legacy X-Promo-Code header alongside JSON body"],
        acceptance_criteria=[
            AcceptanceCriterion(id="AC-1", given="legacy header", when="applying code", then="applies discount cleanly")
        ],
        pinned_interfaces=[
            PinnedInterface(kind="route", identifier="POST /cart/{user_id}/discount", signature_or_contract="-> CartSummary")
        ],
    ).model_dump_json()

    llm = LLMClient(FakeLLMClient(responses=[mutated_spec]), session, Settings(_env_file=None))
    gen = VariantGenerator(llm)
    spec, req_md = gen.generate_variant_spec(
        base_task_dir=golden_dir,
        repo_map=repo_map,
        strategy=VariantStrategy.BACKWARD_COMPATIBILITY,
        seed=55,
    )
    assert "Legacy" in spec.title
    assert "X-Promo-Code" in req_md


def test_eight_seed_batch_diversity_and_repeatability_experiment() -> None:
    """8-seed batch spans >=5 categories and >=3 difficulties with 0 near-duplicates; repeatability passes."""
    res = run_experiment(repo_name="shop-api", seed=42, count=8, provider_name="fake")
    assert res["repeatability"]["identical_spec"] is True
    assert res["repeatability"]["identical_gates"] is True

    div = res["diversity_batch"]
    assert div["validated"] == 8
    assert div["near_duplicates_rejected"] == 0
    assert div["unique_categories"] >= 5
    assert div["unique_difficulties"] >= 3
    assert div["diversity_score"] > 0.5


def test_analytics_api_endpoints(session: Session, tmp_path: Path) -> None:
    """GET /analytics/coverage, /similarity, and /diversity return valid variation metrics."""
    repo = ingest_repository(
        session,
        RepoCreateRequest(source_type="sample", source_uri="shop-api", run_baseline=False),
        runner=_OfflineExperimentSandbox(),
    )
    settings = Settings(_env_file=None, llm_provider="fake", flakiness_runs=2, tasks_dir=tmp_path)
    llm = LLMClient(FakeLLMClient(responder=_make_offline_responder()), session, settings)
    orch = PipelineOrchestrator(session=session, llm=llm, sandbox=_OfflineExperimentSandbox(), settings=settings)
    orch.generate_batch(repo, count=4, seed=200, flakiness_runs=2, tasks_root=tmp_path, planner_mode="coverage", run_soft_gates=False)

    app.dependency_overrides[get_session] = lambda: (yield session)
    try:
        with TestClient(app) as client:
            cov = client.get("/analytics/coverage", params={"repo_id": repo.id})
            assert cov.status_code == 200
            assert cov.json()["validated_tasks"] == 4
            assert cov.json()["covered_cells_3d"] >= 4

            sim = client.get("/analytics/similarity", params={"repo_id": repo.id})
            assert sim.status_code == 200
            assert len(sim.json()["task_ids"]) == 4
            assert sim.json()["pairs_above_threshold"] == 0

            div = client.get("/analytics/diversity", params={"repo_id": repo.id})
            assert div.status_code == 200
            assert div.json()["unique_categories"] == 4
            assert div.json()["diversity_score"] > 0.0
    finally:
        app.dependency_overrides.clear()
