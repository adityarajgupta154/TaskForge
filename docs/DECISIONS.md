# TaskForge — Architectural & Setup Decisions

Date: 2026-12-02  
Status: Task 0 plan and default decisions approved by user

---

## 1. Skill & Tooling Provenance (Phase B Audit)

| Tool / Skill | Requested Source | Local Status & Version | Audit Notes |
| --- | --- | --- | --- |
| **grill-me / grilling** | `justomat/skills` (`npx skills add`) | Already installed globally at `~/.gemini/config/skills/grill-me/` and `~/.gemini/config/skills/grilling/` | Pure Markdown prompt files (`SKILL.md`, `agents/openai.yaml`). No hooks, scripts, network calls, or env/secret reads. Note: `justomat/skills` has no public GitHub match (likely `mattpocock/skills`). |
| **ponytail** | `DietrichGebert/ponytail` | Already installed globally at `~/.gemini/config/skills/ponytail*` (`ponytail`, `ponytail-review`, `ponytail-debt`, `ponytail-audit`, `ponytail-gain`, `ponytail-help`) | Pure Markdown `SKILL.md` files. No hooks, scripts, network calls, or env/secret reads. Rule override enforced: PRD requirements (gates, tests, UI specs) always win over minimalism. |
| **Graphify** | `uvx reposeed graphify extract . --code-only` | **Not installed** | Public `okkur/reposeed` does not provide `graphify`; the public tool is `Graphify-Labs/graphify` (`graphifyy` on PyPI, tree-sitter local AST). Blocked on missing Python 3.11 / `uv` and user confirmation. |

---

## 2. Initial Technical Decisions (Phase A)

- **DEC-001 — Separate Execution State from Curation Status:** Task pipeline state (`running`, `repairing`, `completed`, `failed`) lives separately from library curation status (`draft`, `validated`, `rejected`, `needs_review`, `published`) to resolve the PRD Section 4 vs. Section 9.3/10 enum mismatch.
- **DEC-002 — Deterministic Seed Mode vs. Coverage Mode:** Same-seed repeatability experiments hash `(seed, repo_map_hash, task_index)` directly when testing repeatability so library growth does not alter which cell a seed picks; batch generation uses the least-covered `(category, module, difficulty)` cell deterministically ordered by `(coverage_count, seed_hash)`.
- **DEC-003 — Provider-Agnostic `LLMClient` + Prompt-Hash SQLite Cache:** All LLM calls route through one adapter supporting OpenAI-compatible / Gemini / Anthropic endpoints via `.env` config, enforcing Pydantic JSON schemas, retries, token/cost logging, and prompt-hash caching.
- **DEC-004 — Zero-Dependency Embedding Fallback for Deduplication:** Combine normalized TF-IDF cosine similarity on requirements with AST/file structural patch fingerprinting by default, optionally upgrading to API embeddings if the configured provider exposes an embeddings endpoint.
- **DEC-005 — Scoped Mutation Testing (`mutmut`) for Speed:** Run `mutmut` only against files/lines touched by `reference_solution.patch` inside `--network none` Docker so S1 completes within ~30–60s per task instead of mutating the whole repo.
- **DEC-006 — JS/TS Support & Arena Sequenced After Core Python M0–M5/M8:** Python (`shop-api` + `taskboard`) is the P0 critical path; `inventory-service` (Node/TS + Jest) and Solver Arena (M7) follow only once M0–M5 and M8 pass end-to-end.

---

## 3. Approved Defaults (Post-Task 0 Approval)

- **DEC-007 — Multi-Provider `LLMClient` Defaults:** Support OpenAI-compatible, Gemini, and Anthropic endpoints via `.env`, defaulting to Gemini (`gemini-2.5-flash` / `gemini-2.5-pro`) or OpenAI (`gpt-4o-mini` / `gpt-4o`), swappable via env config.
- **DEC-008 — Task Breakdown Source:** Proceed with the 14-task sequence in `docs/IMPLEMENTATION_PLAN.md` mapped to PRD Milestones M0–M9 until/unless a separate `TASKS.md` is supplied.
- **DEC-009 — Scope Priority:** Lock Python P0 (`shop-api`, `taskboard`, H1–H8 & S1/S2/S5/S6 gates, Variation Engine, Evidence Pack) before Day 4 P1 additions (Solver Arena, `inventory-service` JS/TS).
- **DEC-010 — Local Runtime Setup:** Install Python 3.11 + project `.venv` via `winget`/`pip` during Task 1; Docker Desktop required on Windows before Task 4 sandbox execution.
- **DEC-011 — Demo Mode & Delivery:** Target local `docker compose up` / `make demo` backed by pre-computed Demo Mode and a 3-minute recorded demo video.

