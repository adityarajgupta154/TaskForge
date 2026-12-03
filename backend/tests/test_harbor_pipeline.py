"""Unit tests and end-to-end smoke test for the Harbor-compliant Coding Task Factory pipeline."""

from __future__ import annotations

import json
import subprocess
import tomllib
from pathlib import Path

import pytest
from sqlmodel import Session

from app.config import get_settings, Settings
from app.db import build_engine, init_db
from app.llm import FakeLLMClient, LLMClient
from app.llm.base import LLMAuthError
from app.llm.providers import OpenAIProvider
from app.models import Repo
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
from app.pipeline.agents import build_patch_from_edits
from app.pipeline.harbor_exporter import extract_fail_to_pass_nodeids, write_harbor_task_package
from app.pipeline.taxonomy import FEATURE_TAXONOMY, TAXONOMY_BY_ID
from app.pipeline.upstream import (
    UpstreamRepoError,
    assert_pristine_git_tree,
    prepare_upstream_checkout,
    resolve_upstream_repo,
    verify_upstream_baseline,
)
from app.variation.novelty import build_upstream_knowledge, check_idea_novelty
from taskforge.cli import main as cli_main


def _init_mini_click_git_repo(repo_dir: Path) -> str:
    """Create a tiny authentic git repo mimicking pallets/click layout (`src/click`, `tests`, `pyproject.toml`)."""
    (repo_dir / "src" / "click").mkdir(parents=True)
    (repo_dir / "tests").mkdir(parents=True)
    (repo_dir / "docs").mkdir(parents=True)

    (repo_dir / "pyproject.toml").write_text(
        '[build-system]\nrequires = ["flit_core>=3.11,<4"]\nbuild-backend = "flit_core.buildapi"\n'
        '[project]\nname = "click"\nversion = "8.5.1"\ndescription = "Mini test click"\nlicense = "BSD-3-Clause"\n',
        encoding="utf-8",
    )
    (repo_dir / "CHANGES.rst").write_text("Version 8.5.1\n-------------\n- Core typing updates.\n", encoding="utf-8")
    (repo_dir / "docs" / "options.md").write_text("# Options\nStandard CLI option docs with --show-default.\n", encoding="utf-8")
    (repo_dir / "src" / "click" / "__init__.py").write_text(
        'from .core import Command, Option, greet\n__all__ = ["Command", "Option", "greet"]\n',
        encoding="utf-8",
    )
    (repo_dir / "src" / "click" / "core.py").write_text(
        '"""Core Click primitives."""\n\nclass Option:\n    pass\n\nclass Command:\n    pass\n\ndef greet(name: str) -> str:\n    return f"hi {name}"\n',
        encoding="utf-8",
    )
    (repo_dir / "src" / "click" / "types.py").write_text(
        '"""Click parameter types."""\n\nclass ParamType:\n    name = "text"\n\n    def convert(self, value, param, ctx):\n        return value\n',
        encoding="utf-8",
    )
    (repo_dir / "tests" / "test_core.py").write_text(
        "from click.core import greet\n\n\ndef test_greet():\n    assert greet('world') == 'hi world'\n",
        encoding="utf-8",
    )

    subprocess.run(["git", "init", "-b", "main"], cwd=repo_dir, capture_output=True, check=True)
    subprocess.run(["git", "add", "."], cwd=repo_dir, capture_output=True, check=True)
    subprocess.run(
        ["git", "-c", "user.name=Test", "-c", "user.email=test@example.com", "commit", "-m", "init"],
        cwd=repo_dir,
        capture_output=True,
        check=True,
    )
    sha = subprocess.run(["git", "rev-parse", "HEAD"], cwd=repo_dir, capture_output=True, text=True, check=True).stdout.strip()
    return sha


def test_allowed_repo_strictly_rejects_fastapi_samples() -> None:
    """Only Track 1 allowed repos are accepted; FastAPI sample repos are rejected."""
    spec = resolve_upstream_repo("click")
    assert spec.full_name == "pallets/click"
    assert resolve_upstream_repo("pallets/click").slug == "click"
    with pytest.raises(UpstreamRepoError, match="Unsupported repository"):
        resolve_upstream_repo("shop-api")
    with pytest.raises(UpstreamRepoError, match="Unsupported repository"):
        resolve_upstream_repo("fastapi")


