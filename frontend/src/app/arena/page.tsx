"use client";

import React, { Suspense, useCallback, useEffect, useMemo, useState } from "react";
import { useSearchParams } from "next/navigation";
import {
  CheckCircle2,
  Clock,
  Code2,
  Cpu,
  Play,
  ShieldCheck,
  Swords,
  Trophy,
  XCircle
} from "lucide-react";
import {
  Bar,
  BarChart,
  Legend,
  ResponsiveContainer,
  Tooltip,
  XAxis,
  YAxis
} from "recharts";
import { DiffViewer } from "@/components/DiffViewer";
import { EmptyState, ErrorState, PageSkeleton } from "@/components/States";
import { StatusChip } from "@/components/StatusChip";
import { Button, Card, Input } from "@/components/ui/primitives";
import { api } from "@/lib/api";
import type { ArenaLeaderboard, ArenaRunDetail, TaskSummary } from "@/lib/types";
import { cn } from "@/lib/utils";

const MODEL_PRESETS = ["gpt-4o", "gpt-4o-mini", "gemini-2.5-pro", "gemini-2.5-flash"];
const MODEL_COLORS = ["#6366F1", "#22C55E", "#38BDF8", "#F59E0B", "#EC4899"];

function ArenaInner() {
  const searchParams = useSearchParams();
  const initialTaskId = searchParams.get("taskId") || "";

  const [tasks, setTasks] = useState<TaskSummary[]>([]);
  const [runs, setRuns] = useState<ArenaRunDetail[]>([]);
  const [leaderboard, setLeaderboard] = useState<ArenaLeaderboard | null>(null);
  const [selectedRun, setSelectedRun] = useState<ArenaRunDetail | null>(null);

  const [mode, setMode] = useState<"model" | "diff">("model");
  const [taskId, setTaskId] = useState(initialTaskId);
  const [model, setModel] = useState("gpt-4o");
  const [customModel, setCustomModel] = useState("");
  const [kAttempts, setKAttempts] = useState(1);
  const [pastedPatch, setPastedPatch] = useState("");
  const [diffLabel, setDiffLabel] = useState("manual-diff");

  const [loading, setLoading] = useState(true);
  const [running, setRunning] = useState(false);
  const [error, setError] = useState<string | null>(null);

  const load = useCallback(async () => {
    setLoading(true);
    setError(null);
    try {
      const [taskList, runList, lb] = await Promise.all([
        api.listTasks({ status: "validated", limit: 150 }),
        api.listArenaRuns({ limit: 30 }),
        api.getArenaLeaderboard(false)
      ]);
      setTasks(taskList);
      setRuns(runList);
      setLeaderboard(lb);
      if (!taskId && taskList.length > 0) {
        setTaskId(initialTaskId || taskList[0].id);
      }
      if (!selectedRun && runList.length > 0) {
        setSelectedRun(runList[0]);
      }
    } catch (err) {
      setError(err instanceof Error ? err.message : "Failed to load Solver Arena.");
    } finally {
      setLoading(false);
    }
  }, [initialTaskId, selectedRun, taskId]);

  useEffect(() => {
    load();
  }, [load]);

  const handleRunSolver = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!taskId) return;
    setRunning(true);
    setError(null);
    try {
      const targetModel = customModel.trim() || model;
      const created = await api.runArena({
        task_id: taskId,
        model: targetModel,
        k_attempts: kAttempts
      });
      setSelectedRun(created);
      const [runList, lb] = await Promise.all([
        api.listArenaRuns({ limit: 30 }),
        api.getArenaLeaderboard(false)
      ]);
      setRuns(runList);
      setLeaderboard(lb);
    } catch (err) {
      setError(err instanceof Error ? err.message : "Arena solver execution failed.");
    } finally {
      setRunning(false);
    }
  };

  const handleGradeDiff = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!taskId || !pastedPatch.trim()) return;
    setRunning(true);
    setError(null);
    try {
      const created = await api.gradeArenaDiff({
        task_id: taskId,
        patch_text: pastedPatch,
        label: diffLabel || "manual-diff"
      });
      setSelectedRun(created);
      const [runList, lb] = await Promise.all([
        api.listArenaRuns({ limit: 30 }),
        api.getArenaLeaderboard(false)
      ]);
      setRuns(runList);
      setLeaderboard(lb);
    } catch (err) {
      setError(err instanceof Error ? err.message : "Failed to grade diff.");
    } finally {
      setRunning(false);
    }
  };

  // Build grouped bar-chart rows: { category, [modelA]: pass@1%, [modelB]: pass@1% }
  const { categoryChartData, modelNames } = useMemo(() => {
    if (!leaderboard) return { categoryChartData: [], modelNames: [] };
    const names = leaderboard.models.map((m) => m.model);
    const byCat = new Map<string, Record<string, string | number>>();
    for (const row of leaderboard.by_category) {
      const entry = byCat.get(row.category) || {
        category: row.category.replace(/_/g, " ")
      };
      entry[row.model] = row.pass_at_1_pct;
      byCat.set(row.category, entry);
    }
    return {
      categoryChartData: Array.from(byCat.values()),
      modelNames: names
    };
  }, [leaderboard]);

  if (loading) return <PageSkeleton cards={4} />;
  if (error && tasks.length === 0) return <ErrorState message={error} onRetry={load} />;

  return (
    <div className="space-y-6">
      <div className="flex flex-wrap items-center justify-between gap-4">
        <div>
          <h1 className="flex items-center gap-2 text-2xl font-semibold tracking-tight">
            <Swords className="h-6 w-6 text-primary" />
            Solver Arena & Evaluation Harness
          </h1>
          <p className="text-sm text-muted">
            Benchmark AI models (requirements + visible tests only) or grade custom diffs against isolated hidden tests.
          </p>
        </div>
        <div className="flex items-center gap-2 rounded-input border border-border bg-surface px-3 py-1.5 text-xs text-success">
          <ShieldCheck className="h-4 w-4" />
          Hidden tests isolated from solver
        </div>
      </div>

      {error && (
        <div className="rounded-card border border-danger/40 bg-danger/10 px-4 py-3 text-sm text-danger">
          {error}
        </div>
      )}

      {tasks.length === 0 ? (
        <EmptyState
          title="No validated tasks ready for Arena"
          description="Generate or load demo tasks first, then evaluate AI models or pasted patches in the Arena."
        />
      ) : (
        <>
          {/* Runner + Output split */}
          <div className="grid gap-6 lg:grid-cols-12">
            <Card className="space-y-4 lg:col-span-5">
              <div className="flex rounded-input border border-border bg-background p-1 text-xs font-medium">
                <button
                  type="button"
                  onClick={() => setMode("model")}
                  className={cn(
                    "flex flex-1 items-center justify-center gap-1.5 rounded-md py-1.5 transition",
                    mode === "model" ? "bg-primary text-white" : "text-muted hover:text-foreground"
                  )}
                >
                  <Cpu className="h-3.5 w-3.5" />
                  Run AI Model
                </button>
                <button
                  type="button"
                  onClick={() => setMode("diff")}
                  className={cn(
                    "flex flex-1 items-center justify-center gap-1.5 rounded-md py-1.5 transition",
                    mode === "diff" ? "bg-primary text-white" : "text-muted hover:text-foreground"
                  )}
                >
                  <Code2 className="h-3.5 w-3.5" />
                  Paste & Grade Diff
                </button>
              </div>

              <div>
                <label className="mb-1.5 block text-xs font-medium text-muted">Target Task</label>
                <select
                  aria-label="Target task"
                  value={taskId}
                  onChange={(e) => setTaskId(e.target.value)}
                  className="h-9 w-full rounded-input border border-border bg-background px-3 text-sm"
                >
                  {tasks.map((t) => (
                    <option key={t.id} value={t.id}>
                      [{t.feature_category} · D{t.difficulty}] {t.title || t.id}
                    </option>
                  ))}
                </select>
              </div>

              {mode === "model" ? (
                <form onSubmit={handleRunSolver} className="space-y-4">
                  <div>
                    <label className="mb-1.5 block text-xs font-medium text-muted">Model</label>
                    <select
                      aria-label="Solver model"
                      value={model}
                      onChange={(e) => setModel(e.target.value)}
                      className="h-9 w-full rounded-input border border-border bg-background px-3 font-mono text-sm"
                    >
                      {MODEL_PRESETS.map((m) => (
                        <option key={m} value={m}>
                          {m}
                        </option>
                      ))}
                    </select>
                  </div>
                  <div className="grid grid-cols-2 gap-3">
                    <div>
                      <label className="mb-1.5 block text-xs font-medium text-muted">
                        Custom Model (optional)
                      </label>
                      <Input
                        placeholder="e.g. gpt-4.1-mini"
                        value={customModel}
                        onChange={(e) => setCustomModel(e.target.value)}
                      />
                    </div>
                    <div>
                      <label className="mb-1.5 block text-xs font-medium text-muted">pass@k Attempts</label>
                      <select
                        aria-label="k attempts"
                        value={kAttempts}
                        onChange={(e) => setKAttempts(Number(e.target.value))}
                        className="h-9 w-full rounded-input border border-border bg-background px-3 font-mono text-sm"
                      >
                        <option value={1}>k = 1 (pass@1)</option>
                        <option value={2}>k = 2</option>
                        <option value={3}>k = 3</option>
                      </select>
                    </div>
                  </div>
                  <Button type="submit" disabled={running} className="w-full">
                    <Play className="h-4 w-4" />
                    {running ? "Running Solver & Grading..." : "Run in Arena"}
                  </Button>
                </form>
              ) : (
                <form onSubmit={handleGradeDiff} className="space-y-3">
                  <div>
                    <label className="mb-1.5 block text-xs font-medium text-muted">Submission Label</label>
                    <Input
                      value={diffLabel}
                      onChange={(e) => setDiffLabel(e.target.value)}
                      placeholder="manual-diff"
                    />
                  </div>
                  <div>
                    <label className="mb-1.5 block text-xs font-medium text-muted">
                      Unified Diff (`git diff`)
                    </label>
                    <textarea
                      required
                      rows={8}
                      value={pastedPatch}
                      onChange={(e) => setPastedPatch(e.target.value)}
                      placeholder={"diff --git a/app/main.py b/app/main.py\n--- a/app/main.py\n+++ b/app/main.py\n..."}
                      className="w-full rounded-input border border-border bg-background p-3 font-mono text-xs text-foreground"
                    />
                  </div>
                  <Button type="submit" disabled={running} className="w-full">
                    <ShieldCheck className="h-4 w-4" />
                    {running ? "Grading Patch..." : "Grade Pasted Diff"}
                  </Button>
                </form>
              )}

              {/* Recent Arena Runs */}
              <div className="border-t border-border pt-3 space-y-2">
                <p className="text-xs font-semibold text-muted">Recent Evaluations ({runs.length})</p>
                <div className="max-h-56 space-y-1.5 overflow-y-auto pr-1">
                  {runs.slice(0, 12).map((r) => (
                    <button
                      key={r.id}
                      type="button"
                      onClick={() => setSelectedRun(r)}
                      className={cn(
                        "flex w-full items-center justify-between rounded-input border px-3 py-2 text-left text-xs transition",
                        selectedRun?.id === r.id
                          ? "border-primary bg-primary/10"
                          : "border-border/70 bg-background hover:border-slate-500"
                      )}
                    >
                      <div className="min-w-0">
                        <p className="truncate font-mono font-medium">{r.model}</p>
                        <p className="truncate text-[11px] text-muted">{r.task_title || r.task_id}</p>
                      </div>
                      <StatusChip
                        status={r.passed ? "validated" : "rejected"}
                        label={r.passed ? "PASS" : "FAIL"}
                      />
                    </button>
                  ))}
                </div>
              </div>
            </Card>

            {/* Selected Run Output */}
            <Card className="space-y-4 lg:col-span-7">
              {!selectedRun ? (
                <EmptyState
                  title="Select or launch an Arena evaluation"
                  description="Run an AI model or paste a solution diff on the left to view steps, diff, and hidden test grading."
                />
              ) : (
                <>
                  <div className="flex flex-wrap items-center justify-between gap-3 border-b border-border pb-3">
                    <div>
                      <div className="flex items-center gap-2">
                        <span className="font-mono text-xs text-primary">{selectedRun.id}</span>
                        <StatusChip
                          status={selectedRun.passed ? "validated" : "rejected"}
                          label={selectedRun.passed ? "HIDDEN TESTS PASSED" : "FAILED"}
                        />
                        <span className="rounded bg-surface-elevated px-2 py-0.5 font-mono text-[11px] text-muted">
                          {selectedRun.model}
                        </span>
                      </div>
                      <h2 className="mt-1 text-sm font-semibold">
                        {selectedRun.task_title || selectedRun.task_id}
                      </h2>
                    </div>
                    <div className="flex flex-wrap gap-3 font-mono text-xs">
                      <span>pass@1: {(selectedRun.pass_at_1 * 100).toFixed(0)}%</span>
                      <span>pass@{selectedRun.k_attempts}: {(selectedRun.pass_at_k * 100).toFixed(0)}%</span>
                      <span className="flex items-center gap-1 text-muted">
                        <Clock className="h-3.5 w-3.5" />
                        {selectedRun.duration_sec.toFixed(2)}s
                      </span>
                      <span className="text-muted">
                        {selectedRun.input_tokens + selectedRun.output_tokens} tok
                      </span>
                      <span className="text-muted">${selectedRun.cost_usd.toFixed(4)}</span>
                    </div>
                  </div>

                  {/* Agent Steps */}
                  <div className="space-y-2">
                    <h3 className="text-xs font-semibold uppercase tracking-wide text-muted">
                      Agent Steps
                    </h3>
                    <div className="space-y-1.5">
                      {selectedRun.steps.map((st, idx) => (
                        <div
                          key={`${st.step}-${idx}`}
                          className="flex items-start justify-between gap-3 rounded-input border border-border/70 bg-background px-3 py-2 text-xs"
                        >
                          <div className="flex items-start gap-2">
                            {st.status === "passed" ? (
                              <CheckCircle2 className="mt-0.5 h-3.5 w-3.5 shrink-0 text-success" />
                            ) : (
                              <XCircle className="mt-0.5 h-3.5 w-3.5 shrink-0 text-danger" />
                            )}
                            <div>
                              <span className="font-mono font-medium">{st.step}</span>
                              <p className="text-muted">{st.summary}</p>
                            </div>
                          </div>
                          <span className="shrink-0 font-mono text-[11px] text-muted">
                            {st.duration_sec.toFixed(2)}s
                          </span>
                        </div>
                      ))}
                    </div>
                  </div>

                  {/* Hidden Test Results */}
                  <div className="space-y-2">
                    <div className="flex items-center justify-between">
                      <h3 className="text-xs font-semibold uppercase tracking-wide text-muted">
                        Hidden Test Grading ({selectedRun.test_results.tests_passed ?? 0}/
                        {selectedRun.test_results.total ?? 0})
                      </h3>
                      <span className="font-mono text-xs text-muted">
                        {selectedRun.test_results.reason}
                      </span>
                    </div>
                    {selectedRun.test_results.cases && selectedRun.test_results.cases.length > 0 && (
                      <div className="max-h-40 overflow-y-auto rounded-input border border-border bg-background">
                        <table className="w-full border-collapse text-left font-mono text-xs">
                          <tbody className="divide-y divide-border/50">
                            {selectedRun.test_results.cases.map((tc) => (
                              <tr key={tc.nodeid}>
                                <td className="px-3 py-1.5">{tc.nodeid}</td>
                                <td
                                  className={cn(
                                    "px-3 py-1.5 text-right uppercase",
                                    tc.status === "passed" ? "text-success" : "text-danger"
                                  )}
                                >
                                  {tc.status}
                                </td>
                              </tr>
                            ))}
                          </tbody>
                        </table>
                      </div>
                    )}
                  </div>

                  {/* Final Diff */}
                  <div className="space-y-2">
                    <h3 className="text-xs font-semibold uppercase tracking-wide text-muted">
                      Submitted / Generated Diff
                    </h3>
                    <DiffViewer patch={selectedRun.patch_text} height="280px" />
                  </div>
                </>
              )}
            </Card>
          </div>

          {/* Leaderboard Table & Category Bar Chart */}
          <div className="grid gap-6 lg:grid-cols-12">
            <Card className="space-y-3 lg:col-span-6">
              <div className="flex items-center justify-between">
                <div>
                  <h2 className="flex items-center gap-2 text-sm font-semibold">
                    <Trophy className="h-4 w-4 text-warning" />
                    Model Leaderboard (pass@1)
                  </h2>
                  <p className="text-xs text-muted">
                    Aggregated across {leaderboard?.total_runs ?? 0} benchmark evaluations
                  </p>
                </div>
              </div>
              {!leaderboard || leaderboard.models.length === 0 ? (
                <p className="py-8 text-center text-sm text-muted">No model evaluations recorded yet.</p>
              ) : (
                <div className="overflow-x-auto">
                  <table className="w-full border-collapse text-left text-xs">
                    <thead>
                      <tr className="border-b border-border text-muted">
                        <th className="py-2 pr-2">Model</th>
                        <th className="py-2 pr-2">Runs</th>
                        <th className="py-2 pr-2">Pass@1</th>
                        <th className="py-2 pr-2">Pass@k</th>
                        <th className="py-2 pr-2">Avg Time</th>
                        <th className="py-2 pr-2">Tokens</th>
                        <th className="py-2">Cost</th>
                      </tr>
                    </thead>
                    <tbody className="divide-y divide-border/60 font-mono">
                      {leaderboard.models.map((m) => (
                        <tr key={m.model}>
                          <td className="py-2 pr-2 font-semibold text-foreground">{m.model}</td>
                          <td className="py-2 pr-2">{m.runs}</td>
                          <td className="py-2 pr-2 font-semibold text-success">{m.pass_at_1_pct.toFixed(1)}%</td>
                          <td className="py-2 pr-2 text-info">{m.pass_at_k_pct.toFixed(1)}%</td>
                          <td className="py-2 pr-2 text-muted">{m.avg_duration_sec.toFixed(2)}s</td>
                          <td className="py-2 pr-2 text-muted">{m.total_tokens.toLocaleString()}</td>
                          <td className="py-2 text-muted">${m.total_cost_usd.toFixed(4)}</td>
                        </tr>
                      ))}
                    </tbody>
                  </table>
                </div>
              )}
            </Card>

            <Card className="space-y-3 lg:col-span-6">
              <div>
                <h2 className="text-sm font-semibold">Pass@1 by Category & Model</h2>
                <p className="text-xs text-muted">
                  Comparison across feature taxonomy categories showing meaningful spread
                </p>
              </div>
              {categoryChartData.length === 0 ? (
                <p className="py-8 text-center text-sm text-muted">Run at least one model to plot category pass@1.</p>
              ) : (
                <div className="h-64 w-full" aria-label="Leaderboard pass@1 by category bar chart">
                  <ResponsiveContainer width="100%" height="100%">
                    <BarChart data={categoryChartData}>
                      <XAxis dataKey="category" stroke="#94A3B8" fontSize={10} />
                      <YAxis stroke="#94A3B8" fontSize={11} domain={[0, 100]} unit="%" />
                      <Tooltip
                        contentStyle={{
                          backgroundColor: "#12151C",
                          borderColor: "#232733",
                          borderRadius: "8px",
                          fontSize: "12px"
                        }}
                      />
                      <Legend wrapperStyle={{ fontSize: "11px" }} />
                      {modelNames.map((name, idx) => (
                        <Bar
                          key={name}
                          dataKey={name}
                          fill={MODEL_COLORS[idx % MODEL_COLORS.length]}
                          radius={[4, 4, 0, 0]}
                        />
                      ))}
                    </BarChart>
                  </ResponsiveContainer>
                </div>
              )}
            </Card>
          </div>

          {/* Difficulty Breakdown */}
          {leaderboard && leaderboard.by_difficulty.length > 0 && (
            <Card className="space-y-3">
              <h2 className="text-sm font-semibold">Pass@1 Breakdown by Difficulty (1–5)</h2>
              <div className="overflow-x-auto">
                <table className="w-full border-collapse text-left text-xs">
                  <thead>
                    <tr className="border-b border-border text-muted">
                      <th className="py-2 pr-3">Model</th>
                      <th className="py-2 pr-3">Difficulty</th>
                      <th className="py-2 pr-3">Evaluations</th>
                      <th className="py-2 pr-3">Passed</th>
                      <th className="py-2">Pass@1</th>
                    </tr>
                  </thead>
                  <tbody className="divide-y divide-border/60 font-mono">
                    {leaderboard.by_difficulty.map((d) => (
                      <tr key={`${d.model}-${d.difficulty}`}>
                        <td className="py-1.5 pr-3 font-semibold">{d.model}</td>
                        <td className="py-1.5 pr-3">Level {d.difficulty}</td>
                        <td className="py-1.5 pr-3">{d.runs}</td>
                        <td className="py-1.5 pr-3">{d.passed}</td>
                        <td className="py-1.5 text-success">{d.pass_at_1_pct.toFixed(1)}%</td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            </Card>
          )}
        </>
      )}
    </div>
  );
}

export default function ArenaPage() {
  return (
    <Suspense fallback={<PageSkeleton cards={4} />}>
      <ArenaInner />
    </Suspense>
  );
}
