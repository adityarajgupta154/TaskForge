# TaskForge: PRD for the Innodata AI Hackathon (Coding Task Factory)

**Track:** Challenge 01, Coding Task Factory\
**Deadline:** 6 Dec 2026\
**Build environment:** Google Antigravity (agent-first IDE)\
**Team size:** 1–4\
**Version:** 1.0

> How to use this PRD in Antigravity: paste the whole document into the first prompt. Then ask the agent to build one milestone at a time (Section 15). Do not ask it to build everything in one go.

---

## 1. Context and research summary

**What the hackathon asks for.** Build a reusable system that creates realistic software development tasks, each with requirements, a working reference solution and automated tests. The system must show evidence that it produces different, reliable and repeatable challenges. The example in the brief is a shopping app that gets a discount-code feature: the system writes the requirements, implements the feature and tests it.

**Judging weights (design every decision around these):**

| Criterion | Weight | What it means for us |
| --- | --- | --- |
| Working Implementation | 25% | A live end-to-end demo that runs from repo to validated task with no manual steps |
| Accuracy & Validation | 25% | Every task is proven valid by automated gates, with numbers to show it |
| Meaningful Variation | 20% | Tasks differ in feature type, difficulty and code area, and we measure this |
| Originality & Engineering | 15% | Clean architecture, strong ideas beyond "ask an LLM to write a task" |
| Practical Impact & Clarity | 15% | Clear UI, clear docs, and a story about how labs would use the output |

**What I found about Innodata and the event (research):**

- Innodata sells AI data engineering, model evaluation, benchmarks and trust-and-safety testing to large AI developers. It has also released datasets and evaluation systems for AI coding agents, and built judge frameworks for task success and behavior. So the people judging us care about **evaluation-grade tasks**, not toy apps.
- The same hackathon ran as a New York edition (14 Nov 2026) with the same two tracks, Coding Task Factory and Visual Task Factory. Its public description says teams use organizer-provided model APIs and AI coding assistants. It also says the judges value "evidence that your approach works beyond a single example" and prefer "a focused, reliable prototype" over "a polished product".
- The track question in that listing: "How can we automatically create realistic software-development tasks that are clear, solvable, and reliably testable?" That sentence is our product definition.

**Caveats to confirm on the registration page (I could not verify these):** exact submission format (repo link, demo video, slides?), which model APIs and credits are given to finalists, any rules on which LLM providers are allowed, and finale format. Build the system so the LLM provider can be swapped by changing one config value.

**Winning insight.** Most teams will build "LLM writes a task, LLM writes a test". That is the weak version. The winning version treats task generation like a **manufacturing line with quality control**: every task passes hard, automatic gates, and the dashboard shows pass rates, flakiness, mutation scores and diversity numbers. Accuracy (25%) and Variation (20%) together are 45% of the score, and both are won by measurement, not by prompts.

---

## 2. Product vision

**TaskForge** is a pipeline plus a web dashboard that takes any small or medium code repository and automatically produces a **batch of validated feature-development tasks**. Each task is a self-contained package that an AI coding agent could be evaluated on.

**One-line pitch:** "Point TaskForge at a repo. Get back dozens of diverse, solvable, deterministically tested coding tasks, each with proof that it is valid."

**Target users**

1. **Evaluation engineers at AI labs** who need coding benchmarks (the Innodata use case).
2. **Hackathon judges** who need to see it work in five minutes.
3. **Developers** who want practice tasks generated from their own codebase.

---

## 3. Goals and non-goals

**Goals**

- G1. Fully automatic pipeline: repo in, validated task packages out.
- G2. Every published task passes all validation gates (Section 7). Invalid tasks are rejected with a reason.
- G3. Measurable variation across tasks (feature type, difficulty, files touched, concepts).
- G4. Repeatability: the same seed gives the same task spec and the same validation verdict. Different seeds give different tasks.
- G5. A polished, easy-to-follow dashboard that tells the story during a 3-minute demo.
- G6. Works on at least 3 different repos in at least 2 languages (Python plus JavaScript/TypeScript), to prove generality.

**Non-goals**

- Not a full SWE-bench replacement. No large-scale infrastructure.
- Not a hosted multi-tenant SaaS. Auth can be minimal.
- Not supporting every language. Python is primary, JS/TS is secondary.

