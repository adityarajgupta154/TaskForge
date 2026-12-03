"use client";

import React, { useCallback, useEffect, useState } from "react";
import { Check, Moon, Save, Sun } from "lucide-react";
import { ErrorState, PageSkeleton } from "@/components/States";
import { useTheme } from "@/components/ThemeProvider";
import { Button, Card, Input } from "@/components/ui/primitives";
import { api } from "@/lib/api";
import type { SettingsConfig } from "@/lib/types";

export default function SettingsPage() {
  const { theme, toggleTheme } = useTheme();
  const [cfg, setCfg] = useState<SettingsConfig | null>(null);
  const [apiKeyInput, setApiKeyInput] = useState("");
  const [loading, setLoading] = useState(true);
  const [saving, setSaving] = useState(false);
  const [savedToast, setSavedToast] = useState(false);
  const [error, setError] = useState<string | null>(null);

  const load = useCallback(async () => {
    setLoading(true);
    setError(null);
    try {
      setCfg(await api.getSettings());
    } catch (err) {
      setError(err instanceof Error ? err.message : "Failed to load settings.");
    } finally {
      setLoading(false);
    }
  }, []);

  useEffect(() => {
    load();
  }, [load]);

  const handleSave = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!cfg) return;
    setSaving(true);
    setError(null);
    try {
      const updated = await api.updateSettings({
        llm_provider: cfg.llm_provider,
        llm_base_url: cfg.llm_base_url,
        llm_model: cfg.llm_model,
        llm_fast_model: cfg.llm_fast_model,
        llm_strong_model: cfg.llm_strong_model,
        run_budget_cap_usd: cfg.run_budget_cap_usd,
        flakiness_runs: cfg.flakiness_runs,
        similarity_threshold: cfg.similarity_threshold,
        mutation_target_pct: cfg.mutation_target_pct,
        coverage_target_pct: cfg.coverage_target_pct,
        min_quality_score: cfg.min_quality_score,
        pipeline_concurrency: cfg.pipeline_concurrency,
        ...(apiKeyInput.trim() ? { llm_api_key: apiKeyInput.trim() } : {})
      });
      setCfg(updated);
      setApiKeyInput("");
      setSavedToast(true);
      setTimeout(() => setSavedToast(false), 2000);
    } catch (err) {
      setError(err instanceof Error ? err.message : "Failed to save settings.");
    } finally {
      setSaving(false);
    }
  };

  if (loading) return <PageSkeleton cards={2} />;
  if (error) return <ErrorState message={error} onRetry={load} />;
  if (!cfg) return null;

  return (
    <div className="mx-auto max-w-3xl space-y-6">
      <div className="flex items-center justify-between">
        <div>
          <h1 className="text-2xl font-semibold tracking-tight">Settings</h1>
          <p className="text-sm text-muted">
            Configure LLM provider adapters, masked credentials, validation gates, and appearance.
          </p>
        </div>
        <Button type="button" variant="secondary" onClick={toggleTheme}>
          {theme === "dark" ? <Sun className="h-4 w-4" /> : <Moon className="h-4 w-4" />}
          {theme === "dark" ? "Switch to Light" : "Switch to Dark"}
        </Button>
      </div>

      <form onSubmit={handleSave} className="space-y-6">
        <Card className="space-y-4">
          <h2 className="text-base font-semibold">LLM Provider & Models</h2>
          <div className="grid gap-4 sm:grid-cols-2">
            <div>
              <label className="mb-1 block text-xs font-medium text-muted">Active Provider</label>
              <select
                value={cfg.llm_provider}
                onChange={(e) => setCfg({ ...cfg, llm_provider: e.target.value })}
                className="h-9 w-full rounded-input border border-border bg-background px-3 text-sm"
              >
                <option value="openai">OpenAI / Compatible</option>
                <option value="gemini">Google Gemini</option>
                <option value="fake">FakeLLMClient (Offline Demo)</option>
              </select>
            </div>
            <div>
              <label className="mb-1 block text-xs font-medium text-muted">
                API Key ({cfg.llm_api_key_masked ? `Current: ${cfg.llm_api_key_masked}` : "Not set"})
              </label>
              <Input
                type="password"
                placeholder="Enter new key to update (stored masked)"
                value={apiKeyInput}
                onChange={(e) => setApiKeyInput(e.target.value)}
              />
            </div>
            <div>
              <label className="mb-1 block text-xs font-medium text-muted">Default Model</label>
              <Input
                value={cfg.llm_model}
                onChange={(e) => setCfg({ ...cfg, llm_model: e.target.value })}
              />
            </div>
            <div>
              <label className="mb-1 block text-xs font-medium text-muted">Strong Solver Model</label>
              <Input
                value={cfg.llm_strong_model}
                onChange={(e) => setCfg({ ...cfg, llm_strong_model: e.target.value })}
              />
            </div>
            <div className="sm:col-span-2">
              <label className="mb-1 block text-xs font-medium text-muted">
                Custom Base URL (optional for organizer proxy endpoints)
              </label>
              <Input
                placeholder="https://api.openai.com/v1"
                value={cfg.llm_base_url}
                onChange={(e) => setCfg({ ...cfg, llm_base_url: e.target.value })}
              />
            </div>
          </div>
        </Card>

        <Card className="space-y-4">
          <h2 className="text-base font-semibold">Validation & Cost Thresholds</h2>
          <div className="grid gap-4 sm:grid-cols-3">
            <div>
              <label className="mb-1 block text-xs font-medium text-muted">Mutation Target (%)</label>
              <Input
                type="number"
                min={0}
                max={100}
                step="1"
                value={cfg.mutation_target_pct}
                onChange={(e) => setCfg({ ...cfg, mutation_target_pct: Number(e.target.value) })}
              />
            </div>
            <div>
              <label className="mb-1 block text-xs font-medium text-muted">Coverage Target (%)</label>
              <Input
                type="number"
                min={0}
                max={100}
                step="1"
                value={cfg.coverage_target_pct}
                onChange={(e) => setCfg({ ...cfg, coverage_target_pct: Number(e.target.value) })}
              />
            </div>
            <div>
              <label className="mb-1 block text-xs font-medium text-muted">Flakiness Runs (N)</label>
              <Input
                type="number"
                min={1}
                max={20}
                value={cfg.flakiness_runs}
                onChange={(e) => setCfg({ ...cfg, flakiness_runs: Number(e.target.value) })}
              />
            </div>
            <div>
              <label className="mb-1 block text-xs font-medium text-muted">Similarity Limit (0–1)</label>
              <Input
                type="number"
                min={0}
                max={1}
                step="0.01"
                value={cfg.similarity_threshold}
                onChange={(e) => setCfg({ ...cfg, similarity_threshold: Number(e.target.value) })}
              />
            </div>
            <div>
              <label className="mb-1 block text-xs font-medium text-muted">Budget Cap ($ USD)</label>
              <Input
                type="number"
                min={0}
                step="0.1"
                value={cfg.run_budget_cap_usd}
                onChange={(e) => setCfg({ ...cfg, run_budget_cap_usd: Number(e.target.value) })}
              />
            </div>
            <div>
              <label className="mb-1 block text-xs font-medium text-muted">Min Quality Score</label>
              <Input
                type="number"
                min={0}
                max={100}
                step="1"
                value={cfg.min_quality_score}
                onChange={(e) => setCfg({ ...cfg, min_quality_score: Number(e.target.value) })}
              />
            </div>
          </div>
        </Card>

        <div className="flex justify-end gap-3">
          <Button type="submit" disabled={saving}>
            {savedToast ? <Check className="h-4 w-4 text-success" /> : <Save className="h-4 w-4" />}
            {savedToast ? "Saved" : saving ? "Saving..." : "Save Settings"}
          </Button>
        </div>
      </form>
    </div>
  );
}
