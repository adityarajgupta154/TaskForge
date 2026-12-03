"""Soft validation gates (S1-S6) and changed-line AST mutation & coverage analysis."""

import ast
import copy
import json
import re
import shutil
import subprocess
import tempfile
from pathlib import Path
from typing import Any, Literal
from pydantic import BaseModel, Field

from sqlmodel import select

from app.config import Settings, get_settings
from app.llm.client import LLMClient
from app.llm.prompts import render_template
from app.models import LLMCall
from app.pipeline.agent_schemas import FileEdit, SolverFileEdits
from app.pipeline.agents import _format_files_for_prompt, _load_relevant_files, build_patch_from_edits
from app.pipeline.analyzer import trim_repo_map_to_budget
from app.sandbox.base import BaseSandboxRunner
from app.validation.gates import GateOutcome, TaskContext, build_test_command, is_js_ts_language

_HUNK_RE = re.compile(r"^@@\s+-\d+(?:,\d+)?\s+\+(\d+)(?:,\d+)?\s+@@")


class WrongImplementation(BaseModel):
    """Single deliberately flawed implementation for S6."""

    kind: str  # ignore_edge_case | off_by_one | missing_validation
    edits: SolverFileEdits


class WrongSolutionsBatch(BaseModel):
    """Three deliberately wrong implementations generated for S6."""

    implementations: list[WrongImplementation] = Field(min_length=3, max_length=3)


class ClarityDiagnosis(BaseModel):
    """Diagnosis classifying why an independent solver failed S3."""

    classification: Literal["ambiguous_spec", "hard_task"]
    reason: str
    ambiguous_points: list[str] = Field(default_factory=list)


def parse_changed_lines_from_patch(patch_text: str) -> dict[str, set[int]]:
    """Parse unified diff to map repository-relative file paths to added line numbers."""
    changed: dict[str, set[int]] = {}
    current_file: str | None = None
    cur_line = 0

    for line in patch_text.splitlines():
        if line.startswith("+++ b/"):
            current_file = line[6:].strip()
            changed.setdefault(current_file, set())
        elif line.startswith("+++ "):
            current_file = None
        elif current_file is not None and line.startswith("@@ "):
            m = _HUNK_RE.match(line)
            if m:
                cur_line = int(m.group(1))
        elif current_file is not None and cur_line > 0:
            if line.startswith("+") and not line.startswith("+++"):
                changed[current_file].add(cur_line)
                cur_line += 1
            elif line.startswith("-") and not line.startswith("---"):
                continue
            else:
                cur_line += 1
    return changed


class _SingleSiteMutator(ast.NodeTransformer):
    """Mutates exactly one AST operator/constant matching a target index."""

    def __init__(self, target_lines: set[int], target_index: int) -> None:
        self.target_lines = target_lines
        self.target_index = target_index
        self.seen = 0
        self.mutated = False

    def _hit(self, node: ast.AST) -> bool:
        lineno = getattr(node, "lineno", 0)
        if lineno not in self.target_lines:
            return False
        idx = self.seen
        self.seen += 1
        if idx == self.target_index:
            self.mutated = True
            return True
        return False

    def visit_Compare(self, node: ast.Compare) -> ast.AST:
        self.generic_visit(node)
        swap = {
            ast.Lt: ast.LtE,
            ast.LtE: ast.Lt,
            ast.Gt: ast.GtE,
            ast.GtE: ast.Gt,
            ast.Eq: ast.NotEq,
            ast.NotEq: ast.Eq,
        }
        for i, op in enumerate(node.ops):
            if type(op) in swap and self._hit(node):
                node.ops[i] = swap[type(op)]()
                break
        return node

    def visit_BinOp(self, node: ast.BinOp) -> ast.AST:
        self.generic_visit(node)
        swap = {ast.Add: ast.Sub, ast.Sub: ast.Add, ast.Mult: ast.Div, ast.Div: ast.Mult}
        if type(node.op) in swap and self._hit(node):
            node.op = swap[type(node.op)]()
        return node

    def visit_Constant(self, node: ast.Constant) -> ast.AST:
        if isinstance(node.value, bool) and self._hit(node):
            return ast.copy_location(ast.Constant(value=not node.value), node)
        if isinstance(node.value, int) and not isinstance(node.value, bool) and self._hit(node):
            return ast.copy_location(ast.Constant(value=node.value + 1), node)
        return node