def test_pristine_checkout_and_short_commit_rejected(tmp_path: Path) -> None:
    """Abbreviated hashes fail and modified repositories are refused."""
    cache_root = tmp_path / "cache"
    repo_dir = cache_root / "click"
    sha = _init_mini_click_git_repo(repo_dir)
    assert len(sha) == 40

    with pytest.raises(UpstreamRepoError, match="40-character"):
        prepare_upstream_checkout("click", sha[:8], cache_root=cache_root)

    checkout = prepare_upstream_checkout("click", sha, cache_root=cache_root)
    assert checkout.base_commit == sha
    assert_pristine_git_tree(checkout.repo_dir)

    # Dirty the working tree and verify it refuses
    (checkout.repo_dir / "src" / "click" / "core.py").write_text("# modified\n", encoding="utf-8")
    with pytest.raises(UpstreamRepoError, match="not pristine"):
        prepare_upstream_checkout("click", sha, cache_root=cache_root)


def test_no_bug_fix_category_and_novelty_check(tmp_path: Path) -> None:
    """Bug-fix category is removed and upstream novelty check rejects existing symbols/bugs."""
    assert "bug_fix" not in TAXONOMY_BY_ID
    assert all("bug" not in c.id for c in FEATURE_TAXONOMY)

    repo_dir = tmp_path / "click"
    _init_mini_click_git_repo(repo_dir)
    rmap = {
        "modules": [
            {
                "path": "src/click/core.py",
                "classes": [{"name": "Command", "methods": [{"name": "main"}]}],
                "functions": [{"name": "greet"}],
            }
        ],
        "file_tree": ["src/click/core.py", "docs/options.md", "CHANGES.rst"],
    }
    knowledge = build_upstream_knowledge(repo_dir, rmap)

    bug_idea = FeatureIdea(
        title="Fix bug in Option parsing",
        category="validation_callback",
        target_modules=["src/click/core.py"],
        estimated_difficulty=2,
        rationale="Fix crash",
        summary="Fix a bug in option conversion.",
    )
    res_bug = check_idea_novelty(bug_idea, repo_dir, rmap, upstream_knowledge=knowledge)
    assert res_bug.is_novel is False
    assert "bug-fix" in res_bug.rejection_reason.lower()

    existing_idea = FeatureIdea(
        title="Add Command helper",
        category="api_extension",
        target_modules=["src/click/core.py"],
        estimated_difficulty=2,
        rationale="Expose Command",
        summary="Expose existing `Command` behavior.",
        proposed_symbols=["Command"],
    )
    res_exist = check_idea_novelty(existing_idea, repo_dir, rmap, upstream_knowledge=knowledge)
    assert res_exist.is_novel is False
    assert "Command" in res_exist.matched_existing_symbols

    novel_idea = FeatureIdea(
        title="Add StrictlyTypedRange ParamType",
        category="parameter_type",
        target_modules=["src/click/types.py"],
        estimated_difficulty=3,
        rationale="Support typed exclusive numeric bounds.",
        summary="Introduce StrictBoundRange supporting inclusive/exclusive bounds.",
        proposed_symbols=["StrictBoundRange"],
        proposed_flags=["--strict-bounds"],
    )
    res_ok = check_idea_novelty(novel_idea, repo_dir, rmap, upstream_knowledge=knowledge)
    assert res_ok.is_novel is True
    assert "source_ast" in res_ok.checked_sources


