"use client";

import React, { useCallback, useEffect, useMemo, useState } from "react";
import Link from "next/link";
import { useParams } from "next/navigation";
import { Play, Square, Terminal } from "lucide-react";
import { StageStepper } from "@/components/StageStepper";
import { EmptyState, ErrorState, PageSkeleton } from "@/components/States";
import { StatusChip } from "@/components/StatusChip";
import { Button, Card } from "@/components/ui/primitives";
import { api } from "@/lib/api";
import type { Run, TaskSummary } from "@/lib/types";
import { useRunStream } from "@/lib/useRunStream";
import { cn } from "@/lib/utils";

export default function LiveRunPage() {
  const params = useParams<{ id: string }>();
  const runId = params.id;

  const [run, setRun] = useState<Run | null>(null);
  const [tasks, setTasks] = useState<TaskSummary[]>([]);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);
  const [logLevel, setLogLevel] = useState<"all" | "info" | "warn" | "error">("all");
  const [showRawPayloads, setShowRawPayloads] = useState(false);

  const { events, counters: streamCounters, connected, done } = useRunStream(runId, true);

  const refresh = useCallback(async () => {
    try {
      const [r, t] = await Promise.all([api.getRun(runId), api.listTasks({ limit: 100 })]);
      setRun(r);
      setTasks(t.filter((item) => item.run_id === runId));
      setError(null);
    } catch (err) {
      setError(err instanceof Error ? err.message : "Failed to load run.");
    } finally {
      setLoading(false);
    }
  }, [runId]);

  useEffect(() => {
    refresh();
  }, [refresh]);

  // Refresh run & tasks when terminal event or new gate result arrives
  useEffect(() => {
    if (done || events.some((e) => e.event_type === "gate_result")) {
      refresh();
    }
  }, [done, events.length, refresh, events]);

  // Merge live SSE stage updates onto task list
  const liveTasks = useMemo(() => {
    const stageByTask = new Map<string, string>();
    const repairByTask = new Map<string, number>();
    for (const ev of events) {
      if (!ev.task_id) continue;
      if (ev.stage) stageByTask.set(ev.task_id, ev.stage);
      if (ev.stage === "repairing" || ev.event_type === "repair_attempt") {
        repairByTask.set(ev.task_id, (repairByTask.get(ev.task_id) || 0) + 1);
      }
    }

    const baseIds = new Set(tasks.map((t) => t.id));
    const merged = tasks.map((t) => ({
      ...t,
      pipeline_stage: stageByTask.get(t.id) || t.pipeline_stage,
      repair_count: repairByTask.get(t.id) || 0
    }));

    for (const [tid, st] of Array.from(stageByTask.entries())) {
      if (!baseIds.has(tid)) {
        merged.push({
          id: tid,
          run_id: runId,
          repo_id: run?.repo_id || "",
          title: tid,
          feature_category: "generating",
          difficulty: 3,
          curation_status: "running",
          pipeline_stage: st,
          pipeline_state: st === "repairing" ? "repairing" : "running",
          quality_score: 0,
          estimated_files_touched: 1,
          similarity_max: 0,
          is_demo: false,
          metrics: {},
          gates: {},
          created_at: new Date().toISOString(),
          repair_count: repairByTask.get(tid) || 0
        });
      }
    }
    return merged;
  }, [tasks, events, runId, run?.repo_id]);

  const filteredEvents = events.filter((ev) => logLevel === "all" || ev.level === logLevel);

  if (loading) return <PageSkeleton cards={3} />;
  if (error) return <ErrorState message={error} onRetry={refresh} />;
  if (!run) return null;

  const activeCounters = streamCounters || run.counters;
  const finishedCount =
    (activeCounters?.validated || 0) +
    (activeCounters?.rejected || 0) +
    (activeCounters?.needs_review || 0);
  const progressPct = run.target_count > 0 ? Math.min(100, Math.round((finishedCount / run.target_count) * 100)) : 0;

  return (
    <div className="space-y-6">
      {/* Header & Batch Progress */}
      <Card className="space-y-4">
        <div className="flex flex-wrap items-center justify-between gap-4">
          <div>
            <div className="flex items-center gap-2.5">
              <h1 className="font-mono text-xl font-semibold">{run.id}</h1>
              <StatusChip status={run.status} />
              <span className="text-xs text-muted">
                {connected ? "SSE live" : done ? "Stream complete" : "Reconnecting"}
              </span>
            </div>
            <p className="mt-0.5 text-xs text-muted">
              Seed {run.seed} · Target {run.target_count} tasks · Concurrency {run.concurrency} · Cost $
              {run.total_cost_usd.toFixed(4)}
            </p>
          </div>

          <div className="flex items-center gap-2">
            {(run.status === "running" || run.status === "queued") && (
              <Button variant="danger" size="sm" onClick={() => api.cancelRun(run.id).then(refresh)}>
                <Square className="h-3.5 w-3.5" />
                Cancel
              </Button>
            )}
            {(run.status === "cancelled" || run.status === "failed") && (
              <Button variant="secondary" size="sm" onClick={() => api.resumeRun(run.id).then(refresh)}>
                <Play className="h-3.5 w-3.5" />
                Resume
              </Button>
            )}
          </div>
        </div>

        {/* Batch Progress Bar & Counters */}
        <div className="space-y-2">
          <div className="flex items-center justify-between text-xs">
            <span className="text-muted">
              Batch progress ({finishedCount}/{run.target_count})
            </span>
            <div className="flex items-center gap-3 font-mono">
              <span className="text-success">Passed: {activeCounters?.validated ?? 0}</span>
              <span className="text-warning">Repairing: {activeCounters?.repairing ?? 0}</span>
              <span className="text-danger">Rejected: {activeCounters?.rejected ?? 0}</span>
            </div>
          </div>
          <div className="h-2 w-full overflow-hidden rounded-full bg-surface-elevated">
            <div
              className="h-full bg-primary transition-all duration-300"
              style={{ width: `${progressPct}%` }}
            />
          </div>
        </div>
      </Card>

      {/* Split View: Task Steppers (left) + Streaming Terminal Logs (right) */}
      <div className="grid gap-4 lg:grid-cols-12">
        <div className="space-y-3 lg:col-span-6">
          {liveTasks.length === 0 ? (
            <EmptyState
              title="Waiting for tasks to start"
              description="The background worker is initializing tasks for this batch run."
            />
          ) : (
            liveTasks.map((task) => (
              <Card key={task.id} className="space-y-3">
                <div className="flex items-start justify-between gap-2">
                  <div>
                    <Link
                      href={`/tasks/${task.id}`}
                      className="text-sm font-semibold hover:text-primary hover:underline"
                    >
                      {task.title || task.id}
                    </Link>
                    <div className="mt-0.5 font-mono text-xs text-muted">
                      {task.id} · {task.feature_category.replace(/_/g, " ")}
                    </div>
                  </div>
                  <StatusChip status={task.curation_status} />
                </div>
                <StageStepper
                  currentStage={task.pipeline_stage}
                  status={task.curation_status}
                  repairAttempt={task.repair_count}
                />
              </Card>
            ))
          )}
        </div>

        <Card className="flex flex-col lg:col-span-6">
          <div className="flex flex-wrap items-center justify-between gap-2 border-b border-border pb-3">
            <div className="inline-flex items-center gap-2 text-sm font-semibold">
              <Terminal className="h-4 w-4 text-primary" />
              Streaming Logs ({filteredEvents.length})
            </div>
            <div className="flex items-center gap-1.5">
              {(["all", "info", "warn", "error"] as const).map((lvl) => (
                <button
                  key={lvl}
                  type="button"
                  onClick={() => setLogLevel(lvl)}
                  className={cn(
                    "rounded-md px-2 py-0.5 font-mono text-xs capitalize",
                    logLevel === lvl
                      ? "bg-primary text-white"
                      : "bg-surface-elevated text-muted hover:text-foreground"
                  )}
                >
                  {lvl}
                </button>
              ))}
              <button
                type="button"
                onClick={() => setShowRawPayloads((v) => !v)}
                className={cn(
                  "ml-1 rounded-md border px-2 py-0.5 text-xs",
                  showRawPayloads
                    ? "border-primary text-primary"
                    : "border-border text-muted hover:text-foreground"
                )}
              >
                Raw JSON
              </button>
            </div>
          </div>

          <div className="mt-3 max-h-[520px] flex-1 space-y-1.5 overflow-y-auto rounded-input border border-border bg-background p-3 font-mono text-xs">
            {filteredEvents.length === 0 ? (
              <div className="text-muted">Listening for SSE pipeline events...</div>
            ) : (
              filteredEvents.map((ev, idx) => (
                <div key={`${ev.id}-${idx}`} className="leading-relaxed">
                  <span className="text-muted">[{ev.stage || ev.event_type}]</span>{" "}
                  <span
                    className={cn(
                      ev.level === "error" && "text-danger",
                      ev.level === "warn" && "text-warning",
                      ev.level === "info" && "text-foreground"
                    )}
                  >
                    {ev.message}
                  </span>
                  {showRawPayloads && Object.keys(ev.payload || {}).length > 0 && (
                    <pre className="mt-1 rounded bg-surface p-1.5 text-[11px] text-muted overflow-x-auto">
                      {JSON.stringify(ev.payload, null, 2)}
                    </pre>
                  )}
                </div>
              ))
            )}
          </div>
        </Card>
      </div>
    </div>
  );
}
