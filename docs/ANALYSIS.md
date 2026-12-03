# TaskForge — Deep PRD Analysis

Source of truth: [TaskForge – PRD (Innodata AI Hackathon Coding Task Factory).md](../TaskForge%20%E2%80%93%20PRD%20(Innodata%20AI%20Hackathon%20Coding%20Task%20Factory).md)  
Note: `TASKS.md` was referenced in the warm-up prompt but is not present in the workspace as of 2026-12-02.

---

## a. Product Summary (10 lines max)

TaskForge is an automated coding-benchmark factory and evaluation dashboard built for the Innodata AI Hackathon (Coding Task Factory track). Given any small-to-medium code repository (GitHub URL, ZIP, or bundled sample), it analyzes the codebase structure and generates batches of self-contained feature-development tasks (`requirements.md`, `reference_solution.patch`, hidden `tests/`, and a reproducible `run.sh`). Instead of naive "LLM writes task + test" generation, TaskForge runs a manufacturing-style pipeline with 8 deterministic hard validation gates inside isolated `--network none` Docker containers (including fail-to-pass, 5-run flakiness checks, spec-test traceability, and an automatic 2-retry repair loop) plus 6 quality soft gates (mutation score, line coverage, wrong-solution tests, anti-leak, clarity, and solvability calibration). A coverage-driven Variation Engine uses seeds, an 11-category taxonomy, and embedding + structural deduplication to guarantee measurable diversity and repeatability. The Next.js dashboard provides live streaming pipeline progress, gate inspection, a Solver Arena for comparing AI models, and a one-click Evidence Pack for judges.

---

## b. Judging Criteria Mapping

| Criterion | Weight | PRD Features That Earn These Points |
| --- | --- | --- |
| **Working Implementation** | 25% | • `docker-compose` + `make demo` zero-manual-step launch (Sec 5.2, 16)<br>• End-to-end automated pipeline: Repo Ingestion -> Analyzer -> Ideation -> Spec -> Solver -> Test Writer -> Sandbox Validator -> Scorer -> Exporter (Sec 5.1)<br>• Three sample repos (`shop-api`, `taskboard`, `inventory-service`) with <10s test suites (Sec 11)<br>• Live Run dashboard screen with SSE/WebSocket streaming logs and stage stepper (FR-7, Sec 10.1 Screen 4)<br>• Automatic repair loop (max 2 retries) with visible retry badges and attempt history (FR-8, Sec 7)<br>• One-click Re-validate (FR-14) and executable `run.sh` per task package (Sec 4) |
| **Accuracy & Validation** | 25% | • 8 Hard Gates (H1 baseline health, H2 fail-to-pass without import errors, H3 reference passes, H4 no regression, H5 N=5 determinism/flakiness, H6 Docker `--network none` + fixed seed/tz/clock isolation, H7 spec-test traceability matrix, H8 clean patch apply) (Sec 7)<br>• 6 Soft Gates (S1 `mutmut` mutation score >=70%, S2 >=90% diff coverage, S3 independent LLM clarity/ambiguity check, S4 baseline solver pass@k calibration, S5 anti-leak check, S6 3 deliberately wrong implementations rejected by tests) (Sec 7)<br>• Role separation: Test Writer never sees reference patch; Spec Writer never sees tests (Sec 13)<br>• Interface pinning in `requirements.md` so hidden tests bind to exact signatures/routes (Sec 13)<br>• Rejection funnel & validation metrics on Overview/Analytics screens (FR-21, FR-23) |
| **Meaningful Variation** | 20% | • 11-category feature taxonomy + computed 1–5 difficulty rubric + 7 variation axes (Sec 6)<br>• Coverage-driven Variation Engine selecting least-covered `(category, module, difficulty)` cell (Sec 8.2)<br>• Duplicate detection via requirement embeddings + AST/file structural patch fingerprint (Sec 8.3)<br>• Variant mutation from a single base idea (Sec 8.4)<br>• Seeded repeatability (same seed -> identical spec + gate results; 5 seeds -> 5 distinct tasks + diversity score) (Sec 8.1, 8.6, FR-24)<br>• Variation heatmap & similarity matrix in Analytics UI (FR-22, Sec 10.1 Screen 8) |
| **Originality & Engineering** | 15% | • "Manufacturing line with QC" paradigm + wrong-solution gate (S6) + mutation testing (S1) (Sec 1, 7)<br>• Compact AST/tree-sitter Repo Map grounding + provider-agnostic `LLMClient` with prompt-hash caching, Pydantic structured outputs, and cost/token tracking (Sec 5.2, 12, 13)<br>• Solver Arena & multi-model leaderboard (`pass@1` by category/difficulty) turning TaskForge into an evaluation harness (FR-18, FR-19)<br>• Clean architecture with Python state machine, strict Docker sandbox security, and self-tests for validator/variation/exporter (Sec 5.2, 12) |
| **Practical Impact & Clarity** | 15% | • Benchmark-ready task packages (`tasks/<id>/`), ZIP export, and SWE-bench-style JSONL export (Sec 4, FR-25, FR-26)<br>• Auto-generated 10-section **Evidence Pack** report for judges/AI labs (Sec 14, FR-27)<br>• Linear/Vercel-inspired developer UI with Monaco diff viewer, gate pills, empty/loading/error states, and labeled Demo Mode ("Load demo data") (Sec 10)<br>• Clear README mapping features to judging criteria + 3-minute demo video backup (Sec 16, 18) |

