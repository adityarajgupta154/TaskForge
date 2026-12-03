# TaskForge — Implementation Plan

> Note: `TASKS.md` was not present in the workspace during warm-up. The Task 1–14 mapping below aligns a 14-task execution sequence directly to PRD Section 15 milestones (`M0`–`M9`).

---

## 1. Final Folder Structure

```text
TaskForge/
├── Makefile                        # `make demo`, `make test`, `make build-sandbox`
├── docker-compose.yml              # backend, frontend, (optional) redis/worker
├── .env.example                    # Placeholder provider/model/threshold env vars
├── .env                            # Local secrets (gitignored)
├── README.md                       # Setup, architecture, judging criteria mapping
├── docs/
│   ├── ANALYSIS.md                 # PRD analysis, risks, schedule
│   ├── IMPLEMENTATION_PLAN.md      # This architecture & task plan
│   └── DECISIONS.md                # Logged architectural & phase-C decisions
├── sandbox/
│   ├── python.Dockerfile           # python:3.11-slim + pytest, pytest-cov, mutmut, git
│   └── node.Dockerfile             # (P1) node:20-slim + jest
├── sample_repos/
│   ├── shop-api/                   # Python FastAPI (~1,500 LOC, <10s pytest, seeded bugs)
│   ├── taskboard/                  # Python FastAPI/Flask (~1,000 LOC, <10s pytest)
│   └── inventory-service/          # (P1) Node/TS Express + Jest
├── tasks/                          # Generated task packages (tasks/<task_id>/)
├── backend/
│   ├── pyproject.toml
│   ├── requirements.txt
│   ├── app/
│   │   ├── main.py                 # FastAPI app, CORS, router registration
│   │   ├── config.py               # Pydantic settings (.env + runtime overrides)
│   │   ├── db.py                   # SQLite + SQLModel engine & session helpers
│   │   ├── models.py               # SQLModel tables (Repo, Run, Task, Attempt, etc.)
│   │   ├── schemas.py              # Pydantic API & LLM structured output schemas
│   │   ├── llm/
│   │   │   ├── client.py           # Provider-agnostic LLMClient (cache, retry, cost)
│   │   │   └── prompts.py          # Grounded prompt builders (Ideation, Spec, Solve, Test, Repair)
│   │   ├── pipeline/
│   │   │   ├── state_machine.py    # Task & Batch state transitions + timeouts
│   │   │   ├── ingestion.py        # GitHub/ZIP/sample ingestion + framework detect
│   │   │   ├── analyzer.py         # Python AST (+ tree-sitter) compact Repo Map
│   │   │   ├── ideation.py         # Taxonomy + seed + coverage-driven idea selection
│   │   │   ├── spec_writer.py      # Requirements + pinned signatures + AC IDs
│   │   │   ├── solver.py           # Reference solver loop -> unified diff patch
│   │   │   ├── test_writer.py      # Spec-only hidden tests + traceability map
│   │   │   ├── validator.py        # Docker runner + H1–H8 + S1/S2/S5/S6 gates
│   │   │   ├── scorer.py           # Quality score aggregation & pass/fail verdict
│   │   │   └── variation.py        # Embeddings/TF-IDF + AST fingerprint dedup + heatmap
│   │   ├── services/
│   │   │   ├── exporter.py         # Single/Batch ZIP, SWE-bench JSONL, Evidence Pack MD
│   │   │   ├── arena.py            # (P1) Multi-model solver runner & leaderboard
│   │   │   └── demo_loader.py      # Pre-computed 15+ task fixture loader
│   │   └── routers/
│   │       ├── repos.py
│   │       ├── runs.py             # Batch launch + SSE log stream
│   │       ├── tasks.py
│   │       ├── analytics.py
│   │       ├── arena.py
│   │       ├── exports.py
│   │       └── settings.py
│   └── tests/                      # Unit & E2E smoke tests for TaskForge itself
└── frontend/
    ├── package.json
    ├── next.config.mjs
    ├── tailwind.config.ts
    └── src/
        ├── app/                    # App Router pages (/, /repos, /generate, /runs/[id], /tasks, /tasks/[id], /arena, /analytics, /exports, /settings)
        ├── components/
        │   ├── ui/                 # shadcn/ui primitives
        │   ├── layout/             # Sidebar, TopBar, CmdKPalette
        │   ├── KpiCard.tsx
        │   ├── StatusChip.tsx
        │   ├── GatePills.tsx
        │   ├── StageStepper.tsx
        │   ├── DiffViewer.tsx
        │   └── HeatmapGrid.tsx
        └── lib/
            ├── api.ts              # Typed REST + SSE client
            └── types.ts
```

