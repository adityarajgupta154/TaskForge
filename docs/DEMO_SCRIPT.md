# TaskForge — 3-Minute Live Demo Script

**Target Duration:** 3 minutes (180 seconds)  
**Setup Before Stepping On Stage:**
1. Open `http://localhost:3000` (Overview) and `http://localhost:3000/analytics` in browser tabs.
2. Ensure backend (`http://localhost:8000`) is healthy (`GET /health`).
3. Keep terminal ready at repo root (`TaskForge`) with `backend` virtual env activated if showing CLI repeatability.

---

## 0:00 – 0:20 (20s) | Problem & Pitch (Overview `/`)
- **Screen:** `Overview` (`http://localhost:3000`)
- **Click:** Highlight the 4 KPI cards (*Tasks Validated*, *Validation Pass Rate*, *Mean Mutation Score*, *Flaky Tests: 0.0%*).
- **Talking Points:**
  - *"Evaluating AI coding agents requires trustworthy benchmarks — naive LLM-generated tasks suffer from broken tests, leaking specs, or flakiness."*
  - *"TaskForge manufactures coding tasks with automated quality control: every generated task is executed inside an isolated `--network none` sandbox and must pass **8 hard validation gates** plus **6 quality gates** before entering the library."*

## 0:20 – 1:20 (60s) | Live Run & Repair Loop (`/generate` → `/runs/[id]`)
- **Click:** Click **"Generate tasks"** CTA on Overview → Step 1 select `shop-api` → Step 2 click the Seed **Random Dice**, set count `3` → Step 3 inspect estimated cost/time and click **Launch Batch**.
- **Screen:** Live Run view (`/runs/[id]`).
- **Point Out:**
  - Left column: task cards advancing live through the 6-stage stepper (*Ideate → Spec → Solve → Tests → Validate → Score*).
  - Right column: live SSE terminal logs filterable by severity (`info` / `warn` / `error`) + raw LLM prompt toggle.
  - When a gate fails initial validation, point out the amber **`Repairing (1/2)`** badge feeding the exact failure output back into the solver/test-writer agent.

## 1:20 – 2:05 (45s) | Task Inspection & 8 Hard Gates (`/tasks` → `/tasks/[id]`)
- **Click:** Open **Task Library** (`/tasks`) → click any validated task to open **Task Detail**.
- **Point Out:**
  - **8 Green Hard-Gate Pills** (`H1`–`H8`): click `H2` (Fail-to-Pass on base without `ImportError`) or `H5` (`5/5` identical deterministic runs) to open the exact sandbox log excerpt.
  - **Tabs:** briefly click **Requirements** (Markdown + Pinned Interfaces), **Reference Patch** (Monaco side-by-side diff), **Hidden Tests** (showing Spec-to-Test `H7` traceability matrix mapping every `AC-*` to test cases), and **Validation Report** (showing 5/5 repeated run proof + `S1` mutation / `S6` wrong-solution rejection).

## 2:05 – 2:35 (30s) | Variation Heatmap & Repeatability (`/analytics`)
- **Click:** Open **Analytics** (`/analytics`).
- **Point Out:**
  - **Coverage Heatmap (Category × Difficulty):** explain how the `CoveragePlanner` picks the least-covered cell next to spread across all 11 categories and 5 difficulty tiers.
  - **Cross-Repo Breakdown Table:** show results across **3 repos & 2 languages** (`shop-api` Python, `taskboard` Python, `inventory-service` TypeScript/Express/Jest) — validation pass rate, mutation score, and diversity score.
  - **Repeatability Panel:** select Run A (`seed=42`) vs Run B (`seed=42`) and click **Compare Runs** → proves `identical_spec: true` and `identical_status: true`, while Similarity Matrix stays below the duplicate threshold (`0.82`).

## 2:35 – 2:50 (15s) | Solver Arena (`/arena`)
- **Click:** Click **Run in Arena** from Task Detail (or open **Arena** in sidebar).
- **Point Out:**
  - Emphasize **Hidden Tests Isolated** badge — solver agents only see `requirements.md`, `repo_base`, and `visible_tests`.
  - Show the **Model Leaderboard** comparing `gpt-4o` (`83.3% pass@1`), `gemini-2.5-pro` (`66.7%`), and `gpt-4o-mini` (`66.7%`) with the Category bar chart, plus the **Paste & Grade Diff** tab.

## 2:50 – 3:00 (10s) | Evidence Pack & Close (`/exports`)
- **Click:** Open **Exports** (`/exports`) → preview or download the **10-Section Evidence Pack** (`EVIDENCE_PACK.md`) or **SWE-bench JSONL**.
- **Closing Line:** *"TaskForge turns any repository into a calibrated, reproducible benchmark suite with verifiable zero-flakiness proof. Ready for questions."*

---

## Backup Plan (If Live API, Network, or Docker Stalls)
1. **Zero-Latency Demo Mode (No LLM / No Docker Needed):**
   - On **Overview** (`/`), click **"Load demo data (pre-generated)"** (`POST /demo/load`).
   - This idempotently populates **21 clearly labeled tasks** (`[DEMO]` / `PRE-GENERATED DEMO` badge) spanning all 3 repos, 11 categories, 5 difficulties, repair attempts, gate logs, and precomputed mutation/coverage metrics.
   - Continue Walkthrough seamlessly across `/tasks/[id]`, `/analytics`, `/arena`, and `/exports`.
2. **LLM Prompt-Hash Cache:**
   - Pre-warmed seeds (`seed=42`) hit SQLite `LLMCache` automatically for instant deterministic replay without external API latency.
3. **Offline CLI Proof (Terminal Backup):**
   - Run `python -m scripts.repeatability_experiment --repo shop-api --seed 42 --count 8 --provider fake` to show live same-seed repeatability JSON in < 10 seconds.
   - Show the committed `/evidence/EVIDENCE_PACK.md` directly in the editor or terminal.