def test_replace_edit_builder_and_harbor_exporter(tmp_path: Path) -> None:
    """FileEdit(action='replace') builds minimal patch and Harbor exporter writes valid LF layout."""
    repo_dir = tmp_path / "click"
    sha = _init_mini_click_git_repo(repo_dir)

    patch_text, files_touched, lines_changed = build_patch_from_edits(
        repo_dir,
        SolverFileEdits(
            reasoning="Add farewell function cleanly",
            files=[
                FileEdit(
                    path="src/click/core.py",
                    action="replace",
                    search='def greet(name: str) -> str:\n    return f"hi {name}"',
                    replace='def greet(name: str) -> str:\n    return f"hi {name}"\n\ndef farewell(name: str) -> str:\n    return f"bye {name}"',
                )
            ],
        ),
    )
    assert files_touched == 1
    assert lines_changed >= 3
    assert "+def farewell(" in patch_text

    test_code = "from click.core import farewell\n\n\ndef test_ac1():\n    assert farewell('x') == 'bye x'\n"
    nodeids = extract_fail_to_pass_nodeids("test_generated_feature.py", test_code)
    assert nodeids == ["/tests/test_generated_feature.py::test_ac1"]

    task_dir = write_harbor_task_package(
        out_root=tmp_path / "out",
        task_id="click-s42-demo01",
        title="Add farewell helper",
        description="Adds click.core.farewell(name).",
        repo_full_name="pallets/click",
        repo_url="https://github.com/pallets/click.git",
        base_commit=sha,
        release_tag="8.5.1",
        license_name="BSD-3-Clause",
        feature_category="api_extension",
        difficulty=2,
        target_modules=["src/click/core.py"],
        seed=42,
        generator_model="gpt-4o-mini",
        instruction_md="# Add farewell helper\n\nImplement `click.core.farewell(name: str) -> str`.\n",
        patch_text=patch_text,
        test_file_path="test_generated_feature.py",
        test_code=test_code,
        pass_to_pass_ids=["tests/test_core.py::test_greet"],
        novelty_evidence={"is_novel": True, "checked_sources": ["source_ast", "docs"]},
        baseline_test_count=1,
    )

    # Verify required Harbor 0.25.x layout and strict LF line endings
    for rel in (
        "instruction.md",
        "task.toml",
        "solution/solution.patch",
        "solution/solve.sh",
        "tests/test_generated_feature.py",
        "tests/fail_to_pass.json",
        "tests/pass_to_pass.json",
        "tests/test.sh",
        "environment/Dockerfile",
    ):
        f = task_dir / rel
        assert f.is_file(), f"Missing {rel}"
        assert b"\r\n" not in f.read_bytes(), f"CRLF detected in {rel}"

    # Ensure zero leaked solution/test references in instruction or Dockerfile
    instr = (task_dir / "instruction.md").read_text(encoding="utf-8")
    df = (task_dir / "environment" / "Dockerfile").read_text(encoding="utf-8")
    assert "solve.sh" not in instr
    assert "tests/" not in df

    parsed_toml = tomllib.loads((task_dir / "task.toml").read_text(encoding="utf-8"))
    assert parsed_toml["schema_version"] == "1.4"
    assert parsed_toml["task"]["name"] == "taskforge/click-s42-demo01"
    assert parsed_toml["metadata"]["base_commit"] == sha
    assert parsed_toml["metadata"]["repository"] == "pallets/click"
    assert parsed_toml["environment"]["network_mode"] == "no-network"