---

## c. Critical Path vs. Optional Features

### Critical Path (Minimum Viable Winning Demo — Must Work End-to-End)
1. **M0 Skeleton**: Monorepo (`/backend`, `/frontend`, `/sample_repos`, `/tasks`), SQLite/SQLModel DB, provider-agnostic `LLMClient` (with JSON schema validation, retries, prompt-hash cache, cost logging), `.env` config, `docker-compose` / `make demo`.
2. **M1 Sandbox Validator**: Docker runner (`python:3.11-slim`, `--network none`, CPU/RAM/timeout limits), Hard Gates **H1–H8**, reproducible `run.sh`, JSON `validation_report.json` — verified first with a hand-written task.
3. **M2 Core Pipeline**: `shop-api` sample repo (~1,500 LOC FastAPI with <10s pytest suite + deliberate imperfections), Python `ast` Repo Map analyzer, Ideation Engine, Spec Writer (with interface pinning), Reference Solver Agent, Spec-only Test Writer, 2-retry Failure-Aware Repair Loop.
4. **M3 Dashboard v1**: Overview (4 KPIs + recent runs), Generate wizard, Live Run view (task stepper + SSE/WS streaming logs + Repairing badge), Task Library table/filters, Task Detail (8 clickable gate pills, Markdown spec, Monaco diff, hidden tests, traceability, history, Re-validate button).
5. **M4 Variation & Repeatability**: Seeded generation + prompt cache, 11-category taxonomy, computed 1–5 difficulty, coverage planner matrix, duplicate detection (text/embedding + patch fingerprint), Analytics heatmap + similarity matrix + repeatability comparison.
6. **M5 Quality Evidence**: S1 mutation score (`mutmut` on changed lines), S2 changed-line coverage (`pytest-cov`), S5 anti-leak check, S6 wrong-solution test (3 bad patches rejected), H5 N=5 flakiness runs, H7 traceability matrix.
7. **M8 Exports & Demo Safety Net**: Single/batch ZIP export, SWE-bench-style JSONL export, auto-generated 10-section Evidence Pack (Markdown), pre-computed "Load demo data" button (15+ tasks).

