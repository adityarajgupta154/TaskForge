import React from "react";
import { cn } from "@/lib/utils";

export function DifficultyDots({ level }: { level: number }) {
  const clamped = Math.max(1, Math.min(5, Math.round(level)));
  return (
    <div
      className="inline-flex items-center gap-1"
      aria-label={`Difficulty ${clamped} of 5`}
      title={`Difficulty ${clamped}/5`}
    >
      {[1, 2, 3, 4, 5].map((n) => (
        <span
          key={n}
          className={cn(
            "h-2 w-2 rounded-full border",
            n <= clamped
              ? "border-primary bg-primary"
              : "border-border bg-transparent"
          )}
        />
      ))}
    </div>
  );
}