def generate_ast_mutants(
    repo_base_dir: Path,
    patch_text: str,
    *,
    max_mutants: int = 6,
) -> list[tuple[str, str]]:
    """Generate single-site AST mutant patches scoped strictly to changed Python lines."""
    changed_by_file = parse_changed_lines_from_patch(patch_text)
    py_targets = {
        path: lines
        for path, lines in changed_by_file.items()
        if path.endswith(".py") and not path.startswith("tests/") and lines
    }
    if not py_targets or not patch_text.strip():
        return []

    mutants: list[tuple[str, str]] = []
    with tempfile.TemporaryDirectory(prefix="taskforge_mut_") as tmp:
        patched_dir = Path(tmp) / "patched"
        shutil.copytree(
            repo_base_dir,
            patched_dir,
            ignore=shutil.ignore_patterns(".git", ".venv", "__pycache__", ".pytest_cache"),
        )
        (patched_dir / "ref.patch").write_bytes(patch_text.replace("\r\n", "\n").encode("utf-8"))
        proc = subprocess.run(["git", "apply", "ref.patch"], cwd=patched_dir, capture_output=True, text=True)
        (patched_dir / "ref.patch").unlink(missing_ok=True)
        if proc.returncode != 0:
            return []

        for rel_path, target_lines in sorted(py_targets.items()):
            file_path = patched_dir / rel_path
            if not file_path.is_file():
                continue
            source = file_path.read_text(encoding="utf-8", errors="replace")
            try:
                tree = ast.parse(source)
            except SyntaxError:
                continue

            counter = _SingleSiteMutator(target_lines, target_index=-1)
            counter.visit(copy.deepcopy(tree))
            for site_idx in range(counter.seen):
                if len(mutants) >= max_mutants:
                    break
                mut_tree = copy.deepcopy(tree)
                transformer = _SingleSiteMutator(target_lines, target_index=site_idx)
                transformer.visit(mut_tree)
                if not transformer.mutated:
                    continue
                ast.fix_missing_locations(mut_tree)
                mutated_src = ast.unparse(mut_tree) + "\n"
                # Rebuild full patch from repo_base_dir with all patched files + this mutated file
                edits = [
                    FileEdit(path=p, content=(patched_dir / p).read_text(encoding="utf-8"))
                    for p in sorted(py_targets.keys())
                    if p != rel_path and (patched_dir / p).is_file()
                ]
                edits.append(FileEdit(path=rel_path, content=mutated_src))
                mut_patch, _, _ = build_patch_from_edits(
                    repo_base_dir,
                    SolverFileEdits(reasoning=f"mutant {rel_path}#{site_idx}", files=edits),
                )
                mutants.append((f"{rel_path}#site{site_idx}", mut_patch))
            if len(mutants) >= max_mutants:
                break
    return mutants


_JS_MUTATION_RULES: list[tuple[str, str]] = [
    ("===", "!=="),
    ("!==", "==="),
    ("<=", "<"),
    (">=", ">"),
    (" < ", " <= "),
    (" > ", " >= "),
    (" + ", " - "),
    (" - ", " + "),
    ("true", "false"),
    ("false", "true"),
]


