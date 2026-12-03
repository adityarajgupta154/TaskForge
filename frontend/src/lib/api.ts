import type {
  ArenaLeaderboard,
  ArenaRunDetail,
  CoverageAnalytics,
  HealthDetails,
  DiversityAnalytics,
  FunnelAnalytics,
  OverviewAnalytics,
  PerRepoAnalytics,
  RepeatabilityComparison,
  Repo,
  RepoMapResponse,
  Run,
  SettingsConfig,
  SimilarityAnalytics,
  TaskDetail,
  TaskSummary
} from "@/lib/types";

export const API_BASE =
  process.env.NEXT_PUBLIC_API_URL?.replace(/\/$/, "") || "http://localhost:8000";

export class ApiError extends Error {
  status: number;
  constructor(message: string, status: number) {
    super(message);
    this.status = status;
  }
}

async function request<T>(path: string, init?: RequestInit): Promise<T> {
  const res = await fetch(`${API_BASE}${path}`, {
    ...init,
    headers: {
      ...(init?.body instanceof FormData ? {} : { "Content-Type": "application/json" }),
      ...(init?.headers || {})
    },
    cache: "no-store"
  });

  if (!res.ok) {
    let msg = `Request failed (${res.status})`;
    try {
      const errBody = await res.json();
      msg = errBody?.error?.message || errBody?.detail || msg;
    } catch {
      // ignore parse failure
    }
    throw new ApiError(msg, res.status);
  }
  return (await res.json()) as T;
}

