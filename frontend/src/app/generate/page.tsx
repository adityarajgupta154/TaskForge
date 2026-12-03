"use client";

import React, { Suspense, useEffect, useState } from "react";
import { useRouter, useSearchParams } from "next/navigation";
import { ArrowLeft, ArrowRight, Dices, Rocket } from "lucide-react";
import { EmptyState, ErrorState, PageSkeleton } from "@/components/States";
import { StatusChip } from "@/components/StatusChip";
import { Button, Card, Input } from "@/components/ui/primitives";
import { api } from "@/lib/api";
import type { Repo } from "@/lib/types";
import { cn } from "@/lib/utils";

const ALL_CATEGORIES = [
  "new_feature",
  "business_rule_change",
  "validation_error_handling",
  "refactor_behavior_preserved",
  "bug_fix",
  "api_extension",
  "data_persistence",
  "performance",
  "security",
  "concurrency_idempotency",
  "integration"
];

function GenerateWizardInner() {
  const router = useRouter();
  const searchParams = useSearchParams();
  const preselectedRepo = searchParams.get("repo_id") || "";

  const [step, setStep] = useState<1 | 2 | 3>(1);
  const [repos, setRepos] = useState<Repo[]>([]);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);

  const [repoId, setRepoId] = useState(preselectedRepo);
  const [count, setCount] = useState(5);
  const [seed, setSeed] = useState(42);
  const [diffMin, setDiffMin] = useState(1);
  const [diffMax, setDiffMax] = useState(5);
  const [selectedCats, setSelectedCats] = useState<string[]>(ALL_CATEGORIES);
  const [plannerMode, setPlannerMode] = useState<"coverage" | "seeded">("coverage");
  const [concurrency, setConcurrency] = useState(2);
  const [runSoftGates, setRunSoftGates] = useState(true);
  const [launching, setLaunching] = useState(false);

  const loadRepos = async () => {
    setLoading(true);
    setError(null);
    try {
      const list = await api.listRepos();
      setRepos(list);
      if (!repoId && list.length > 0) setRepoId(list[0].id);
    } catch (err) {
      setError(err instanceof Error ? err.message : "Failed to load repositories.");
    } finally {
      setLoading(false);
    }
  };

  useEffect(() => {
    loadRepos();
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, []);

  const handleQuickAddShopApi = async () => {
    setLoading(true);
    try {
      const created = await api.createRepo({ source_type: "sample", source_uri: "shop-api" });
      await loadRepos();
      setRepoId(created.id);
    } catch (err) {
      setError(err instanceof Error ? err.message : "Failed to add shop-api.");
      setLoading(false);
    }
  };

  const toggleCategory = (cat: string) => {
    setSelectedCats((prev) =>
      prev.includes(cat) ? (prev.length > 1 ? prev.filter((c) => c !== cat) : prev) : [...prev, cat]
    );
  };

  const handleLaunch = async () => {
    setLaunching(true);
    setError(null);
    try {
      const run = await api.createRun({
        repo_id: repoId,
        count,
        seed,
        difficulty_min: diffMin,
        difficulty_max: Math.max(diffMin, diffMax),
        categories: selectedCats,
        concurrency,
        planner_mode: plannerMode,
        run_soft_gates: runSoftGates
      });
      router.push(`/runs/${run.id}`);
    } catch (err) {
      setError(err instanceof Error ? err.message : "Failed to launch batch run.");
      setLaunching(false);
    }
  };

  if (loading) return <PageSkeleton cards={2} />;
  if (error) return <ErrorState message={error} onRetry={loadRepos} />;
  if (repos.length === 0) {
    return (
      <EmptyState
        title="Add a repository before generating tasks"
        description="TaskForge needs a target codebase and AST repo map to ground feature tasks."
        actionLabel="Quick-add shop-api"
        onAction={handleQuickAddShopApi}
      />
    );
  }

  const chosenRepo = repos.find((r) => r.id === repoId) || repos[0];
  const estMinutes = Math.ceil((count * (runSoftGates ? 2.5 : 1.0)) / concurrency);
  const estCost = (count * (runSoftGates ? 0.06 : 0.025)).toFixed(2);

  return (
    <div className="mx-auto max-w-4xl space-y-6">
      <div>
        <h1 className="text-2xl font-semibold tracking-tight">Generate Tasks</h1>
        <p className="text-sm text-muted">
          Configure seeded variation, quality gates, and launch a background factory batch.
        </p>
      </div>

      {/* Stepper Header */}
      <div className="flex items-center gap-3 text-xs font-medium">
        {[
          { n: 1, title: "1. Repository" },
          { n: 2, title: "2. Variation & Options" },
          { n: 3, title: "3. Review & Launch" }
        ].map((s) => (
          <button
            key={s.n}
            type="button"
            onClick={() => setStep(s.n as 1 | 2 | 3)}
            className={cn(
              "flex-1 rounded-input border px-3 py-2 text-left transition-colors",
              step === s.n
                ? "border-primary bg-primary/15 text-primary"
                : "border-border bg-surface text-muted hover:text-foreground"
            )}
          >
            {s.title}
          </button>
        ))}
      </div>

      {step === 1 && (
        <Card className="space-y-4">
          <h2 className="text-base font-semibold">Pick target repository</h2>
          <div className="grid gap-3 sm:grid-cols-2">
            {repos.map((r) => (
              <button
                key={r.id}
                type="button"
                onClick={() => setRepoId(r.id)}
                className={cn(
                  "flex flex-col gap-2 rounded-card border p-4 text-left transition-colors",
                  repoId === r.id
                    ? "border-primary bg-primary/10"
                    : "border-border bg-background hover:border-slate-500"
                )}
              >
                <div className="flex items-center justify-between">
                  <span className="font-semibold">{r.name}</span>
                  <StatusChip status={r.baseline_status} />
                </div>
                <span className="font-mono text-xs text-muted">
                  {r.language} · {r.framework} · {r.loc_count} LOC
                </span>
              </button>
            ))}
          </div>
          <div className="flex justify-end">
            <Button onClick={() => setStep(2)}>
              Next: Options
              <ArrowRight className="h-4 w-4" />
            </Button>
          </div>
        </Card>
      )}

      {step === 2 && (
        <Card className="space-y-5">
          <h2 className="text-base font-semibold">Generation & Variation Options</h2>
          <div className="grid gap-4 sm:grid-cols-3">
            <div>
              <label className="mb-1 block text-xs font-medium text-muted">Task count (1–20)</label>
              <Input
                type="number"
                min={1}
                max={20}
                value={count}
                onChange={(e) => setCount(Math.max(1, Math.min(20, Number(e.target.value) || 1)))}
              />
            </div>

            <div>
              <label className="mb-1 block text-xs font-medium text-muted">Deterministic Seed</label>
              <div className="flex gap-2">
                <Input
                  type="number"
                  value={seed}
                  onChange={(e) => setSeed(Number(e.target.value) || 0)}
                />
                <Button
                  type="button"
                  variant="secondary"
                  aria-label="Randomize seed"
                  onClick={() => setSeed(Math.floor(1 + Math.random() * 99999))}
                >
                  <Dices className="h-4 w-4" />
                </Button>
              </div>
            </div>

            <div>
              <label className="mb-1 block text-xs font-medium text-muted">Concurrency</label>
              <Input
                type="number"
                min={1}
                max={4}
                value={concurrency}
                onChange={(e) => setConcurrency(Math.max(1, Math.min(4, Number(e.target.value) || 1)))}
              />
            </div>
          </div>

          <div className="grid gap-4 sm:grid-cols-2">
            <div>
              <label className="mb-1 block text-xs font-medium text-muted">
                Difficulty range ({diffMin} – {diffMax})
              </label>
              <div className="flex items-center gap-3">
                <input
                  type="range"
                  min={1}
                  max={5}
                  value={diffMin}
                  onChange={(e) => setDiffMin(Number(e.target.value))}
                  aria-label="Minimum difficulty"
                  className="w-full accent-primary"
                />
                <input
                  type="range"
                  min={1}
                  max={5}
                  value={diffMax}
                  onChange={(e) => setDiffMax(Number(e.target.value))}
                  aria-label="Maximum difficulty"
                  className="w-full accent-primary"
                />
              </div>
            </div>

            <div>
              <label className="mb-1 block text-xs font-medium text-muted">Planner Mode</label>
              <select
                value={plannerMode}
                onChange={(e) => setPlannerMode(e.target.value as "coverage" | "seeded")}
                className="h-9 w-full rounded-input border border-border bg-background px-3 text-sm"
              >
                <option value="coverage">Coverage-driven (fill matrix gaps)</option>
                <option value="seeded">Isolated Seeded (repeatability mode)</option>
              </select>
            </div>
          </div>

          <div>
            <div className="mb-2 text-xs font-medium text-muted">
              Feature Categories ({selectedCats.length} selected)
            </div>
            <div className="flex flex-wrap gap-2">
              {ALL_CATEGORIES.map((cat) => {
                const active = selectedCats.includes(cat);
                return (
                  <button
                    key={cat}
                    type="button"
                    onClick={() => toggleCategory(cat)}
                    className={cn(
                      "rounded-full border px-2.5 py-1 text-xs capitalize transition-colors",
                      active
                        ? "border-primary/50 bg-primary/15 text-primary"
                        : "border-border bg-background text-muted"
                    )}
                  >
                    {cat.replace(/_/g, " ")}
                  </button>
                );
              })}
            </div>
          </div>

          <label className="flex items-center gap-2 text-sm">
            <input
              type="checkbox"
              checked={runSoftGates}
              onChange={(e) => setRunSoftGates(e.target.checked)}
              className="h-4 w-4 accent-primary"
            />
            <span>Run S1–S6 quality gates (mutation score, coverage, 3 wrong solutions, clarity)</span>
          </label>

          <div className="flex justify-between">
            <Button variant="secondary" onClick={() => setStep(1)}>
              <ArrowLeft className="h-4 w-4" />
              Back
            </Button>
            <Button onClick={() => setStep(3)}>
              Next: Review
              <ArrowRight className="h-4 w-4" />
            </Button>
          </div>
        </Card>
      )}

      {step === 3 && (
        <Card className="space-y-5">
          <h2 className="text-base font-semibold">Review & Launch</h2>
          <div className="grid gap-4 rounded-input border border-border bg-surface-elevated p-4 sm:grid-cols-2">
            <div>
              <div className="text-xs text-muted">Repository</div>
              <div className="font-semibold">{chosenRepo.name}</div>
            </div>
            <div>
              <div className="text-xs text-muted">Batch Size & Seed</div>
              <div className="font-mono text-sm">
                {count} tasks · seed {seed} ({plannerMode})
              </div>
            </div>
            <div>
              <div className="text-xs text-muted">Estimated Time</div>
              <div className="font-mono text-sm">~{estMinutes} min</div>
            </div>
            <div>
              <div className="text-xs text-muted">Estimated Cost</div>
              <div className="font-mono text-sm text-success">~${estCost} USD</div>
            </div>
          </div>

          <div className="flex justify-between">
            <Button variant="secondary" onClick={() => setStep(2)}>
              <ArrowLeft className="h-4 w-4" />
              Back
            </Button>
            <Button onClick={handleLaunch} disabled={launching}>
              <Rocket className="h-4 w-4" />
              {launching ? "Launching..." : "Launch Factory Run"}
            </Button>
          </div>
        </Card>
      )}
    </div>
  );
}

export default function GeneratePage() {
  return (
    <Suspense fallback={<PageSkeleton cards={2} />}>
      <GenerateWizardInner />
    </Suspense>
  );
}