def test_taskforge_cli_dry_run_and_e2e_smoke(tmp_path: Path, monkeypatch) -> None:
    """End-to-end smoke test: CLI --dry-run and full Harbor generation + --resume produce valid folders."""
    cache_root = tmp_path / "cache"
    repo_dir = cache_root / "click"
    sha = _init_mini_click_git_repo(repo_dir)
    out_dir = tmp_path / "output"

    # 1. Dry-run smoke check
    rc_dry = cli_main(
        [
            "generate",
            "--repo",
            "click",
            "--commit",
            sha,
            "--count",
            "2",
            "--seed",
            "42",
            "--out",
            str(out_dir),
            "--provider",
            "fake",
            "--sandbox",
            "local",
            "--cache-dir",
            str(cache_root),
            "--dry-run",
        ]
    )
    assert rc_dry == 0
    dry_json = json.loads((out_dir / "dry_run_plan.json").read_text(encoding="utf-8"))
    assert len(dry_json["planned_slots"]) == 2
    assert dry_json["base_commit"] == sha
    assert dry_json["baseline_test_count"] == 1

    # 2. Full end-to-end generation smoke test using deterministic FakeLLMClient
    counter = {"n": 0}

    def _responder(prompt: str) -> str:
        if "FeatureIdea schema" in prompt:
            counter["n"] += 1
            idx = counter["n"]
            fn_name = f"shout_helper_{idx}"
            return FeatureIdea(
                title=f"Add {fn_name} formatter",
                category="api_extension" if idx == 1 else "parameter_type",
                target_modules=["src/click/core.py" if idx == 1 else "src/click/types.py"],
                estimated_difficulty=2 + (idx % 2),
                rationale=f"Expose deterministic helper {fn_name}.",
                summary=f"Add public function `{fn_name}(text: str) -> str` returning uppercase text.",
                proposed_symbols=[fn_name],
            ).model_dump_json()

        if "TaskSpec schema" in prompt:
            fn_name = f"shout_helper_{counter['n']}"
            return TaskSpec(
                title=f"Add {fn_name} helper",
                background="Users need a helper returning uppercase values.",
                user_story=f"As a caller I want `{fn_name}` in `click.core`.",
                functional_requirements=[f"Implement `{fn_name}(text: str) -> str` returning `text.upper()`."],
                acceptance_criteria=[
                    AcceptanceCriterion(
                        id="AC-1",
                        given="input 'hello'",
                        when=f"calling click.core.{fn_name}('hello')",
                        then="returns 'HELLO'",
                    )
                ],
                edge_cases=["Empty string returns empty string."],
                pinned_interfaces=[
                    PinnedInterface(
                        kind="function",
                        identifier=f"click.core.{fn_name}",
                        signature_or_contract=f"def {fn_name}(text: str) -> str",
                    )
                ],
                out_of_scope=["CLI script entrypoints"],
            ).model_dump_json()

        if "SolverFileEdits schema" in prompt:
            fn_name = f"shout_helper_{counter['n']}"
            return SolverFileEdits(
                reasoning=f"Add {fn_name}",
                files=[
                    FileEdit(
                        path="src/click/core.py",
                        action="replace",
                        search='def greet(name: str) -> str:\n    return f"hi {name}"',
                        replace=(
                            f'def greet(name: str) -> str:\n    return f"hi {{name}}"\n\n'
                            f"def {fn_name}(text: str) -> str:\n    return text.upper()"
                        ),
                    )
                ],
            ).model_dump_json()

        fn_name = f"shout_helper_{counter['n']}"
        return GeneratedTestSuite(
            test_file_path="tests/test_generated_feature.py",
            test_code=(
                "import click.core\n\n\n"
                "def test_ac1():\n"
                f"    fn = getattr(click.core, '{fn_name}')\n"
                "    assert fn('hello') == 'HELLO'\n"
            ),
            traceability=[TraceabilityEntry(criterion_id="AC-1", test_names=["test_ac1"])],
        ).model_dump_json()

    monkeypatch.setattr("taskforge.cli.build_provider", lambda _s: FakeLLMClient(responder=_responder))
    rc_gen = cli_main(
        [
            "generate",
            "--repo",
            "click",
            "--commit",
            sha,
            "--count",
            "2",
            "--seed",
            "42",
            "--out",
            str(out_dir),
            "--provider",
            "fake",
            "--sandbox",
            "local",
            "--flakiness-runs",
            "2",
            "--cache-dir",
            str(cache_root),
        ]
    )
    assert rc_gen == 0

    manifest = json.loads((out_dir / "manifest.json").read_text(encoding="utf-8"))
    assert manifest["validated_count"] == 2
    assert manifest["diversity"]["task_count"] == 2
    audit_lines = (out_dir / "llm_audit.jsonl").read_text(encoding="utf-8").strip().splitlines()
    assert len(audit_lines) >= 8
    first_call = json.loads(audit_lines[0])
    assert first_call["model"] == "gpt-4o-mini"
    assert first_call["prompt_hash"]
    assert first_call["seed"] is not None

    task_dirs = [p for p in out_dir.iterdir() if p.is_dir() and p.name.startswith("click-s")]
    assert len(task_dirs) == 2
    for td in task_dirs:
        assert (td / "instruction.md").is_file()
        assert (td / "task.toml").is_file()
        assert (td / "solution" / "solve.sh").is_file()
        assert (td / "tests" / "test.sh").is_file()
        assert (td / "tests" / "fail_to_pass.json").is_file()
        assert (td / "tests" / "pass_to_pass.json").is_file()
        assert (td / "environment" / "Dockerfile").is_file()

    # 3. Verify --resume reuses existing folders cleanly without calling LLM again
    prev_calls = counter["n"]
    rc_resume = cli_main(
        [
            "generate",
            "--repo",
            "click",
            "--commit",
            sha,
            "--count",
            "2",
            "--seed",
            "42",
            "--out",
            str(out_dir),
            "--provider",
            "fake",
            "--sandbox",
            "local",
            "--flakiness-runs",
            "2",
            "--cache-dir",
            str(cache_root),
            "--resume",
        ]
    )
    assert rc_resume == 0
    assert counter["n"] == prev_calls