### Optional / Deferrable (P1/P2 — Cut in Order if Time Runs Short)
1. **JS/TS support & `inventory-service` repo** (M6 secondary language: `node:20-slim`, tree-sitter JS/TS, Jest + Stryker) — *Cut 1st if behind schedule; use 2nd Python repo (`taskboard`) instead.*
2. **Solver Arena & Leaderboard** (M7: FR-18, FR-19, S4 calibration, FR-20 paste diff) — *High impact for Innodata story, keep if Day 3 finishes on time; cut 2nd.*
3. **PDF Evidence Pack export** (FR-27 PDF rendering) — *Keep Markdown export; cut PDF generation 3rd.*
4. **Light Theme** (FR-30) — *Default dark theme only; cut light theme 4th.*
5. **P1/P2 UX Extras**: Interactive repo map graph (FR-4), folder inclusion picker (FR-5), cancel/resume run (FR-9), "Surprise me" mode (FR-11), manual spec edit + re-run (FR-16), task review status workflow (FR-17), rejection funnel chart (FR-23), Framer Motion micro-polish & Cmd+K palette (M9).

---

## d. Technical Risks & Mitigations

| Risk Area | Specific Failure Mode | Concrete Mitigation |
| --- | --- | --- |
| **Sandbox & Environment** | Docker Desktop not installed/running on Windows; slow container cold starts or `pip install` inside `--network none` sandbox; Windows line endings (`CRLF`) breaking `run.sh` or `git apply`. | 1. Pre-bake all sample-repo dependencies into base Docker images (`taskforge-py-base:3.11`, `taskforge-node-base:20`) during setup.<br>2. Mount repo read-only or copy into `/workspace` inside container; normalize `LF` line endings on patches and `run.sh`.<br>3. Enforce strict `--network none --cpus=1 --memory=512m --user nobody` and hard per-stage timeouts (e.g., 60s per pytest run, 180s for `mutmut`). |
| **Flaky or Weak Tests** | Generated tests use wall-clock `datetime.now()`, random UUIDs, dict ordering, or fail on base repo due to syntax/`ImportError` (false H2 pass); or tests mirror bugs/pass trivial implementations. | 1. H2 explicitly checks exit code & parses stderr to reject `ImportError`/`SyntaxError`/`ModuleNotFoundError` as invalid tests.<br>2. H5 runs full test suite N=5 times with fixed `PYTHONHASHSEED`, fixed timezone (`UTC`), and freezegun/seed injection.<br>3. S6 generates 3 deliberately flawed patches and requires tests to fail all 3; S1 runs `mutmut` scoped only to modified files/lines for speed. |
| **LLM Unreliability** | Invalid JSON outputs, hallucinated file paths/functions, Test Writer leaking implementation assumptions, Reference Solver unable to fix errors within 2 retries. | 1. Wrap every LLM call in `LLMClient` using strict JSON Schema / Pydantic validation with automatic retry on parse error.<br>2. Feed compact Repo Map + exact file contents (grounding) and enforce interface pinning in Spec Writer.<br>3. Strict role isolation (Test Writer sees only `requirements.md` + `repo_base`, never `reference_solution.patch`).<br>4. Feed exact pytest/git diff error logs into the 2-retry repair prompt. |
| **API Limits, Latency & Cost** | Rate limits (429), slow model responses (>6 min/task), or API outage during the live finale demo; runaway token spend on 20-task batches. | 1. SQLite prompt-hash response cache (also guarantees same-seed determinism).<br>2. Per-run hard budget cap + configurable concurrency (2–3 tasks in parallel).<br>3. Pre-generate 15+ real validated tasks for "Load demo data" mode + record a 3-minute backup demo video. |
| **Time Crunch (4 Days)** | Trying to build all 9 UI screens, 3 repos, JS/TS Stryker mutation testing, and Arena before core pipeline works reliably. | 1. Strict milestone gating: verify M1 with a hand-written task before M2; verify M2 on `shop-api` before M3.<br>2. Scope `mutmut` to changed lines only (fast, <30s) rather than whole repo.<br>3. Freeze features 6 hours before deadline for bug fixes, Evidence Pack generation, and demo video recording. |

