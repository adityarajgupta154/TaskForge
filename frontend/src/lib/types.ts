/** Shared TypeScript contracts matching the TaskForge FastAPI backend. */

export interface Repo {
  id: string;
  name: string;
  source_type: "sample" | "github" | "zip";
  source_uri: string;
  local_path: string;
  base_commit: string;
  language: string;
  framework: string;
  test_command: string;
  baseline_status: "pending" | "passed" | "failed" | "error";
  baseline_test_count: number;
  baseline_output: string;
  loc_count: number;
  created_at: string;
}

export interface RepoModule {
  module: string;
  path: string;
  loc: number;
  docstring: string;
  imports: string[];
  classes: { name: string; bases: string[]; lineno: number }[];
  functions: { name: string; signature: string; lineno: number; is_async: boolean }[];
  coverage_pct: number | null;
}

export interface RepoMapPayload {
  repo_name: string;
  language: string;
  framework: string;
  total_files: number;
  total_loc: number;
  file_tree: string[];
  modules: RepoModule[];
  routes: { method: string; path: string; handler: string; module: string; lineno: number }[];
  data_models: { name: string; kind: string; module: string; fields: string[] }[];
  dependency_graph: { source: string; target: string }[];
  test_coverage: Record<string, number | null>;
}

export interface RepoMapResponse {
  repo_id: string;
  estimated_tokens: number;
  trimmed: boolean;
  repo_map: RepoMapPayload;
}

export interface RunCounters {
  total: number;
  validated: number;
  rejected: number;
  needs_review: number;
  repairing: number;
  running: number;
}

export interface Run {
  id: string;
  repo_id: string;
  seed: number;
  target_count: number;
  difficulty_min: number;
  difficulty_max: number;
  categories: string[];
  planner_mode: "coverage" | "seeded";
  concurrency: number;
  status: "queued" | "running" | "completed" | "failed" | "cancelled";
  budget_cap_usd: number;
  total_cost_usd: number;
  total_tokens: number;
  counters: RunCounters;
  started_at: string | null;
  finished_at: string | null;
  created_at: string;
}

export interface RunEvent {
  id: number;
  run_id: string;
  task_id?: string | null;
  level: "info" | "warn" | "error";
  event_type: "stage_change" | "log" | "gate_result" | "repair_attempt" | "counters" | "done";
  stage: string;
  message: string;
  payload: Record<string, unknown>;
  created_at?: string;
}

export interface TaskSummary {
  id: string;
  run_id: string | null;
  repo_id: string;
  title: string;
  feature_category: string;
  difficulty: number;
  curation_status: "draft" | "running" | "validated" | "rejected" | "needs_review" | "published";
  pipeline_stage: string;
  pipeline_state: string;
  quality_score: number;
  estimated_files_touched: number;
  similarity_max: number;
  is_demo: boolean;
  metrics: {
    mutation_score?: number | null;
    coverage?: number | null;
    flakiness_rate?: number;
    wrong_solutions_rejected?: number;
    wrong_solutions_total?: number;
    pass_at_k?: number | null;
    clarity?: string | null;
    quality_score?: number;
    quality_breakdown?: Record<string, number>;
  };
  gates: Record<string, boolean>;
  created_at: string;
}

export interface GateResultDetail {
  gate_code: string;
  gate_type: "hard" | "soft";
  passed: boolean;
  score: number | null;
  details: Record<string, unknown>;
  log_excerpt: string;
}

export interface AttemptDetail {
  attempt_number: number;
  failed_stage: string;
  repair_target: string;
  error_summary: string;
  duration_sec: number;
}

export interface TaskDetail extends TaskSummary {
  base_commit: string;
  seed: number;
  generator_model: string;
  rejection_reason: string;
  nearest_task_id: string | null;
  package_dir: string;
  duration_sec: number;
  requirements_md: string;
  reference_patch: string;
  hidden_tests: Record<string, string>;
  traceability_matrix: {
    passed?: boolean;
    reason?: string;
    ac_to_tests?: Record<string, string[]>;
    missing_acs?: string[];
    extra_behavior_flags?: string[];
    entries?: { criterion_id: string; test_names: string[] }[];
  };
  validation_report: {
    task_id?: string;
    passed?: boolean;
    failed_gate?: string | null;
    duration_sec?: number;
    flakiness_runs?: number;
    validated_at?: string;
    quality_score?: number;
    decision?: string;
    gates?: GateResultDetail[];
  };
  gate_results: GateResultDetail[];
  attempts: AttemptDetail[];
}

export interface CoverageAnalytics {
  categories: string[];
  difficulties: number[];
  modules: string[];
  heatmap: Record<string, Record<string, number>>;
  total_cells_3d: number;
  covered_cells_3d: number;
  validated_tasks: number;
  recommended_next?: {
    category: string;
    target_module: string;
    target_difficulty: number;
  };
}