---

## 4. The task package (core output format)

Each generated task is a folder and a JSON record. This is the artifact judges will inspect, so make it clean.

```
tasks/<task_id>/
  task.json              # metadata, difficulty, tags, seed, scores
  requirements.md        # human-readable spec (user story, acceptance criteria, edge cases)
  repo_base/             # snapshot of repo BEFORE the feature (or a git ref)
  reference_solution.patch   # unified diff that implements the feature
  tests/                 # hidden tests that validate the feature
  visible_tests/         # optional subset shown to the solver
  validation_report.json # results of every gate, with logs
  run.sh                 # one command to reproduce validation in Docker
```

**task.json fields:** `task_id`, `repo_id`, `base_commit`, `title`, `feature_category`, `difficulty` (1–5), `estimated_files_touched`, `languages`, `seed`, `generator_model`, `created_at`, `gates` (pass/fail per gate), `metrics` (mutation score, coverage, flakiness, similarity score), `status` (draft, validated, rejected, published).

A task is **valid** only if tests fail on the base repo and pass with the reference solution (the standard "fail-to-pass" rule), and existing tests still pass ("pass-to-pass").

---

## 5. System architecture

```
[Repo Ingestion] -> [Codebase Analyzer] -> [Task Ideation Engine]
        -> [Spec Writer] -> [Reference Solver Agent] -> [Test Writer]
        -> [Sandbox Validator (gates)] -> [Quality Scorer]
        -> [Variation Engine / Dedup] -> [Task Library + Exporter]
                                   \-> [Dashboard UI]
```

### 5.1 Components

1. **Repo Ingestion.** Accepts a GitHub URL, a zip upload, or a bundled sample repo. Clones it, detects language and test framework, runs the existing tests to get a baseline. If baseline tests fail, the repo is flagged and cannot be used.
2. **Codebase Analyzer.** Builds a structured "repo map": file tree, modules, functions and classes (via tree-sitter or Python `ast`), routes/endpoints, data models, dependency graph, existing test coverage per file. Output is a compact JSON that fits in an LLM prompt.
3. **Task Ideation Engine.** Proposes feature ideas grounded in the repo map. Uses a **feature taxonomy** (Section 6) and a **seed** to force variety. Each idea includes: category, target modules, difficulty guess, and why it fits this codebase.
4. **Spec Writer.** Turns an idea into `requirements.md` with: background, user story, functional requirements, acceptance criteria (Given/When/Then), edge cases, explicit API/function signatures the solver must follow (so hidden tests can call them), and out-of-scope notes.
5. **Reference Solver Agent.** Implements the feature in a copy of the repo inside the sandbox. It loops: write code, run existing tests, fix errors. Output is `reference_solution.patch`.
6. **Test Writer.** Writes hidden tests from the **spec only** (not from the solution). This avoids tests that just mirror the implementation. A second pass checks that every acceptance criterion has at least one test (traceability matrix).
7. **Sandbox Validator.** Runs all gates in Docker with no network, CPU and memory limits and timeouts (Section 7).
8. **Quality Scorer.** Combines gate results and LLM-judge checks into a single quality score and a pass/fail decision.
9. **Variation Engine.** Tracks the task library, computes similarity between tasks, rejects near-duplicates, and chooses the next seed and category to fill coverage gaps.
10. **Task Library and Exporter.** Stores tasks, exports as ZIP, JSONL (benchmark-style), and a Markdown report.
11. **Dashboard (web UI).** Covered in Sections 9 and 10.

### 5.2 Recommended tech stack

| Layer | Choice | Reason |
| --- | --- | --- |
| Backend | Python 3.11, FastAPI | Fast to build, good async, easy LLM SDKs |
| Pipeline orchestration | Simple state machine in Python plus background worker (asyncio or RQ). Avoid heavy frameworks | Reliability and debuggability beat complexity |
| Sandbox | Docker (python:3.11-slim and node:20-slim images), `--network none`, resource limits | Reproducible and safe |
| Code analysis | Python `ast`, tree-sitter for JS/TS | Language-aware repo maps |
| Testing tools | pytest, pytest-cov, mutmut (or cosmic-ray) for Python; jest plus Stryker for JS if time allows | Gives mutation score evidence |
| DB | SQLite via SQLModel/SQLAlchemy (Postgres optional) | Zero setup |
| LLM layer | Provider-agnostic adapter (`LLMClient` interface) with retries, JSON-schema output, token and cost logging | Use organizer-provided APIs when given; fall back to any other key |
| Frontend | Next.js 14 (App Router), TypeScript, Tailwind CSS, shadcn/ui, Recharts, Framer Motion, Monaco diff viewer | Modern, fast, good looking |
| Realtime | Server-Sent Events or WebSocket for live pipeline logs | Impressive in demo |
| Packaging | docker-compose (backend, frontend, worker) plus one `make demo` command | Judges can run it |

