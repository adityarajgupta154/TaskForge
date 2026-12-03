"""Pipeline agents: IdeationAgent, SpecWriterAgent, ReferenceSolverAgent, TestWriterAgent."""

import ast
import json
import re
import shutil
import subprocess
import tempfile
from pathlib import Path
from typing import Optional

from app.llm.client import LLMClient
from app.llm.prompts import render_template
from app.pipeline.agent_schemas import (
    FeatureIdea,
    GeneratedTestSuite,
    IdeationInput,
    SolverFileEdits,
    SpecWriterInput,
    TaskSpec,
)
from app.pipeline.analyzer import trim_repo_map_to_budget
from app.pipeline.taxonomy import TAXONOMY_BY_ID
from app.sandbox.base import BaseSandboxRunner, SandboxConfig
from app.validation.gates import is_js_ts_language

_SRC_EXTENSIONS = (".py", ".ts", ".tsx", ".js", ".jsx")
_JS_TEST_DECL_RE = re.compile(r"""\b(?:test|it)\(\s*["'`]([^"'`]+)["'`]\s*,""")


def _load_relevant_files(repo_dir: Path, target_modules: list[str], max_chars: int = 12000) -> dict[str, str]:
    """Read source files matching target modules (or core app files) up to a character cap."""
    selected: dict[str, str] = {}
    total = 0
    all_src: list[Path] = []
    for path in sorted(repo_dir.rglob("*")):
        if not path.is_file() or path.suffix not in _SRC_EXTENSIONS:
            continue
        rel = path.relative_to(repo_dir).as_posix()
        if rel.startswith(("tests/", "tests_hidden/")) or any(
            seg in rel for seg in ("__pycache__", "node_modules", "/dist/", ".git/")
        ):
            continue
        all_src.append(path)

    candidates: list[Path] = [
        path
        for path in all_src
        if any(
            mod.replace(".", "/") in path.relative_to(repo_dir).as_posix()
            or path.relative_to(repo_dir).as_posix() in mod
            for mod in target_modules
        )
    ]
    if not candidates:
        candidates = all_src[:6]

    for path in candidates:
        rel = path.relative_to(repo_dir).as_posix()
        text = path.read_text(encoding="utf-8", errors="replace")
        if total + len(text) > max_chars and selected:
            break
        selected[rel] = text[:max_chars]
        total += len(selected[rel])
    return selected


def _lang_fence(path: str) -> str:
    if path.endswith((".ts", ".tsx")):
        return "typescript"
    if path.endswith((".js", ".jsx")):
        return "javascript"
    return "python"


def _format_files_for_prompt(files: dict[str, str]) -> str:
    if not files:
        return "(none)"
    return "\n\n".join(f"### {path}\n```{_lang_fence(path)}\n{content}\n```" for path, content in files.items())


def render_requirements_md(spec: TaskSpec) -> str:
    """Render structured TaskSpec into human-readable requirements.md."""
    lines = [
        f"# {spec.title}",
        "",
        "## Background",
        spec.background,
        "",
        "## User Story",
        spec.user_story,
        "",
        "## Functional Requirements",
    ]
    for idx, req in enumerate(spec.functional_requirements, start=1):
        lines.append(f"{idx}. {req}")

    lines.extend(["", "## Pinned Interfaces"])
    for iface in spec.pinned_interfaces:
        err = f" | Errors: {iface.error_behavior}" if iface.error_behavior else ""
        lines.append(f"- **[{iface.kind}] `{iface.identifier}`**: `{iface.signature_or_contract}`{err}")

    lines.extend(["", "## Acceptance Criteria"])
    for ac in spec.acceptance_criteria:
        lines.append(f"- **{ac.id}**: Given {ac.given}, when {ac.when}, then {ac.then}.")

    if spec.edge_cases:
        lines.extend(["", "## Edge Cases"])
        for edge in spec.edge_cases:
            lines.append(f"- {edge}")

    if spec.out_of_scope:
        lines.extend(["", "## Out of Scope"])
        for oos in spec.out_of_scope:
            lines.append(f"- {oos}")

    lines.append("")
    return "\n".join(lines)


