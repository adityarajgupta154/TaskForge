# TaskForge — Coding Task Factory

**Innodata AI Hackathon (Challenge 01: Coding Task Factory)**

> **"Point TaskForge at a repo. Get back dozens of diverse, solvable, deterministically tested coding tasks, each with proof that it is valid."**

---

## Overview

TaskForge is an automated coding-benchmark factory, validator, and Solver Arena evaluation harness. Instead of relying on naive single-shot LLM prompting, TaskForge runs a multi-stage manufacturing pipeline with automated quality control: every generated task package (`requirements.md`, `reference_solution.patch`, isolated hidden `tests/`, `validation_report.json`, and standalone `run.sh`) must pass **8 hard validation gates** inside `--network none` Docker sandboxes plus **6 quantitative quality gates** before entering the Task Library.

---

## Architecture

```mermaid
flowchart LR
    Ingest["Repo Ingestion\n(Sample / GitHub / Zip)"] --> Analyze["AST Repo Map\n(Python AST + TS/JS Tree-Sitter)"]
    Analyze --> Planner["Variation Planner\n(Seeded 3D Coverage Matrix)"]
    Planner --> Ideate["Ideation Agent\n(11 Categories, 1-5 Rubric)"]
    Ideate --> Spec["Spec Writer\n(Given/When/Then + Pinned Interfaces)"]
    Spec --> Solver["Reference Solver\n(Sandbox Loop -> git diff)"]
    Spec -. "Spec Only (Zero Solution Leak)" .-> Tests["Test Writer\n(Pytest / Jest + H7 Traceability)"]
    Solver --> Validate["Docker Validator\n(H1-H8 Hard Gates, N=5 Flakiness)"]
    Tests --> Validate
    Validate -- "Gate Failure (Max 2 Retries)" --> Repair["Failure-Aware Repair Loop"]
    Repair --> Validate
    Validate -- "All 8 Hard Gates Pass" --> Soft["Soft Gates & Scorer\n(S1-S6: Mutation, Coverage, S6 Bad Impls)"]
    Soft --> Dedup["TF-IDF + AST Dedup"]
    Dedup --> Out["Task Library, Arena, Exports & Evidence Pack"]
```

- **Backend (`/backend`):** Python 3.11, FastAPI, SQLModel + SQLite, provider-agnostic `LLMClient` (OpenAI-compatible, Gemini, `FakeLLMClient`) with prompt-hash caching, Pydantic structured outputs, background concurrency worker, and per-run USD budget caps.
- **Sandbox (`/sandbox`):** Ephemeral non-root (`10001:10001`) `--network none` containers (`python.Dockerfile` for Python 3.11 + pytest/mutmut, `node.Dockerfile` for Node 20 + TypeScript + Express + Jest + Supertest) with CPU/memory/timeout limits, `TZ=UTC`, and fixed `PYTHONHASHSEED` / `TASKFORGE_SEED`.
- **Frontend (`/frontend`):** Next.js 14 (App Router), TypeScript, Tailwind CSS, Recharts, Framer Motion, Monaco side-by-side `DiffViewer`, and live SSE run/re-validation streaming across Dark and Light themes.

---

## Sample Repositories

| Repository | Stack | Baseline Tests | Domain & Role |
| --- | --- | --- | --- |
| `sample_repos/shop-api` | Python 3.11 / FastAPI / pytest | 16 deterministic tests | Primary e-commerce backend (products, cart, orders, users, pricing; intentionally lacks discount codes) |
| `sample_repos/taskboard` | Python 3.11 / FastAPI / pytest | 11 deterministic tests | Cross-domain Python service (projects, tasks, assignees, due dates, workload) |
| `sample_repos/inventory-service` | Node 20 / TypeScript / Express / Jest | 10 deterministic tests | Multi-language service (warehouses, SKU reservations, stock transfers, valuations) |

---

## Setup & Installation

### 1. Environment Configuration
```bash
cp .env.example .env
# Set LLM_PROVIDER (openai, gemini, or fake) and LLM_API_KEY in .env
```

### 2. One-Command Demo (Windows PowerShell & Docker)
**Windows PowerShell:**
```powershell
.\start.ps1
```
Uses Docker Compose when Docker Desktop is running, or automatically launches local FastAPI + Next.js dev servers and opens `http://127.0.0.1:3000`.

