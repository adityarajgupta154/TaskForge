"use client";

import React, { useCallback, useEffect, useMemo, useState } from "react";
import Link from "next/link";
import { ArrowUpDown, Download, LayoutGrid, Search, Table as TableIcon } from "lucide-react";
import { DifficultyDots } from "@/components/DifficultyDots";
import { EmptyState, ErrorState, PageSkeleton } from "@/components/States";
import { StatusChip } from "@/components/StatusChip";
import { Button, Card, Input } from "@/components/ui/primitives";
import { api } from "@/lib/api";
import type { Repo, TaskSummary } from "@/lib/types";
import { cn } from "@/lib/utils";

type SortKey = "created_at" | "title" | "difficulty" | "mutation_score";

export default function TaskLibraryPage() {
  const [tasks, setTasks] = useState<TaskSummary[]>([]);
  const [repos, setRepos] = useState<Repo[]>([]);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);

  // Filters & view state
  const [repoFilter, setRepoFilter] = useState("");
  const [categoryFilter, setCategoryFilter] = useState("");
  const [difficultyFilter, setDifficultyFilter] = useState("");
  const [statusFilter, setStatusFilter] = useState("");
  const [search, setSearch] = useState("");
  const [viewMode, setViewMode] = useState<"table" | "grid">("table");
  const [sortKey, setSortKey] = useState<SortKey>("created_at");
  const [sortAsc, setSortAsc] = useState(false);
  const [selectedIds, setSelectedIds] = useState<string[]>([]);
  const [exporting, setExporting] = useState(false);

  const load = useCallback(async () => {
    setLoading(true);
    setError(null);
    try {
      const [taskList, repoList] = await Promise.all([
        api.listTasks({
          repo_id: repoFilter || undefined,
          category: categoryFilter || undefined,
          difficulty: difficultyFilter ? Number(difficultyFilter) : undefined,
          status: statusFilter || undefined,
          q: search || undefined,
          limit: 200
        }),
        api.listRepos()
      ]);
      setTasks(taskList);
      setRepos(repoList);
    } catch (err) {
      setError(err instanceof Error ? err.message : "Failed to load task library.");
    } finally {
      setLoading(false);
    }
  }, [repoFilter, categoryFilter, difficultyFilter, statusFilter, search]);

  useEffect(() => {
    load();
  }, [load]);

  const sortedTasks = useMemo(() => {
    const copy = [...tasks];
    copy.sort((a, b) => {
      let cmp = 0;
      if (sortKey === "title") cmp = a.title.localeCompare(b.title);
      else if (sortKey === "difficulty") cmp = a.difficulty - b.difficulty;
      else if (sortKey === "mutation_score") {
        cmp = (a.metrics?.mutation_score ?? -1) - (b.metrics?.mutation_score ?? -1);
      } else {
        cmp = a.created_at.localeCompare(b.created_at);
      }
      return sortAsc ? cmp : -cmp;
    });
    return copy;
  }, [tasks, sortKey, sortAsc]);

  const toggleSort = (key: SortKey) => {
    if (sortKey === key) setSortAsc((v) => !v);
    else {
      setSortKey(key);
      setSortAsc(false);
    }
  };

  const toggleSelect = (id: string) => {
    setSelectedIds((prev) => (prev.includes(id) ? prev.filter((x) => x !== id) : [...prev, id]));
  };

  const toggleSelectAll = () => {
    if (selectedIds.length === sortedTasks.length) setSelectedIds([]);
    else setSelectedIds(sortedTasks.map((t) => t.id));
  };

  const handleBatchExport = async () => {
    if (selectedIds.length === 0) return;
    setExporting(true);
    try {
      const blob = await api.exportBatchZip(selectedIds);
      const url = URL.createObjectURL(blob);
      const a = document.createElement("a");
      a.href = url;
      a.download = "taskforge_batch.zip";
      a.click();
      URL.revokeObjectURL(url);
    } catch (err) {
      setError(err instanceof Error ? err.message : "Batch export failed.");
    } finally {
      setExporting(false);
    }
  };

  const categories = useMemo(
    () => Array.from(new Set(tasks.map((t) => t.feature_category))).sort(),
    [tasks]
  );

  if (loading) return <PageSkeleton cards={4} />;
  if (error) return <ErrorState message={error} onRetry={load} />;

  return (
    <div className="space-y-6">
      <div className="flex flex-wrap items-center justify-between gap-4">
        <div>
          <h1 className="text-2xl font-semibold tracking-tight">Task Library</h1>
          <p className="text-sm text-muted">
            Browse, filter, inspect, and export validated benchmark task packages ({sortedTasks.length}).
          </p>
        </div>

        <div className="flex items-center gap-2">
          {selectedIds.length > 0 && (
            <Button onClick={handleBatchExport} disabled={exporting}>
              <Download className="h-4 w-4" />
              {exporting ? "Exporting..." : `Export (${selectedIds.length}) ZIP`}
            </Button>
          )}
          <div className="flex rounded-input border border-border bg-surface p-0.5">
            <button
              type="button"
              onClick={() => setViewMode("table")}
              aria-label="Table view"
              className={cn(
                "rounded-md p-1.5",
                viewMode === "table" ? "bg-primary text-white" : "text-muted hover:text-foreground"
              )}
            >
              <TableIcon className="h-4 w-4" />
            </button>
            <button
              type="button"
              onClick={() => setViewMode("grid")}
              aria-label="Card grid view"
              className={cn(
                "rounded-md p-1.5",
                viewMode === "grid" ? "bg-primary text-white" : "text-muted hover:text-foreground"
              )}
            >
              <LayoutGrid className="h-4 w-4" />
            </button>
          </div>
        </div>
      </div>

      {/* Filters Bar */}
      <Card className="grid gap-3 sm:grid-cols-2 lg:grid-cols-5">
        <div className="relative">
          <Search className="pointer-events-none absolute left-3 top-2.5 h-4 w-4 text-muted" />
          <Input
            placeholder="Search ID or title..."
            value={search}
            onChange={(e) => setSearch(e.target.value)}
            className="pl-9"
          />
        </div>

        <select
          aria-label="Filter by repository"
          value={repoFilter}
          onChange={(e) => setRepoFilter(e.target.value)}
          className="h-9 rounded-input border border-border bg-background px-3 text-sm"
        >
          <option value="">All repositories</option>
          {repos.map((r) => (
            <option key={r.id} value={r.id}>
              {r.name}
            </option>
          ))}
        </select>

        <select
          aria-label="Filter by category"
          value={categoryFilter}
          onChange={(e) => setCategoryFilter(e.target.value)}
          className="h-9 rounded-input border border-border bg-background px-3 text-sm"
        >
          <option value="">All categories</option>
          {categories.map((c) => (
            <option key={c} value={c}>
              {c.replace(/_/g, " ")}
            </option>
          ))}
        </select>

        <select
          aria-label="Filter by difficulty"
          value={difficultyFilter}
          onChange={(e) => setDifficultyFilter(e.target.value)}
          className="h-9 rounded-input border border-border bg-background px-3 text-sm"
        >
          <option value="">All difficulties</option>
          {[1, 2, 3, 4, 5].map((d) => (
            <option key={d} value={String(d)}>
              Difficulty {d}
            </option>
          ))}
        </select>

        <select
          aria-label="Filter by status"
          value={statusFilter}
          onChange={(e) => setStatusFilter(e.target.value)}
          className="h-9 rounded-input border border-border bg-background px-3 text-sm"
        >
          <option value="">All statuses</option>
          {["validated", "published", "needs_review", "rejected", "draft", "running"].map((st) => (
            <option key={st} value={st}>
              {st.replace(/_/g, " ")}
            </option>
          ))}
        </select>
      </Card>

      {sortedTasks.length === 0 ? (
        <EmptyState
          title="No matching tasks found"
          description="Try clearing your search filters, generating a new batch, or loading precomputed demo data from Overview."
          actionLabel="Reset filters"
          onAction={() => {
            setRepoFilter("");
            setCategoryFilter("");
            setDifficultyFilter("");
            setStatusFilter("");
            setSearch("");
          }}
        />
      ) : viewMode === "table" ? (
        <Card className="overflow-x-auto p-0">
          <table className="w-full border-collapse text-left text-sm">
            <thead>
              <tr className="border-b border-border text-xs uppercase tracking-wider text-muted">
                <th className="p-3">
                  <input
                    type="checkbox"
                    aria-label="Select all tasks"
                    checked={selectedIds.length === sortedTasks.length && sortedTasks.length > 0}
                    onChange={toggleSelectAll}
                    className="h-4 w-4 accent-primary"
                  />
                </th>
                <th className="p-3 font-medium">ID</th>
                <th className="p-3 font-medium">
                  <button type="button" onClick={() => toggleSort("title")} className="inline-flex items-center gap-1 hover:text-foreground">
                    Title <ArrowUpDown className="h-3 w-3" />
                  </button>
                </th>
                <th className="p-3 font-medium">Category</th>
                <th className="p-3 font-medium">
                  <button type="button" onClick={() => toggleSort("difficulty")} className="inline-flex items-center gap-1 hover:text-foreground">
                    Difficulty <ArrowUpDown className="h-3 w-3" />
                  </button>
                </th>
                <th className="p-3 font-medium">Status</th>
                <th className="p-3 font-medium">
                  <button type="button" onClick={() => toggleSort("mutation_score")} className="inline-flex items-center gap-1 hover:text-foreground">
                    Mutation <ArrowUpDown className="h-3 w-3" />
                  </button>
                </th>
                <th className="p-3 font-medium">pass@k</th>
                <th className="p-3 font-medium">Files</th>
                <th className="p-3 font-medium">
                  <button type="button" onClick={() => toggleSort("created_at")} className="inline-flex items-center gap-1 hover:text-foreground">
                    Created <ArrowUpDown className="h-3 w-3" />
                  </button>
                </th>
              </tr>
            </thead>
            <tbody className="divide-y divide-border/60">
              {sortedTasks.map((t) => (
                <tr key={t.id} className="hover:bg-surface-elevated/50 transition-colors">
                  <td className="p-3">
                    <input
                      type="checkbox"
                      aria-label={`Select ${t.id}`}
                      checked={selectedIds.includes(t.id)}
                      onChange={() => toggleSelect(t.id)}
                      className="h-4 w-4 accent-primary"
                    />
                  </td>
                  <td className="p-3 font-mono text-xs text-primary">
                    <Link href={`/tasks/${t.id}`} className="hover:underline">
                      {t.id}
                    </Link>
                  </td>
                  <td className="p-3 max-w-xs">
                    <Link href={`/tasks/${t.id}`} className="font-medium hover:text-primary line-clamp-1">
                      {t.title || t.id}
                    </Link>
                    {t.is_demo && (
                      <span className="mt-0.5 inline-block rounded bg-primary/15 px-1.5 py-0.5 font-mono text-[10px] text-primary">
                        PRE-GENERATED DEMO
                      </span>
                    )}
                  </td>
                  <td className="p-3 text-xs capitalize text-muted">
                    {t.feature_category.replace(/_/g, " ")}
                  </td>
                  <td className="p-3">
                    <DifficultyDots level={t.difficulty} />
                  </td>
                  <td className="p-3">
                    <StatusChip status={t.curation_status} />
                  </td>
                  <td className="p-3 font-mono text-xs">
                    {t.metrics?.mutation_score != null ? `${t.metrics.mutation_score.toFixed(0)}%` : "—"}
                  </td>
                  <td className="p-3 font-mono text-xs">
                    {t.metrics?.pass_at_k != null ? t.metrics.pass_at_k.toFixed(2) : "—"}
                  </td>
                  <td className="p-3 font-mono text-xs text-muted">{t.estimated_files_touched}</td>
                  <td className="p-3 font-mono text-xs text-muted">
                    {new Date(t.created_at).toLocaleDateString()}
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </Card>
      ) : (
        <div className="grid gap-4 md:grid-cols-2 lg:grid-cols-3">
          {sortedTasks.map((t) => (
            <Card key={t.id} className="flex flex-col justify-between gap-3">
              <div className="space-y-2">
                <div className="flex items-start justify-between gap-2">
                  <div className="flex items-center gap-2">
                    <input
                      type="checkbox"
                      aria-label={`Select ${t.id}`}
                      checked={selectedIds.includes(t.id)}
                      onChange={() => toggleSelect(t.id)}
                      className="h-4 w-4 accent-primary"
                    />
                    <span className="font-mono text-xs text-primary">{t.id}</span>
                  </div>
                  <StatusChip status={t.curation_status} />
                </div>
                <Link href={`/tasks/${t.id}`} className="block text-sm font-semibold hover:text-primary">
                  {t.title || t.id}
                </Link>
              </div>
              <div className="flex items-center justify-between border-t border-border pt-3 text-xs text-muted">
                <span className="capitalize">{t.feature_category.replace(/_/g, " ")}</span>
                <DifficultyDots level={t.difficulty} />
              </div>
            </Card>
          ))}
        </div>
      )}
    </div>
  );
}