def test_cli_rejects_placeholder_api_key_fast(tmp_path: Path, monkeypatch, capsys) -> None:
    """CLI rejects unfilled template placeholder keys immediately before cloning or hitting the API."""
    monkeypatch.setenv("LLM_API_KEY", "your-api-key-here")
    get_settings.cache_clear()
    rc = cli_main(
        [
            "generate",
            "--repo",
            "click",
            "--commit",
            "cf19179e8e2fd54c601378cec9e0d21bb12b6fb1",
            "--count",
            "5",
            "--seed",
            "42",
            "--out",
            str(tmp_path / "out"),
            "--provider",
            "openai",
            "--cache-dir",
            str(tmp_path / "cache"),
        ]
    )
    get_settings.cache_clear()
    captured = capsys.readouterr()
    assert rc == 2
    assert "placeholder" in captured.err.lower()


def test_orchestrator_aborts_immediately_on_llm_auth_error(tmp_path: Path, monkeypatch) -> None:
    """HTTP 401/403 raises LLMAuthError and aborts generate_batch on attempt 1 instead of looping count+4 times."""
    import httpx
    from app.pipeline.analyzer import analyze_repository
    from app.pipeline.orchestrator import PipelineOrchestrator
    from app.sandbox.local_runner import LocalIsolatedSandboxRunner

    repo_dir = tmp_path / "click"
    sha = _init_mini_click_git_repo(repo_dir)
    out_dir = tmp_path / "out"
    out_dir.mkdir(parents=True)

    calls = {"count": 0}

    class _MockClient:
        def __init__(self, *args, **kwargs):
            pass

        def __enter__(self):
            return self

        def __exit__(self, *args):
            return False

        def post(self, *args, **kwargs):
            calls["count"] += 1
            return httpx.Response(401, json={"error": {"message": "Incorrect API key provided"}})

    monkeypatch.setattr(httpx, "Client", _MockClient)

    engine = init_db(build_engine(f"sqlite:///{(tmp_path / 'auth.db').as_posix()}"))
    repo_map = analyze_repository(repo_dir, repo_name="click", language="python", framework="pytest")
    settings = Settings(llm_provider="openai", llm_api_key="sk-test-invalid", llm_model="gpt-4o-mini")

    with Session(engine) as session:
        repo_row = Repo(
            id="repo-auth-test",
            name="click",
            source_type="github",
            source_uri="https://github.com/pallets/click",
            local_path=str(repo_dir),
            base_commit=sha,
            language="python",
            framework="pytest",
            test_command="pytest",
            baseline_status="passed",
            baseline_test_count=1,
            baseline_output="1 passed",
            repo_map_json=repo_map.model_dump_json(),
            loc_count=repo_map.total_loc,
        )
        session.add(repo_row)
        session.commit()
        session.refresh(repo_row)

        orch = PipelineOrchestrator(
            session=session,
            llm=LLMClient(OpenAIProvider(api_key="sk-test-invalid"), session, settings),
            sandbox=LocalIsolatedSandboxRunner(),
            settings=settings,
        )
        with pytest.raises(LLMAuthError):
            orch.generate_batch(
                repo_row,
                count=3,
                seed=42,
                tasks_root=out_dir,
                export_format="harbor",
                run_soft_gates=False,
            )

    engine.dispose()
    assert calls["count"] == 1