def _extract_js_test_names(test_code: str) -> set[str]:
    """Extract Jest `test("...", ...)` / `it("...", ...)` case names."""
    return {m.strip() for m in _JS_TEST_DECL_RE.findall(test_code) if m.strip()}


def build_traceability_matrix(spec: TaskSpec, suite: GeneratedTestSuite) -> dict[str, object]:
    """Build full H7 traceability matrix linking ACs to tests and flagging extra behavior."""
    is_js = suite.test_file_path.endswith((".ts", ".tsx", ".js", ".jsx")) or (
        "def test_" not in suite.test_code and bool(_JS_TEST_DECL_RE.search(suite.test_code))
    )
    if is_js:
        defined_tests = _extract_js_test_names(suite.test_code)
        if not defined_tests:
            return {
                "passed": False,
                "reason": "Generated JS/TS test_code defines zero Jest test()/it() cases.",
                "ac_to_tests": {},
                "missing_acs": [ac.id for ac in spec.acceptance_criteria],
                "extra_behavior_flags": [],
            }
    else:
        try:
            tree = ast.parse(suite.test_code)
        except SyntaxError as exc:
            return {
                "passed": False,
                "reason": f"Generated test_code has SyntaxError: {exc}",
                "ac_to_tests": {},
                "missing_acs": [ac.id for ac in spec.acceptance_criteria],
                "extra_behavior_flags": [],
            }

        defined_tests = {
            node.name
            for node in tree.body
            if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)) and node.name.startswith("test_")
        }
        if not defined_tests:
            return {
                "passed": False,
                "reason": "Generated test_code defines zero test_* functions.",
                "ac_to_tests": {},
                "missing_acs": [ac.id for ac in spec.acceptance_criteria],
                "extra_behavior_flags": [],
            }

    ac_ids = {ac.id for ac in spec.acceptance_criteria}
    ac_to_tests: dict[str, list[str]] = {ac_id: [] for ac_id in sorted(ac_ids)}
    mapped_tests: set[str] = set()
    unknown_ac_refs: list[str] = []

    for entry in suite.traceability:
        if entry.criterion_id not in ac_ids:
            unknown_ac_refs.append(entry.criterion_id)
            continue
        valid_names = [t for t in entry.test_names if t in defined_tests]
        ac_to_tests[entry.criterion_id].extend(valid_names)
        mapped_tests.update(valid_names)

    missing_acs = sorted(ac_id for ac_id, tests in ac_to_tests.items() if not tests)
    unmapped_tests = sorted(defined_tests - mapped_tests)

    if unknown_ac_refs:
        reason = f"Traceability references unknown criterion_id: {', '.join(unknown_ac_refs)}."
        passed = False
    elif missing_acs:
        reason = f"Acceptance criteria missing tests: {', '.join(missing_acs)}"
        passed = False
    elif unmapped_tests:
        reason = f"Tests check behavior not mapped to any spec AC: {', '.join(unmapped_tests)}"
        passed = False
    else:
        reason = f"Traceability complete: {len(ac_ids)} ACs mapped across {len(defined_tests)} tests."
        passed = True

    return {
        "passed": passed,
        "reason": reason,
        "ac_to_tests": ac_to_tests,
        "missing_acs": missing_acs,
        "extra_behavior_flags": unmapped_tests,
    }


def check_spec_test_traceability(spec: TaskSpec, suite: GeneratedTestSuite) -> tuple[bool, str]:
    """H7 check: every AC maps to >=1 defined test function and all tests map back to an AC."""
    matrix = build_traceability_matrix(spec, suite)
    return bool(matrix["passed"]), str(matrix["reason"])


