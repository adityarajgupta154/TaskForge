"use client";

import React from "react";
import { motion } from "framer-motion";
import { Check, RefreshCw, X } from "lucide-react";
import { cn } from "@/lib/utils";

const STAGES = [
  { key: "ideating", label: "Ideate" },
  { key: "writing_spec", label: "Spec" },
  { key: "solving", label: "Solve" },
  { key: "writing_tests", label: "Tests" },
  { key: "validating", label: "Validate" },
  { key: "completed", label: "Score" }
];

const STAGE_ORDER: Record<string, number> = {
  queued: -1,
  ideating: 0,
  writing_spec: 1,
  solving: 2,
  writing_tests: 3,
  validating: 4,
  repairing: 4,
  completed: 5,
  failed: 4
};

export function StageStepper({
  currentStage,
  status,
  repairAttempt = 0,
  maxRetries = 2
}: {
  currentStage: string;
  status: string;
  repairAttempt?: number;
  maxRetries?: number;
}) {
  const activeIdx = STAGE_ORDER[currentStage] ?? 0;
  const isRepairing = currentStage === "repairing" || repairAttempt > 0;
  const isFailed = status === "rejected" || currentStage === "failed";
  const isDone = status === "validated" || currentStage === "completed";

  return (
    <div className="space-y-2">
      <div className="flex items-center justify-between gap-2">
        <div className="flex flex-1 items-center gap-1.5" role="list" aria-label="Pipeline stages">
          {STAGES.map((st, idx) => {
            const passed = isDone || idx < activeIdx;
            const active = !isDone && !isFailed && idx === activeIdx;
            const failedHere = isFailed && idx === activeIdx;

            return (
              <React.Fragment key={st.key}>
                <div role="listitem" className="flex items-center gap-1.5">
                  <motion.div
                    animate={active ? { scale: [1, 1.08, 1] } : {}}
                    transition={{ repeat: active ? Infinity : 0, duration: 1.4 }}
                    className={cn(
                      "flex h-6 items-center gap-1 rounded-md border px-2 text-[11px] font-medium",
                      passed && "border-success/40 bg-success/15 text-success",
                      active && "border-info/50 bg-info/15 text-info",
                      failedHere && "border-danger/50 bg-danger/15 text-danger",
                      !passed && !active && !failedHere && "border-border bg-surface-elevated text-muted"
                    )}
                  >
                    {passed && <Check className="h-3 w-3" />}
                    {failedHere && <X className="h-3 w-3" />}
                    {active && <span className="h-1.5 w-1.5 rounded-full bg-info animate-pulse" />}
                    <span>{st.label}</span>
                  </motion.div>
                </div>
                {idx < STAGES.length - 1 && (
                  <div className={cn("h-px flex-1", passed ? "bg-success/50" : "bg-border")} />
                )}
              </React.Fragment>
            );
          })}
        </div>

        {isRepairing && !isDone && (
          <span className="inline-flex items-center gap-1 rounded-full border border-warning/40 bg-warning/15 px-2.5 py-0.5 text-xs font-medium text-warning">
            <RefreshCw className="h-3 w-3 animate-spin" />
            Repairing ({Math.max(1, repairAttempt)}/{maxRetries})
          </span>
        )}
      </div>
    </div>
  );
}
