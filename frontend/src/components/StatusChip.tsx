import React from "react";
import { cn } from "@/lib/utils";

const STATUS_STYLES: Record<string, string> = {
  draft: "bg-slate-500/15 text-slate-300 border-slate-500/30",
  queued: "bg-slate-500/15 text-slate-300 border-slate-500/30",
  running: "bg-info/15 text-info border-info/35",
  repairing: "bg-warning/15 text-warning border-warning/35",
  validated: "bg-success/15 text-success border-success/35",
  passed: "bg-success/15 text-success border-success/35",
  completed: "bg-success/15 text-success border-success/35",
  rejected: "bg-danger/15 text-danger border-danger/35",
  failed: "bg-danger/15 text-danger border-danger/35",
  error: "bg-danger/15 text-danger border-danger/35",
  cancelled: "bg-slate-500/15 text-slate-400 border-slate-500/30",
  needs_review: "bg-warning/15 text-warning border-warning/35",
  published: "bg-primary/15 text-primary border-primary/35"
};

export function StatusChip({
  status,
  label,
  className
}: {
  status: string;
  label?: string;
  className?: string;
}) {
  const key = status.toLowerCase();
  const style = STATUS_STYLES[key] || STATUS_STYLES.draft;
  const isPulsing = key === "running" || key === "repairing";

  return (
    <span
      className={cn(
        "inline-flex items-center gap-1.5 rounded-full border px-2.5 py-0.5 text-xs font-medium capitalize",
        style,
        className
      )}
    >
      {isPulsing && (
        <span
          className={cn(
            "h-1.5 w-1.5 rounded-full animate-pulse",
            key === "running" ? "bg-info" : "bg-warning"
          )}
        />
      )}
      {label || status.replace(/_/g, " ")}
    </span>
  );
}