---

## 6. Feature taxonomy (drives variation)

Task ideas must be drawn from a fixed, extensible taxonomy so we can prove coverage.

| Category | Examples (shopping app) |
| --- | --- |
| New feature (additive) | Discount codes, wishlist, order notes |
| Business-rule change | Free shipping above a threshold, tiered pricing |
| Validation and error handling | Reject negative quantities, input sanitization |
| Refactor with behavior preserved | Extract a pricing service, replace a loop with a strategy pattern |
| Bug fix from a seeded bug | Rounding error in tax, off-by-one in pagination |
| API extension | New endpoint with filters, sorting and pagination |
| Data and persistence | New model field plus migration, soft delete |
| Performance | Add caching, remove an N+1 query (must be testable deterministically) |
| Security | Add rate limiting, fix an injection issue |
| Concurrency and idempotency | Idempotent order submission |
| Integration | Add a webhook, a notification interface with a fake provider |

**Difficulty rubric (1–5).** Computed, not guessed: based on lines changed in the reference patch, number of files touched, number of distinct modules, whether a new abstraction is needed, number of edge cases in the spec, and the pass rate of baseline AI solvers (Section 8).

**Variation axes** that each task is tagged on: category, difficulty, language, code area (module), number of files, requirement style (user story vs. technical ticket vs. bug report), and test style (unit vs. integration vs. API).

---

## 7. Validation gates (this is where we win Accuracy, 25%)

A task moves to `validated` only if it passes **all hard gates**. Soft gates reduce the quality score.

**Hard gates**

| # | Gate | Check |
| --- | --- | --- |
| H1 | Baseline health | Existing repo tests pass on the base commit |
| H2 | Fail-to-pass | New hidden tests **fail** on the base repo (for the right reason, not an import error) |
| H3 | Reference passes | All hidden tests **pass** with the reference patch applied |
| H4 | No regression | Pre-existing tests still pass with the patch (pass-to-pass) |
| H5 | Determinism and flakiness | Run the full validation N=5 times (configurable). Results must be identical. Any flaky test rejects the task or quarantines that test |
| H6 | Isolation | Runs with no network, fixed timezone, fixed random seed, fixed clock where needed |
| H7 | Spec-test traceability | Every acceptance criterion maps to at least one test; no test checks behavior that is not in the spec |
| H8 | Patch applies cleanly | The patch applies to a fresh checkout of the base commit |

**Soft gates (scored)**

- S1. **Mutation score** of the reference solution against the hidden tests (target 70% or higher on changed lines). This proves the tests actually catch wrong implementations.
- S2. **Coverage** of changed lines (target 90% or higher).
- S3. **Spec clarity check.** An independent LLM "solver" reads only the requirements and the repo and tries to solve it. If it fails because the spec is ambiguous (not because the task is hard), the failure analyzer flags ambiguity.
- S4. **Solvability calibration.** Run 1–2 baseline solver agents (a small model and a stronger model) for k attempts. Record pass@k. Tasks that nobody can solve are flagged as possibly broken. Tasks that everyone solves are marked as easy.
- S5. **Anti-leak check.** The requirements must not contain the solution code or test code verbatim.
- S6. **Wrong-solution test.** Generate 3 deliberately wrong implementations (e.g., ignoring edge cases). The tests must fail all of them. This is a cheap, convincing proof of test quality.

**Failure handling.** When a gate fails, the system tries an automatic **repair loop** (max 2 retries) with the failure log fed back to the relevant agent. Each task stores its full attempt history.

**Headline metrics for the dashboard:** validation pass rate, repair success rate, mean mutation score, flakiness rate (target 0%), and cost and time per validated task.

---