---

## 4. Task 1 Implementation Notes

- **DEC-012 — `httpx`-Based `LLMClient` Providers:** Implemented `OpenAIProvider`, `GeminiProvider`, and `FakeLLMClient` behind `BaseLLMProvider` using `httpx` directly instead of heavy vendor SDKs so swapping providers or custom organizer endpoints requires only env config.
- **DEC-013 — Normalized DB Models (`Task 1`):** Adopted exact Task 1 model names (`Repo`, `Run`, `Task`, `GateResult`, `Attempt`, `LLMCall`, plus `LLMCache`) so per-gate verdicts and prompt-hash caches are queryable in SQLite.

---

## 5. Task 2 Implementation Notes

- **DEC-014 — `shop-api` Deterministic Store & Seeded Imperfections:** Built `shop-api` with a resettable in-memory store (`reset_store()`) and sequential IDs so pytest runs in <1s deterministically, while embedding 3 realistic imperfections documented only in `sample_repos/shop-api/docs/KNOWN_ISSUES.md` (hidden from the TaskForge analyzer).

---

## 6. Task 3 Implementation Notes

- **DEC-015 — `docker create` + `docker cp` + `/tmp/work` Isolation:** `DockerSandboxRunner` stages files with `docker create --network none ...` + `docker cp` and copies `/workspace` to `/tmp/work` as UID `10001`, preventing host workspace mutation and Windows bind-mount UID permission issues while keeping non-root execution strict.
- **DEC-016 — `tests_hidden/` Directory Separation:** Hidden tests mount into `tests_hidden/` inside the sandbox while pre-existing repo tests remain in `tests/`, preventing filename collisions and cleanly isolating `H2`/`H3` (hidden) from `H4` (regression) and `H5` (combined N=5 runs).
- **DEC-017 — Behavioral API Tests for H2:** Hidden tests in `tasks/shop-discount-golden` test via FastAPI REST endpoints (`TestClient`) rather than top-level imports of new modules so `H2` fails on `repo_base` with assertion/404 failures instead of `ImportError`.

---

## 7. Task 4 Implementation Notes

- **DEC-018 — `KNOWN_ISSUES.md` Exclusion in Analyzer:** `_collect_file_tree` excludes `docs/KNOWN_ISSUES.md` alongside `.git`/caches so the generator never peeks at seeded bug spoilers in sample repos.
- **DEC-019 — Graceful Baseline Sandbox Handling:** `ingest_repository` invokes `BaseSandboxRunner` (Docker) and records `baseline_status="error"` with the `SandboxError` message when Docker is unavailable rather than failing repo creation with HTTP 500 or executing untrusted code on the host.
- **DEC-020 — Progressive Token-Budget Trimmer:** `trim_repo_map_to_budget` prioritizes named modules and strips docstrings/imports before dropping non-priority/test modules so prompts stay grounded within token limits.

---

## 8. Task 5 Implementation Notes

- **DEC-021 — Full-File Edits -> `git diff` Patch Generation:** `ReferenceSolverAgent` emits structured `SolverFileEdits` (`path`, `content`), which `build_patch_from_edits` converts into an exact LF-normalized unified diff via `git diff`, eliminating malformed LLM hunk line numbers (`H8`).
- **DEC-022 — Prompt Templates as Separate Files (`prompt_templates/`):** Stored Ideation, SpecWriter, ReferenceSolver, TestWriter, and Repair templates under `backend/app/llm/prompt_templates/` for easy auditing and prompt iteration.
- **DEC-023 — Registered `e2e` Pytest Marker:** Added `e2e` marker in `pyproject.toml` so live API + Docker smoke tests skip cleanly when offline or without an API key.

---

## 9. Task 6 Implementation Notes

- **DEC-024 — Coverage vs. Seeded Planner Modes:** `PipelineOrchestrator.generate_batch` defaults to `planner_mode="coverage"` (picking the least-covered `(category, module, difficulty)` cell across the library) while supporting `planner_mode="seeded"` (`plan_from_seed` independent of library state) so same-seed repeatability remains 100% deterministic.
- **DEC-025 — Combined Text + Structural Patch Deduplication:** `check_duplicate` blends swappable requirement-embedding cosine similarity (`0.65`, defaulting to offline TF-IDF) with unified-diff AST symbol/file Jaccard (`0.35`), rejecting tasks at or above `SIMILARITY_THRESHOLD` (`0.82`).

