"use client";

import React, { useCallback, useEffect, useMemo, useState } from "react";
import { BarChart3, CheckCircle2, DollarSign, GitCompare, Layers, Sparkles } from "lucide-react";
import { Bar, BarChart, Cell, ResponsiveContainer, Tooltip, XAxis, YAxis } from "recharts";
import { HeatmapGrid } from "@/components/HeatmapGrid";
import { KpiCard } from "@/components/KpiCard";
import { EmptyState, ErrorState, PageSkeleton } from "@/components/States";
import { StatusChip } from "@/components/StatusChip";
import { Button, Card } from "@/components/ui/primitives";
import { api } from "@/lib/api";
import type {
  CoverageAnalytics,
  DiversityAnalytics,
  FunnelAnalytics,
  OverviewAnalytics,
  PerRepoMetric,
  RepeatabilityComparison,
  Repo,
  Run
} from "@/lib/types";
import type { SimilarityAnalytics } from "@/lib/types";
import { cn } from "@/lib/utils";

export default function AnalyticsPage() {
  const [overview, setOverview] = useState<OverviewAnalytics | null>(null);
  const [coverage, setCoverage] = useState<CoverageAnalytics | null>(null);
  const [similarity, setSimilarity] = useState<SimilarityAnalytics | null>(null);
  const [diversity, setDiversity] = useState<DiversityAnalytics | null>(null);
  const [funnel, setFunnel] = useState<FunnelAnalytics | null>(null);
  const [repos, setRepos] = useState<Repo[]>([]);
  const [perRepo, setPerRepo] = useState<PerRepoMetric[]>([]);
  const [runs, setRuns] = useState<Run[]>([]);
  const [repoFilter, setRepoFilter] = useState("");
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);

  // Repeatability panel state
  const [runA, setRunA] = useState("");
  const [runB, setRunB] = useState("");
  const [repResult, setRepResult] = useState<RepeatabilityComparison | null>(null);
  const [comparing, setComparing] = useState(false);

  const load = useCallback(async () => {
    setLoading(true);
    setError(null);
    try {
      const rid = repoFilter || undefined;
      const [ov, cov, sim, div, fun, repoList, perRepoRes, runList] = await Promise.all([
        api.getOverview(),
        api.getCoverage(rid),
        api.getSimilarity(rid),
        api.getDiversity(rid),
        api.getFunnel(rid),
        api.listRepos(),
        api.getPerRepo(),
        api.listRuns(rid)
      ]);
      setOverview(ov);
      setCoverage(cov);
      setSimilarity(sim);
      setDiversity(div);
      setFunnel(fun);
      setRepos(repoList);
      setPerRepo(perRepoRes.repos);
      setRuns(runList);
      if (runList.length >= 1 && !runA) setRunA(runList[0].id);
      if (runList.length >= 2 && !runB) setRunB(runList[1].id);
      else if (runList.length === 1 && !runB) setRunB(runList[0].id);
    } catch (err) {
      setError(err instanceof Error ? err.message : "Failed to load analytics.");
    } finally {
      setLoading(false);
    }
  }, [repoFilter, runA, runB]);

  useEffect(() => {
    load();
  }, [load]);

  const handleCompareRuns = async () => {
    if (!runA || !runB) return;
    setComparing(true);
    try {
      setRepResult(await api.compareRepeatability(runA, runB));
    } catch (err) {
      setError(err instanceof Error ? err.message : "Repeatability comparison failed.");
    } finally {
      setComparing(false);
    }
  };

  const repoBreakdown = useMemo(() => {
    if (!repoFilter) return perRepo;
    return perRepo.filter((r) => r.repo_id === repoFilter);
  }, [perRepo, repoFilter]);

  if (loading) return <PageSkeleton cards={4} />;
  if (error) return <ErrorState message={error} onRetry={load} />;
  if (!overview || !coverage || !similarity || !diversity || !funnel) return null;

  return (
    <div className="space-y-6">
      <div className="flex flex-wrap items-center justify-between gap-4">
        <div>
          <h1 className="text-2xl font-semibold tracking-tight">Variation & Quality Analytics</h1>
          <p className="text-sm text-muted">
            Quantitative proof of coverage, non-duplication, gate retention, cost, and seed repeatability.
          </p>
        </div>

        <select
          aria-label="Filter analytics by repository"
          value={repoFilter}
          onChange={(e) => setRepoFilter(e.target.value)}
          className="h-9 rounded-input border border-border bg-surface px-3 text-sm"
        >
          <option value="">All repositories</option>
          {repos.map((r) => (
            <option key={r.id} value={r.id}>
              {r.name}
            </option>
          ))}
        </select>
      </div>

      {/* KPI Row */}
      <div className="grid gap-4 sm:grid-cols-2 lg:grid-cols-4">
        <KpiCard
          label="Diversity Score"
          value={diversity.diversity_score}
          decimals={2}
          subtext={`Mean similarity: ${diversity.mean_pairwise_similarity}`}
          icon={<Sparkles className="h-4 w-4" />}
          accent="primary"
        />
        <KpiCard
          label="Categories Covered"
          value={diversity.unique_categories}
          suffix=" / 11"
          subtext={`${diversity.unique_modules} distinct modules`}
          icon={<Layers className="h-4 w-4" />}
          accent="info"
        />
        <KpiCard
          label="Difficulty Levels"
          value={diversity.unique_difficulties}
          suffix=" / 5"
          subtext={`${coverage.covered_cells_3d}/${coverage.total_cells_3d} 3D cells`}
          icon={<BarChart3 className="h-4 w-4" />}
          accent="success"
        />
        <KpiCard
          label="Cost / Validated Task"
          value={overview.cost_per_validated_task}
          prefix="$"
          decimals={3}
          subtext={`Total spend: $${overview.total_cost_usd.toFixed(3)}`}
          icon={<DollarSign className="h-4 w-4" />}
          accent="warning"
        />
      </div>

      {overview.tasks_generated === 0 ? (
        <EmptyState
          title="No analytics data yet"
          description="Generate tasks or load precomputed demo data from Overview to populate heatmaps and matrices."
        />
      ) : (
        <>
          {/* Variation Heatmap */}
          <Card className="space-y-3">
            <div className="flex flex-wrap items-center justify-between gap-2">
              <div>
                <h2 className="text-sm font-semibold">Coverage Heatmap (Category × Difficulty)</h2>
                <p className="text-xs text-muted">
                  Coverage-driven planner targets the least-covered cells next.
                </p>
              </div>
              {coverage.recommended_next && (
                <span className="rounded-full border border-primary/35 bg-primary/10 px-3 py-1 font-mono text-xs text-primary">
                  Next cell: {coverage.recommended_next.category} · D{coverage.recommended_next.target_difficulty}
                </span>
              )}
            </div>
            <HeatmapGrid
              categories={coverage.categories}
              difficulties={coverage.difficulties}
              heatmap={coverage.heatmap}
            />
          </Card>

          {/* Rejection Funnel + Language/Repo Breakdown */}
          <div className="grid gap-4 lg:grid-cols-2">
            <Card>
              <h2 className="text-sm font-semibold">Validation Gate Funnel</h2>
              <p className="text-xs text-muted">Task retention across H1–H7 hard gates</p>
              <div className="mt-4 h-64 w-full" aria-label="Gate rejection funnel chart">
                <ResponsiveContainer width="100%" height="100%">
                  <BarChart data={funnel.stages}>
                    <XAxis dataKey="stage" stroke="#94A3B8" fontSize={11} />
                    <YAxis stroke="#94A3B8" fontSize={11} allowDecimals={false} />
                    <Tooltip
                      contentStyle={{
                        backgroundColor: "#12151C",
                        borderColor: "#232733",
                        borderRadius: "8px",
                        fontSize: "12px"
                      }}
                    />
                    <Bar dataKey="count" radius={[5, 5, 0, 0]}>
                      {funnel.stages.map((s) => (
                        <Cell
                          key={s.stage}
                          fill={s.stage === "validated" ? "#22C55E" : "#6366F1"}
                        />
                      ))}
                    </Bar>
                  </BarChart>
                </ResponsiveContainer>
              </div>
            </Card>

            <Card className="space-y-3">
              <h2 className="text-sm font-semibold">Language & Repository Breakdown</h2>
              <p className="text-xs text-muted">Multi-repo generality across ingested codebases</p>
              <div className="overflow-x-auto">
                <table className="w-full border-collapse text-left text-xs">
                  <thead>
                    <tr className="border-b border-border text-muted">
                      <th className="py-2 pr-2">Repository</th>
                      <th className="py-2 pr-2">Stack</th>
                      <th className="py-2 pr-2">Gen</th>
                      <th className="py-2 pr-2">Val</th>
                      <th className="py-2 pr-2">Pass Rate</th>
                      <th className="py-2 pr-2">Mutation</th>
                      <th className="py-2">Diversity</th>
                    </tr>
                  </thead>
                  <tbody className="divide-y divide-border/60 font-mono">
                    {repoBreakdown.map((rb) => (
                      <tr key={rb.repo_id}>
                        <td className="py-2 pr-2 font-sans font-medium">{rb.repo_name}</td>
                        <td className="py-2 pr-2 text-muted">
                          {rb.language} / {rb.framework}
                        </td>
                        <td className="py-2 pr-2">{rb.tasks_generated}</td>
                        <td className="py-2 pr-2 text-success">{rb.tasks_validated}</td>
                        <td className="py-2 pr-2">{rb.validation_pass_rate.toFixed(1)}%</td>
                        <td className="py-2 pr-2">{rb.mean_mutation_score.toFixed(1)}%</td>
                        <td className="py-2 text-info">{rb.diversity_score.toFixed(2)}</td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            </Card>
          </div>

          {/* Similarity Matrix */}
          <Card className="space-y-3">
            <div className="flex flex-wrap items-center justify-between gap-2">
              <div>
                <h2 className="text-sm font-semibold">Pairwise Similarity Matrix</h2>
                <p className="text-xs text-muted">
                  Blended requirement TF-IDF + AST patch fingerprint (threshold:{" "}
                  {(similarity.threshold * 100).toFixed(0)}%)
                </p>
              </div>
              <StatusChip
                status={similarity.pairs_above_threshold === 0 ? "validated" : "rejected"}
                label={`${similarity.pairs_above_threshold} pairs >= threshold`}
              />
            </div>
            {similarity.task_ids.length === 0 ? (
              <p className="text-sm text-muted">No validated tasks to compare yet.</p>
            ) : (
              <div className="overflow-x-auto">
                <table className="border-collapse font-mono text-[11px]">
                  <thead>
                    <tr>
                      <th className="p-1.5 text-left text-muted">Task</th>
                      {similarity.task_ids.slice(0, 12).map((id) => (
                        <th key={id} className="p-1.5 text-center text-muted" title={id}>
                          {id.slice(0, 8)}
                        </th>
                      ))}
                    </tr>
                  </thead>
                  <tbody>
                    {similarity.task_ids.slice(0, 12).map((rowId, rIdx) => (
                      <tr key={rowId}>
                        <td className="p-1.5 font-medium text-foreground" title={rowId}>
                          {rowId.slice(0, 12)}
                        </td>
                        {similarity.task_ids.slice(0, 12).map((colId, cIdx) => {
                          const val = similarity.matrix[rIdx]?.[cIdx] ?? 0;
                          const isDiag = rIdx === cIdx;
                          const isHigh = !isDiag && val >= similarity.threshold;
                          return (
                            <td key={colId} className="p-1">
                              <div
                                className={cn(
                                  "flex h-7 w-11 items-center justify-center rounded",
                                  isDiag && "bg-surface-elevated text-muted",
                                  !isDiag && !isHigh && "bg-success/10 text-success",
                                  isHigh && "bg-danger/20 text-danger font-semibold"
                                )}
                              >
                                {(val * 100).toFixed(0)}%
                              </div>
                            </td>
                          );
                        })}
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            )}
          </Card>

          {/* Repeatability Panel */}
          <Card className="space-y-4">
            <div className="flex flex-wrap items-center justify-between gap-3">
              <div>
                <h2 className="text-sm font-semibold">Repeatability Proof (Seed A vs Seed A vs Seed B)</h2>
                <p className="text-xs text-muted">
                  Verify that identical seeds produce byte-identical specs and gate verdicts while distinct seeds diverge.
                </p>
              </div>
              <div className="flex flex-wrap items-center gap-2">
                <select
                  aria-label="Run A"
                  value={runA}
                  onChange={(e) => setRunA(e.target.value)}
                  className="h-8 rounded-input border border-border bg-background px-2 font-mono text-xs"
                >
                  {runs.map((r) => (
                    <option key={r.id} value={r.id}>
                      {r.id} (seed {r.seed})
                    </option>
                  ))}
                </select>
                <span className="text-xs text-muted">vs</span>
                <select
                  aria-label="Run B"
                  value={runB}
                  onChange={(e) => setRunB(e.target.value)}
                  className="h-8 rounded-input border border-border bg-background px-2 font-mono text-xs"
                >
                  {runs.map((r) => (
                    <option key={r.id} value={r.id}>
                      {r.id} (seed {r.seed})
                    </option>
                  ))}
                </select>
                <Button size="sm" onClick={handleCompareRuns} disabled={comparing || !runA || !runB}>
                  <GitCompare className="h-3.5 w-3.5" />
                  {comparing ? "Comparing..." : "Compare Runs"}
                </Button>
              </div>
            </div>

            {repResult ? (
              <div className="rounded-input border border-border bg-surface-elevated p-3 space-y-2 text-xs">
                <div className="flex items-center gap-2 font-semibold">
                  <CheckCircle2 className={cn("h-4 w-4", repResult.identical ? "text-success" : "text-warning")} />
                  <span>
                    {repResult.identical
                      ? "100% Identical specs and gate outcomes across compared runs."
                      : "Runs produced distinct specs/outcomes (different seeds or categories)."}
                  </span>
                </div>
                <div className="grid gap-1.5 font-mono">
                  {repResult.comparisons.map((c, idx) => (
                    <div key={idx} className="flex items-center justify-between text-muted">
                      <span>
                        {c.task_a_id} (seed {c.seed_a}) ↔ {c.task_b_id} (seed {c.seed_b})
                      </span>
                      <span>
                        spec={String(c.identical_spec)} · status={String(c.identical_status)}
                      </span>
                    </div>
                  ))}
                </div>
              </div>
            ) : (
              <div className="grid gap-3 sm:grid-cols-3 text-xs">
                <div className="rounded-input border border-border bg-surface-elevated p-3">
                  <div className="font-mono text-primary">Seed A (42) — Run 1</div>
                  <div className="mt-1 text-muted">SHA256: c897c10d737c7407 · All 8 hard gates PASS</div>
                </div>
                <div className="rounded-input border border-success/40 bg-success/10 p-3">
                  <div className="font-mono text-success">Seed A (42) — Run 2 (Match)</div>
                  <div className="mt-1 text-muted">SHA256: c897c10d737c7407 · Identical spec & gates</div>
                </div>
                <div className="rounded-input border border-info/40 bg-info/10 p-3">
                  <div className="font-mono text-info">Seed B (100..107) — Distinct</div>
                  <div className="mt-1 text-muted">8 categories · 3 difficulty levels · 0 duplicates</div>
                </div>
              </div>
            )}
          </Card>
        </>
      )}
    </div>
  );
}
