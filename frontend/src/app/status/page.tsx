"use client";

import React, { useCallback, useEffect, useState } from "react";
import { Activity, AlertTriangle, CheckCircle2, RefreshCw, XCircle } from "lucide-react";
import { ErrorState, PageSkeleton } from "@/components/States";
import { StatusChip } from "@/components/StatusChip";
import { Button, Card } from "@/components/ui/primitives";
import { api } from "@/lib/api";
import type { HealthDetails } from "@/lib/types";

export default function StatusPage() {
  const [data, setData] = useState<HealthDetails | null>(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);

  const load = useCallback(async () => {
    setLoading(true);
    setError(null);
    try {
      setData(await api.getHealthDetails());
    } catch (err) {
      setError(err instanceof Error ? err.message : "Failed to fetch system health.");
    } finally {
      setLoading(false);
    }
  }, []);

  useEffect(() => {
    load();
  }, [load]);

  if (loading) return <PageSkeleton cards={4} />;
  if (error) return <ErrorState message={error} onRetry={load} />;
  if (!data) return null;

  return (
    <div className="space-y-6">
      <div className="flex flex-wrap items-center justify-between gap-4">
        <div>
          <h1 className="flex items-center gap-2 text-2xl font-semibold tracking-tight">
            <Activity className="h-6 w-6 text-primary" />
            System Health & Sandbox Status
          </h1>
          <p className="text-sm text-muted">
            Live readiness checks for Docker, SQLite, LLM provider keys, and sandbox images.
          </p>
        </div>
        <div className="flex items-center gap-3">
          <StatusChip
            status={data.status === "ok" ? "validated" : "needs_review"}
            label={data.status === "ok" ? "ALL SYSTEMS READY" : "DEGRADED (SEE HINTS)"}
          />
          <Button variant="secondary" onClick={load}>
            <RefreshCw className="h-4 w-4" />
            Re-check
          </Button>
        </div>
      </div>

      <div className="grid gap-4 md:grid-cols-2">
        {data.checks.map((chk) => (
          <Card key={chk.name} className="space-y-2">
            <div className="flex items-center justify-between">
              <div className="flex items-center gap-2">
                {chk.status === "ok" ? (
                  <CheckCircle2 className="h-5 w-5 text-success" />
                ) : chk.status === "warn" ? (
                  <AlertTriangle className="h-5 w-5 text-warning" />
                ) : (
                  <XCircle className="h-5 w-5 text-danger" />
                )}
                <h2 className="text-sm font-semibold">{chk.name}</h2>
              </div>
              <StatusChip
                status={chk.status === "ok" ? "validated" : chk.status === "warn" ? "needs_review" : "rejected"}
                label={chk.status.toUpperCase()}
              />
            </div>
            <p className="font-mono text-xs text-muted">{chk.detail}</p>
            {chk.fix_hint && (
              <div className="rounded-input border border-warning/30 bg-warning/10 px-3 py-2 text-xs text-foreground">
                <span className="font-semibold text-warning">Fix hint: </span>
                {chk.fix_hint}
              </div>
            )}
          </Card>
        ))}
      </div>
    </div>
  );
}
