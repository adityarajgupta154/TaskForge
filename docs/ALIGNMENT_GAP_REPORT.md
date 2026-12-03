# TaskForge — Official Spec Alignment Gap Report (Phase A Audit)

**Date:** 2026-12-02  
**Workspace Audited:** `C:\Users\adity\OneDrive\Desktop\TaskForge`  
**Audit Mode:** Read-only code/environment inspection (no source code modified)

---

## 0. Critical Audit Blockers & Unverified Local Artifacts

Before inspecting gaps, three official baseline prerequisites do **not** currently exist in the workspace or on this host:

| Prerequisite | Observed Check Result | Impact on Audit |
| --- | --- | --- |
| `docs/OFFICIAL_SPEC.md` | **Missing** (`file does not exist`) | Official Track 1 spec evaluated strictly from the clauses in the user prompt; must be cross-checked line-by-line once `docs/OFFICIAL_SPEC.md` is added. |
| `template/` | **Missing** (`Test-Path template` -> `False`) | Exact keys in `task.toml`, exact `tests/test.sh` runner/exit conventions, exact `solution/` layout (`solve.sh` vs `.patch`), and exact reward output path/format remain **UNVERIFIED ON DISK**. |
| `harbor` CLI (`harbor==0.25.*`) | **Not installed** (`harbor --version` -> `CommandNotFoundException`; `Test-Path backend\.venv\Scripts\harbor.exe` -> `False`; absent from `backend/requirements.txt`) | Real Harbor 0.25.x CLI syntax (`harbor run --help`) and any differences vs the prompt summary could **not** be verified locally. |
| Docker Desktop (`docker`) | **Not installed** (`docker` -> `CommandNotFoundException`) | Containerized Harbor runs (`nop` / `oracle`) and Docker sandbox execution (`H1–H6`) cannot run locally until Docker is installed/configured. |
| Git repo at root | **Not initialized** (`git status` -> `fatal: not a git repository`) | Workspace root is unversioned (only nested `sample_repos/*` have git state). `.gitignore` also misses `backend/tasks/` and `**/node_modules/`. |

> **OneDrive Path Hazard Warning:** `C:\Users\adity\OneDrive\Desktop\TaskForge` sits inside OneDrive. On Windows this risks OneDrive file-locking on SQLite databases (`taskforge.db`), massive sync thrashing across `.venv/` and `frontend/node_modules/`, Docker Desktop bind-mount failures on cloud reparse points, and Windows path-length limits during `git` / Harbor container builds. **Recommendation:** Move the repo to `C:\dev\TaskForge` before initializing git or running Harbor containers (not moved during this audit).

---

## 1. Current Codebase Map

