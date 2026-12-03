"""Repeatability & 8-seed diversity experiment runner."""

import argparse
import hashlib
import json
import re
import tempfile
from pathlib import Path
from typing import Any

from sqlalchemy.pool import StaticPool
from sqlmodel import Session, SQLModel, create_engine

from app.config import Settings, get_settings
from app.llm import FakeLLMClient, LLMClient, build_provider
from app.pipeline.agent_schemas import (
    AcceptanceCriterion,
    FeatureIdea,
    FileEdit,
    GeneratedTestSuite,
    PinnedInterface,
    SolverFileEdits,
    TaskSpec,
    TraceabilityEntry,
)
from app.pipeline.ingestion import ingest_repository
from app.pipeline.orchestrator import PipelineOrchestrator
from app.sandbox.base import BaseSandboxRunner, SandboxConfig, SandboxResult
from app.sandbox.docker_runner import DockerSandboxRunner
from app.schemas import RepoCreateRequest
from app.variation.dedup import build_similarity_matrix
from app.variation.metrics import compute_diversity_score


class _OfflineExperimentSandbox(BaseSandboxRunner):
    """Deterministic sandbox simulator used when running offline `--provider fake` demos."""

    _PASS = b'<?xml version="1.0" encoding="utf-8"?><testsuite name="pytest" tests="2" failures="0" errors="0" time="0.1"><testcase classname="t" name="test_ac1" time="0.05"/><testcase classname="t" name="test_ac2" time="0.05"/></testsuite>'
    _FAIL = b'<?xml version="1.0" encoding="utf-8"?><testsuite name="pytest" tests="2" failures="1" errors="0" time="0.1"><testcase classname="t" name="test_ac1" time="0.05"><failure message="assert 404 == 200">err</failure></testcase><testcase classname="t" name="test_ac2" time="0.05"/></testsuite>'

    def run(self, workspace_dir: Path, command: str, *, config: SandboxConfig | None = None, extra_files=None, collect_paths=None) -> SandboxResult:
        cfg = config or SandboxConfig()
        if "git apply --check" in command:
            return SandboxResult(command=command, stdout="ok", stderr="", exit_code=0, duration_sec=0.01)
        if "os.getuid()" in command:
            return SandboxResult(command=command, stdout=f"uid=10001 tz=UTC seed={cfg.random_seed}\n", stderr="", exit_code=0, duration_sec=0.01)
        if "tests_hidden" in command and "git apply reference_solution.patch" not in command:
            return SandboxResult(command=command, stdout="", stderr="", exit_code=1, duration_sec=0.02, collected_files={"/tmp/junit.xml": self._FAIL})
        return SandboxResult(command=command, stdout="2 passed", stderr="", exit_code=0, duration_sec=0.02, collected_files={"/tmp/junit.xml": self._PASS})


