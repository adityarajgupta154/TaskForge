"use client";

import React, { useCallback, useEffect, useState } from "react";
import Link from "next/link";
import {
  Activity,
  ArrowRight,
  CheckCircle2,
  Database,
  Download,
  FileCheck2,
  Info,
  ShieldCheck,
  Sparkles
} from "lucide-react";
import {
  Bar,
  BarChart,
  Cell,
  Legend,
  Pie,
  PieChart,
  ResponsiveContainer,
  Tooltip,
  XAxis,
  YAxis
} from "recharts";
import { KpiCard } from "@/components/KpiCard";
import { EmptyState, ErrorState, PageSkeleton } from "@/components/States";
import { StatusChip } from "@/components/StatusChip";
import { Button, Card } from "@/components/ui/primitives";
import { api } from "@/lib/api";
import type { OverviewAnalytics, TaskSummary } from "@/lib/types";

const CHART_COLORS = [
  "#6366F1",
  "#38BDF8",
  "#22C55E",
  "#F59E0B",
  "#EC4899",
  "#8B5CF6",
  "#14B8A6",
  "#F97316"
];

export default function OverviewPage() {
  const [data, setData] = useState<OverviewAnalytics | null>(null);
  const [hasDemo, setHasDemo] = useState(false);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);
  const [demoLoading, setDemoLoading] = useState(false);

  const load = useCallback(async () => {
    setLoading(true);
    setError(null);
    try {
      const [ov, tasks] = await Promise.all([
        api.getOverview(),
        api.listTasks({ limit: 50 })
      ]);
      setData(ov);
      setHasDemo(tasks.some((t: TaskSummary) => t.is_demo));
    } catch (err) {
      setError(err instanceof Error ? err.message : "Failed to load overview metrics.");
    } finally {
      setLoading(false);
    }
  }, []);

  useEffect(() => {
    load();
  }, [load]);

  const handleLoadDemo = async () => {
    setDemoLoading(true);
    try {
      await api.loadDemoData();
      await load();
    } catch (err) {
      setError(err instanceof Error ? err.message : "Failed to load demo dataset.");
    } finally {
      setDemoLoading(false);
    }
  };

  if (loading) return <PageSkeleton />;
  if (error) return <ErrorState message={error} onRetry={load} />;
  if (!data) return null;

  const categoryData = Object.entries(data.category_distribution).map(([name, value]) => ({
    name: name.replace(/_/g, " "),
    value
  }));
  const difficultyData = ["1", "2", "3", "4", "5"].map((d) => ({
    difficulty: `D${d}`,
    count: data.difficulty_distribution[d] || 0
  }));

  return (
    <div className="space-y-6">
      {/* Hero Strip */}
      <Card className="flex flex-col justify-between gap-4 border-primary/25 bg-gradient-to-r from-surface via-surface to-primary/10 sm:flex-row sm:items-center">
        <div>
          <div className="inline-flex items-center gap-1.5 rounded-full border border-primary/35 bg-primary/10 px-2.5 py-0.5 text-xs font-medium text-primary">
            <Sparkles className="h-3 w-3" />
            Evaluation-Grade Task Factory
          </div>
          <h1 className="mt-2 text-2xl font-semibold tracking-tight">TaskForge Control Center</h1>
          <p className="mt-1 text-sm text-muted">
            Point TaskForge at any codebase to manufacture deterministically validated coding benchmarks.
          </p>
        </div>
        <div className="flex flex-wrap items-center gap-2.5">
          <Button
            variant="secondary"
            onClick={handleLoadDemo}
            disabled={demoLoading}
            title="Loads 16 pre-generated demo tasks for offline presentation"
          >
            <Database className="h-4 w-4" />
            {demoLoading ? "Loading..." : "Load demo data (pre-generated)"}
          </Button>
          <Link href="/generate">
            <Button>
              Generate tasks
              <ArrowRight className="h-4 w-4" />
            </Button>
          </Link>
        </div>
      </Card>

      {hasDemo && (
        <div className="flex flex-wrap items-center justify-between gap-2 rounded-card border border-info/35 bg-info/10 px-4 py-2.5 text-xs text-info">
          <span className="inline-flex items-center gap-2 font-medium">
            <Info className="h-4 w-4 shrink-0" />
            Pre-generated demo data is loaded alongside live runs (clearly tagged PRE-GENERATED DEMO in the library).
          </span>
          <Link href="/tasks" className="font-semibold underline">
            Inspect Task Library →
          </Link>
        </div>
      )}

      {/* 4 KPI Cards */}
      <div className="grid gap-4 sm:grid-cols-2 lg:grid-cols-4">
        <KpiCard
          label="Tasks Validated"
          value={data.tasks_validated}
          subtext={`${data.tasks_generated} generated · ${data.tasks_rejected} rejected`}
          icon={<CheckCircle2 className="h-4 w-4" />}
          accent="success"
        />
        <KpiCard
          label="Validation Pass Rate"
          value={data.validation_pass_rate}
          suffix="%"
          decimals={1}
          subtext={`Repair recovery: ${data.repair_success_rate}%`}
          icon={<ShieldCheck className="h-4 w-4" />}
          accent="primary"
        />
        <KpiCard
          label="Mean Mutation Score"
          value={data.mean_mutation_score}
          suffix="%"
          decimals={1}
          subtext={`Changed-line coverage: ${data.mean_coverage_pct}%`}
          icon={<Activity className="h-4 w-4" />}
          accent="info"
        />
        <KpiCard
          label="Flaky Tests"
          value={data.flakiness_rate}
          suffix="%"
          decimals={1}
          subtext={`Cost/task: $${data.cost_per_validated_task.toFixed(3)}`}
          icon={<FileCheck2 className="h-4 w-4" />}
          accent="warning"
        />
      </div>

      {data.tasks_generated === 0 ? (
        <EmptyState
          title="No tasks generated yet"
          description="Ingest a repository like shop-api and run the pipeline, or click Load demo data (pre-generated) to explore 16 sample tasks."
          actionLabel="Load demo data (pre-generated)"
          onAction={handleLoadDemo}
        />
      ) : (
        <>
          {/* Mini Charts */}
          <div className="grid gap-4 lg:grid-cols-2">
            <Card>
              <h2 className="text-sm font-semibold">Category Distribution</h2>
              <p className="text-xs text-muted">Validated tasks across the 11-category taxonomy</p>
              <div className="mt-4 h-64 w-full" aria-label="Category distribution chart">
                <ResponsiveContainer width="100%" height="100%">
                  <PieChart>
                    <Pie
                      data={categoryData}
                      dataKey="value"
                      nameKey="name"
                      innerRadius={48}
                      outerRadius={78}
                      paddingAngle={3}
                    >
                      {categoryData.map((entry, idx) => (
                        <Cell key={entry.name} fill={CHART_COLORS[idx % CHART_COLORS.length]} />
                      ))}
                    </Pie>
                    <Tooltip
                      contentStyle={{
                        backgroundColor: "#12151C",
                        borderColor: "#232733",
                        borderRadius: "8px",
                        fontSize: "12px"
                      }}
                    />
                    <Legend wrapperStyle={{ fontSize: "11px" }} />
                  </PieChart>
                </ResponsiveContainer>
              </div>
            </Card>

            <Card>
              <h2 className="text-sm font-semibold">Difficulty Distribution (1–5)</h2>
              <p className="text-xs text-muted">Computed from patch footprint, modules, and edge cases</p>
              <div className="mt-4 h-64 w-full" aria-label="Difficulty distribution histogram">
                <ResponsiveContainer width="100%" height="100%">
                  <BarChart data={difficultyData}>
                    <XAxis dataKey="difficulty" stroke="#94A3B8" fontSize={12} />
                    <YAxis stroke="#94A3B8" fontSize={12} allowDecimals={false} />
                    <Tooltip
                      contentStyle={{
                        backgroundColor: "#12151C",
                        borderColor: "#232733",
                        borderRadius: "8px",
                        fontSize: "12px"
                      }}
                    />
                    <Bar dataKey="count" fill="#6366F1" radius={[6, 6, 0, 0]} />
                  </BarChart>
                </ResponsiveContainer>
              </div>
            </Card>
          </div>

          {/* Recent Runs & Evidence Pack */}
          <div className="grid gap-4 lg:grid-cols-3">
            <Card className="lg:col-span-2">
              <div className="mb-3 flex items-center justify-between">
                <h2 className="text-sm font-semibold">Recent Runs</h2>
                <Link href="/generate" className="text-xs font-medium text-primary hover:underline">
                  New batch run
                </Link>
              </div>
              {data.recent_runs.length === 0 ? (
                <p className="text-sm text-muted">No batch runs recorded yet.</p>
              ) : (
                <div className="divide-y divide-border">
                  {data.recent_runs.map((run) => (
                    <Link
                      key={run.id}
                      href={`/runs/${run.id}`}
                      className="flex items-center justify-between rounded-input px-2 py-2.5 text-sm transition-colors hover:bg-surface-elevated/60"
                    >
                      <div className="flex items-center gap-3">
                        <span className="font-mono text-xs text-primary">{run.id}</span>
                        <span className="text-xs text-muted">
                          seed {run.seed} · {run.target_count} tasks
                        </span>
                      </div>
                      <div className="flex items-center gap-3">
                        <span className="font-mono text-xs text-muted">
                          ${run.total_cost_usd.toFixed(3)}
                        </span>
                        <StatusChip status={run.status} />
                      </div>
                    </Link>
                  ))}
                </div>
              )}
            </Card>

            <Card className="flex flex-col justify-between gap-4">
              <div>
                <h2 className="text-sm font-semibold">Judges Evidence Pack</h2>
                <p className="mt-1 text-xs text-muted">
                  Auto-generated 10-section Markdown report covering pass rates, mutation scores,
                  flakiness proof, variation metrics, and cost per task.
                </p>
              </div>
              <a
                href={api.evidencePackUrl}
                download="evidence_pack.md"
                className="inline-flex h-9 items-center justify-center gap-2 rounded-input bg-primary px-4 text-sm font-medium text-white hover:bg-indigo-500 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-primary"
              >
                <Download className="h-4 w-4" />
                Download Evidence Pack
              </a>
            </Card>
          </div>
        </>
      )}
    </div>
  );
}