**Linux/macOS with Docker:**
```bash
make demo
```
`make demo` ensures `.env` exists, builds the sandbox images (`taskforge-sandbox-py:3.11` and `taskforge-sandbox-node:20`), starts `backend`, `worker`, and `frontend` via `docker compose up --build -d`, and opens `http://localhost:3000`.

### 3. Local Development Setup
**Backend:**
```bash
cd backend
python -m venv .venv
# Linux/macOS: source .venv/bin/activate | Windows PowerShell: .\.venv\Scripts\Activate.ps1
pip install -r requirements.txt
python -m scripts.init_db
uvicorn app.main:app --reload --port 8000
```

**Frontend:**
```bash
cd frontend
npm install
npm run dev
```
Open `http://localhost:3000` (API docs at `http://localhost:8000/docs`).

---

## How to Run Experiments & Demo

1. **Interactive UI Walkthrough:** Follow [docs/DEMO_SCRIPT.md](docs/DEMO_SCRIPT.md) for the 3-minute stage walkthrough (Overview → Live Run `/runs/[id]` → Task Detail 8 gates → `/analytics` heatmap & repeatability → `/arena` leaderboard → `/exports` Evidence Pack).
2. **Precomputed Demo Mode (Offline Backup):** Click **"Load demo data (pre-generated)"** on Overview (or run `python -m scripts.load_demo`) to populate **21 labeled tasks** (`is_demo=True`) spanning all 3 repos, 11 categories, and 5 difficulty tiers.
3. **CLI Experiments & Tests:**
   ```bash
   cd backend
   pytest -v
   python -m scripts.repeatability_experiment --repo shop-api --seed 42 --count 8 --provider fake
   python -m scripts.cross_repo_experiment --count 3 --persist --provider fake
   python -m scripts.arena_benchmark --tasks 6 --provider fake
   ```

---

## Mapping to Judging Criteria

| Judging Criterion | Weight | How TaskForge Satisfies It |
| --- | --- | --- |
| **Working Implementation** | 25% | End-to-end automated pipeline (`backend/app/pipeline/orchestrator.py`), async `RunManager` + SSE streaming (`/runs/{id}/events`), automatic 2-retry repair loop, `make demo` / Docker Compose, and full 11-route Next.js dashboard. |
| **Accuracy & Validation** | 25% | **8 Hard Gates** (`H1` baseline health, `H2` behavioral fail-to-pass without `ImportError`, `H3` reference pass, `H4` zero regression, `H5` `N=5` determinism check with `0.0%` flakiness, `H6` `--network none` isolation, `H7` spec-test traceability matrix, `H8` clean `git apply`) + **6 Soft Gates** (`S1` AST/JS changed-line mutation score, `S2` changed-line coverage, `S3` spec clarity check, `S4` `pass@k` calibration, `S5` anti-leak check, `S6` 3 wrong-solution rejections). |
| **Meaningful Variation** | 20% | 11-category taxonomy, computed 1–5 difficulty rubric, 3D `(category × module × difficulty)` `CoveragePlanner`, TF-IDF + AST structural fingerprint deduplication, `VariantGenerator`, and repeatability + diversity analytics (`/analytics`, `repeatability_experiment.py`, `cross_repo_experiment.py`). |
| **Originality & Engineering** | 15% | Strict Spec/Test/Solver separation, interface pinning, full-file edit → unified `git diff` builder, isolated Solver Arena (`/arena`) with hidden-test protection & custom diff grading, `QualityScorer`, `LLMClient` caching + cost controls, and 53 passing backend unit/integration tests. |
| **Practical Impact & Clarity** | 15% | Ready-to-benchmark `tasks/<id>/` packages with standalone `run.sh`, SWE-bench-style JSONL & batch ZIP exports, auto-generated **10-section Evidence Pack** (`evidence/EVIDENCE_PACK.md`), and a clean dark/light UI. |

---

## Limitations & Future Work

- **Host Execution Constraint:** Live containerized execution of `H1–H6` requires a running Docker daemon (`docker` CLI); environments without Docker Desktop (including our local Windows test workstation) execute pipeline tests via an offline deterministic sandbox simulator.
- **TS/JS Dependency Layering:** `sandbox/node.Dockerfile` caches core Express/TypeScript/Jest/Supertest packages offline; JS/TS repositories needing extra npm dependencies require pre-caching them into `node.Dockerfile`.
- **Future Work:** Multi-turn tool-using coding agents inside the Solver Arena container, direct GitHub PR export for validated tasks, and automated Playwright/Cypress E2E browser recording.
