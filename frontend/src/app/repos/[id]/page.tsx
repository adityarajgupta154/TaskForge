"use client";

import React, { useCallback, useEffect, useState } from "react";
import Link from "next/link";
import { useParams } from "next/navigation";
import { ArrowLeft, ChevronDown, ChevronRight, FileCode, Folder, Sparkles } from "lucide-react";
import { ErrorState, PageSkeleton } from "@/components/States";
import { StatusChip } from "@/components/StatusChip";
import { Button, Card } from "@/components/ui/primitives";
import { api } from "@/lib/api";
import type { Repo, RepoMapResponse } from "@/lib/types";

export default function RepoDetailPage() {
  const params = useParams<{ id: string }>();
  const repoId = params.id;
  const [repo, setRepo] = useState<Repo | null>(null);
  const [mapRes, setMapRes] = useState<RepoMapResponse | null>(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);
  const [treeOpen, setTreeOpen] = useState(true);

  const load = useCallback(async () => {
    setLoading(true);
    setError(null);
    try {
      const [r, m] = await Promise.all([api.getRepo(repoId), api.getRepoMap(repoId)]);
      setRepo(r);
      setMapRes(m);
    } catch (err) {
      setError(err instanceof Error ? err.message : "Failed to load repository details.");
    } finally {
      setLoading(false);
    }
  }, [repoId]);

  useEffect(() => {
    load();
  }, [load]);

  if (loading) return <PageSkeleton cards={3} />;
  if (error) return <ErrorState message={error} onRetry={load} />;
  if (!repo || !mapRes) return null;

  const rmap = mapRes.repo_map;

  return (
    <div className="space-y-6">
      <div className="flex flex-wrap items-center justify-between gap-4">
        <div className="flex items-center gap-3">
          <Link href="/repos">
            <Button variant="secondary" size="sm">
              <ArrowLeft className="h-4 w-4" />
              Back
            </Button>
          </Link>
          <div>
            <div className="flex items-center gap-2.5">
              <h1 className="text-2xl font-semibold tracking-tight">{repo.name}</h1>
              <StatusChip status={repo.baseline_status} />
            </div>
            <p className="font-mono text-xs text-muted">
              {repo.language} · {repo.framework} · {repo.loc_count} LOC · ~{mapRes.estimated_tokens} map tokens
            </p>
          </div>
        </div>
        <Link href={`/generate?repo_id=${encodeURIComponent(repo.id)}`}>
          <Button>
            <Sparkles className="h-4 w-4" />
            Generate tasks
          </Button>
        </Link>
      </div>

      <div className="grid gap-4 lg:grid-cols-3">
        {/* Collapsible File Tree */}
        <Card className="lg:col-span-1">
          <button
            type="button"
            onClick={() => setTreeOpen((o) => !o)}
            className="flex w-full items-center justify-between text-sm font-semibold"
          >
            <span className="inline-flex items-center gap-2">
              <Folder className="h-4 w-4 text-primary" />
              File Tree ({rmap.file_tree.length})
            </span>
            {treeOpen ? <ChevronDown className="h-4 w-4" /> : <ChevronRight className="h-4 w-4" />}
          </button>
          {treeOpen && (
            <ul className="mt-3 max-h-80 space-y-1 overflow-y-auto font-mono text-xs text-muted">
              {rmap.file_tree.map((filePath) => (
                <li key={filePath} className="flex items-center gap-1.5 truncate">
                  <FileCode className="h-3.5 w-3.5 shrink-0 text-info" />
                  <span className="truncate">{filePath}</span>
                </li>
              ))}
            </ul>
          )}
        </Card>

        {/* Routes & Models */}
        <Card className="lg:col-span-2 space-y-4">
          <div>
            <h2 className="text-sm font-semibold">Detected API Routes ({rmap.routes.length})</h2>
            <div className="mt-2 max-h-44 overflow-y-auto rounded-input border border-border bg-background p-2.5 font-mono text-xs">
              {rmap.routes.length === 0 ? (
                <span className="text-muted">No routes detected.</span>
              ) : (
                rmap.routes.map((rt, i) => (
                  <div key={`${rt.method}-${rt.path}-${i}`} className="flex items-center gap-2 py-0.5">
                    <span className="w-14 font-semibold text-primary">{rt.method}</span>
                    <span className="text-foreground">{rt.path}</span>
                    <span className="ml-auto text-muted">{rt.handler}()</span>
                  </div>
                ))
              )}
            </div>
          </div>

          <div>
            <h2 className="text-sm font-semibold">Data Models ({rmap.data_models.length})</h2>
            <div className="mt-2 flex flex-wrap gap-1.5">
              {rmap.data_models.map((m) => (
                <span
                  key={`${m.module}-${m.name}`}
                  className="rounded-md border border-border bg-surface-elevated px-2 py-1 font-mono text-xs"
                >
                  {m.name} <span className="text-muted">({m.kind})</span>
                </span>
              ))}
            </div>
          </div>
        </Card>
      </div>

      {/* Baseline Test Output */}
      <Card>
        <h2 className="text-sm font-semibold">Baseline Test Output ({repo.test_command})</h2>
        <pre className="mt-3 max-h-60 overflow-auto rounded-input border border-border bg-background p-3 font-mono text-xs text-muted whitespace-pre-wrap">
          {repo.baseline_output || "No baseline output recorded yet."}
        </pre>
      </Card>
    </div>
  );
}