## 8. Variation and repeatability (this wins Meaningful Variation, 20%)

1. **Seeded generation.** Every run takes a seed. The seed controls category selection, target module selection and style choices. Same seed gives the same idea spec (LLM temperature is low and outputs are cached by prompt hash). Different seeds give different tasks.
2. **Coverage-driven planning.** The Variation Engine keeps a matrix of category by module by difficulty and **picks the least-covered cell next**. The dashboard shows this matrix as a heatmap filling up.
3. **Duplicate detection.** Compute embeddings of the requirements and a structural fingerprint of the patch (files touched, AST diff shape). Reject tasks above a similarity threshold. Show a similarity matrix in the UI.
4. **Variant generation from one idea.** "Mutate" a task into harder or different variants: add a constraint, change a business rule, require backward compatibility, demand a specific API shape. This shows meaningful variation within a feature family.
5. **Multi-repo generality.** Run the pipeline on at least three repos: (a) a shopping app (matches the brief), (b) a different-domain Python app (e.g., library or task manager), (c) a JS/TS service. Report results per repo.
6. **Repeatability experiment (include in the demo).** Run the same seed twice and show an identical spec and identical gate results. Run five seeds and show five distinct tasks with a diversity score.

---

## 9. Functional requirements (the product)

Priority key: **P0** = must have, **P1** = should have, **P2** = nice to have.

### 9.1 Repo management

- FR-1 (P0). Add a repo by bundled sample, GitHub URL or zip upload.
- FR-2 (P0). Auto-detect language, framework and test command. Allow manual override.
- FR-3 (P0). Run baseline tests and show the result.
- FR-4 (P1). Interactive repo map visualization (tree or graph).
- FR-5 (P2). Choose which folders the generator may touch.

### 9.2 Generation

- FR-6 (P0). "Generate batch" form: repo, number of tasks (1–20), seed, difficulty range, categories, languages.
- FR-7 (P0). Live pipeline view showing each stage per task (Ideation, Spec, Solve, Tests, Validate, Score) with streaming logs.
- FR-8 (P0). Automatic repair loop with visible retry history.
- FR-9 (P1). Cancel and resume a run.
- FR-10 (P1). Cost and token tracker per task and per run.
- FR-11 (P2). "Surprise me" mode that picks the least-covered category automatically.

### 9.3 Task library and detail

- FR-12 (P0). Library table with filters (repo, category, difficulty, status) and search.
- FR-13 (P0). Task detail page with tabs: Requirements, Reference Patch (diff viewer), Tests, Validation Report, Metrics, Attempt History.
- FR-14 (P0). One-click **Re-validate** that reruns all gates and shows pass or fail live.
- FR-15 (P1). Copy-paste reproduction command (`./run.sh`).
- FR-16 (P1). Manual edit of requirements, then re-run tests (human-in-the-loop).
- FR-17 (P1). Mark a task as approved, rejected or needs review.

### 9.4 Evaluation playground (extra feature to stand out)

- FR-18 (P1). **Solver Arena.** Run an AI agent (any configured model) against a task in the sandbox, then grade with hidden tests and show pass or fail, time and tokens. This turns TaskForge from a generator into an **evaluation harness**, which matches Innodata's business.
- FR-19 (P1). Leaderboard of models by pass@1 across the task set, broken down by category and difficulty.
- FR-20 (P2). Paste your own solution diff and grade it.

### 9.5 Analytics

- FR-21 (P0). Overview dashboard with KPIs (tasks generated, validated, rejection reasons, mean mutation score, flaky rate).
- FR-22 (P0). Variation view: coverage heatmap (category by difficulty), distribution charts, similarity matrix.
- FR-23 (P1). Rejection funnel chart (generated to passed H1 to H2 to H3 and so on).
- FR-24 (P1). Repeatability report (same seed twice comparison).

### 9.6 Export

- FR-25 (P0). Export one task as ZIP, a batch as ZIP.
- FR-26 (P0). Export the library as JSONL in a SWE-bench-like schema.
- FR-27 (P1). Auto-generated Markdown or PDF report for judges ("Evidence Pack") with all metrics and charts.

### 9.7 Settings

- FR-28 (P0). Configure LLM provider, model names and API keys (stored in `.env` and shown masked in UI).
- FR-29 (P1). Configure thresholds (mutation target, flakiness runs, similarity limit).
- FR-30 (P1). Light and dark theme.