def _make_offline_responder():
    """Deterministic responder keyed by prompt category/module/seed/difficulty."""

    def _respond(prompt: str) -> str:
        cat_m = re.search(r"Target category:\s*([a-z_]+)", prompt)
        mod_m = re.search(r"Target module focus:\s*([^\n]+)", prompt)
        diff_m = re.search(r"Target difficulty \(1-5\):\s*(\d+)", prompt) or re.search(
            r'"estimated_difficulty":\s*(\d+)', prompt
        )
        seed_m = re.search(r"Seed:\s*(\d+)", prompt)

        cat = cat_m.group(1) if cat_m else "new_feature"
        mod = mod_m.group(1).strip() if mod_m else "app/services/pricing.py"
        diff = int(diff_m.group(1)) if diff_m else 3
        seed = int(seed_m.group(1)) if seed_m else 42

        if "FeatureIdea schema" in prompt:
            return FeatureIdea(
                title=f"{cat.replace('_', ' ').title()} for {Path(mod).stem} (seed {seed})",
                category=cat,
                target_modules=[mod],
                estimated_difficulty=diff,
                rationale=f"Targets {mod} under category {cat}.",
                summary=f"Implements {cat} behavior in {mod} at difficulty {diff}.",
            ).model_dump_json()

        if "TaskSpec schema" in prompt:
            title_m = re.search(r'"title":\s*"([^"]+)"', prompt)
            title = title_m.group(1) if title_m else "Task"
            new_abs = diff >= 4
            edge_count = max(1, diff)
            return TaskSpec(
                title=title,
                background=f"Feature {title} in shop-api.",
                user_story=f"As an API consumer, I need {title.lower()} so workflows stay reliable.",
                functional_requirements=[f"Implement {title} cleanly in {mod}."],
                acceptance_criteria=[
                    AcceptanceCriterion(id="AC-1", given="valid request", when="calling endpoint", then="returns 200"),
                    AcceptanceCriterion(id="AC-2", given="invalid input", when="calling endpoint", then="returns 400"),
                ],
                edge_cases=[f"Edge case {i}" for i in range(edge_count)],
                pinned_interfaces=[
                    PinnedInterface(kind="route", identifier=f"GET /v{seed}/status", signature_or_contract="-> {ok}")
                ],
                out_of_scope=["UI changes"],
                new_abstraction_needed=new_abs,
            ).model_dump_json()

        if "SolverFileEdits schema" in prompt:
            req_title_m = re.search(r"^#\s+(.+)$", prompt, re.MULTILINE)
            title_txt = req_title_m.group(1) if req_title_m else "x"
            tag = hashlib.sha1(title_txt.encode()).hexdigest()[:6]
            edge_cnt = prompt.count("- Edge case ")
            n_files = 1 if edge_cnt <= 2 else (3 if edge_cnt >= 4 else 1)
            n_lines = 12 if edge_cnt <= 2 else (45 if edge_cnt >= 4 else 45)
            files = []
            for f_idx in range(n_files):
                body = "\n".join(f"RULE_{tag}_{f_idx}_{i} = {i}" for i in range(1, n_lines))
                files.append(
                    FileEdit(
                        path=f"app/services/ext_{tag}_{f_idx}.py",
                        content=f'"""Extension {tag}_{f_idx}."""\n\n{body}\n\ndef run_{tag}_{f_idx}() -> bool:\n    return True\n',
                    )
                )
            return SolverFileEdits(reasoning=f"Implement {tag}", files=files).model_dump_json()

        if "GeneratedTestSuite schema" in prompt:
            return GeneratedTestSuite(
                test_file_path="tests/test_generated_feature.py",
                test_code="def test_ac1(client):\n    assert client.get('/health').status_code == 200\n\ndef test_ac2(client):\n    assert client.get('/products').status_code == 200\n",
                traceability=[
                    TraceabilityEntry(criterion_id="AC-1", test_names=["test_ac1"]),
                    TraceabilityEntry(criterion_id="AC-2", test_names=["test_ac2"]),
                ],
            ).model_dump_json()

        raise RuntimeError(f"Unexpected prompt: {prompt[:80]}")

    return _respond


