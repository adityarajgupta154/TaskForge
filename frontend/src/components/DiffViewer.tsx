"use client";

import React, { useMemo } from "react";
import dynamic from "next/dynamic";
import { useTheme } from "@/components/ThemeProvider";

const MonacoDiffEditor = dynamic(
  () => import("@monaco-editor/react").then((m) => m.DiffEditor),
  { ssr: false }
);

function splitUnifiedPatch(patch: string): { original: string; modified: string } {
  const origLines: string[] = [];
  const modLines: string[] = [];
  for (const line of patch.split("\n")) {
    if (
      line.startsWith("diff ") ||
      line.startsWith("index ") ||
      line.startsWith("--- ") ||
      line.startsWith("+++ ") ||
      line.startsWith("@@ ")
    ) {
      continue;
    }
    if (line.startsWith("-")) {
      origLines.push(line.slice(1));
    } else if (line.startsWith("+")) {
      modLines.push(line.slice(1));
    } else {
      const ctx = line.startsWith(" ") ? line.slice(1) : line;
      origLines.push(ctx);
      modLines.push(ctx);
    }
  }
  return { original: origLines.join("\n"), modified: modLines.join("\n") };
}

export function DiffViewer({
  patch,
  language = "python",
  height = "420px"
}: {
  patch: string;
  language?: string;
  height?: string;
}) {
  const { theme } = useTheme();
  const { original, modified } = useMemo(() => splitUnifiedPatch(patch || ""), [patch]);

  if (!patch.trim()) {
    return (
      <div className="rounded-input border border-border bg-surface-elevated p-4 font-mono text-xs text-muted">
        No patch diff available.
      </div>
    );
  }

  return (
    <div className="overflow-hidden rounded-input border border-border">
      <MonacoDiffEditor
        height={height}
        language={language}
        original={original}
        modified={modified}
        theme={theme === "dark" ? "vs-dark" : "light"}
        options={{
          readOnly: true,
          renderSideBySide: true,
          minimap: { enabled: false },
          fontSize: 12,
          scrollBeyondLastLine: false
        }}
      />
    </div>
  );
}
