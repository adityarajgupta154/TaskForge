import React from "react";

function renderInline(text: string): React.ReactNode[] {
  const tokens = text.split(/(`[^`]+`|\*\*[^*]+\*\*)/g);
  return tokens.map((tok, i) => {
    if (tok.startsWith("`") && tok.endsWith("`")) {
      return (
        <code
          key={i}
          className="rounded bg-surface-elevated px-1.5 py-0.5 font-mono text-xs text-info"
        >
          {tok.slice(1, -1)}
        </code>
      );
    }
    if (tok.startsWith("**") && tok.endsWith("**")) {
      return (
        <strong key={i} className="font-semibold text-foreground">
          {tok.slice(2, -2)}
        </strong>
      );
    }
    return <React.Fragment key={i}>{tok}</React.Fragment>;
  });
}

export function MarkdownView({ content }: { content: string }) {
  if (!content.trim()) {
    return <p className="text-sm text-muted">No specification content available.</p>;
  }

  const lines = content.split("\n");
  const blocks: React.ReactNode[] = [];
  let inCode = false;
  let codeLines: string[] = [];

  for (let idx = 0; idx < lines.length; idx++) {
    const line = lines[idx];
    if (line.trim().startsWith("```")) {
      if (inCode) {
        blocks.push(
          <pre
            key={`code-${idx}`}
            className="overflow-x-auto rounded-input border border-border bg-background p-3 font-mono text-xs text-foreground"
          >
            {codeLines.join("\n")}
          </pre>
        );
        codeLines = [];
        inCode = false;
      } else {
        inCode = true;
      }
      continue;
    }
    if (inCode) {
      codeLines.push(line);
      continue;
    }

    if (line.startsWith("# ")) {
      blocks.push(
        <h1 key={idx} className="text-xl font-semibold tracking-tight text-foreground">
          {renderInline(line.slice(2))}
        </h1>
      );
    } else if (line.startsWith("## ")) {
      blocks.push(
        <h2 key={idx} className="pt-3 text-base font-semibold text-foreground border-b border-border/60 pb-1">
          {renderInline(line.slice(3))}
        </h2>
      );
    } else if (line.startsWith("### ")) {
      blocks.push(
        <h3 key={idx} className="pt-2 text-sm font-semibold text-primary">
          {renderInline(line.slice(4))}
        </h3>
      );
    } else if (line.trim().startsWith("- ")) {
      blocks.push(
        <li key={idx} className="ml-5 list-disc text-sm text-foreground/90 leading-relaxed">
          {renderInline(line.trim().slice(2))}
        </li>
      );
    } else if (/^\d+\.\s/.test(line.trim())) {
      blocks.push(
        <li key={idx} className="ml-5 list-decimal text-sm text-foreground/90 leading-relaxed">
          {renderInline(line.trim().replace(/^\d+\.\s/, ""))}
        </li>
      );
    } else if (line.trim() === "") {
      blocks.push(<div key={idx} className="h-1" />);
    } else {
      blocks.push(
        <p key={idx} className="text-sm leading-relaxed text-foreground/90">
          {renderInline(line)}
        </p>
      );
    }
  }

  return <div className="space-y-1.5">{blocks}</div>;
}