def generate_jsts_mutants(
    repo_base_dir: Path,
    patch_text: str,
    *,
    max_mutants: int = 6,
) -> list[tuple[str, str]]:
    """Generate single-line operator/boolean mutants on changed JS/TS source lines."""
    changed_by_file = parse_changed_lines_from_patch(patch_text)
    js_targets = {
        path: lines
        for path, lines in changed_by_file.items()
        if path.endswith((".ts", ".tsx", ".js", ".jsx")) and not path.startswith("tests/") and lines
    }
    if not js_targets or not patch_text.strip():
        return []

    mutants: list[tuple[str, str]] = []
    with tempfile.TemporaryDirectory(prefix="taskforge_jsmut_") as tmp:
        patched_dir = Path(tmp) / "patched"
        shutil.copytree(
            repo_base_dir,
            patched_dir,
            ignore=shutil.ignore_patterns(".git", "node_modules", "dist", "coverage"),
        )
        (patched_dir / "ref.patch").write_bytes(patch_text.replace("\r\n", "\n").encode("utf-8"))
        proc = subprocess.run(["git", "apply", "ref.patch"], cwd=patched_dir, capture_output=True, text=True)
        (patched_dir / "ref.patch").unlink(missing_ok=True)
        if proc.returncode != 0:
            return []

        for rel_path, target_lines in sorted(js_targets.items()):
            file_path = patched_dir / rel_path
            if not file_path.is_file():
                continue
            orig_lines = file_path.read_text(encoding="utf-8", errors="replace").splitlines()
            for lineno in sorted(target_lines):
                if len(mutants) >= max_mutants:
                    break
                idx = lineno - 1
                if idx < 0 or idx >= len(orig_lines):
                    continue
                line = orig_lines[idx]
                stripped = line.strip()
                if not stripped or stripped.startswith(("//", "/*", "*", "import ", "export type ", "interface ")):
                    continue
                for old, new in _JS_MUTATION_RULES:
                    if old in line:
                        mutated_lines = list(orig_lines)
                        mutated_lines[idx] = line.replace(old, new, 1)
                        edits = [
                            FileEdit(path=p, content=(patched_dir / p).read_text(encoding="utf-8"))
                            for p in sorted(js_targets.keys())
                            if p != rel_path and (patched_dir / p).is_file()
                        ]
                        edits.append(FileEdit(path=rel_path, content="\n".join(mutated_lines) + "\n"))
                        mut_patch, _, _ = build_patch_from_edits(
                            repo_base_dir,
                            SolverFileEdits(reasoning=f"js mutant {rel_path}:{lineno}", files=edits),
                        )
                        mutants.append((f"{rel_path}:L{lineno}", mut_patch))
                        break
    return mutants


def run_s1_mutation(
    runner: BaseSandboxRunner,
    ctx: TaskContext,
    *,
    max_mutants: int = 6,
    target_pct: float = 70.0,
) -> tuple[GateOutcome, float]:
    """S1: Run AST/source mutants scoped to changed lines against hidden tests in sandbox."""
    patch_text = ctx.patch_bytes.decode("utf-8", errors="replace")
    if is_js_ts_language(ctx.language):
        mutants = generate_jsts_mutants(ctx.repo_base_dir, patch_text, max_mutants=max_mutants)
    else:
        mutants = generate_ast_mutants(ctx.repo_base_dir, patch_text, max_mutants=max_mutants)
    if not mutants:
        return (
            GateOutcome(
                gate_code="S1",
                gate_type="soft",
                passed=True,
                reason="No mutable AST sites found on changed lines (default 100%).",
                details={"total_mutants": 0, "killed": 0, "mutation_score": 100.0},
            ),
            100.0,
        )

    hidden_cmd, _ = build_test_command(ctx, "hidden")
    killed = 0
    details_list: list[dict[str, Any]] = []
    for label, mut_patch in mutants:
        extra = dict(ctx.hidden_tests)
        extra["reference_solution.patch"] = mut_patch.encode("utf-8")
        res = runner.run(
            ctx.repo_base_dir,
            f"git apply reference_solution.patch && {hidden_cmd}",
            config=ctx.sandbox_config,
            extra_files=extra,
        )
        was_killed = res.exit_code != 0
        if was_killed:
            killed += 1
        details_list.append({"mutant": label, "killed": was_killed, "exit_code": res.exit_code})

    score = round(100.0 * killed / len(mutants), 2)
    passed = score >= target_pct
    return (
        GateOutcome(
            gate_code="S1",
            gate_type="soft",
            passed=passed,
            reason=f"Mutation score {score:.1f}% ({killed}/{len(mutants)} mutants killed; target >= {target_pct:.0f}%).",
            details={"total_mutants": len(mutants), "killed": killed, "mutation_score": score, "mutants": details_list},
        ),
        score,
    )


