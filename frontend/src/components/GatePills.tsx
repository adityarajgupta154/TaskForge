"use client";

import React from "react";
import { Check, X } from "lucide-react";
import { cn } from "@/lib/utils";

const HARD_GATES = ["H1", "H2", "H3", "H4", "H5", "H6", "H7", "H8"];

export function GatePills({
  gates,
  onSelectGate,
  selectedGate
}: {
  gates: Record<string, boolean>;
  onSelectGate?: (code: string) => void;
  selectedGate?: string | null;
}) {
  return (
    <div className="flex flex-wrap gap-1.5" role="group" aria-label="Validation hard gates">
      {HARD_GATES.map((code) => {
        const val = gates[code];
        const passed = val === true;
        const failed = val === false;
        return (
          <button
            key={code}
            type="button"
            onClick={() => onSelectGate?.(code)}
            aria-label={`Gate ${code} ${passed ? "passed" : failed ? "failed" : "pending"}`}
            className={cn(
              "inline-flex items-center gap-1 rounded-md border px-2 py-0.5 font-mono text-xs font-medium transition-colors focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-primary",
              passed && "border-success/40 bg-success/15 text-success",
              failed && "border-danger/40 bg-danger/15 text-danger",
              !passed && !failed && "border-border bg-surface-elevated text-muted",
              selectedGate === code && "ring-2 ring-primary"
            )}
          >
            {passed ? <Check className="h-3 w-3" /> : failed ? <X className="h-3 w-3" /> : null}
            {code}
          </button>
        );
      })}
    </div>
  );
}
