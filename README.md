# TaskForge — Harbor Coding Task Factory (Track 1)

Automated coding-benchmark factory targeting **`pallets/click`** at a pinned 40-character upstream release commit and emitting self-contained **Harbor `0.25.x`** task packages (`instruction.md`, `task.toml`, `solution/`, `tests/`, `environment/`).

---

## Architecture

- **Upstream Checkout & Baseline Verification ([upstream.py](backend/app/pipeline/upstream.py)):** Resolves allowed repositories (`click` / `pallets/click`), clones into `backend/data/repos_cache/`, checks out the exact 40-character `base_commit` (`cf19179e8e2fd54c601378cec9e0d21bb12b6fb1` for Click `8.5.1`), enforces a pristine `git status` / `git diff`, builds cleanly, runs baseline `pytest`, and refuses to proceed if baseline tests fail.
- **Knowledge Map & Novelty Check ([novelty.py](backend/app/variation/novelty.py)):** Indexes Python AST symbols/CLI flags across `src/click/`, `docs/`, `CHANGES*`, upstream git commits, and optional GitHub issues (`--check-github-issues`). Rejects bug fixes, trivial renames, and features that already exist upstream, recording evidence inside `task.toml` `[metadata].novelty_evidence`.
- **Variation Taxonomy & Module Spread ([taxonomy.py](backend/app/pipeline/taxonomy.py), [planner.py](backend/app/variation/planner.py)):** Restricts ideation to 8 non-bug-fix categories (`parameter_type`, `option_command_behavior`, `help_formatting`, `shell_completion`, `validation_callback`, `env_config`, `api_extension`, `security_hardening`) spread across distinct Click modules and difficulties `1–5`.
- **Isolated Agent Generation & Repair Loop ([agents.py](backend/app/pipeline/agents.py), [orchestrator.py](backend/app/pipeline/orchestrator.py)):** Spec Writer produces `instruction.md` (the only file shown to the evaluated AI, with pinned public interfaces); Test Writer works strictly from the spec without seeing any solution patch; Reference Solver generates targeted diffs (`solution.patch`); a max-2-retry repair loop feeds real failure logs back to repair; every LLM call logs `model`, `prompt_hash`, and `seed` to SQLite and `llm_audit.jsonl`.
- **Harbor `0.25.x` Package Exporter ([harbor_exporter.py](backend/app/pipeline/harbor_exporter.py)):** Writes self-contained LF-normalized folders:
  - `instruction.md` (strictly anti-leak checked via S5)
  - `task.toml` (`schema_version = "1.4"`, `network_mode = "no-network"`, `[metadata]` with 40-char `base_commit`, license, seed, novelty evidence)
  - `environment/Dockerfile` (`python:3.12-slim`, pinned `pytest==8.3.4` + `flit_core==3.12.0`, offline build at `base_commit`)
  - `solution/solve.sh` + `solution/solution.patch`
  - `tests/test_generated_feature.py`, `tests/fail_to_pass.json`, `tests/pass_to_pass.json`, and `tests/test.sh` (deterministic offline verifier writing `/logs/verifier/reward.txt` and `details.json`).

---

## Setup & Installation

### 1. Environment Variables (No Hardcoded Secrets)

Copy `.env.example` to `.env` or export environment variables directly in your shell:

```bash
cp .env.example .env
# Export a valid API key before live generation:
# export LLM_PROVIDER=openai
# export LLM_API_KEY="sk-..."   # or OPENAI_API_KEY / GEMINI_API_KEY
```

### 2. Run the One-Command CLI (Repo Root or `backend/`)

```bash
# Dry-run: verify pristine upstream checkout, run baseline Click tests, and preview the 5-slot variation plan
python -m taskforge generate --repo click --commit cf19179e8e2fd54c601378cec9e0d21bb12b6fb1 --count 5 --seed 42 --out ./output --dry-run

# Full Harbor task generation
python -m taskforge generate --repo click --commit cf19179e8e2fd54c601378cec9e0d21bb12b6fb1 --count 5 --seed 42 --out ./output
```