class IdeationAgent:
    """Proposes grounded feature ideas from a repo map, category, and seed."""

    def __init__(self, llm: LLMClient) -> None:
        self.llm = llm

    def run(
        self,
        data: IdeationInput,
        *,
        run_id: str | None = None,
        task_id: str | None = None,
        model: str | None = None,
    ) -> FeatureIdea:
        trimmed_map, _, _ = trim_repo_map_to_budget(
            data.repo_map,
            max_tokens=2400,
            priority_modules=[data.target_module] if data.target_module else None,
        )
        cat_info = TAXONOMY_BY_ID.get(data.target_category)
        cat_desc = cat_info.description if cat_info else data.target_category
        prompt = render_template(
            "ideation.txt",
            target_category=data.target_category,
            category_description=cat_desc,
            target_module=data.target_module or "any",
            target_difficulty=data.target_difficulty,
            seed=data.seed,
            requirement_style=data.requirement_style,
            test_style=data.test_style,
            existing_titles=json.dumps(data.existing_titles),
            repo_map_json=json.dumps(trimmed_map, indent=2),
        )
        return self.llm.complete_json(
            prompt,
            FeatureIdea,
            model=model,
            temperature=0.2,
            run_id=run_id,
            task_id=task_id,
            stage="ideation",
        )


class SpecWriterAgent:
    """Turns a FeatureIdea into a structured specification with pinned interfaces."""

    def __init__(self, llm: LLMClient) -> None:
        self.llm = llm

    def run(
        self,
        data: SpecWriterInput,
        *,
        run_id: str | None = None,
        task_id: str | None = None,
        model: str | None = None,
    ) -> TaskSpec:
        trimmed_map, _, _ = trim_repo_map_to_budget(
            data.repo_map,
            max_tokens=2200,
            priority_modules=data.idea.target_modules,
        )
        prompt = render_template(
            "spec_writer.txt",
            idea_json=data.idea.model_dump_json(indent=2),
            repo_map_json=json.dumps(trimmed_map, indent=2),
            relevant_files_text=_format_files_for_prompt(data.relevant_files),
        )
        return self.llm.complete_json(
            prompt,
            TaskSpec,
            model=model,
            temperature=0.2,
            run_id=run_id,
            task_id=task_id,
            stage="spec_writer",
        )


def build_patch_from_edits(repo_dir: Path, edits: SolverFileEdits) -> tuple[str, int, int]:
    """Apply SolverFileEdits in a temp git copy and return (unified_diff, files_touched, lines_changed)."""
    with tempfile.TemporaryDirectory(prefix="taskforge_diff_") as tmp:
        work = Path(tmp) / "repo"
        shutil.copytree(
            repo_dir,
            work,
            ignore=shutil.ignore_patterns(
                ".git", ".venv", "__pycache__", ".pytest_cache", "docs", "node_modules", "dist", "coverage"
            ),
        )
        subprocess.run(["git", "init", "-q"], cwd=work, capture_output=True, check=True)
        subprocess.run(["git", "add", "."], cwd=work, capture_output=True, check=True)
        subprocess.run(
            ["git", "-c", "user.name=TaskForge", "-c", "user.email=dev@taskforge.local", "commit", "-q", "-m", "base"],
            cwd=work,
            capture_output=True,
            check=True,
        )

        work_resolved = work.resolve()
        for edit in edits.files:
            rel_clean = edit.path.lstrip("/").replace("\\", "/")
            target = (work_resolved / rel_clean).resolve()
            if not str(target).startswith(str(work_resolved)):
                raise ValueError(f"Unsafe solver edit path: {edit.path}")
            if edit.action == "delete":
                target.unlink(missing_ok=True)
            else:
                target.parent.mkdir(parents=True, exist_ok=True)
                normalized = edit.content.replace("\r\n", "\n")
                target.write_bytes(normalized.encode("utf-8"))

        subprocess.run(["git", "add", "-N", "."], cwd=work, capture_output=True, check=True)
        diff_proc = subprocess.run(
            ["git", "diff", "HEAD"],
            cwd=work,
            capture_output=True,
            text=True,
            encoding="utf-8",
            check=True,
        )
        patch_text = diff_proc.stdout.replace("\r\n", "\n")
        numstat = subprocess.run(
            ["git", "diff", "--numstat", "HEAD"],
            cwd=work,
            capture_output=True,
            text=True,
            check=True,
        )
        files_touched = 0
        lines_changed = 0
        for row in numstat.stdout.strip().splitlines():
            parts = row.split("\t")
            if len(parts) >= 2:
                files_touched += 1
                added = int(parts[0]) if parts[0].isdigit() else 0
                deleted = int(parts[1]) if parts[1].isdigit() else 0
                lines_changed += added + deleted
        return patch_text, files_touched, lines_changed