---

## 10. UI/UX specification

**Design direction:** a modern developer tool with a calm, focused look, similar in feel to Linear, Vercel and GitHub. Clean, spacious, data-first. Dark mode as the default with a polished light mode.

**Design system**

- Font: Inter for UI, JetBrains Mono for code.
- Colors (dark): background `#0B0D12`, surface `#12151C`, border `#232733`, primary accent indigo `#6366F1`, success `#22C55E`, warning `#F59E0B`, danger `#EF4444`, info `#38BDF8`. Light mode inverts surfaces and keeps accents.
- Radius 12px on cards, 8px on inputs. Soft shadows only in light mode.
- Status chips with consistent colors: Draft (gray), Running (blue, pulsing), Validated (green), Rejected (red), Needs review (amber).
- Micro-interactions with Framer Motion: stage transitions, number count-ups on KPIs, smooth chart loading. Keep them subtle.
- Accessibility: WCAG AA contrast, keyboard navigation, visible focus rings, ARIA labels on charts.
- Responsive down to tablet. Desktop is the primary target.

**Navigation (left sidebar):** Overview, Repositories, Generate, Task Library, Arena, Analytics, Exports, Settings. Top bar has a global search (Cmd+K command palette), theme toggle and the current run status.

### 10.1 Screens

**Screen 1: Overview (home).**

- Hero strip with the product name and a primary button "Generate tasks".
- Four KPI cards: Tasks validated, Validation pass rate, Mean mutation score, Flaky tests (0).
- Mini charts: tasks over time, category distribution (donut), difficulty histogram.
- "Recent runs" list with status and quick links.
- "Evidence Pack" card with a download button.

**Screen 2: Repositories.**

- Cards for each repo showing language, size, baseline test status and a coverage ring.
- "Add repository" modal with three tabs (Sample, GitHub URL, Upload).
- Repo detail page with a collapsible file tree, a repo map graph and the baseline test output.

**Screen 3: Generate (wizard).**

- Step 1: pick a repo. Step 2: set options (count, seed with a dice button for random, difficulty slider, category checkboxes). Step 3: review and launch.
- Estimated time and cost shown before launch.

**Screen 4: Live Run view (the demo hero screen).**

- Left: a vertical list of task cards, each with a horizontal stepper (Ideate, Spec, Solve, Tests, Validate, Score) where the current step pulses.
- Right: streaming terminal-style log with filters (info, warn, error) and a toggle for raw LLM prompts.
- Top: progress bar for the whole batch and counters (passed, repairing, rejected).
- When a gate fails and the repair loop starts, show an amber "Repairing (1/2)" badge. This makes reliability visible.

**Screen 5: Task Library.**

- Data table with columns: ID, Title, Category, Difficulty (5-dot indicator), Status, Mutation score, pass@k, Files touched, Created. Sort, filter, multi-select export.
- Toggle between Table and Card grid.

**Screen 6: Task Detail.**

- Header: title, status chip, difficulty, tags, action buttons (Re-validate, Run in Arena, Export).
- A **gate checklist** row of 8 hard gates as green or red pills, clickable to see logs.
- Tabs: Requirements (rendered Markdown), Reference Patch (Monaco side-by-side diff), Hidden Tests (code view with a traceability matrix linking acceptance criteria to tests), Validation Report (per-run table showing 5 identical runs), Metrics (mutation, coverage, similarity to nearest task), History (every attempt and repair).

**Screen 7: Arena.**

- Pick a task and a model, then press Run. Show agent steps, final diff, test results and score.
- Leaderboard table with a bar chart by category.

**Screen 8: Analytics.**

- Variation heatmap (category by difficulty by cell count), similarity matrix, language and repo breakdown, rejection funnel, cost per validated task, repeatability panel (seed A vs seed A vs seed B).

**Screen 9: Exports and Settings.** As described in FR-25 to FR-30.

**Empty, loading and error states.** Every screen gets a friendly empty state with an illustration and one clear action, skeleton loaders (no blank flashes) and plain-language error messages with a retry.

**Demo mode.** A "Load demo data" button pre-fills the library with 15+ precomputed tasks, so the UI looks full even if the live API is slow during the finale. Keep this clearly labeled as pre-generated.