---

## 2. Database Models (SQLite via SQLModel)

| Model | Key Fields | Purpose |
| --- | --- | --- |
| `Repository` | `id`, `name`, `source_type` (`sample\|github\|zip`), `source_uri`, `local_path`, `base_commit`, `language`, `framework`, `test_command`, `baseline_status` (`pending\|passed\|failed`), `baseline_output`, `repo_map_json`, `loc_count`, `created_at` | Registered target repositories and cached AST repo maps |
| `GenerationRun` | `id`, `repo_id` (FK), `seed`, `target_count`, `difficulty_min`, `difficulty_max`, `categories_json`, `status` (`queued\|running\|completed\|failed\|cancelled`), `budget_cap_usd`, `total_cost_usd`, `total_tokens`, `started_at`, `finished_at` | Tracks a batch generation job and overall budget |
| `TaskPackage` | `id` (`task_id`), `run_id` (FK), `repo_id` (FK), `base_commit`, `title`, `feature_category`, `difficulty` (1–5), `requirement_style`, `test_style`, `estimated_files_touched`, `languages_json`, `seed`, `generator_model`, `pipeline_stage`, `pipeline_state` (`running\|repairing\|completed\|failed`), `curation_status` (`draft\|validated\|rejected\|needs_review\|published`), `rejection_reason`, `gates_json`, `metrics_json`, `quality_score`, `similarity_max`, `nearest_task_id`, `is_demo` (bool), `package_dir`, `created_at` | Core generated task record indexed for Library & Analytics |
| `TaskAttempt` | `id`, `task_id` (FK), `attempt_number` (0..2), `failed_stage`, `repair_target` (`solver\|tests\|spec`), `error_summary`, `gates_snapshot_json`, `duration_sec`, `cost_usd`, `created_at` | Audit trail for initial attempt + automatic repair retries |
| `RunLog` | `id`, `run_id` (FK), `task_id` (nullable), `level` (`info\|warn\|error`), `stage`, `message`, `raw_prompt_preview`, `created_at` | Persisted & streamed via SSE for Live Run view |
| `LLMCache` | `prompt_hash` (PK), `model`, `temperature`, `response_json`, `input_tokens`, `output_tokens`, `cost_usd`, `created_at` | Guarantees same-seed repeatability and saves API quota |
| `ArenaResult` | `id`, `task_id` (FK), `model_name`, `passed` (bool), `gates_json`, `patch_diff`, `tokens_used`, `cost_usd`, `duration_sec`, `created_at` | (P1) Solver Arena benchmark runs for model leaderboard |

---

## 3. Task Package Directory & `task.json` Schema

Directory layout (`tasks/<task_id>/`):
```text
tasks/<task_id>/
  task.json
  requirements.md
  repo_base/               # Clean checkout at base_commit
  reference_solution.patch # Unified diff (LF line endings)
  tests/                   # Hidden pytest/jest files
  visible_tests/           # Optional subset
  validation_report.json   # Detailed H1-H8 & S1-S6 logs and N=5 run matrix
  run.sh                   # One-command Docker verification script
```

