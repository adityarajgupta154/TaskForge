"use client";

import React, { useCallback, useEffect, useState } from "react";
import { Archive, Download, FileJson, FileText } from "lucide-react";
import { MarkdownView } from "@/components/MarkdownView";
import { EmptyState, ErrorState, PageSkeleton } from "@/components/States";
import { StatusChip } from "@/components/StatusChip";
import { Button, Card } from "@/components/ui/primitives";
import { api } from "@/lib/api";
import type { TaskSummary } from "@/lib/types";

export default function ExportsPage() {
  const [tasks, setTasks] = useState<TaskSummary[]>([]);
  const [selectedIds, setSelectedIds] = useState<string[]>([]);
  const [jsonlStatus, setJsonlStatus] = useState<"validated" | "all">("validated");
  const [evidencePreview, setEvidencePreview] = useState<string | null>(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);
  const [exportingZip, setExportingZip] = useState(false);

  const load = useCallback(async () => {
    setLoading(true);
    setError(null);
    try {
      const list = await api.listTasks({ limit: 200 });
      setTasks(list);
      setSelectedIds(list.filter((t) => t.curation_status === "validated").map((t) => t.id));
    } catch (err) {
      setError(err instanceof Error ? err.message : "Failed to load exportable tasks.");
    } finally {
      setLoading(false);
    }
  }, []);

  useEffect(() => {
    load();
  }, [load]);

  const handlePreviewEvidence = async () => {
    try {
      const md = await api.fetchEvidencePackText();
      setEvidencePreview(md);
    } catch (err) {
      setError(err instanceof Error ? err.message : "Failed to generate Evidence Pack.");
    }
  };

  const handleBatchZip = async () => {
    if (selectedIds.length === 0) return;
    setExportingZip(true);
    try {
      const blob = await api.exportBatchZip(selectedIds);
      const url = URL.createObjectURL(blob);
      const a = document.createElement("a");
      a.href = url;
      a.download = "taskforge_batch.zip";
      a.click();
      URL.revokeObjectURL(url);
    } catch (err) {
      setError(err instanceof Error ? err.message : "Failed to export ZIP archive.");
    } finally {
      setExportingZip(false);
    }
  };

  const toggleId = (id: string) => {
    setSelectedIds((prev) => (prev.includes(id) ? prev.filter((x) => x !== id) : [...prev, id]));
  };

  if (loading) return <PageSkeleton cards={3} />;
  if (error) return <ErrorState message={error} onRetry={load} />;

  return (
    <div className="space-y-6">
      <div>
        <h1 className="text-2xl font-semibold tracking-tight">Exports & Evidence Pack</h1>
        <p className="text-sm text-muted">
          Download benchmark-ready task archives, SWE-bench JSONL, and the 10-section hackathon Evidence Pack.
        </p>
      </div>

      <div className="grid gap-4 lg:grid-cols-3">
        {/* Evidence Pack */}
        <Card className="flex flex-col justify-between gap-4 border-primary/30">
          <div className="space-y-2">
            <div className="flex items-center gap-2 text-primary">
              <FileText className="h-5 w-5" />
              <h2 className="text-base font-semibold text-foreground">Judges Evidence Pack</h2>
            </div>
            <p className="text-xs text-muted">
              Auto-generated Markdown report covering all 10 PRD Section 14 proof sections: pass rates,
              mutation scores, 5-run flakiness, 3 wrong-solution results, diversity, and cost.
            </p>
          </div>
          <div className="flex flex-wrap gap-2">
            <Button variant="secondary" size="sm" onClick={handlePreviewEvidence}>
              Preview Report
            </Button>
            <a
              href={api.evidencePackUrl}
              download="evidence_pack.md"
              className="inline-flex h-8 items-center gap-1.5 rounded-input bg-primary px-3 text-xs font-medium text-white hover:bg-indigo-500"
            >
              <Download className="h-3.5 w-3.5" />
              Download .md
            </a>
          </div>
        </Card>

        {/* JSONL Benchmark Export */}
        <Card className="flex flex-col justify-between gap-4">
          <div className="space-y-2">
            <div className="flex items-center gap-2 text-info">
              <FileJson className="h-5 w-5" />
              <h2 className="text-base font-semibold text-foreground">SWE-bench JSONL</h2>
            </div>
            <p className="text-xs text-muted">
              Standard benchmark JSONL containing <code>instance_id</code>,{" "}
              <code>problem_statement</code>, <code>patch</code>, <code>test_patch</code>, and gate metrics.
            </p>
            <select
              aria-label="JSONL status filter"
              value={jsonlStatus}
              onChange={(e) => setJsonlStatus(e.target.value as "validated" | "all")}
              className="h-8 w-full rounded-input border border-border bg-background px-2 text-xs"
            >
              <option value="validated">Validated tasks only</option>
              <option value="all">All tasks (including rejected/demo)</option>
            </select>
          </div>
          <a
            href={api.jsonlUrl(jsonlStatus)}
            download="taskforge_tasks.jsonl"
            className="inline-flex h-8 items-center justify-center gap-1.5 rounded-input border border-border bg-surface-elevated px-3 text-xs font-medium hover:border-slate-500"
          >
            <Download className="h-3.5 w-3.5" />
            Download JSONL
          </a>
        </Card>

        {/* Batch ZIP Export */}
        <Card className="flex flex-col justify-between gap-4">
          <div className="space-y-2">
            <div className="flex items-center gap-2 text-success">
              <Archive className="h-5 w-5" />
              <h2 className="text-base font-semibold text-foreground">Batch ZIP Package</h2>
            </div>
            <p className="text-xs text-muted">
              Exports self-contained <code>tasks/&lt;id&gt;/</code> folders with{" "}
              <code>requirements.md</code>, <code>reference_solution.patch</code>, hidden{" "}
              <code>tests/</code>, and <code>run.sh</code>.
            </p>
          </div>
          <Button onClick={handleBatchZip} disabled={exportingZip || selectedIds.length === 0}>
            <Download className="h-4 w-4" />
            {exportingZip ? "Packaging..." : `Download ${selectedIds.length} Selected ZIP`}
          </Button>
        </Card>
      </div>

      {evidencePreview && (
        <Card className="space-y-3">
          <div className="flex items-center justify-between border-b border-border pb-2">
            <h2 className="text-sm font-semibold">Evidence Pack Preview</h2>
            <Button variant="ghost" size="sm" onClick={() => setEvidencePreview(null)}>
              Close
            </Button>
          </div>
          <div className="max-h-96 overflow-y-auto pr-2">
            <MarkdownView content={evidencePreview} />
          </div>
        </Card>
      )}

      {/* Task Selection List */}
      {tasks.length === 0 ? (
        <EmptyState
          title="No tasks available to export"
          description="Generate tasks or load demo data from Overview first."
        />
      ) : (
        <Card className="space-y-3">
          <div className="flex items-center justify-between">
            <h2 className="text-sm font-semibold">Select Tasks for ZIP Export</h2>
            <div className="flex gap-2">
              <Button variant="ghost" size="sm" onClick={() => setSelectedIds(tasks.map((t) => t.id))}>
                Select all
              </Button>
              <Button variant="ghost" size="sm" onClick={() => setSelectedIds([])}>
                Clear
              </Button>
            </div>
          </div>
          <div className="max-h-80 divide-y divide-border/60 overflow-y-auto">
            {tasks.map((t) => (
              <div key={t.id} className="flex items-center justify-between py-2 text-xs">
                <label className="flex items-center gap-3 cursor-pointer">
                  <input
                    type="checkbox"
                    checked={selectedIds.includes(t.id)}
                    onChange={() => toggleId(t.id)}
                    className="h-4 w-4 accent-primary"
                  />
                  <span className="font-mono text-primary">{t.id}</span>
                  <span className="font-medium text-foreground">{t.title || t.id}</span>
                </label>
                <div className="flex items-center gap-3">
                  <StatusChip status={t.curation_status} />
                  <a
                    href={api.exportTaskZipUrl(t.id)}
                    className="text-primary hover:underline font-mono"
                  >
                    ZIP
                  </a>
                </div>
              </div>
            ))}
          </div>
        </Card>
      )}
    </div>
  );
}