---

## 10. Task 7 Implementation Notes

- **DEC-026 — AST Mutator Scoped to Changed Lines (`S1`):** Implemented a deterministic single-site Python AST mutator (`_SingleSiteMutator`) targeting only lines added/modified in `reference_solution.patch` inside the Docker sandbox, avoiding slow full-repo `mutmut` sweeps.
- **DEC-027 — Weighted `QualityScorer` (`0–100`):** Combines `S1` (25 pts), `S2` (20 pts), `S6` (20 pts), `S3` (15 pts), `S5` (10 pts), and `S4` (10 pts) against configurable `.env` targets; hard failures yield `rejected`, while spec ambiguity, leaks, or scores below `MIN_QUALITY_SCORE` yield `needs_review`.

---

## 11. Task 8 Implementation Notes

- **DEC-028 — In-Process `RunManager` + `RunEventBus` + Standalone Worker:** `POST /runs` dispatches bounded concurrent tasks via `ThreadPoolExecutor` and broadcasts `RunLog` events over `RunEventBus` to SSE subscribers (`/runs/{id}/events`), while `app/worker.py` polls queued rows for multi-container compose deployments.
- **DEC-029 — Unified Error Envelope & Masked Settings:** Global FastAPI exception handlers normalize HTTP, validation, and 500 errors to `{"error": {"code", "message", "details"}}`; `GET/PUT /settings` never returns plaintext `LLM_API_KEY`.

---

## 12. Task 9 Implementation Notes

- **DEC-030 — CSS-Variable Dark/Light Theme Tokens:** Implemented PRD Section 10 colors (`#0B0D12` / `#12151C` / `#232733` / `#6366F1` etc.) via CSS variables in `globals.css` with `.dark` default on `<html>` and `ThemeProvider` persistence in `localStorage` so light mode inverts surfaces smoothly without flickering.
- **DEC-031 — Dynamic Monaco DiffEditor + Unified Patch Splitter:** `DiffViewer` loads `@monaco-editor/react` client-side (`ssr: false`) and splits unified patches into side-by-side original/modified panes.

---

## 13. Task 10 Implementation Notes

- **DEC-032 — Live SSE Gate Re-validation Stream:** Added `GET /tasks/{id}/revalidate/stream` alongside `POST /tasks/{id}/revalidate` so Task Detail streams each gate (`H1..H6, H8`) in real time into clickable `GatePills` and persists updated `GateResult` rows and `validation_report.json`.

## 14. Task 11 Implementation Notes

- **DEC-033 — Client-Side Analytics Views & Export Controls:** Built `/analytics` (KPIs, variation `HeatmapGrid`, rejection funnel, similarity matrix, repeatability comparison), `/exports` (10-section Evidence Pack preview/download, JSONL, batch/single ZIP), `/settings` (masked API keys, thresholds, provider/model, theme), and Overview `"Load demo data (pre-generated)"` workflow with `PRE-GENERATED DEMO` labels directly on the existing FastAPI endpoints.

## 15. Task 12 Implementation Notes

- **DEC-034 — Multi-Language Node/Jest Sandbox, TS AST Analyzer & Cross-Repo Analytics:** Added `sandbox/node.Dockerfile` (`taskforge-sandbox-node:20`) with offline cached Express/TypeScript/Jest/Supertest (`NODE_PATH`), Jest JSON report parser (`parse_jest_json`), `TreeSitterJSAnalyzer` (preferring `tree-sitter` bindings with TypeScript Compiler AST `tsc` and pure-Python fallbacks), Jest support across `H1`–`H8`, `S1`–`S6`, and `run.sh`, plus `GET /analytics/per-repo`, Evidence Pack Section 8 per-repo pass-rate/mutation/diversity metrics, and `sample_repos/taskboard` + `sample_repos/inventory-service`.

## 16. Task 13 Implementation Notes

- **DEC-035 — Solver Arena, Hidden-Test Isolation & Multi-Model Leaderboard:** Added `ArenaRun` SQLite model, `app/services/arena.py` (`build_arena_solver_inputs`, `run_arena_model` with `k_attempts` pass@k, `grade_pasted_diff`, `compute_leaderboard`), `POST /arena/run`, `POST /arena/grade-diff`, `GET /arena/leaderboard`, Evidence Pack Section 9 leaderboard integration, `/arena` UI with category BarChart + diff viewer, and unlocked the `"Run in Arena"` button on Task Detail. Solver inputs and solver sandbox checks strictly exclude `tests/` (`tests_hidden`), which are only mounted during post-solve grading.