CLI flags:
- `--repo click`: resolved against the strict Track 1 allowlist (`pallets/click`).
- `--commit <40-char-sha>`: exact 40-character upstream git SHA (short SHAs and dirty repos are rejected).
- `--dry-run`: runs repo checkout, baseline verification, novelty indexing, and variation planning without LLM calls (`dry_run_plan.json`).
- `--resume`: reuses complete valid Harbor folders already in `--out` and completes up to `--count`.
- `--sandbox auto|docker|local`: uses Docker `--network none` containers when available (`docker`), or `LocalIsolatedSandboxRunner` (`local`, default fallback under `auto` when Docker daemon is unavailable).
- `--check-github-issues`: queries GitHub issues/PRs in addition to local git/docs/AST novelty checks.
- `--soft-gates`: runs S1–S6 quality gates (mutation score, changed-line coverage, clarity check, wrong-solution rejection) alongside H1–H8 hard validation gates.
- `--harbor-validate auto|required|skip` & `--harbor-repeats N`: integrates `harbor lint` and `harbor run` (`nop` / `oracle`, `k=N` repeats for determinism/flakiness detection) inside the repair loop.
- `--evidence-dir ./evidence`: emits Harbor `raw_logs/`, `SUMMARY.md`, `FAILURE_CASES.md`, `MANUAL_FIXES.md`, and `EVIDENCE_PACK.md`.

Additional Phase C CLI commands:

```bash
# Run Harbor nop/oracle determinism & extra validity checks across ./output and write ./evidence
python -m taskforge validate --tasks-dir ./output --out ./evidence --repeats 3 --extra-checks

# Run same-seed repeatability (x2) + alternate-seed divergence comparison
python -m taskforge repeatability --repo click --commit cf19179e8e2fd54c601378cec9e0d21bb12b6fb1 --count 5 --seed 42 --alt-seed 99 --out ./evidence/repeatability
```

### 3. Standardized Linux Container Execution (Judges / CI)

Both [Dockerfile](Dockerfile) and [backend/Dockerfile](backend/Dockerfile) pin **`python:3.12-slim`**, all Python dependencies in [backend/requirements.txt](backend/requirements.txt), and **`harbor==0.25.0`**:

```bash
docker build -t taskforge .
docker run --rm \
  -e LLM_PROVIDER=openai \
  -e LLM_API_KEY="$LLM_API_KEY" \
  -v /var/run/docker.sock:/var/run/docker.sock \
  -v "$(pwd)/output:/output" \
  taskforge generate --repo click --commit cf19179e8e2fd54c601378cec9e0d21bb12b6fb1 --count 5 --seed 42 --out /output
```

Or via Docker Compose CLI profile:

```bash
docker compose --profile cli run --rm factory generate --repo click --commit cf19179e8e2fd54c601378cec9e0d21bb12b6fb1 --count 5 --seed 42 --out /output
```

### 4. Local Python Environment & Tests

All dependencies in [backend/requirements.txt](backend/requirements.txt) are version-pinned. Note that `harbor==0.25.0` requires Python `>=3.12` (installed inside the Dockerfiles); host unit/integration tests run on Python 3.11+ inside `backend/.venv`:

```bash
cd backend
python -m venv .venv
pip install -r requirements.txt
pytest tests/test_harbor_pipeline.py -v
```

---

## Internal Unit-Test Fixtures & Host Constraints

- Legacy sample repositories (`shop-api`, `taskboard`, `inventory-service`) were moved to [backend/tests/fixtures/](backend/tests/fixtures/) and are **strictly internal unit-test fixtures**, never submission targets (`taskforge` refuses any non-allowlisted repo).
- Running container-based validation (`--sandbox docker` and `harbor run`) requires an active Linux Docker daemon; hosts without Docker fall back to `--sandbox auto` (`local_isolated`, recorded explicitly as `verified_in_docker=false` in `baseline.json` and `manifest.json`).