---

## e. Ambiguities, Contradictions & Proposed Decisions

1. **Missing `TASKS.md` and `.env.example` in workspace**: The warm-up prompt references `TASKS.md` (Tasks 1–14) and `.env.example`, neither of which exists in the repository yet.  
   *Proposed Decision*: Treat PRD Section 15 (M0–M9) as the canonical milestone order, map a proposed 14-task plan to M0–M9 in `docs/IMPLEMENTATION_PLAN.md`, and reconcile if `TASKS.md` is provided later.
2. **Task `status` enum mismatch**: Section 4 defines `status` as `(draft, validated, rejected, published)`, whereas Section 9.3 FR-17 adds `needs review` and Section 10 adds `Running` as a status chip.  
   *Proposed Decision*: Separate **execution state** (`pending | running | repairing | completed | failed`) on `PipelineTaskRun` from **library curation status** (`draft | validated | rejected | needs_review | published`) on `Task`.
3. **Seeded determinism vs. Coverage-driven planner**: Section 8.1 says "the same seed gives the same task spec", while Section 8.2 says the Variation Engine "picks the least-covered cell next" from the current library state. If the library changes between two runs of Seed A, the least-covered cell would change!  
   *Proposed Decision*: Support an explicit **Isolated Seed Mode** (or compute category/module deterministically from `(seed, repo_map_hash, task_index)` when `category/module` is unspecified in repeatability mode, vs. `planner="coverage"` when running batch diversity mode). Document this clearly so the same-seed repeatability proof is 100% deterministic regardless of library size.
4. **H7 Spec-Test Traceability ("no test checks behavior not in spec") & S5 Anti-leak**: Fully proving no extra behavior is tested is tricky statically.  
   *Proposed Decision*: Have Test Writer emit a structured `traceability_map` (`criterion_id -> [test_nodeid]`), require 100% coverage of AC IDs and reject any test function lacking a valid `criterion_id` tag/mapping; verify via AST + LLM judge. For S5 Anti-leak, combine programmatic n-gram / AST-identifier overlap check against `reference_solution.patch` and `tests/` plus an LLM check.
5. **Diff/Patch application vs. `repo_base/` snapshot storage**: Section 4 shows `repo_base/` inside every `tasks/<task_id>/` folder. Copying the entire repo per task wastes disk; git worktrees/commits are cleaner.  
   *Proposed Decision*: Store `base_commit` + repo archive reference in DB, and materialize `repo_base/` as a clean git archive/checkout (excluding `.git` or shallow clone) when exporting a self-contained task folder/ZIP so `run.sh` works standalone anywhere.
6. **Embedding model for Duplicate Detection (Sec 8.3)**: PRD mentions "Compute embeddings of the requirements" without specifying an embedding model/provider (some organizer LLM APIs only expose chat completions).  
   *Proposed Decision*: Primary: call provider embedding endpoint if configured; Fallback (default zero-dependency): TF-IDF cosine similarity + normalized token/n-gram Jaccard combined with structural patch fingerprint (files touched + AST node diff).
7. **Mutation testing in JS/TS (`Stryker`)**: Section 5.2 says "jest plus Stryker for JS if time allows". Stryker setup on dynamic patches can easily eat half a day.  
   *Proposed Decision*: Implement `mutmut` (scoped to changed lines) for Python in M5 (P0); mark JS/TS + `inventory-service` as P1 (M6) and use Jest + wrong-solution gate (S6) for JS instead of Stryker unless ahead of schedule.
8. **S3/S4/S6 LLM-cost explosion per task**: Running S3 (independent solver), S4 (2 baseline solvers x k attempts), and S6 (3 wrong solutions) on every task could require 10+ agent loops per task and blow past the 3–6 min latency target.  
   *Proposed Decision*: Make S6 (3 single-shot wrong implementations, very cheap) part of M5 P0; defer S4 multi-model `pass@k` calibration to M7 (Arena) and run S3 as a single-shot spec-ambiguity judge/probe so each task completes in ~2–4 minutes.