---

## 11. Sample repositories (build these first)

1. **`shop-api` (Python, FastAPI).** Products, cart, orders, users, simple pricing logic, about 1,500 lines, with a decent existing test suite. This matches the brief's discount-code example. Include a few realistic imperfections so bug-fix tasks are possible.
2. **`taskboard` (Python, Flask or FastAPI).** Projects, tasks, assignees and due dates. A different domain for generality.
3. **`inventory-service` (Node/TypeScript, Express plus Jest).** Proves multi-language support. If time is short, ship it as P1 and use one more Python repo instead.

All sample repos must be pinned, deterministic and fast to test (full suite under 10 seconds).

---

## 12. Non-functional requirements

- **Reliability.** The pipeline must never leave a task in a limbo state. Every stage has a timeout and a defined failure outcome.
- **Reproducibility.** `docker compose up` plus `make demo` runs everything on a clean machine. Pin all dependency versions. Log the model name, prompt hash and seed for every LLM call.
- **Security.** Generated code runs **only** inside the sandbox with no network, a non-root user, read-only mounts where possible, and CPU, memory and time limits. Never execute generated code on the host. Keep API keys out of the repo.
- **Performance.** Target 3–6 minutes per validated task end-to-end. Run tasks in a batch in parallel (configurable concurrency).
- **Cost control.** Cache LLM responses by prompt hash. Show cost per task. Add a hard budget cap per run.
- **Observability.** Structured logs, per-stage timings and a debug bundle download for any failed task.
- **Testing our own system.** Unit tests for the validator, the variation engine and the exporter. One end-to-end smoke test that runs on a tiny repo. This also counts as evidence of engineering quality.

---

## 13. LLM prompting strategy (important for quality)

1. **Structured outputs everywhere.** Each agent returns JSON that is validated against a schema (Pydantic). Reject and retry on invalid JSON.
2. **Separation of roles.** The Test Writer never sees the reference solution. The Spec Writer never sees the tests. This avoids circular tests and leaks.
3. **Grounding.** Always include the repo map plus the relevant source files. Tell the model to use only functions and files that exist.
4. **Interface pinning.** The spec must state exact function names, signatures, route paths and error behaviors that hidden tests rely on. This is the most common reason generated tasks become unsolvable by other agents.
5. **Low temperature for repeatability** (for example 0.2), plus caching. Use higher temperature only in the ideation step, controlled by the seed.
6. **Failure-aware repair prompts.** Feed back the exact failing output, not a vague "fix it".
7. **LLM-as-judge rubric** for spec clarity, realism and ambiguity, with a scored checklist, not a free-form opinion.

---

## 14. Evidence plan for the demo and submission

Produce an **Evidence Pack** (auto-generated) with:

1. Number of tasks generated, validated and rejected, with rejection reasons.
2. Per-gate pass rates and the repair success rate.
3. Mutation score and coverage distributions.
4. Flakiness proof: 5 identical runs per task.
5. Wrong-solution test results (tests reject all 3 bad implementations).
6. Variation heatmap, similarity matrix and diversity score.
7. Repeatability experiment (same seed twice, identical output).
8. Cross-repo results (3 repos, 2 languages).
9. Solver Arena results: pass@1 for at least two models, showing the difficulty range is meaningful.
10. Cost and time per validated task.

**Suggested 3-minute demo script**

1. (20s) Problem and pitch: "Evaluating AI coders needs trustworthy tasks. We manufacture them with quality control."
2. (60s) Live run on `shop-api`: watch the stepper and logs, show a repair loop.
3. (45s) Open one task: requirements, diff, tests, the 8 green gate pills.
4. (30s) Variation heatmap and the same-seed repeatability proof.
5. (25s) Arena: two models attempt the task and get graded.
6. (20s) Evidence Pack and close with the practical impact.

---

## 15. Milestones (build order for Antigravity)

The deadline is 6 Dec 2026, so the plan is compressed. If you have 3–4 days, follow this order and **never start a later milestone before the earlier one works end-to-end**.