| Layer | Observed Files & Entry Points |
| --- | --- |
| **Root Config & Scripts** | [Makefile](file:///c:/Users/adity/OneDrive/Desktop/TaskForge/Makefile), [start.ps1](file:///c:/Users/adity/OneDrive/Desktop/TaskForge/start.ps1), [docker-compose.yml](file:///c:/Users/adity/OneDrive/Desktop/TaskForge/docker-compose.yml), [.gitignore](file:///c:/Users/adity/OneDrive/Desktop/TaskForge/.gitignore), `backend/requirements.txt`, `backend/Dockerfile`, [README.md](file:///c:/Users/adity/OneDrive/Desktop/TaskForge/README.md) |
| **Backend Core (`backend/app/`)** | `config.py`, `db.py`, `logging_config.py`, `main.py`, `models.py`, `schemas.py`, `worker.py` |
| **LLM Layer (`backend/app/llm/`)** | `base.py`, `client.py`, `prompts.py`, `providers.py`, prompt templates (`ideation.txt`, `spec_writer.txt`, `test_writer.txt`, `reference_solver.txt`, `repair.txt`, `clarity_diagnosis.txt`, `variant.txt`, `wrong_solutions.txt`, `arena_solver.txt`) |
| **Pipeline (`backend/app/pipeline/`)** | `__main__.py` (`python -m app.pipeline generate`), `ingestion.py`, `analyzer.py`, `taxonomy.py`, `agents.py`, `agent_schemas.py`, `orchestrator.py`, `packager.py` |
| **Variation Engine (`backend/app/variation/`)** | `planner.py`, `dedup.py`, `metrics.py`, `variants.py` |
| **Validation & Sandbox (`backend/app/validation/`, `sandbox/`)** | `__main__.py` (`python -m app.validation`), `gates.py`, `quality_gates.py`, `validator.py`, `scorer.py`, `parser.py`; `sandbox/base.py`, `sandbox/docker_runner.py`, `sandbox/python.Dockerfile`, `sandbox/node.Dockerfile` |
| **Services & Routers (`backend/app/services/`, `routers/`)** | Services: `arena.py`, `demo_loader.py`, `exporter.py`, `run_manager.py`. Routers: `analytics.py`, `arena.py`, `demo.py`, `exports.py`, `repos.py`, `runs.py`, `settings.py`, `tasks.py` |
| **Experiment & Ops Scripts (`backend/scripts/`)** | `init_db.py`, `load_demo.py`, `repeatability_experiment.py`, `cross_repo_experiment.py`, `arena_benchmark.py` |
| **Frontend (`frontend/src/`)** | 11 Next.js 14 App Router routes (`page.tsx`, `analytics/`, `arena/`, `exports/`, `generate/`, `repos/`, `repos/[id]/`, `runs/[id]/`, `settings/`, `status/`, `tasks/`, `tasks/[id]/`) + components (`DiffViewer.tsx`, `GatePills.tsx`, `HeatmapGrid.tsx`, `StageStepper.tsx`, `KpiCard.tsx`, `DifficultyDots.tsx`, `MarkdownView.tsx`, `States.tsx`, `StatusChip.tsx`, `ThemeProvider.tsx`, `layout/AppShell.tsx`, `ui/primitives.tsx`) |
| **Tests (`backend/tests/`)** | `conftest.py`, `test_api_routers.py`, `test_arena.py`, `test_config.py`, `test_cross_repo_jest.py`, `test_health.py`, `test_ingestion_and_analyzer.py`, `test_junit_parser.py`, `test_llm_client.py`, `test_pipeline_e2e.py`, `test_quality_and_scorer.py`, `test_validation_gates.py`, `test_variation.py` |
| **Legacy Docs, Sample Repos & Outputs** | Docs: `TaskForge – PRD (Innodata AI Hackathon Coding Task Factory).md`, `docs/IMPLEMENTATION_PLAN.md`, `ACCEPTANCE_REPORT.md`, `ANALYSIS.md`, `DECISIONS.md`, `DEMO_SCRIPT.md`, `AUDIT/WORKLOG.md`, `AUDIT/05_FINAL_REPORT.md`. Sample repos: `sample_repos/shop-api`, `sample_repos/taskboard`, `sample_repos/inventory-service`. Prebuilt task: `tasks/shop-discount-golden/`. Evidence: `evidence/EVIDENCE_PACK.md`. |

---

## 2. Requirement-by-Requirement Gap Analysis

> Because `docs/OFFICIAL_SPEC.md` and `template/` are not present locally, status entries below reflect comparison against every official requirement provided in the prompt plus observed workspace files.

| Requirement | Status | Evidence (File / Command) | Work Needed | Effort (hrs) | Priority |
| --- | --- | --- | --- | --- | --- |
| **docs/OFFICIAL_SPEC.md & template/ verification** | `missing` | `docs/OFFICIAL_SPEC.md` not found; `Test-Path template` -> `False` | Obtain official guide & `template/` from portal; reconcile any schema/CLI deltas before Harbor implementation. | 1.0 | **P0** |
| **Automated coding task factory (not hand-made tasks)** | `partial` | `backend/app/pipeline/orchestrator.py`, `backend/app/pipeline/__main__.py`; however `tasks/shop-discount-golden` and FastAPI demo tasks exist | Re-target automated CLI/UI pipeline exclusively at allowed upstream repo and regenerate 5 tasks end-to-end with zero manual authoring. | 2.0 | **P0** |
| **Allowed target repo ONLY (`pallets/click`, `colinhacks/zod`, or `jsoncpp`; no FastAPI/Express)** | `conflicts` | `sample_repos/shop-api` (FastAPI), `taskboard` (FastAPI), `inventory-service` (Express); `ingestion.py:67-68` detects `fastapi`; `sandbox/python.Dockerfile` pre-installs FastAPI/Uvicorn; `planner.py:32` defaults to `["app/main.py"]`; `ideation.txt` / `spec_writer.txt` / `test_writer.txt` assume HTTP routes & `TestClient(app)` | Configure `pallets/click` ingestion; strip FastAPI/HTTP assumptions from prompts, planner fallback, pytest flags, and Dockerfiles; archive/exclude non-compliant sample repos from submission runs. | 6.0 | **P0** |
| **Clean upstream release commit & full 40-char `base_commit`** | `conflicts` | `ingestion.py:80-89` runs `git rev-parse --short HEAD` (short SHA); `ingestion.py:138` runs `git clone --depth 1` | Clone full history (or targeted tag depth with tag checkout cleanly verified), record full 40-char `git rev-parse HEAD`, assert `git status --porcelain` is empty at `base_commit`. | 1.5 | **P0** |
| **New feature / behavior change ONLY (NO bug-fix tasks)** | `conflicts` | `backend/app/pipeline/taxonomy.py:21` defines `TaxonomyCategory("bug_fix", ...)` | Remove `bug_fix` from `FEATURE_TAXONOMY`, prompt categories, variation planner targets, and demo taxonomy datasets. | 1.0 | **P0** |
| **Generated feature must NOT already exist upstream** | `missing` | No upstream capability / AST / doc / flag check in `ideation.txt` or `orchestrator.py` | Add pre-spec & post-ideation check verifying proposed CLI options/flags/functions/behaviors do not already exist in analyzed repo symbols, AST, help text, or README/CHANGELOG. | 3.0 | **P0** |
| **5 distinct, substantively different tasks from one repo** | `partial` | `backend/app/variation/planner.py`, `dedup.py`, `variants.py` exist, built around FastAPI modules (`app/main.py`) | Generalize module extraction (`src/click/*.py`) + behavioral variation prompts so 5 generated Click tasks alter distinct modules/behaviors with low similarity. | 3.0 | **P0** |
| **Harbor framework `0.25.x` CLI & Python env** | `missing` | `harbor --version` -> `CommandNotFoundException`; `backend/requirements.txt` lacks `harbor` | Install `pip install "harbor==0.25.*"` in `.venv` & backend image; capture `harbor --version` & `harbor run --help` and verify CLI flags. | 1.0 | **P0** |
| **Harbor task folder structure (`instruction.md`, `task.toml`, `solution/`, `tests/`, `environment/`)** | `conflicts` | `backend/app/pipeline/packager.py` writes legacy layout (`task.json`, `requirements.md`, `repo_base/`, `reference_solution.patch`, `tests/`, `visible_tests/`, `traceability.json`) | Build `HarborExporter` producing exact `template/` structure: `instruction.md`, `task.toml` (with 40-char `base_commit`, repo, license), `environment/Dockerfile`, `solution/`, `tests/`. | 6.0 | **P0** |
| **SWE-bench test manifests (`fail_to_pass.json`, `pass_to_pass.json`) + `tests/test.sh` + reward output** | `conflicts` | Current validator uses pytest JUnit XML + `gates.py` (`--cov=app` hardcoded in `ingestion.py:169`, `quality_gates.py:409`); no `tests/test.sh`, `fail_to_pass.json`, `pass_to_pass.json`, or `/logs/verifier/reward.txt` | Implement `tests/test.sh` + JSON test nodeid manifests + exact Harbor reward calculation (`0.0` if any regression fails, `1.0` if all pass, fractional share otherwise, non-null guard). | 5.0 | **P0** |
| **Harbor `nop` (reward `0.0`) & `oracle` (reward `1.0`) validation matrix** | `missing` | `backend/app/validation/__main__.py` uses `DockerSandboxRunner` + custom `H1–H8` gates, not `harbor run` | Integrate `harbor run -p <task_dir> -a nop -k 1 -o <out_dir> --no-delete -y` (`0.0`) and `-a oracle` (`1.0`) as hard pass/fail validation gates. | 4.0 | **P0** |
| **`instruction.md` strict anti-leak (ONLY file agent sees)** | `partial` | `test_writer.txt` and `quality_gates.py` S5 anti-leak check exist, targeted at `requirements.md` | Map S5 anti-leak & prompt hygiene onto `instruction.md` and `environment/Dockerfile` (ensure `solution/` & new tests are absent from image/workspace). | 1.5 | **P1** |
| **No network / real creds in tests; no vulnerability/exploit tasks** | `partial` | `docker_runner.py` enforces `--network none`; prompts don't explicitly guard against exploit/credential generation | Add negative rules in `ideation.txt` / `test_writer.txt` and S5 checks banning network calls, secrets, and exploit-style tasks; verify inside `--network none` Docker. | 1.0 | **P1** |
| **Standardized Docker execution & Windows dev compatibility** | `conflicts` | `docker` CLI missing on host; `README.md` notes offline simulator fallback on Windows | Install & configure Docker Desktop (WSL2) so real containers execute locally without falling back to simulator; verify `environment/Dockerfile` builds cleanly offline. | 2.0 | **P0** |
| **Mutation testing & test integrity verification** | `done` (needs generalization) | `mutmut==3.2.2` in `requirements.txt`; `quality_gates.py` (`S1` mutation, `S2` coverage, `S6` wrong-solution rejection) | Verify `S1`–`S6` run cleanly against `src/click` without `--cov=app` assumptions. | 2.0 | **P1** |
| **Exports API & UI alignment (`/exports`, `/tasks`, `/generate`)** | `partial` | `backend/app/routers/exports.py` exports legacy ZIP/JSONL; Next.js UI renders `tasks/`, `runs/`, `analytics/` | Update ZIP exporter & UI Task Detail to display/download Harbor package layout + Harbor `nop`/`oracle` validation status. | 3.0 | **P1** |
| **Final deliverables (repo docs, 5 exported Harbor tasks, logs/evidence, tech writeup, demo video)** | `partial` | `evidence/EVIDENCE_PACK.md`, `README.md`, `docs/DEMO_SCRIPT.md`, `docs/ACCEPTANCE_REPORT.md` exist for legacy FastAPI version | Regenerate Evidence Pack, document all models/tools/manual fixes, update README/architecture/demo script, record walkthrough video before Dec 20. | 4.0 | **P1** |
| **Git hygiene, `.gitignore`, OneDrive relocation** | `conflicts` | No root `.git`; repo inside OneDrive; `.gitignore` omits `backend/tasks/` and `**/node_modules/` | Move to `C:\dev\TaskForge` (after confirmation), tighten `.gitignore`, commit baseline, branch `official-alignment`. | 0.5 | **P0** |

**Total Estimated Core Alignment Effort:** ~47.5 hours (~35 hours strictly P0 Harbor + `pallets/click` core; ~12.5 hours P1 UI/docs/evidence).

---

## 3. Reuse vs. Change vs. Remove Inventory

### A. REUSE As-Is (High Value, Architecture Fits)
- **LLM Client & Prompt Infrastructure (`backend/app/llm/client.py`, `providers.py`, `base.py`, `prompts.py`):** Provider abstraction, prompt-hash caching, budget caps, structured JSON schema parsing (`agent_schemas.py`).
- **Multi-Stage Agent & Repair Pipeline (`backend/app/pipeline/orchestrator.py`, `agents.py`):** Separation between Spec Writer, Test Writer (no solution leak), Reference Solver, and failure-aware repair loop (`repair.txt`).
- **Python AST Analyzer (`backend/app/pipeline/analyzer.py`):** Python AST module/symbol mapping fits `pallets/click` (`src/click/*.py`) cleanly once ingestion points at `src/`.
- **Variation & Dedup Engine (`backend/app/variation/dedup.py`, `metrics.py`, `variants.py`):** TF-IDF + AST structural fingerprint deduplication and diversity scoring (`coverage` planning concepts).
- **Quality Gates & Test Integrity (`backend/app/validation/quality_gates.py`, `scorer.py`, `parser.py`):** Mutation testing (`S1`), changed-line coverage (`S2`), clarity diagnosis (`S3`), anti-leak (`S5`), 3-wrong-solution rejection (`S6`), JUnit parser.
- **Sandbox Architecture & Async UI (`backend/app/sandbox/base.py`, `docker_runner.py`, `run_manager.py`, `frontend/src/`):** Non-root `--network none` runner, SSE run streaming, `DiffViewer`, `GatePills`, `HeatmapGrid`, `StageStepper`.

### B. CHANGE / ADAPT (Minimal Targeted Rewrites)
1. **`backend/app/pipeline/ingestion.py`:** Replace `git clone --depth 1` and `git rev-parse --short HEAD` with clean release tag / full 40-char SHA checkout; detect Python package source dir (e.g. `src/click` or `pyproject.toml`) rather than assuming `fastapi` + `--cov=app`.
2. **`backend/app/pipeline/taxonomy.py` & `backend/app/variation/planner.py`:** Delete `bug_fix`; align categories with CLI/library feature evolution; replace `["app/main.py"]` fallback with repository module paths.
3. **`backend/app/llm/prompt_templates/*.txt`:** Rewrite `ideation.txt`, `spec_writer.txt`, `test_writer.txt` (and check `reference_solver.txt`, `variant.txt`, `wrong_solutions.txt`, `repair.txt`) to generate library/CLI specs & `pytest` (`CliRunner`) tests rather than HTTP routes + `TestClient(app)`; add upstream feature-existence check.
4. **`backend/app/pipeline/packager.py`, `services/exporter.py`, `routers/exports.py`:** Emit Harbor 0.25.x layout (`instruction.md`, `task.toml`, `environment/Dockerfile`, `solution/`, `tests/test.sh`, `tests/fail_to_pass.json`, `tests/pass_to_pass.json`).
5. **`backend/app/validation/gates.py`, `quality_gates.py`, `validator.py`:** Remove `--cov=app` hardcoding; add official `harbor run` `nop` (`reward == 0.0`) & `oracle` (`reward == 1.0`) runner gate + fractional/null reward validation.
6. **`sandbox/python.Dockerfile`, `backend/requirements.txt`, `start.ps1`, `.gitignore`:** Add `harbor==0.25.*`, remove FastAPI dependencies from task sandbox templates, cover `backend/tasks/` + Harbor outputs in `.gitignore`.
7. **`backend/app/services/demo_loader.py`, `evidence/`, `README.md`, `docs/`:** Replace FastAPI demo fixtures with verified `pallets/click` Harbor outputs and updated technical documentation.

### C. REMOVE / DEPRECATE (Flagged for User Approval)
- **Remove from code:** `bug_fix` category in `backend/app/pipeline/taxonomy.py`.
- **Deprecate / exclude from hackathon submission (do NOT delete without asking):** `sample_repos/shop-api`, `sample_repos/taskboard`, `sample_repos/inventory-service`, `tasks/shop-discount-golden/`, legacy FastAPI `task.json`-only exporter contracts, and FastAPI seed data in `demo_loader.py`.

---

## 4. `template/` Folder & `harbor` CLI Check

### Observed Results
- **`template/` folder:** Does **NOT** exist in `C:\Users\adity\OneDrive\Desktop\TaskForge` (`Test-Path template` -> `False`).
- **`docs/OFFICIAL_SPEC.md`:** Does **NOT** exist on disk.
- **`harbor --version`:** Failed with `CommandNotFoundException: The term 'harbor' is not recognized...` (`backend\.venv\Scripts\harbor.exe` -> `False`).

### What Could Not Be Verified (Must Reconcile Once Provided)
Because neither `template/` nor `harbor==0.25.*` exists locally yet, **all template-level and CLI-level details remain unverified**, including:
1. Exact keys, sections, and metadata schema inside `template/task.toml` (e.g., `base_commit`, repo URL, license, timeouts, verifier config).
2. Exact filename and contract inside `template/solution/` (e.g., `solve.sh` vs patch invocation).
3. Exact contents of `template/tests/test.sh` (how pytest runs, how `fail_to_pass.json` / `pass_to_pass.json` are evaluated, where `/logs/verifier/reward.txt` or JSON reward files are written, and exit codes).
4. Exact base OS / Python installation inside `template/environment/Dockerfile`.
5. Exact `harbor run` flags/output in `harbor==0.25.*` (`harbor --version`, `harbor run --help`) vs the user's summary (`harbor run -p <task_dir> -a nop -k 1 -o <out_dir> --no-delete -y`).

> **Rule for Phase B:** As soon as `docs/OFFICIAL_SPEC.md` + `template/` are dropped into the repo and `pip install "harbor==0.25.*"` is run, inspecting `template/` and running `harbor run --help` is Step 1 before modifying `packager.py` or `gates.py` (**template and CLI strictly override any assumption**).

---

## 5. Minimal Risk-Ordered Alignment Plan & Schedule (Dec 2 → Dec 20)

### Risk-Ordered Execution Strategy
1. **Risk 1 — Environment & Official Schema Blindness (Day 1–2):** Without moving off OneDrive, installing Docker + `harbor==0.25.*`, and inspecting `template/` + `docs/OFFICIAL_SPEC.md`, every Harbor task risks format rejection. Fix environment, git branch `official-alignment`, and schema verification first.
2. **Risk 2 — Harbor `nop`/`oracle` Format Mismatch (Day 3–6):** Judges grade automatically via `harbor run ... -a nop` (`0.0`) and `-a oracle` (`1.0`). Build `HarborExporter` + `test.sh` + `environment/Dockerfile` + Harbor validator early using 1 minimal end-to-end Click task before scaling to 5.
3. **Risk 3 — Target Repo / Prompt / Upstream-Existence Drift (Day 6–9):** Rewrite ingestion (full commit hash, clean tree, `src/click`), strip `bug_fix`, convert HTTP/FastAPI prompts to Python library/CLI prompts, add upstream duplication checks.
4. **Risk 4 — Multi-Task Generation & Quality Matrix (Day 10–14):** Generate and lock 5 substantively distinct Click tasks passing Harbor `nop`/`oracle`, `fail_to_pass.json`/`pass_to_pass.json`, `mutmut` / wrong-solution tests, and TF-IDF/AST distinctness.
5. **Risk 5 — Dashboard Alignment, Docs, Technical Explanation & Demo (Day 15–18):** Wire UI/Exports/Evidence Pack, test clean-machine Docker run, record demo video cleanly before Dec 20.

### Day-by-Day Schedule (Dec 2 – Dec 20, 2026)

| Dates | Focus | Concrete Deliverable / Exit Check |
| --- | --- | --- |
| **Dec 2–3** | **Env, Git, Official Docs & Template** | Confirm move to `C:\dev\TaskForge`; tighten `.gitignore`; `git init` baseline commit + branch `official-alignment`; add `docs/OFFICIAL_SPEC.md` & `template/`; install Docker Desktop + `harbor==0.25.*`; record `harbor --version` & `harbor run --help`. |
| **Dec 4–5** | **Repo Pinning & Ingestion Fix** | Clone `pallets/click`, benchmark top candidate tags, select pinned 40-char `base_commit`; update `ingestion.py` (full SHA, clean worktree, `src/<pkg>` discovery, no `--cov=app`). |
| **Dec 6–8** | **Harbor 0.25 Exporter & Validator** | Implement `instruction.md`, `task.toml`, `environment/Dockerfile`, `solution/`, `tests/test.sh`, `fail_to_pass.json`, `pass_to_pass.json`, and `harbor run` `nop`/`oracle` validation wrapper; prove 1 synthetic Click task passes `nop=0.0` & `oracle=1.0`. |
| **Dec 9–11** | **Prompt Rewrite & Anti-Leak/Upstream Guard** | Remove `bug_fix`; convert `ideation.txt`, `spec_writer.txt`, `test_writer.txt`, `repair.txt` from HTTP/FastAPI to Click CLI/Python APIs (`CliRunner`); add upstream existence check & planner module discovery. |
| **Dec 12–14** | **Run Automated Factory for 5 Click Tasks** | Generate 5 distinct features from `pallets/click`; verify all 5 against `harbor run` `nop` (`0.0`) & `oracle` (`1.0`), `S1` mutation, `S5` anti-leak, `S6` wrong-solution rejection, and dedup diversity scores. |
| **Dec 15–16** | **API / UI / Exporter Polish** | Update `/exports`, Task Detail Harbor gate view, and `demo_loader.py` (using Click Harbor tasks); fix/extend pytest unit suite (`backend/tests/`). |
| **Dec 17–18** | **Evidence, Clean-Machine Test & Video** | Run clean Docker reproduction from scratch; compile `evidence/EVIDENCE_PACK.md` (logs, failure cases, manual fixes, full model/tool disclosures), finalize `README.md`, record walkthrough video. |
| **Dec 19–20** | **Freeze & Live Rehearsal** | Dry-run live Dec 20 presentation & backup exports; zero risky code changes after Dec 18 night. |

### Cut List (If Time Runs Out)
Cut strictly in this order **without compromising Harbor compliance**:
1. **Cut Multi-Repo (`zod`, `jsoncpp`, Express) support** — Official Spec requires ONE allowed repo (`pallets/click`).
2. **Cut Solver Arena leaderboard UI polish & `variant.txt` cross-repo scripts** — nice-to-have evaluation extras, not core factory compliance.
3. **Cut Next.js dashboard updates first if pipeline stalls** — keep CLI (`python -m app.pipeline generate` + Harbor exporter/validator) rock-solid, since judges run containerized CLI & `harbor run`.
4. **Cut automated UI re-validation SSE enhancements** — static import/download of Harbor outputs + CLI logs satisfy evidence requirements.

---

## 6. Target Repository & Release Tag Recommendation

### Verdict: Confirm `pallets/click` (Strongest Fit)

| Criterion | `pallets/click` (Python / pytest) — **RECOMMENDED** | `colinhacks/zod` (TS / vitest / pnpm) | `open-source-parsers/jsoncpp` (C++ / CMake / ctest) |
| --- | --- | --- | --- |
| **Fit with Existing Pipeline** | **High:** `backend/app/pipeline/analyzer.py` already parses Python AST; `validation/` already parses `pytest` JUnit XML + `pytest-cov` + `mutmut`. | **Medium-Low:** Current JS/TS support uses Jest/Express/npm, not `pnpm` monorepo workspaces or `vitest`; no JS/TS `mutmut` equivalent integrated cleanly. | **Low:** No C++ AST analyzer, no CMake build orchestration, and no CTest output parser in TaskForge. |
| **Build & Dependency Simplicity** | `flit_core` build backend (`pyproject.toml`), **zero runtime dependencies**, pure Python, trivial offline Docker container caching. | `pnpm` workspace setup + TypeScript compilation step; Vitest runs test suite **twice** (interpreted + `z.compile()` AOT mode), adding build/test complexity. | Requires `g++`/`clang`, `cmake`, native binary compilation per edit (`Debug`/`Release` tradeoffs). |
| **Test Suite Scale (Web-Verified)** | `testpaths = ["tests"]`, `addopts = "-m 'not stress'"`; **2,000+ deterministic tests** covering commands, options, arguments, types, isolation, and `CliRunner`. | Thousands of assertions across types + runtime (multiplied x2 by JIT/AOT pass). | Native C++ test executables wired via CMake `add_test()` + `ctest`. |

### Candidate Release Tags for `pallets/click` (Verified via `git ls-remote --tags https://github.com/pallets/click.git`)

Do not lock the final commit until local build + test runtime are benchmarked, and verify how recent a tag `docs/OFFICIAL_SPEC.md` expects:

| Release Tag | Release Date | Tag Object SHA | Full 40-Char `base_commit` (Peeled Commit) | Notes |
| --- | --- | --- | --- | --- |
| **`8.5.1`** | 2026-11-06 | `57292a92a56908efe3fd1e5bfaaea4a658181aa8` | `cf19179e8e2fd54c601378cec9e0d21bb12b6fb1` | Latest stable release; ideal if "recent stable commit" favors current upstream APIs (`pyproject.toml` / `pytest` defaults). |
| **`8.2.1`** | 2025-05-20 | `d44436997f26cb2890ff3c094352540473c69777` | `fd183b2ced1cb5857784fe7fb22f4982f671f098` | Mature, widely tested 8.2 patch release; zero new 8.3–8.5 churn while keeping modern typing/pyproject layout. |
| **`8.1.8`** | 2024-12-21 | `d4ecb8a89a52ad3faacf3f1c65065d08c1d11c14` | `934813e4d421071a1b3db3973c02fe2721359a6e` | Final 8.1 maintenance release; maximum ecosystem familiarity, though older than 8.2+/8.5. |

*(Also observed from upstream remote tags: `8.3.3` peeled commit `c06d2d0a6aee6bcc50bd8257be2a4a592f4e75d0`, tag `b062b89369721a56e8766677d33f7944c404ade3`.)*

### How to Verify Candidate Tags Locally (Run Inside `C:\dev\` Docker/Sandbox Setup)
```powershell
git clone https://github.com/pallets/click.git C:\dev\click-bench
cd C:\dev\click-bench
git checkout 8.5.1
git rev-parse HEAD            # Must match cf19179e8e2fd54c601378cec9e0d21bb12b6fb1 (40 chars)
git status --porcelain        # Must be empty
pip install -e . pytest
pytest -q --durations=10      # Record exact baseline test count, pass status, and wall-clock time
```
Repeat cleanly for `8.2.1` (`fd183b2ced1cb5857784fe7fb22f4982f671f098`) and `8.1.8` (`934813e4d421071a1b3db3973c02fe2721359a6e`), and measure `docker build` + container `pytest` runtime inside the candidate `environment/Dockerfile` before choosing the single `base_commit`.