def run_s2_coverage(
    runner: BaseSandboxRunner,
    ctx: TaskContext,
    *,
    target_pct: float = 90.0,
) -> tuple[GateOutcome, float]:
    """S2: Measure hidden-test coverage on lines added/modified by reference_solution.patch."""
    patch_text = ctx.patch_bytes.decode("utf-8", errors="replace")
    changed_by_file = parse_changed_lines_from_patch(patch_text)
    extra = dict(ctx.hidden_tests)
    extra["reference_solution.patch"] = ctx.patch_bytes

    if is_js_ts_language(ctx.language):
        hidden_cmd, _ = build_test_command(ctx, "hidden")
        cov_path = "/tmp/jest_cov/coverage-final.json"
        res = runner.run(
            ctx.repo_base_dir,
            f"git apply reference_solution.patch && {hidden_cmd} --coverage --coverageReporters=json --coverageDirectory=/tmp/jest_cov",
            config=ctx.sandbox_config,
            extra_files=extra,
            collect_paths=[cov_path],
        )
        cov_bytes = (res.collected_files or {}).get(cov_path)
        if not cov_bytes:
            return (
                GateOutcome(
                    gate_code="S2",
                    gate_type="soft",
                    passed=False,
                    reason=f"Coverage report {cov_path} was not produced.",
                    details={"coverage_pct": 0.0},
                ),
                0.0,
            )
        cov_data = json.loads(cov_bytes.decode("utf-8", errors="replace"))
        norm_cov: dict[str, dict[str, Any]] = {}
        for abs_k, meta in cov_data.items():
            nk = abs_k.replace("\\", "/")
            if "/src/" in nk:
                nk = "src/" + nk.split("/src/", 1)[1]
            norm_cov[nk] = meta

        exec_changed_total = 0
        exec_changed_covered = 0
        per_file: dict[str, dict[str, int]] = {}
        for rel_path, added_lines in changed_by_file.items():
            if not rel_path.endswith((".ts", ".tsx", ".js", ".jsx")) or rel_path.startswith("tests/") or not added_lines:
                continue
            f_meta = norm_cov.get(rel_path, {})
            stmt_map = f_meta.get("statementMap", {})
            counts = f_meta.get("s", {})
            file_exec = 0
            file_cov = 0
            for sid, loc in stmt_map.items():
                start_line = int((loc or {}).get("start", {}).get("line", 0))
                if start_line in added_lines:
                    file_exec += 1
                    if int(counts.get(sid, 0)) > 0:
                        file_cov += 1
            if file_exec:
                exec_changed_total += file_exec
                exec_changed_covered += file_cov
                per_file[rel_path] = {"total": file_exec, "covered": file_cov}

        pct = round(100.0 * exec_changed_covered / exec_changed_total, 2) if exec_changed_total else 100.0
        passed = pct >= target_pct
        return (
            GateOutcome(
                gate_code="S2",
                gate_type="soft",
                passed=passed,
                reason=f"Changed-line coverage {pct:.1f}% ({exec_changed_covered}/{exec_changed_total} statements; target >= {target_pct:.0f}%).",
                details={"coverage_pct": pct, "covered": exec_changed_covered, "total": exec_changed_total, "files": per_file},
            ),
            pct,
        )

    cov_target = "src" if (ctx.repo_base_dir / "src").is_dir() else "app"
    res = runner.run(
        ctx.repo_base_dir,
        (
            f"git apply reference_solution.patch && {ctx.test_command} "
            f"-o cache_dir=/tmp/pytest_cache --cov={cov_target} --cov-report=json:/tmp/coverage.json tests_hidden"
        ),
        config=ctx.sandbox_config,
        extra_files=extra,
        collect_paths=["/tmp/coverage.json"],
    )

    cov_bytes = (res.collected_files or {}).get("/tmp/coverage.json")
    if not cov_bytes:
        return (
            GateOutcome(
                gate_code="S2",
                gate_type="soft",
                passed=False,
                reason="Coverage report /tmp/coverage.json was not produced.",
                details={"coverage_pct": 0.0},
            ),
            0.0,
        )

    cov_data = json.loads(cov_bytes.decode("utf-8", errors="replace"))
    files_cov = {k.replace("\\", "/"): v for k, v in cov_data.get("files", {}).items()}

    exec_changed_total = 0
    exec_changed_covered = 0
    per_file: dict[str, dict[str, int]] = {}

    for rel_path, added_lines in changed_by_file.items():
        if not rel_path.endswith(".py") or rel_path.startswith("tests/") or not added_lines:
            continue
        f_cov = files_cov.get(rel_path, {})
        executed = set(f_cov.get("executed_lines", []))
        missing = set(f_cov.get("missing_lines", []))
        executable_added = added_lines & (executed | missing)
        if not executable_added:
            continue
        covered_added = executable_added & executed
        exec_changed_total += len(executable_added)
        exec_changed_covered += len(covered_added)
        per_file[rel_path] = {"total": len(executable_added), "covered": len(covered_added)}

    if exec_changed_total == 0:
        pct = float(cov_data.get("totals", {}).get("percent_covered", 100.0))
    else:
        pct = round(100.0 * exec_changed_covered / exec_changed_total, 2)

    passed = pct >= target_pct
    return (
        GateOutcome(
            gate_code="S2",
            gate_type="soft",
            passed=passed,
            reason=f"Changed-line coverage {pct:.1f}% ({exec_changed_covered}/{exec_changed_total} lines; target >= {target_pct:.0f}%).",
            details={"coverage_pct": pct, "covered": exec_changed_covered, "total": exec_changed_total, "files": per_file},
        ),
        pct,
    )