JSON Schema for `task.json`:
```json
{
  "$schema": "https://json-schema.org/draft/2020-12/schema",
  "title": "TaskForgeTaskPackage",
  "type": "object",
  "required": [
    "task_id", "repo_id", "base_commit", "title", "feature_category",
    "difficulty", "estimated_files_touched", "languages", "seed",
    "generator_model", "created_at", "gates", "metrics", "status"
  ],
  "properties": {
    "task_id": { "type": "string" },
    "repo_id": { "type": "string" },
    "base_commit": { "type": "string" },
    "title": { "type": "string" },
    "feature_category": {
      "type": "string",
      "enum": [
        "new_feature", "business_rule_change", "validation_error_handling",
        "refactor_behavior_preserved", "bug_fix", "api_extension",
        "data_persistence", "performance", "security",
        "concurrency_idempotency", "integration"
      ]
    },
    "difficulty": { "type": "integer", "minimum": 1, "maximum": 5 },
    "estimated_files_touched": { "type": "integer", "minimum": 1 },
    "languages": { "type": "array", "items": { "type": "string" } },
    "variation_tags": {
      "type": "object",
      "properties": {
        "code_area": { "type": "string" },
        "requirement_style": { "type": "string", "enum": ["user_story", "technical_ticket", "bug_report"] },
        "test_style": { "type": "string", "enum": ["unit", "integration", "api"] }
      }
    },
    "seed": { "type": "integer" },
    "generator_model": { "type": "string" },
    "created_at": { "type": "string", "format": "date-time" },
    "gates": {
      "type": "object",
      "required": ["H1", "H2", "H3", "H4", "H5", "H6", "H7", "H8"],
      "additionalProperties": { "type": "boolean" }
    },
    "metrics": {
      "type": "object",
      "properties": {
        "mutation_score": { "type": ["number", "null"] },
        "coverage": { "type": ["number", "null"] },
        "flakiness_rate": { "type": "number" },
        "similarity_score": { "type": "number" },
        "quality_score": { "type": "number" },
        "wrong_solutions_rejected": { "type": "integer" },
        "cost_usd": { "type": "number" },
        "duration_sec": { "type": "number" }
      }
    },
    "status": {
      "type": "string",
      "enum": ["draft", "validated", "rejected", "needs_review", "published"]
    }
  }
}
```

---

## 4. API Endpoint List

| Group | Method & Path | Purpose |
| --- | --- | --- |
| **Health** | `GET /api/health` | Backend, DB, and Docker daemon readiness check |
| **Repos** | `GET /api/repos` | List repositories with baseline status |
| | `POST /api/repos` | Add repo (sample name, GitHub URL, or ZIP upload) |
| | `GET /api/repos/{id}` | Repo details, file tree, AST repo map, baseline logs |
| | `POST /api/repos/{id}/baseline` | Re-run baseline health check (H1) in Docker |
| **Runs** | `POST /api/runs` | Launch batch generation run (returns `run_id`) |
| | `GET /api/runs` | List recent generation runs |
| | `GET /api/runs/{id}` | Run summary, per-task states, token/cost totals |
| | `GET /api/runs/{id}/events` | SSE stream of stage transitions and live logs |
| | `POST /api/runs/{id}/cancel` | (P1) Cancel active run |
| **Tasks** | `GET /api/tasks` | Filterable/searchable library (`repo`, `category`, `difficulty`, `status`, `q`) |
| | `GET /api/tasks/{id}` | Full detail: spec, patch, tests, gates, metrics, attempts |
| | `POST /api/tasks/{id}/revalidate` | Re-run all sandbox gates live |
| | `PATCH /api/tasks/{id}` | Update `curation_status` or (P1) edit `requirements.md` |
| **Analytics** | `GET /api/analytics/overview` | KPIs, category/difficulty charts, recent runs |
| | `GET /api/analytics/variation` | Coverage heatmap, similarity matrix, diversity score, rejection funnel |
| | `POST /api/analytics/repeatability` | Compare two runs (same seed vs. different seed) |
| **Exports** | `GET /api/exports/tasks/{id}/zip` | Download single self-contained task ZIP |
| | `POST /api/exports/batch/zip` | Download selected/filtered tasks as ZIP |
| | `GET /api/exports/jsonl` | Export validated tasks in SWE-bench-like JSONL |
| | `GET /api/exports/evidence-pack` | Generate & download 10-section Evidence Pack Markdown |
| **Demo** | `POST /api/demo/load` | Load 15+ precomputed demo tasks (labeled `is_demo=true`) |
| **Arena (P1)** | `POST /api/arena/run` | Run a target model against a task in Docker & grade |
| | `GET /api/arena/leaderboard` | Model `pass@1` aggregated by category and difficulty |
| **Settings** | `GET /api/settings` | Masked LLM provider config & gate thresholds |
| | `PUT /api/settings` | Update active provider/model/thresholds |