export const api = {
  getHealth: () => request<{ status: string; llm_provider: string }>("/health"),
  getOverview: () => request<OverviewAnalytics>("/analytics/overview"),

  listRepos: () => request<Repo[]>("/repos"),
  getRepo: (id: string) => request<Repo>(`/repos/${encodeURIComponent(id)}`),
  getRepoMap: (id: string) => request<RepoMapResponse>(`/repos/${encodeURIComponent(id)}/map`),
  createRepo: (payload: {
    name?: string;
    source_type: "sample" | "github" | "zip";
    source_uri: string;
    language?: string;
    framework?: string;
    test_command?: string;
  }) =>
    request<Repo>("/repos", {
      method: "POST",
      body: JSON.stringify(payload)
    }),
  uploadRepoZip: (formData: FormData) =>
    request<Repo>("/repos/upload", {
      method: "POST",
      body: formData
    }),

  listRuns: (repoId?: string) =>
    request<Run[]>(repoId ? `/runs?repo_id=${encodeURIComponent(repoId)}` : "/runs"),
  getRun: (id: string) => request<Run>(`/runs/${encodeURIComponent(id)}`),
  createRun: (payload: {
    repo_id: string;
    count: number;
    seed: number;
    difficulty_min: number;
    difficulty_max: number;
    categories: string[];
    concurrency: number;
    planner_mode: "coverage" | "seeded";
    run_soft_gates: boolean;
  }) =>
    request<Run>("/runs", {
      method: "POST",
      body: JSON.stringify(payload)
    }),
  cancelRun: (id: string) => request<Run>(`/runs/${encodeURIComponent(id)}/cancel`, { method: "POST" }),
  resumeRun: (id: string) => request<Run>(`/runs/${encodeURIComponent(id)}/resume`, { method: "POST" }),

  listTasks: (params?: {
    run_id?: string;
    repo_id?: string;
    category?: string;
    difficulty?: number;
    status?: string;
    q?: string;
    limit?: number;
  }) => {
    const qs = new URLSearchParams();
    if (params?.repo_id) qs.set("repo_id", params.repo_id);
    if (params?.category) qs.set("category", params.category);
    if (params?.difficulty) qs.set("difficulty", String(params.difficulty));
    if (params?.status) qs.set("status", params.status);
    if (params?.q) qs.set("q", params.q);
    if (params?.limit) qs.set("limit", String(params.limit));
    const suffix = qs.toString() ? `?${qs.toString()}` : "";
    return request<TaskSummary[]>(`/tasks${suffix}`);
  },
  getTask: (id: string) => request<TaskDetail>(`/tasks/${encodeURIComponent(id)}`),
  patchTask: (id: string, payload: { curation_status?: string; requirements_md?: string }) =>
    request<TaskDetail>(`/tasks/${encodeURIComponent(id)}`, {
      method: "PATCH",
      body: JSON.stringify(payload)
    }),
  revalidateTask: (id: string) =>
    request<TaskDetail>(`/tasks/${encodeURIComponent(id)}/revalidate`, { method: "POST" }),
  revalidateTaskStreamUrl: (id: string) =>
    `${API_BASE}/tasks/${encodeURIComponent(id)}/revalidate/stream`,
  exportTaskZipUrl: (id: string) =>
    `${API_BASE}/exports/tasks/${encodeURIComponent(id)}/zip`,
  exportBatchZip: async (taskIds: string[]) => {
    const res = await fetch(`${API_BASE}/exports/batch/zip`, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ task_ids: taskIds })
    });
    if (!res.ok) throw new ApiError(`Batch export failed (${res.status})`, res.status);
    return res.blob();
  },

  loadDemoData: () =>
    request<{ loaded: number; total_demo_tasks: number }>("/demo/load", {
      method: "POST"
    }),

  getCoverage: (repoId?: string) =>
    request<CoverageAnalytics>(
      repoId ? `/analytics/coverage?repo_id=${encodeURIComponent(repoId)}` : "/analytics/coverage"
    ),
  getSimilarity: (repoId?: string) =>
    request<SimilarityAnalytics>(
      repoId ? `/analytics/similarity?repo_id=${encodeURIComponent(repoId)}` : "/analytics/similarity"
    ),
  getDiversity: (repoId?: string) =>
    request<DiversityAnalytics>(
      repoId ? `/analytics/diversity?repo_id=${encodeURIComponent(repoId)}` : "/analytics/diversity"
    ),
  getFunnel: (repoId?: string) =>
    request<FunnelAnalytics>(
      repoId ? `/analytics/funnel?repo_id=${encodeURIComponent(repoId)}` : "/analytics/funnel"
    ),
  getPerRepo: () => request<PerRepoAnalytics>("/analytics/per-repo"),
  compareRepeatability: (runAId: string, runBId: string) =>
    request<RepeatabilityComparison>("/analytics/repeatability", {
      method: "POST",
      body: JSON.stringify({ run_a_id: runAId, run_b_id: runBId })
    }),

  getSettings: () => request<SettingsConfig>("/settings"),
  updateSettings: (payload: Partial<SettingsConfig> & { llm_api_key?: string }) =>
    request<SettingsConfig>("/settings", {
      method: "PUT",
      body: JSON.stringify(payload)
    }),

  fetchEvidencePackText: async () => {
    const res = await fetch(`${API_BASE}/exports/evidence-pack`, { cache: "no-store" });
    if (!res.ok) throw new ApiError(`Failed to fetch Evidence Pack (${res.status})`, res.status);
    return res.text();
  },
  jsonlUrl: (status: string = "validated") =>
    `${API_BASE}/exports/jsonl?status=${encodeURIComponent(status)}`,
  evidencePackUrl: `${API_BASE}/exports/evidence-pack`,

  runArena: (payload: { task_id: string; model: string; k_attempts?: number }) =>
    request<ArenaRunDetail>("/arena/run", {
      method: "POST",
      body: JSON.stringify(payload)
    }),
  gradeArenaDiff: (payload: { task_id: string; patch_text: string; label?: string }) =>
    request<ArenaRunDetail>("/arena/grade-diff", {
      method: "POST",
      body: JSON.stringify(payload)
    }),
  listArenaRuns: (params?: { task_id?: string; model?: string; limit?: number }) => {
    const qs = new URLSearchParams();
    if (params?.task_id) qs.set("task_id", params.task_id);
    if (params?.model) qs.set("model", params.model);
    if (params?.limit) qs.set("limit", String(params.limit));
    const suffix = qs.toString() ? `?${qs.toString()}` : "";
    return request<ArenaRunDetail[]>(`/arena/runs${suffix}`);
  },
  getArenaLeaderboard: (includeManual: boolean = false) =>
    request<ArenaLeaderboard>(`/arena/leaderboard?include_manual=${includeManual}`),
  getHealthDetails: () => request<HealthDetails>("/health/details")
};