| Milestone | Scope | Priority |
| --- | --- | --- |
| M0. Skeleton | Monorepo (`/backend`, `/frontend`, `/sample_repos`, `/tasks`), docker-compose, `.env.example`, LLM client adapter, DB models | P0 |
| M1. Sandbox and validator | Docker runner, gates H1–H5 and H8, JSON report. Test it with a **hand-written** task first | P0 |
| M2. Core pipeline | Repo analyzer, ideation, spec, solver, test writer, repair loop, one validated task from `shop-api` | P0 |
| M3. Dashboard v1 | Overview, Generate, Live Run, Task Library, Task Detail with gate pills | P0 |
| M4. Variation | Seeds, taxonomy, coverage planner, similarity check, heatmap | P0 |
| M5. Quality evidence | Mutation score, wrong-solution test, flakiness run, traceability matrix | P0 |
| M6. Second and third repos | `taskboard`, `inventory-service`, cross-repo stats | P1 |
| M7. Arena and leaderboard | Solver agent runner plus pass@k | P1 |
| M8. Evidence Pack and export | JSONL, ZIP, Markdown report, demo data loader | P0 |
| M9. Polish | Animations, empty states, dark and light theme, README, demo video | P1 |

**Suggested 4-day split (2–4 Dec plus the final day):**

- Day 1: M0, M1, start M2.
- Day 2: finish M2, M3 and the first real validated tasks.
- Day 3: M4, M5 and M8 (these carry the most points), start M6.
- Day 4 (final): M7 if time allows, M9 polish, demo video, README, submission. Leave the last few hours for **no new features, only bug fixes**.

If you are short on time, cut in this order: JS repo, Arena, PDF report, light theme. Never cut: validation gates, variation proof, and the live demo path.

---

## 16. Acceptance criteria (definition of done)

- [ ] `make demo` starts everything on a clean machine and opens the dashboard.
- [ ] One click generates at least 5 tasks on `shop-api`, and at least 80% of them reach `validated` with no manual edits.
- [ ] Every validated task has: requirements, reference patch, hidden tests, validation report and a working `run.sh`.
- [ ] All 8 hard gates pass for every published task, and 5 repeated runs give identical results.
- [ ] Mean mutation score at or above 70% across validated tasks.
- [ ] Tasks span at least 6 categories and at least 3 difficulty levels, with the heatmap showing it.
- [ ] No pair of published tasks exceeds the similarity threshold.
- [ ] Same seed gives an identical task spec. Different seeds give different tasks.
- [ ] At least 2 repos (ideally 3) processed, with at least 2 languages if possible.
- [ ] Evidence Pack downloads with all ten sections.
- [ ] README explains setup, architecture and how each judging criterion is met.
- [ ] A 3-minute demo video is recorded as a backup in case live demo fails.

---

## 17. Risks and mitigations

| Risk | Mitigation |
| --- | --- |
| LLM-written tests are flaky or wrong | Gates H2, H3, H5, S6, and the repair loop |
| Tasks are unsolvable because the spec is vague | Interface pinning, S3 ambiguity check, solvability calibration |
| Tasks are too similar | Coverage planner, similarity rejection, variant generator |
| API rate limits or outages during demo | Response cache, demo data loader, recorded video |
| Sandbox is slow | Prebuilt Docker images, dependency layer caching, small sample repos |
| Scope creep | Strict P0, P1, P2 order and the cut list in Section 15 |
| Unclear submission rules | Re-read the portal and confirm format on day 1 |

---

## 18. Instructions for the Antigravity agent

Paste this section as your working rules:

1. Build **one milestone at a time** in the order of Section 15. After each milestone, run the tests and show me the results before moving on.
2. Use the tech stack in Section 5.2 unless there is a strong reason not to, and tell me why if you deviate.
3. Write code with types, docstrings and small modules. Add unit tests for the validator, variation engine and exporter.
4. Never run generated code outside the Docker sandbox.
5. All LLM calls go through the `LLMClient` adapter with caching, JSON-schema validation, retries and cost logging.
6. For the frontend, follow the design system in Section 10 exactly. Build reusable components (KpiCard, StatusChip, GatePills, StageStepper, DiffViewer, HeatmapGrid). Add loading, empty and error states to every screen.
7. Prefer a working, simple solution over a clever one. A reliable prototype beats an unfinished ambitious one.
8. Keep a `docs/DECISIONS.md` file with short notes on architecture choices, and a `README.md` that maps features to the judging criteria.
9. Before each milestone, list the files you plan to create, then proceed.