_LEAK_META_MARKERS = (
    "tests_hidden",
    "fail_to_pass",
    "pass_to_pass",
    "base_commit",
    "upstream commit",
    "hidden test",
)


def run_s5_antileak(
    requirements_md: str,
    patch_text: str,
    hidden_tests: dict[str, bytes],
) -> GateOutcome:
    """S5: Ensure instruction/requirements.md does not leak code, tests, hidden-test refs, or upstream hints."""
    req_norm = "\n".join(line.strip() for line in requirements_md.splitlines())
    req_low = req_norm.lower()
    leaks: list[str] = []

    for marker in _LEAK_META_MARKERS:
        if marker in req_low:
            leaks.append(f"forbidden_ref:{marker}")

    for raw_line in patch_text.splitlines():
        if not raw_line.startswith("+") or raw_line.startswith("+++"):
            continue
        code_line = raw_line[1:].strip()
        if len(code_line) < 24 or code_line.startswith(("#", "import ", "from ", "@", "class ", "def ", "async def ", '"""', "//", "/*")):
            continue
        if code_line in req_norm:
            leaks.append(f"patch:{code_line[:60]}")

    for path, content in hidden_tests.items():
        for raw_line in content.decode("utf-8", errors="replace").splitlines():
            code_line = raw_line.strip()
            if len(code_line) < 24 or code_line.startswith(("#", "import ", "from ", "def ", '"""', "//")):
                continue
            if code_line.startswith(("assert ", "expect(")) and code_line in req_norm:
                leaks.append(f"{path}:{code_line[:60]}")

    passed = len(leaks) == 0
    return GateOutcome(
        gate_code="S5",
        gate_type="soft",
        passed=passed,
        reason="No solution or test code leaked in requirements.md." if passed else f"Detected {len(leaks)} leaked line(s) in requirements.md.",
        details={"leaks": leaks},
    )


