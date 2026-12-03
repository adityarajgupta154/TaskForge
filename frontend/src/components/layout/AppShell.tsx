"use client";

import React, { useEffect, useState } from "react";
import Link from "next/link";
import { usePathname, useRouter } from "next/navigation";
import {
  Activity,
  BarChart3,
  BookOpen,
  Command,
  Download,
  FolderGit2,
  Hammer,
  LayoutDashboard,
  Moon,
  Settings,
  Sparkles,
  Sun,
  Swords
} from "lucide-react";
import { useTheme } from "@/components/ThemeProvider";
import { api } from "@/lib/api";
import { cn } from "@/lib/utils";

const NAV_ITEMS = [
  { href: "/", label: "Overview", icon: LayoutDashboard },
  { href: "/repos", label: "Repositories", icon: FolderGit2 },
  { href: "/generate", label: "Generate", icon: Sparkles },
  { href: "/tasks", label: "Task Library", icon: BookOpen },
  { href: "/arena", label: "Arena", icon: Swords },
  { href: "/analytics", label: "Analytics", icon: BarChart3 },
  { href: "/exports", label: "Exports", icon: Download },
  { href: "/status", label: "Status", icon: Activity },
  { href: "/settings", label: "Settings", icon: Settings }
];

export function AppShell({ children }: { children: React.ReactNode }) {
  const pathname = usePathname();
  const router = useRouter();
  const { theme, toggleTheme } = useTheme();
  const [cmdOpen, setCmdOpen] = useState(false);
  const [cmdQuery, setCmdQuery] = useState("");
  const [activeRunId, setActiveRunId] = useState<string | null>(null);

  useEffect(() => {
    const onKeyDown = (e: KeyboardEvent) => {
      if ((e.metaKey || e.ctrlKey) && e.key.toLowerCase() === "k") {
        e.preventDefault();
        setCmdOpen((open) => !open);
      } else if (e.key === "Escape") {
        setCmdOpen(false);
      }
    };
    window.addEventListener("keydown", onKeyDown);
    return () => window.removeEventListener("keydown", onKeyDown);
  }, []);

  useEffect(() => {
    api
      .listRuns()
      .then((runs) => {
        const running = runs.find((r) => r.status === "running" || r.status === "queued");
        setActiveRunId(running ? running.id : runs[0]?.id || null);
      })
      .catch(() => {});
  }, [pathname]);

  const filteredNav = NAV_ITEMS.filter((item) =>
    item.label.toLowerCase().includes(cmdQuery.toLowerCase())
  );

  return (
    <div className="flex min-h-screen bg-background text-foreground">
      {/* Left Sidebar */}
      <aside className="hidden w-60 shrink-0 flex-col border-r border-border bg-surface md:flex">
        <div className="flex h-14 items-center gap-2.5 border-b border-border px-5">
          <div className="flex h-8 w-8 items-center justify-center rounded-lg bg-primary text-white">
            <Hammer className="h-4 w-4" />
          </div>
          <div>
            <div className="text-sm font-semibold tracking-tight">TaskForge</div>
            <div className="text-[11px] text-muted">Coding Task Factory</div>
          </div>
        </div>

        <nav className="flex-1 space-y-1 p-3" aria-label="Main navigation">
          {NAV_ITEMS.map((item) => {
            const Icon = item.icon;
            const active =
              item.href === "/" ? pathname === "/" : pathname?.startsWith(item.href);
            return (
              <Link
                key={item.href}
                href={item.href}
                className={cn(
                  "flex items-center gap-2.5 rounded-input px-3 py-2 text-sm font-medium transition-colors focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-primary",
                  active
                    ? "bg-primary/15 text-primary border border-primary/30"
                    : "text-muted hover:bg-surface-elevated hover:text-foreground border border-transparent"
                )}
              >
                <Icon className="h-4 w-4 shrink-0" />
                <span>{item.label}</span>
              </Link>
            );
          })}
        </nav>

        <div className="border-t border-border p-3 text-xs text-muted">
          <div className="flex items-center justify-between">
            <span>Sandbox</span>
            <span className="font-mono text-success">Docker --network none</span>
          </div>
        </div>
      </aside>

      {/* Main Content Area */}
      <div className="flex min-w-0 flex-1 flex-col">
        <header className="sticky top-0 z-20 flex h-14 items-center justify-between gap-4 border-b border-border bg-surface/90 px-4 backdrop-blur md:px-6">
          <button
            type="button"
            onClick={() => setCmdOpen(true)}
            className="flex h-9 w-full max-w-sm items-center justify-between rounded-input border border-border bg-background px-3 text-xs text-muted hover:border-slate-500 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-primary"
          >
            <span className="flex items-center gap-2">
              <Command className="h-3.5 w-3.5" />
              Search screens or jump to action...
            </span>
            <kbd className="rounded border border-border px-1.5 py-0.5 font-mono text-[10px]">
              Ctrl+K
            </kbd>
          </button>

          <div className="flex items-center gap-2.5">
            {activeRunId && (
              <Link
                href={`/runs/${activeRunId}`}
                className="inline-flex items-center gap-1.5 rounded-full border border-info/35 bg-info/10 px-3 py-1 text-xs font-medium text-info hover:bg-info/20"
              >
                <Activity className="h-3.5 w-3.5" />
                <span className="font-mono">{activeRunId}</span>
              </Link>
            )}
            <button
              type="button"
              onClick={toggleTheme}
              aria-label={`Switch to ${theme === "dark" ? "light" : "dark"} theme`}
              className="flex h-9 w-9 items-center justify-center rounded-input border border-border bg-background text-muted hover:text-foreground focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-primary"
            >
              {theme === "dark" ? <Sun className="h-4 w-4" /> : <Moon className="h-4 w-4" />}
            </button>
          </div>
        </header>

        <main className="mx-auto w-full max-w-7xl flex-1 p-4 md:p-6">{children}</main>
      </div>

      {/* Cmd+K Command Palette */}
      {cmdOpen && (
        <div
          className="fixed inset-0 z-50 flex items-start justify-center bg-black/60 pt-24 p-4"
          role="dialog"
          aria-modal="true"
          aria-label="Command palette"
          onClick={() => setCmdOpen(false)}
        >
          <div
            className="w-full max-w-md rounded-card border border-border bg-surface p-3 shadow-2xl"
            onClick={(e) => e.stopPropagation()}
          >
            <input
              autoFocus
              value={cmdQuery}
              onChange={(e) => setCmdQuery(e.target.value)}
              placeholder="Jump to page..."
              className="mb-2 h-10 w-full rounded-input border border-border bg-background px-3 text-sm text-foreground focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-primary"
            />
            <div className="max-h-64 space-y-1 overflow-y-auto">
              {filteredNav.map((item) => {
                const Icon = item.icon;
                return (
                  <button
                    key={item.href}
                    type="button"
                    onClick={() => {
                      setCmdOpen(false);
                      setCmdQuery("");
                      router.push(item.href);
                    }}
                    className="flex w-full items-center gap-2.5 rounded-input px-3 py-2 text-left text-sm text-foreground hover:bg-surface-elevated"
                  >
                    <Icon className="h-4 w-4 text-primary" />
                    <span>{item.label}</span>
                  </button>
                );
              })}
            </div>
          </div>
        </div>
      )}
    </div>
  );
}
