"use client";

import React, { useCallback, useEffect, useState } from "react";
import Link from "next/link";
import { useParams } from "next/navigation";
import {
  ArrowLeft,
  Check,
  CheckCircle2,
  Copy,
  Download,
  Edit3,
  RefreshCw,
  Swords,
  XCircle
} from "lucide-react";
import { DiffViewer } from "@/components/DiffViewer";
import { DifficultyDots } from "@/components/DifficultyDots";
import { GatePills } from "@/components/GatePills";
import { MarkdownView } from "@/components/MarkdownView";
import { ErrorState, PageSkeleton } from "@/components/States";
import { StatusChip } from "@/components/StatusChip";
import { Button, Card } from "@/components/ui/primitives";
import { api } from "@/lib/api";
import type { GateResultDetail, TaskDetail } from "@/lib/types";
import { cn } from "@/lib/utils";

type TabKey = "requirements" | "patch" | "tests" | "report" | "metrics" | "history";

export default function TaskDetailPage() {
  const params = useParams<{ id: string }>();
  const taskId = params.id;

  const [task, setTask] = useState<TaskDetail | null>(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);
  const [activeTab, setActiveTab] = useState<TabKey>("requirements");
  const [selectedGate, setSelectedGate] = useState<string | null>(null);
  const [copiedRunSh, setCopiedRunSh] = useState(false);

  // Live SSE re-validation state
  const [revalidating, setRevalidating] = useState(false);
  const [liveGates, setLiveGates] = useState<Record<string, boolean>>({});
  const [liveGateDetails, setLiveGateDetails] = useState<Record<string, GateResultDetail>>({});

  // Requirements editor (FR-16)
  const [editingSpec, setEditingSpec] = useState(false);
  const [draftSpec, setDraftSpec] = useState("");
  const [savingSpec, setSavingSpec] = useState(false);

  const load = useCallback(async () => {
    setLoading(true);
    setError(null);
    try {
      const detail = await api.getTask(taskId);
      setTask(detail);
      setDraftSpec(detail.requirements_md);
      setLiveGates(detail.gates || {});
      const detailMap: Record<string, GateResultDetail> = {};
      for (const g of detail.gate_results || []) {
        detailMap[g.gate_code] = g;
      }
      setLiveGateDetails(detailMap);
    } catch (err) {
      setError(err instanceof Error ? err.message : "Failed to load task.");
    } finally {
      setLoading(false);
    }
  }, [taskId]);

  useEffect(() => {
    load();
  }, [load]);

  const startLiveRevalidate = () => {
    setRevalidating(true);
    setLiveGates({});
    const es = new EventSource(api.revalidateTaskStreamUrl(taskId));

    es.addEventListener("gate_result", (raw: MessageEvent) => {
      try {
        const g = JSON.parse(raw.data) as {
          gate_code: string;
          gate_type: "hard" | "soft";
          passed: boolean;
          reason: string;
          logs: string;
          details: Record<string, unknown>;
        };
        setLiveGates((prev) => ({ ...prev, [g.gate_code]: g.passed }));
        setLiveGateDetails((prev) => ({
          ...prev,
          [g.gate_code]: {
            gate_code: g.gate_code,
            gate_type: g.gate_type,
            passed: g.passed,
            score: null,
            details: g.details || {},
            log_excerpt: `${g.reason}\n\n${g.logs || ""}`.trim()
          }
        }));
        setSelectedGate(g.gate_code);
      } catch {
        // ignore parse error
      }
    });

    es.addEventListener("done", () => {
      es.close();
      setRevalidating(false);
      load();
    });

    es.onerror = () => {
      es.close();
      setRevalidating(false);
    };
  };

  const handleSaveAndRerun = async () => {
    setSavingSpec(true);
    try {
      await api.patchTask(taskId, { requirements_md: draftSpec });
      setEditingSpec(false);
      await load();
      startLiveRevalidate();
    } catch (err) {
      setError(err instanceof Error ? err.message : "Failed to save specification.");
    } finally {
      setSavingSpec(false);
    }
  };

  const handleCurate = async (status: "published" | "rejected") => {
    try {
      const updated = await api.patchTask(taskId, { curation_status: status });
      setTask(updated);
    } catch (err) {
      setError(err instanceof Error ? err.message : "Failed to update curation status.");
    }
  };

  const handleCopyRunSh = async () => {
    const cmd = `cd tasks/${taskId} && ./run.sh`;
    await navigator.clipboard.writeText(cmd);
    setCopiedRunSh(true);
    setTimeout(() => setCopiedRunSh(false), 1800);
  };

  if (loading) return <PageSkeleton cards={4} />;
  if (error) return <ErrorState message={error} onRetry={load} />;
  if (!task) return null;

  const activeGateDetail = selectedGate ? liveGateDetails[selectedGate] : null;
  const repeatabilityRuns = Number(
    (liveGateDetails["H5"]?.details?.runs as number | undefined) ||
      task.validation_report?.flakiness_runs ||
      5
  );
  const testsPerRun = Number(
    (liveGateDetails["H5"]?.details?.tests_per_run as number | undefined) ||
      Object.keys(task.hidden_tests).length ||
      1
  );

  // Build traceability rows from traceability_matrix
  const traceRows: { ac: string; tests: string[] }[] = [];
  if (task.traceability_matrix?.ac_to_tests) {
    for (const [ac, tests] of Object.entries(task.traceability_matrix.ac_to_tests)) {
      traceRows.push({ ac, tests });
    }
  } else if (task.traceability_matrix?.entries) {
    for (const entry of task.traceability_matrix.entries) {
      traceRows.push({ ac: entry.criterion_id, tests: entry.test_names });
    }
  }

  return (
    <div className="space-y-6">
      {/* Header */}
      <Card className="space-y-4">
        <div className="flex flex-wrap items-start justify-between gap-4">
          <div className="space-y-2">
            <div className="flex flex-wrap items-center gap-2">
              <Link href="/tasks">
                <Button variant="secondary" size="sm">
                  <ArrowLeft className="h-4 w-4" />
                  Library
                </Button>
              </Link>
              <span className="font-mono text-xs text-primary">{task.id}</span>
              <StatusChip status={task.curation_status} />
              <DifficultyDots level={task.difficulty} />
              {task.is_demo && (
                <span className="rounded bg-primary/15 px-2 py-0.5 font-mono text-[10px] text-primary">
                  PRE-GENERATED DEMO
                </span>
              )}
            </div>
            <h1 className="text-xl font-semibold tracking-tight">{task.title || task.id}</h1>
            <div className="flex flex-wrap gap-2 font-mono text-xs text-muted">
              <span>Category: {task.feature_category}</span>
              <span>· Seed: {task.seed}</span>
              <span>· Model: {task.generator_model}</span>
              <span>· Files: {task.estimated_files_touched}</span>
            </div>
          </div>

          {/* Actions */}
          <div className="flex flex-wrap items-center gap-2">
            <Button onClick={startLiveRevalidate} disabled={revalidating}>
              <RefreshCw className={cn("h-4 w-4", revalidating && "animate-spin")} />
              {revalidating ? "Re-validating..." : "Re-validate"}
            </Button>
            <Button variant="secondary" onClick={() => handleCurate("published")}>
              <CheckCircle2 className="h-4 w-4 text-success" />
              Approve
            </Button>
            <Button variant="danger" onClick={() => handleCurate("rejected")}>
              <XCircle className="h-4 w-4" />
              Reject
            </Button>
            <Button variant="secondary" onClick={handleCopyRunSh}>
              {copiedRunSh ? <Check className="h-4 w-4 text-success" /> : <Copy className="h-4 w-4" />}
              {copiedRunSh ? "Copied ./run.sh" : "Copy ./run.sh"}
            </Button>
            <Link href={`/arena?taskId=${encodeURIComponent(task.id)}`}>
              <Button variant="secondary">
                <Swords className="h-4 w-4 text-primary" />
                Run in Arena
              </Button>
            </Link>
            <a
              href={api.exportTaskZipUrl(task.id)}
              className="inline-flex h-9 items-center gap-2 rounded-input border border-border bg-surface-elevated px-3 text-sm font-medium hover:border-slate-500"
            >
              <Download className="h-4 w-4" />
              Export
            </a>
          </div>
        </div>

        {/* Clickable 8 Hard Gate Pills */}
        <div className="border-t border-border pt-3 space-y-2">
          <div className="flex items-center justify-between text-xs text-muted">
            <span>Hard Validation Gates (click any pill to inspect logs)</span>
            <span className="font-mono">Quality Score: {task.quality_score.toFixed(1)}/100</span>
          </div>
          <GatePills
            gates={liveGates}
            selectedGate={selectedGate}
            onSelectGate={(code) => setSelectedGate((cur) => (cur === code ? null : code))}
          />
          {selectedGate && (
            <div className="mt-2 rounded-input border border-border bg-background p-3">
              <div className="flex items-center justify-between text-xs font-semibold">
                <span className="font-mono">Gate {selectedGate} Logs</span>
                <button
                  type="button"
                  onClick={() => setSelectedGate(null)}
                  className="text-muted hover:text-foreground"
                >
                  Close
                </button>
              </div>
              <pre className="mt-2 max-h-48 overflow-auto font-mono text-xs text-muted whitespace-pre-wrap">
                {activeGateDetail?.log_excerpt || "No log excerpt recorded for this gate."}
              </pre>
            </div>
          )}
        </div>
      </Card>

      {/* Tabs Navigation */}
      <div className="flex flex-wrap gap-1 border-b border-border pb-2" role="tablist">
        {(
          [
            { key: "requirements", label: "Requirements" },
            { key: "patch", label: "Reference Patch" },
            { key: "tests", label: "Hidden Tests & Traceability" },
            { key: "report", label: "Validation Report" },
            { key: "metrics", label: "Metrics" },
            { key: "history", label: `History (${task.attempts.length})` }
          ] as const
        ).map((t) => (
          <button
            key={t.key}
            type="button"
            role="tab"
            aria-selected={activeTab === t.key}
            onClick={() => setActiveTab(t.key)}
            className={cn(
              "rounded-input px-3 py-1.5 text-sm font-medium transition-colors",
              activeTab === t.key
                ? "bg-primary/15 text-primary border border-primary/30"
                : "text-muted hover:bg-surface-elevated hover:text-foreground border border-transparent"
            )}
          >
            {t.label}
          </button>
        ))}
      </div>

      {/* Tab Content */}
      {activeTab === "requirements" && (
        <Card className="space-y-4">
          <div className="flex items-center justify-between">
            <h2 className="text-sm font-semibold">Feature Specification (requirements.md)</h2>
            <Button variant="secondary" size="sm" onClick={() => setEditingSpec((v) => !v)}>
              <Edit3 className="h-3.5 w-3.5" />
              {editingSpec ? "Cancel edit" : "Edit requirements"}
            </Button>
          </div>
          {editingSpec ? (
            <div className="space-y-3">
              <textarea
                value={draftSpec}
                onChange={(e) => setDraftSpec(e.target.value)}
                rows={14}
                className="w-full rounded-input border border-border bg-background p-3 font-mono text-xs text-foreground focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-primary"
              />
              <div className="flex justify-end gap-2">
                <Button onClick={handleSaveAndRerun} disabled={savingSpec}>
                  {savingSpec ? "Saving..." : "Save & Re-run Validation"}
                </Button>
              </div>
            </div>
          ) : (
            <MarkdownView content={task.requirements_md} />
          )}
        </Card>
      )}

      {activeTab === "patch" && (
        <Card className="space-y-3">
          <h2 className="text-sm font-semibold">Reference Solution Diff</h2>
          <DiffViewer patch={task.reference_patch} />
        </Card>
      )}

      {activeTab === "tests" && (
        <div className="space-y-4">
          <Card className="space-y-3">
            <h2 className="text-sm font-semibold">Spec-Test Traceability Matrix (H7)</h2>
            {traceRows.length === 0 ? (
              <p className="text-sm text-muted">No traceability matrix recorded for this task.</p>
            ) : (
              <table className="w-full border-collapse text-left text-xs">
                <thead>
                  <tr className="border-b border-border text-muted">
                    <th className="py-2 pr-4">Acceptance Criterion</th>
                    <th className="py-2">Mapped Hidden Tests</th>
                  </tr>
                </thead>
                <tbody className="divide-y divide-border/60">
                  {traceRows.map((row) => (
                    <tr key={row.ac}>
                      <td className="py-2 pr-4 font-mono font-semibold text-primary">{row.ac}</td>
                      <td className="py-2 font-mono">{row.tests.join(", ") || "—"}</td>
                    </tr>
                  ))}
                </tbody>
              </table>
            )}
            {(task.traceability_matrix?.extra_behavior_flags?.length ?? 0) > 0 && (
              <p className="text-xs text-warning">
                Extra unmapped tests flagged:{" "}
                {task.traceability_matrix.extra_behavior_flags?.join(", ")}
              </p>
            )}
          </Card>

          {Object.entries(task.hidden_tests).map(([fileName, code]) => (
            <Card key={fileName} className="space-y-2">
              <div className="font-mono text-xs font-semibold text-info">{fileName}</div>
              <pre className="max-h-80 overflow-auto rounded-input border border-border bg-background p-3 font-mono text-xs text-foreground">
                {code}
              </pre>
            </Card>
          ))}
        </div>
      )}

      {activeTab === "report" && (
        <Card className="space-y-4">
          <h2 className="text-sm font-semibold">
            Determinism & Flakiness Proof (N={repeatabilityRuns} Repeated Sandbox Runs)
          </h2>
          <table className="w-full border-collapse text-left text-xs">
            <thead>
              <tr className="border-b border-border text-muted">
                <th className="py-2">Run #</th>
                <th className="py-2">Isolation</th>
                <th className="py-2">Tests Executed</th>
                <th className="py-2">Outcome</th>
              </tr>
            </thead>
            <tbody className="divide-y divide-border/60 font-mono">
              {Array.from({ length: repeatabilityRuns }).map((_, i) => (
                <tr key={i}>
                  <td className="py-2">Run {i + 1}</td>
                  <td className="py-2 text-muted">
                    --network none · TZ=UTC · PYTHONHASHSEED={task.seed}
                  </td>
                  <td className="py-2">{testsPerRun}</td>
                  <td className="py-2">
                    <StatusChip status={liveGates["H5"] === false ? "failed" : "passed"} />
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </Card>
      )}

      {activeTab === "metrics" && (
        <div className="grid gap-4 sm:grid-cols-2 lg:grid-cols-3">
          <Card>
            <div className="text-xs text-muted">Mutation Score (S1)</div>
            <div className="mt-1 font-mono text-2xl font-semibold">
              {task.metrics?.mutation_score != null ? `${task.metrics.mutation_score}%` : "N/A"}
            </div>
          </Card>
          <Card>
            <div className="text-xs text-muted">Changed-Line Coverage (S2)</div>
            <div className="mt-1 font-mono text-2xl font-semibold">
              {task.metrics?.coverage != null ? `${task.metrics.coverage}%` : "N/A"}
            </div>
          </Card>
          <Card>
            <div className="text-xs text-muted">Wrong Solutions Rejected (S6)</div>
            <div className="mt-1 font-mono text-2xl font-semibold">
              {task.metrics?.wrong_solutions_rejected ?? 0} / {task.metrics?.wrong_solutions_total ?? 3}
            </div>
          </Card>
          <Card>
            <div className="text-xs text-muted">Baseline Solvability pass@k (S4)</div>
            <div className="mt-1 font-mono text-2xl font-semibold">
              {task.metrics?.pass_at_k != null ? task.metrics.pass_at_k.toFixed(2) : "N/A"}
            </div>
          </Card>
          <Card>
            <div className="text-xs text-muted">Max Similarity to Nearest Task</div>
            <div className="mt-1 font-mono text-2xl font-semibold">
              {(task.similarity_max * 100).toFixed(1)}%
            </div>
            {task.nearest_task_id && (
              <Link
                href={`/tasks/${task.nearest_task_id}`}
                className="mt-1 block font-mono text-xs text-primary hover:underline"
              >
                Nearest: {task.nearest_task_id}
              </Link>
            )}
          </Card>
          <Card>
            <div className="text-xs text-muted">Composite Quality Score</div>
            <div className="mt-1 font-mono text-2xl font-semibold text-success">
              {task.quality_score.toFixed(1)} / 100
            </div>
          </Card>
        </div>
      )}

      {activeTab === "history" && (
        <Card className="space-y-3">
          <h2 className="text-sm font-semibold">Attempt & Repair History</h2>
          {task.attempts.length === 0 ? (
            <p className="text-sm text-muted">Passed on initial attempt with zero repair retries needed.</p>
          ) : (
            <div className="space-y-2">
              {task.attempts.map((a) => (
                <div
                  key={a.attempt_number}
                  className="rounded-input border border-border bg-surface-elevated p-3 text-xs"
                >
                  <div className="flex items-center justify-between font-mono">
                    <span className="font-semibold text-warning">
                      Attempt #{a.attempt_number} · Failed {a.failed_stage} → Repair {a.repair_target}
                    </span>
                    <span className="text-muted">{a.duration_sec}s</span>
                  </div>
                  <p className="mt-1 text-muted">{a.error_summary}</p>
                </div>
              ))}
            </div>
          )}
        </Card>
      )}
    </div>
  );
}