def run_s6_wrong_solutions(
    llm: LLMClient,
    runner: BaseSandboxRunner,
    ctx: TaskContext,
    *,
    requirements_md: str,
    target_modules: list[str],
    run_id: str | None = None,
    task_id: str | None = None,
) -> tuple[GateOutcome, int, int]:
    """S6: Generate 3 deliberately wrong implementations and verify hidden tests fail all 3."""
    relevant = _load_relevant_files(ctx.repo_base_dir, target_modules)
    prompt = render_template(
        "wrong_solutions.txt",
        requirements_md=requirements_md,
        relevant_files_text=_format_files_for_prompt(relevant),
    )
    batch = llm.complete_json(
        prompt,
        WrongSolutionsBatch,
        temperature=0.2,
        run_id=run_id,
        task_id=task_id,
        stage="s6_wrong_solutions",
    )

    hidden_cmd, _ = build_test_command(ctx, "hidden")
    rejected_count = 0
    results: list[dict[str, Any]] = []
    for impl in batch.implementations:
        wrong_patch, _, _ = build_patch_from_edits(ctx.repo_base_dir, impl.edits)
        extra = dict(ctx.hidden_tests)
        extra["reference_solution.patch"] = wrong_patch.encode("utf-8")
        res = runner.run(
            ctx.repo_base_dir,
            f"git apply reference_solution.patch && {hidden_cmd}",
            config=ctx.sandbox_config,
            extra_files=extra,
        )
        caught = res.exit_code != 0
        if caught:
            rejected_count += 1
        results.append({"kind": impl.kind, "rejected_by_tests": caught, "exit_code": res.exit_code})

    total = len(batch.implementations)
    passed = rejected_count == total
    return (
        GateOutcome(
            gate_code="S6",
            gate_type="soft",
            passed=passed,
            reason=f"Hidden tests caught {rejected_count}/{total} deliberately wrong implementations.",
            details={"rejected": rejected_count, "total": total, "results": results},
        ),
        rejected_count,
        total,
    )


def run_s3_spec_clarity(
    llm: LLMClient,
    runner: BaseSandboxRunner,
    ctx: TaskContext,
    *,
    requirements_md: str,
    repo_map: dict[str, Any],
    target_modules: list[str],
    run_id: str | None = None,
    task_id: str | None = None,
) -> tuple[GateOutcome, str]:
    """S3: Independent solver attempts spec alone; failures are diagnosed as ambiguous_spec vs hard_task."""
    trimmed_map, _, _ = trim_repo_map_to_budget(repo_map, max_tokens=2000, priority_modules=target_modules)
    relevant = _load_relevant_files(ctx.repo_base_dir, target_modules)
    prompt = render_template(
        "reference_solver.txt",
        requirements_md=requirements_md,
        repo_map_json=json.dumps(trimmed_map, indent=2),
        relevant_files_text=_format_files_for_prompt(relevant),
        repair_block="",
    )
    edits = llm.complete_json(
        prompt,
        SolverFileEdits,
        temperature=0.2,
        run_id=run_id,
        task_id=task_id,
        stage="s3_clarity_solver",
        use_cache=False,
    )
    cand_patch, _, _ = build_patch_from_edits(ctx.repo_base_dir, edits)
    extra = dict(ctx.hidden_tests)
    extra["reference_solution.patch"] = cand_patch.encode("utf-8")
    hidden_cmd, _ = build_test_command(ctx, "hidden")
    res = runner.run(
        ctx.repo_base_dir,
        f"git apply reference_solution.patch && {hidden_cmd}",
        config=ctx.sandbox_config,
        extra_files=extra,
    )
    if res.exit_code == 0:
        return (
            GateOutcome(
                gate_code="S3",
                gate_type="soft",
                passed=True,
                reason="Spec clarity verified: independent solver passed all hidden tests.",
                details={"classification": "clear"},
            ),
            "clear",
        )

    diag_prompt = render_template(
        "clarity_diagnosis.txt",
        requirements_md=requirements_md,
        failure_logs=f"{res.stdout[-1500:]}\n{res.stderr[-1000:]}",
    )
    diag = llm.complete_json(
        diag_prompt,
        ClarityDiagnosis,
        temperature=0.2,
        run_id=run_id,
        task_id=task_id,
        stage="s3_clarity_diagnosis",
    )
    passed = diag.classification == "hard_task"
    return (
        GateOutcome(
            gate_code="S3",
            gate_type="soft",
            passed=passed,
            reason=f"Independent solver failed; classified as '{diag.classification}': {diag.reason}",
            details=diag.model_dump(),
        ),
        diag.classification,
    )