---

## f. 4-Day Realistic Schedule (Deadline: 6 Dec 2026)

Current date: **2 Dec 2026**. Total window: **4 days (Dec 2 – Dec 6)**.

| Day | Date | Focus & Milestones | Exit Criteria (Must Pass Before Moving On) |
| --- | --- | --- | --- |
| **Day 1** | **2 Dec** | **Environment + M0 (Skeleton) + M1 (Sandbox Validator)**<br>• Install Python 3.11 & Docker Desktop; pull base images.<br>• Build monorepo, SQLite/SQLModel schema, `LLMClient` adapter, `.env` config, `shop-api` sample repo.<br>• Build Docker sandbox runner + Gates H1–H8 + `run.sh` + hand-written golden task test. | Hand-written `shop-api` discount task passes H1–H8 inside `--network none` Docker; `pytest` unit tests for validator pass. |
| **Day 2** | **3 Dec** | **M2 (Core Pipeline) + M3 (Dashboard v1)**<br>• Build Python `ast` Repo Map analyzer, Ideation, Spec Writer, Reference Solver, Test Writer, 2-retry repair loop, SSE streaming.<br>• Build Next.js UI shell + Overview, Repositories, Generate Wizard, Live Run screen, Task Library, Task Detail (gate pills + Monaco diff). | Clicking "Generate" on `shop-api` produces at least 1–3 real validated tasks end-to-end with live logs visible in UI. |
| **Day 3** | **4 Dec** | **M4 (Variation) + M5 (Quality Evidence) + M8 (Exports)**<br>• Coverage planner matrix, embeddings/TF-IDF + AST structural dedup, variant generator, repeatability check.<br>• `mutmut` changed-line mutation score (S1), coverage (S2), anti-leak (S5), 3 wrong-solution gate (S6), N=5 flakiness (H5).<br>• ZIP, JSONL, 10-section Evidence Pack Markdown, Demo Data loader (15+ cached tasks).<br>• Start M6 (`taskboard` second Python repo). | Batch of 5+ `shop-api` tasks (>=80% validated, mean mutation >=70%, >=6 categories, 0% flaky); same-seed repeatability verified; Evidence Pack downloads. |
| **Day 4** | **5–6 Dec** | **M6/M7 (Time-Boxed) + M9 (Polish, Video & Freeze)**<br>• Morning: Finish `taskboard` runs. If ahead of schedule, add Solver Arena (M7) and/or `inventory-service` (M6).<br>• Afternoon/Final 6h: **Feature freeze**. Run full E2E rehearsal, pre-populate Demo Mode data, record 3-minute backup video, finalize `README.md` & `make demo`. | Clean `make demo` run on fresh check; 3-min demo video recorded; zero P0 bugs. |

### Strict Cut List (If Time Runs Out)
Cut strictly in this order:
1. `inventory-service` (Node/TS + Jest/Stryker) — keep `shop-api` + `taskboard` (two Python domains).
2. Solver Arena & Leaderboard (M7) — keep generation + validation + variation + Evidence Pack.
3. PDF Evidence Pack rendering — keep auto-generated Markdown Evidence Pack.
4. Light Theme toggle — ship polished Dark Mode only.
5. P1/P2 UI niceties (repo graph canvas, Cmd+K palette, inline spec editing, Framer Motion extras).

**NEVER CUT:**
- All 8 Hard Validation Gates (H1–H8) + S1/S2/S6 quality proof inside Docker `--network none`.
- Variation proof (taxonomy coverage heatmap, similarity check, same-seed repeatability experiment).
- Live end-to-end demo path (`make demo` -> Generate -> Live Run -> Task Detail -> Evidence Pack) + backup demo data & video.