def run_experiment(
    *,
    repo_name: str = "shop-api",
    seed: int = 42,
    count: int = 8,
    provider_name: str = "fake",
) -> dict[str, Any]:
    """Execute same-seed repeatability proof and N-seed coverage diversity batch."""
    engine = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    SQLModel.metadata.create_all(engine)

    with tempfile.TemporaryDirectory(prefix="taskforge_exp_") as tmp, Session(engine) as session:
        tmp_path = Path(tmp)
        settings = get_settings().model_copy(
            update={"llm_provider": provider_name, "flakiness_runs": 2, "tasks_dir": tmp_path}
        )
        if provider_name == "fake":
            provider = FakeLLMClient(responder=_make_offline_responder(), default_cost_usd=0.01)
            sandbox: BaseSandboxRunner = _OfflineExperimentSandbox()
        else:
            provider = build_provider(settings)
            sandbox = DockerSandboxRunner()

        llm = LLMClient(provider, session, settings)
        repo = ingest_repository(
            session,
            RepoCreateRequest(source_type="sample", source_uri=repo_name, run_baseline=False),
            settings=settings,
            runner=sandbox,
        )

        orch = PipelineOrchestrator(session=session, llm=llm, sandbox=sandbox, settings=settings)

        # Part A: Same-seed repeatability (seed twice in seeded mode, dedup off so 2nd doesn't reject 1st)
        _, run_a = orch.generate_batch(repo, count=1, seed=seed, flakiness_runs=2, tasks_root=tmp_path / "rep_a", planner_mode="seeded", deduplicate=False, run_soft_gates=False)
        _, run_b = orch.generate_batch(repo, count=1, seed=seed, flakiness_runs=2, tasks_root=tmp_path / "rep_b", planner_mode="seeded", deduplicate=False, run_soft_gates=False)

        req_a = (Path(run_a[0].package_dir) / "requirements.md").read_text(encoding="utf-8")
        req_b = (Path(run_b[0].package_dir) / "requirements.md").read_text(encoding="utf-8")
        gates_a = json.loads((Path(run_a[0].package_dir) / "task.json").read_text(encoding="utf-8"))["gates"]
        gates_b = json.loads((Path(run_b[0].package_dir) / "task.json").read_text(encoding="utf-8"))["gates"]

        # Part B: N distinct seeds in coverage mode
        _, diverse_tasks = orch.generate_batch(
            repo,
            count=count,
            seed=seed + 100,
            flakiness_runs=2,
            tasks_root=tmp_path / "batch",
            planner_mode="coverage",
            deduplicate=True,
            run_soft_gates=False,
        )

        validated = [t for t in diverse_tasks if t.curation_status == "validated"]
        items = []
        task_dicts = []
        for t in validated:
            pkg = Path(t.package_dir)
            meta = json.loads((pkg / "task.json").read_text(encoding="utf-8"))
            items.append((t.id, t.title, (pkg / "requirements.md").read_text(encoding="utf-8"), (pkg / "reference_solution.patch").read_text(encoding="utf-8")))
            task_dicts.append(
                {
                    "id": t.id,
                    "feature_category": t.feature_category,
                    "difficulty": t.difficulty,
                    "variation_tags": meta.get("variation_tags", {}),
                }
            )
        sim = build_similarity_matrix(items)
        diversity = compute_diversity_score(task_dicts, similarity_matrix=sim["matrix"])

        return {
            "repeatability": {
                "seed": seed,
                "identical_spec": req_a == req_b,
                "identical_gates": gates_a == gates_b,
                "spec_sha256": hashlib.sha256(req_a.encode("utf-8")).hexdigest()[:16],
            },
            "diversity_batch": {
                "requested": count,
                "validated": len(validated),
                "near_duplicates_rejected": sum(1 for t in diverse_tasks if "Near-duplicate" in t.rejection_reason),
                **diversity,
            },
        }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Run TaskForge repeatability and diversity experiment")
    parser.add_argument("--repo", default="shop-api")
    parser.add_argument("--seed", type=int, default=42)
    parser.add_argument("--count", type=int, default=8)
    parser.add_argument("--provider", default="fake")
    args = parser.parse_args(argv)

    results = run_experiment(repo_name=args.repo, seed=args.seed, count=args.count, provider_name=args.provider)
    print(json.dumps(results, indent=2))
    rep_ok = results["repeatability"]["identical_spec"] and results["repeatability"]["identical_gates"]
    div = results["diversity_batch"]
    div_ok = div["unique_categories"] >= 5 and div["unique_difficulties"] >= 3 and div["near_duplicates_rejected"] == 0
    return 0 if (rep_ok and div_ok) else 1


if __name__ == "__main__":
    raise SystemExit(main())
