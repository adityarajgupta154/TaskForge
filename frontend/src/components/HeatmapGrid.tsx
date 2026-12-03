"use client";

import React from "react";
import { cn } from "@/lib/utils";

export function HeatmapGrid({
  categories,
  difficulties,
  heatmap
}: {
  categories: string[];
  difficulties: number[];
  heatmap: Record<string, Record<string, number>>;
}) {
  return (
    <div className="overflow-x-auto">
      <table className="w-full border-collapse text-xs" aria-label="Category by difficulty coverage heatmap">
        <thead>
          <tr className="border-b border-border text-left text-muted">
            <th className="py-2 pr-4 font-medium">Category</th>
            {difficulties.map((d) => (
              <th key={d} className="px-2 py-2 text-center font-mono font-medium">
                D{d}
              </th>
            ))}
          </tr>
        </thead>
        <tbody>
          {categories.map((cat) => (
            <tr key={cat} className="border-b border-border/50">
              <td className="py-2 pr-4 font-medium text-foreground capitalize">
                {cat.replace(/_/g, " ")}
              </td>
              {difficulties.map((d) => {
                const count = heatmap?.[cat]?.[String(d)] ?? 0;
                return (
                  <td key={d} className="px-1.5 py-1.5 text-center">
                    <div
                      title={`${cat} D${d}: ${count} tasks`}
                      className={cn(
                        "mx-auto flex h-7 w-10 items-center justify-center rounded-md font-mono font-semibold",
                        count === 0 && "border border-border bg-surface-elevated text-muted",
                        count === 1 && "bg-primary/25 text-primary border border-primary/40",
                        count >= 2 && "bg-primary/55 text-white border border-primary/70"
                      )}
                    >
                      {count}
                    </div>
                  </td>
                );
              })}
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  );
}