export interface SimilarityAnalytics {
  task_ids: string[];
  titles: string[];
  matrix: number[][];
  threshold: number;
  pairs_above_threshold: number;
}

export interface DiversityAnalytics {
  task_count: number;
  diversity_score: number;
  unique_categories: number;
  unique_difficulties: number;
  unique_modules: number;
  mean_pairwise_similarity: number;
  category_distribution: Record<string, number>;
  difficulty_distribution: Record<string, number>;
}

export interface FunnelAnalytics {
  stages: { stage: string; count: number }[];
}

export interface PerRepoMetric {
  repo_id: string;
  repo_name: string;
  language: string;
  framework: string;
  baseline_status: string;
  baseline_test_count: number;
  loc_count: number;
  tasks_generated: number;
  tasks_validated: number;
  tasks_rejected: number;
  validation_pass_rate: number;
  mean_mutation_score: number;
  mean_coverage_pct: number;
  mean_quality_score: number;
  diversity_score: number;
  unique_categories: number;
  unique_difficulties: number;
}

export interface PerRepoAnalytics {
  repos: PerRepoMetric[];
}

export interface RepeatabilityComparison {
  run_a_id: string;
  run_b_id: string;
  identical: boolean;
  comparisons: {
    task_a_id: string;
    task_b_id: string;
    seed_a: number;
    seed_b: number;
    identical_spec: boolean;
    identical_status: boolean;
  }[];
}

export interface SettingsConfig {
  llm_provider: string;
  llm_api_key_masked: string;
  llm_base_url: string;
  llm_model: string;
  llm_fast_model: string;
  llm_strong_model: string;
  run_budget_cap_usd: number;
  sandbox_timeout_sec: number;
  sandbox_memory_limit: string;
  sandbox_cpu_limit: number;
  flakiness_runs: number;
  similarity_threshold: number;
  mutation_target_pct: number;
  coverage_target_pct: number;
  min_quality_score: number;
  calibration_k: number;
  pipeline_concurrency: number;
}

export interface OverviewAnalytics {
  tasks_generated: number;
  tasks_validated: number;
  tasks_rejected: number;
  validation_pass_rate: number;
  repair_success_rate: number;
  mean_mutation_score: number;
  mean_coverage_pct: number;
  flakiness_rate: number;
  total_cost_usd: number;
  cost_per_validated_task: number;
  rejection_reasons: Record<string, number>;
  category_distribution: Record<string, number>;
  difficulty_distribution: Record<string, number>;
  recent_runs: {
    id: string;
    repo_id: string;
    seed: number;
    target_count: number;
    status: string;
    total_cost_usd: number;
    created_at: string;
  }[];
}

export interface ArenaStep {
  step: string;
  status: string;
  summary: string;
  duration_sec: number;
}

export interface ArenaTestCase {
  nodeid: string;
  classname: string;
  name: string;
  status: string;
  duration_sec: number;
  message: string;
}

export interface ArenaTestResults {
  passed?: boolean;
  hidden_passed?: boolean;
  regression_passed?: boolean;
  reason?: string;
  total?: number;
  tests_passed?: number;
  failed?: number;
  errors?: number;
  cases?: ArenaTestCase[];
  logs?: string;
}

export interface ArenaRunDetail {
  id: string;
  task_id: string;
  task_title: string;
  repo_id: string;
  model: string;
  mode: "model" | "pasted_diff";
  k_attempts: number;
  passes_count: number;
  passed: boolean;
  pass_at_1: number;
  pass_at_k: number;
  duration_sec: number;
  input_tokens: number;
  output_tokens: number;
  cost_usd: number;
  patch_text: string;
  steps: ArenaStep[];
  test_results: ArenaTestResults;
  error_message: string;
  created_at: string;
}

export interface LeaderboardModelRow {
  model: string;
  runs: number;
  tasks_evaluated: number;
  passed_count: number;
  pass_at_1_pct: number;
  pass_at_k_pct: number;
  avg_duration_sec: number;
  total_tokens: number;
  total_cost_usd: number;
}

export interface LeaderboardCategoryRow {
  model: string;
  category: string;
  runs: number;
  passed: number;
  pass_at_1_pct: number;
}

export interface LeaderboardDifficultyRow {
  model: string;
  difficulty: number;
  runs: number;
  passed: number;
  pass_at_1_pct: number;
}

export interface ArenaLeaderboard {
  total_runs: number;
  models: LeaderboardModelRow[];
  by_category: LeaderboardCategoryRow[];
  by_difficulty: LeaderboardDifficultyRow[];
}

export interface HealthCheckItem {
  name: string;
  status: "ok" | "warn" | "error";
  detail: string;
  fix_hint: string;
}

export interface HealthDetails {
  status: "ok" | "degraded";
  checks: HealthCheckItem[];
}