def run_s4_solvability_calibration(
    llm: LLMClient,
    runner: BaseSandboxRunner,
    ctx: TaskContext,
    *,
    requirements_md: str,
    repo_map: dict[str, Any],
    target_modules: list[str],
    model: str | None = None,
    k: int = 2,
    run_id: str | None = None,
    task_id: str | None = None,
) -> tuple[GateOutcome, float]:
    """S4: Run baseline solver model k times and record pass@k."""
    trimmed_map, _, _ = trim_repo_map_to_budget(repo_map, max_tokens=2000, priority_modules=target_modules)
    relevant = _load_relevant_files(ctx.repo_base_dir, target_modules)

    passes = 0
    existing_calls = (
        llm.session.exec(
            select(LLMCall.id).where(LLMCall.task_id == task_id, LLMCall.stage == "s4_calibration")
        ).all()
        if task_id
        else []
    )
    prev_max_id = max(existing_calls) if existing_calls else 0

    for attempt_idx in range(k):
        prompt = render_template(
            "reference_solver.txt",
            requirements_md=requirements_md,
            repo_map_json=json.dumps(trimmed_map, indent=2),
            relevant_files_text=_format_files_for_prompt(relevant),
            repair_block=f"Calibration attempt {attempt_idx + 1}/{k}.",
        )
        edits = llm.complete_json(
            prompt,
            SolverFileEdits,
            model=model,
            temperature=0.4,
            run_id=run_id,
            task_id=task_id,
            stage="s4_calibration",
            use_cache=False,
        )
        cand_patch, _, _ = build_patch_from_edits(ctx.repo_base_dir, edits)
        extra = dict(ctx.hidden_tests)
        extra["reference_solution.patch"] = cand_patch.encode("utf-8")
        hidden_cmd, _ = build_test_command(ctx, "hidden")
        res = runner.run(
            ctx.repo_base_dir,
            f"git apply reference_solution.patch && {hidden_cmd}",
            config=ctx.sandbox_config,
            extra_files=extra,
        )
        if res.exit_code == 0:
            passes += 1

    new_calls = (
        llm.session.exec(
            select(LLMCall).where(
                LLMCall.task_id == task_id,
                LLMCall.stage == "s4_calibration",
                LLMCall.id > prev_max_id,
            )
        ).all()
        if task_id
        else []
    )
    solver_tokens = sum(c.input_tokens + c.output_tokens for c in new_calls)
    solver_cost = round(sum(c.cost_usd for c in new_calls), 6)
    solver_model = (new_calls[0].model if new_calls else "") or model or llm.settings.calibration_model or llm.settings.llm_fast_model
    difficulty_signal = "easy" if passes == k else ("calibrated" if passes > 0 else "hard_unsolved_by_baseline")

    pass_at_k = 1.0 if passes > 0 else 0.0
    label = "easy" if passes == k else ("calibrated" if passes > 0 else "unsolved")
    return (
        GateOutcome(
            gate_code="S4",
            gate_type="soft",
            passed=passes > 0,
            reason=f"Solvability pass@{k}={pass_at_k:.1f} ({passes}/{k} attempts passed; {label}).",
            details={
                "k": k,
                "passes": passes,
                "pass_at_k": pass_at_k,
                "label": label,
                "solver_model": solver_model,
                "solver_passed": passes > 0,
                "solver_tokens": solver_tokens,
                "solver_cost_usd": solver_cost,
                "difficulty_signal": difficulty_signal,
            },
        ),
        pass_at_k,
    )
