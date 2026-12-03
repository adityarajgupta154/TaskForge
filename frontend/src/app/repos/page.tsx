"use client";

import React, { useCallback, useEffect, useState } from "react";
import Link from "next/link";
import { FileCode2, FolderGit2, GitBranch, Plus, Upload, X } from "lucide-react";
import { EmptyState, ErrorState, PageSkeleton } from "@/components/States";
import { StatusChip } from "@/components/StatusChip";
import { Button, Card, Input } from "@/components/ui/primitives";
import { api } from "@/lib/api";
import type { Repo } from "@/lib/types";
import { cn } from "@/lib/utils";

export default function RepositoriesPage() {
  const [repos, setRepos] = useState<Repo[]>([]);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);
  const [modalOpen, setModalOpen] = useState(false);

  // Add modal state
  const [tab, setTab] = useState<"sample" | "github" | "zip">("sample");
  const [sampleName, setSampleName] = useState("shop-api");
  const [githubUrl, setGithubUrl] = useState("");
  const [zipFile, setZipFile] = useState<File | null>(null);
  const [languageOverride, setLanguageOverride] = useState("");
  const [testCmdOverride, setTestCmdOverride] = useState("");
  const [submitting, setSubmitting] = useState(false);
  const [formError, setFormError] = useState<string | null>(null);

  const load = useCallback(async () => {
    setLoading(true);
    setError(null);
    try {
      setRepos(await api.listRepos());
    } catch (err) {
      setError(err instanceof Error ? err.message : "Failed to load repositories.");
    } finally {
      setLoading(false);
    }
  }, []);

  useEffect(() => {
    load();
  }, [load]);

  const handleSubmit = async (e: React.FormEvent) => {
    e.preventDefault();
    setSubmitting(true);
    setFormError(null);
    try {
      if (tab === "zip") {
        if (!zipFile) throw new Error("Choose a .zip archive first.");
        const fd = new FormData();
        fd.append("file", zipFile);
        if (languageOverride) fd.append("language", languageOverride);
        if (testCmdOverride) fd.append("test_command", testCmdOverride);
        await api.uploadRepoZip(fd);
      } else {
        await api.createRepo({
          source_type: tab,
          source_uri: tab === "sample" ? sampleName : githubUrl.trim(),
          language: languageOverride || undefined,
          test_command: testCmdOverride || undefined
        });
      }
      setModalOpen(false);
      await load();
    } catch (err) {
      setFormError(err instanceof Error ? err.message : "Repository ingestion failed.");
    } finally {
      setSubmitting(false);
    }
  };

  if (loading) return <PageSkeleton cards={3} />;
  if (error) return <ErrorState message={error} onRetry={load} />;

  return (
    <div className="space-y-6">
      <div className="flex flex-wrap items-center justify-between gap-4">
        <div>
          <h1 className="text-2xl font-semibold tracking-tight">Repositories</h1>
          <p className="text-sm text-muted">
            Ingested target codebases, baseline test verdicts, and AST repo maps.
          </p>
        </div>
        <Button onClick={() => setModalOpen(true)}>
          <Plus className="h-4 w-4" />
          Add repository
        </Button>
      </div>

      {repos.length === 0 ? (
        <EmptyState
          title="No repositories ingested"
          description="Add the bundled shop-api sample repo, clone from GitHub, or upload a zip archive to inspect its AST map."
          actionLabel="Add repository"
          onAction={() => setModalOpen(true)}
          icon={<FolderGit2 className="h-5 w-5" />}
        />
      ) : (
        <div className="grid gap-4 md:grid-cols-2 lg:grid-cols-3">
          {repos.map((repo) => (
            <Link key={repo.id} href={`/repos/${repo.id}`}>
              <Card className="h-full transition-colors hover:border-primary/60">
                <div className="flex items-start justify-between gap-3">
                  <div>
                    <h2 className="text-base font-semibold">{repo.name}</h2>
                    <p className="mt-0.5 font-mono text-xs text-muted">
                      {repo.language} · {repo.framework}
                    </p>
                  </div>
                  <StatusChip status={repo.baseline_status} />
                </div>

                <div className="mt-4 grid grid-cols-3 gap-2 rounded-input border border-border bg-surface-elevated p-2.5 text-center">
                  <div>
                    <div className="font-mono text-sm font-semibold">{repo.loc_count}</div>
                    <div className="text-[11px] text-muted">LOC</div>
                  </div>
                  <div>
                    <div className="font-mono text-sm font-semibold">{repo.baseline_test_count}</div>
                    <div className="text-[11px] text-muted">Tests</div>
                  </div>
                  <div>
                    <div className="font-mono text-sm font-semibold truncate">{repo.base_commit}</div>
                    <div className="text-[11px] text-muted">Commit</div>
                  </div>
                </div>

                <div className="mt-3 flex items-center justify-between text-xs text-muted">
                  <span className="inline-flex items-center gap-1 font-mono">
                    <GitBranch className="h-3.5 w-3.5" />
                    {repo.test_command}
                  </span>
                  <span className="inline-flex items-center gap-1 text-primary">
                    <FileCode2 className="h-3.5 w-3.5" />
                    Inspect map →
                  </span>
                </div>
              </Card>
            </Link>
          ))}
        </div>
      )}

      {/* Add Repository Modal */}
      {modalOpen && (
        <div
          className="fixed inset-0 z-50 flex items-center justify-center bg-black/65 p-4"
          role="dialog"
          aria-modal="true"
          aria-label="Add repository"
        >
          <Card className="w-full max-w-lg">
            <div className="flex items-center justify-between border-b border-border pb-3">
              <h2 className="text-base font-semibold">Add repository</h2>
              <button
                type="button"
                aria-label="Close modal"
                onClick={() => setModalOpen(false)}
                className="rounded-md p-1 text-muted hover:text-foreground"
              >
                <X className="h-4 w-4" />
              </button>
            </div>

            <div className="mt-4 flex gap-2 border-b border-border pb-3" role="tablist">
              {(["sample", "github", "zip"] as const).map((t) => (
                <button
                  key={t}
                  type="button"
                  role="tab"
                  aria-selected={tab === t}
                  onClick={() => setTab(t)}
                  className={cn(
                    "rounded-input px-3 py-1.5 text-xs font-medium capitalize",
                    tab === t
                      ? "bg-primary text-white"
                      : "bg-surface-elevated text-muted hover:text-foreground"
                  )}
                >
                  {t === "github" ? "GitHub URL" : t === "zip" ? "ZIP Upload" : "Sample"}
                </button>
              ))}
            </div>

            <form onSubmit={handleSubmit} className="mt-4 space-y-4">
              {tab === "sample" && (
                <div>
                  <label className="mb-1.5 block text-xs font-medium text-muted">
                    Bundled Sample Repository
                  </label>
                  <select
                    value={sampleName}
                    onChange={(e) => setSampleName(e.target.value)}
                    className="h-9 w-full rounded-input border border-border bg-background px-3 text-sm text-foreground"
                  >
                    <option value="shop-api">shop-api (Python / FastAPI)</option>
                    <option value="taskboard">taskboard (Python / FastAPI)</option>
                    <option value="inventory-service">inventory-service (TypeScript / Express)</option>
                  </select>
                </div>
              )}

              {tab === "github" && (
                <div>
                  <label className="mb-1.5 block text-xs font-medium text-muted">GitHub Repository URL</label>
                  <Input
                    required
                    placeholder="https://github.com/org/repo.git"
                    value={githubUrl}
                    onChange={(e) => setGithubUrl(e.target.value)}
                  />
                </div>
              )}

              {tab === "zip" && (
                <div>
                  <label className="mb-1.5 block text-xs font-medium text-muted">Repository ZIP Archive</label>
                  <label className="flex cursor-pointer items-center justify-center gap-2 rounded-input border border-dashed border-border bg-background p-4 text-xs text-muted hover:border-primary">
                    <Upload className="h-4 w-4" />
                    <span>{zipFile ? zipFile.name : "Select .zip file"}</span>
                    <input
                      type="file"
                      accept=".zip"
                      className="sr-only"
                      onChange={(e) => setZipFile(e.target.files?.[0] || null)}
                    />
                  </label>
                </div>
              )}

              <div className="grid gap-3 sm:grid-cols-2">
                <div>
                  <label className="mb-1 block text-xs text-muted">Language override (optional)</label>
                  <Input
                    placeholder="auto-detect"
                    value={languageOverride}
                    onChange={(e) => setLanguageOverride(e.target.value)}
                  />
                </div>
                <div>
                  <label className="mb-1 block text-xs text-muted">Test command override</label>
                  <Input
                    placeholder="auto-detect (pytest)"
                    value={testCmdOverride}
                    onChange={(e) => setTestCmdOverride(e.target.value)}
                  />
                </div>
              </div>

              {formError && <p className="text-xs text-danger">{formError}</p>}

              <div className="flex justify-end gap-2 pt-2">
                <Button type="button" variant="secondary" onClick={() => setModalOpen(false)}>
                  Cancel
                </Button>
                <Button type="submit" disabled={submitting}>
                  {submitting ? "Ingesting..." : "Ingest & Analyze"}
                </Button>
              </div>
            </form>
          </Card>
        </div>
      )}
    </div>
  );
}