class ReferenceSolverAgent:
    """Implements a TaskSpec inside a sandbox loop and emits reference_solution.patch."""

    def __init__(self, llm: LLMClient, sandbox: BaseSandboxRunner) -> None:
        self.llm = llm
        self.sandbox = sandbox

    def run(
        self,
        *,
        repo_dir: Path,
        repo_map: dict,
        spec: TaskSpec,
        requirements_md: str,
        target_modules: list[str],
        test_command: str = "pytest",
        sandbox_config: SandboxConfig | None = None,
        language: str = "python",
        repair_feedback: str = "",
        max_solver_iters: int = 2,
        run_id: str | None = None,
        task_id: str | None = None,
        model: str | None = None,
    ) -> tuple[str, int, int]:
        trimmed_map, _, _ = trim_repo_map_to_budget(repo_map, max_tokens=2200, priority_modules=target_modules)
        relevant = _load_relevant_files(repo_dir, target_modules)
        current_feedback = repair_feedback
        last_patch = ""
        files_touched = 0
        lines_changed = 0

        for iteration in range(max_solver_iters):
            prompt = render_template(
                "reference_solver.txt",
                requirements_md=requirements_md,
                repo_map_json=json.dumps(trimmed_map, indent=2),
                relevant_files_text=_format_files_for_prompt(relevant),
                repair_block=current_feedback,
            )
            edits = self.llm.complete_json(
                prompt,
                SolverFileEdits,
                model=model,
                temperature=0.2,
                run_id=run_id,
                task_id=task_id,
                stage="reference_solver",
                use_cache=(iteration == 0 and not repair_feedback),
            )
            last_patch, files_touched, lines_changed = build_patch_from_edits(repo_dir, edits)
            if not last_patch.strip():
                current_feedback = "Previous edits produced an empty git diff. Modify or add files to implement the spec."
                continue

            if is_js_ts_language(language):
                existing_test_cmd = 'git apply reference_solution.patch && npx jest --runInBand --testMatch "**/tests/**/*.test.[jt]s"'
            else:
                existing_test_cmd = f"git apply reference_solution.patch && {test_command} -o cache_dir=/tmp/pytest_cache tests"

            res = self.sandbox.run(
                repo_dir,
                existing_test_cmd,
                config=sandbox_config,
                extra_files={"reference_solution.patch": last_patch.encode("utf-8")},
            )
            if res.exit_code == 0:
                return last_patch, files_touched, lines_changed

            current_feedback = (
                f"Existing tests failed inside sandbox (exit={res.exit_code}):\n"
                f"{res.stdout[-2000:]}\n{res.stderr[-1000:]}"
            )

        return last_patch, files_touched, lines_changed


class TestWriterAgent:
    """Writes hidden tests strictly from requirements.md and pinned interfaces (never sees solution)."""

    def __init__(self, llm: LLMClient) -> None:
        self.llm = llm

    def run(
        self,
        *,
        repo_map: dict,
        spec: TaskSpec,
        requirements_md: str,
        target_modules: list[str],
        test_file_path: str = "tests/test_generated_feature.py",
        repair_feedback: str = "",
        run_id: str | None = None,
        task_id: str | None = None,
        model: str | None = None,
    ) -> GeneratedTestSuite:
        trimmed_map, _, _ = trim_repo_map_to_budget(repo_map, max_tokens=2000, priority_modules=target_modules)
        prompt = render_template(
            "test_writer.txt",
            requirements_md=requirements_md,
            pinned_interfaces_json=json.dumps([p.model_dump() for p in spec.pinned_interfaces], indent=2),
            repo_map_json=json.dumps(trimmed_map, indent=2),
            test_file_path=test_file_path,
            repair_block=repair_feedback,
        )
        return self.llm.complete_json(
            prompt,
            GeneratedTestSuite,
            model=model,
            temperature=0.2,
            run_id=run_id,
            task_id=task_id,
            stage="test_writer",
            use_cache=(not repair_feedback),
        )