---

## 5. Pipeline State Machine (Per Task)

```text
  [QUEUED]
     │
     ▼
  [IDEATING] ──(duplicate / invalid schema)──▶ retry ideation w/ next cell or [REJECTED]
     │
     ▼
  [WRITING_SPEC] ──(S5 leak or missing pinned signatures)──▶ [REPAIRING] (spec)
     │
     ▼
  [SOLVING] ──(patch empty / H8 fail / H4 fail)──▶ [REPAIRING] (solver)
     │
     ▼
  [WRITING_TESTS] ──(H7 traceability incomplete)──▶ [REPAIRING] (tests)
     │
     ▼
  [VALIDATING] (Docker --network none: H1..H8 + S1/S2/S5/S6)
     ├──(all H1..H8 PASS)──▶ [SCORING] ──(not near-duplicate)──▶ [VALIDATED]
     │                                └──(similarity > threshold)──▶ [REJECTED] (duplicate)
     └──(any H1..H8 FAIL)
           ├──(attempt < 2)──▶ [REPAIRING] (feed exact error log to solver/tests/spec) ──▶ [VALIDATING]
           └──(attempt >= 2)──▶ [REJECTED] (stored with rejection_reason + debug bundle)
```

Every stage has a strict `asyncio.wait_for` timeout; any unhandled exception transitions the task cleanly to `REJECTED` (never left in limbo).

---

## 6. Mapping of Proposed Task 1–14 to PRD Milestones (M0–M9)

| Task # | Task Title | PRD Milestone | Priority | Est. Time |
| --- | --- | --- | --- | --- |
| **Task 1** | Monorepo skeleton, config, SQLModel DB & Dockerfiles | **M0** Skeleton | P0 | 1.5h |
| **Task 2** | Provider-agnostic `LLMClient` with cache, schemas & cost tracking | **M0** Skeleton | P0 | 2.0h |
| **Task 3** | Sample repo `shop-api` (FastAPI, ~1,500 LOC, tests + seeded bugs) | **M0 / M2** Sample Repo 1 | P0 | 2.0h |
| **Task 4** | Docker sandbox runner + Hard Gates H1–H8 + `run.sh` + golden test | **M1** Sandbox & Validator | P0 | 3.5h |
| **Task 5** | Repo Ingestion + Python AST Repo Map Analyzer | **M2** Core Pipeline | P0 | 2.0h |
| **Task 6** | Ideation Engine + Spec Writer (interface pinning) + Reference Solver + Test Writer | **M2** Core Pipeline | P0 | 4.0h |
| **Task 7** | Pipeline State Machine, 2-Retry Repair Loop, Runs API & SSE stream | **M2** Core Pipeline | P0 | 3.0h |
| **Task 8** | Next.js Dashboard v1 (Overview, Repos, Generate, Live Run, Library, Detail) | **M3** Dashboard v1 | P0 | 5.0h |
| **Task 9** | Variation Engine (Seeds, Taxonomy, Coverage Planner, Dedup, Analytics UI) | **M4** Variation | P0 | 3.5h |
| **Task 10** | Quality Evidence Gates (`mutmut` S1, `pytest-cov` S2, Anti-leak S5, 3 Wrong Solutions S6, N=5 H5) | **M5** Quality Evidence | P0 | 3.5h |
| **Task 11** | Exporters (ZIP, JSONL), 10-Section Evidence Pack & Demo Data Loader | **M8** Evidence Pack & Export | P0 | 2.5h |
| **Task 12** | Second Python Repo (`taskboard`) + (if time allows) JS/TS (`inventory-service`) | **M6** Second & Third Repos | P1 | 2.5h |
| **Task 13** | Solver Arena & Model Leaderboard | **M7** Arena & Leaderboard | P1 | 3.0h |
| **Task 14** | `make demo`, `docker-compose`, UI polish, Self-tests, README & Demo Video | **M9** Polish & Packaging | P0/P1 | 3.0h |

Total estimated effort: ~32h P0 core + ~9h P1/M9 = ~41h across 4 days (cut P1 items per [ANALYSIS.md](ANALYSIS.md) if schedule slips).
