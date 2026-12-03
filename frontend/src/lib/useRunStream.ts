"use client";

import { useEffect, useState } from "react";
import { API_BASE } from "@/lib/api";
import type { RunCounters, RunEvent } from "@/lib/types";

interface UseRunStreamResult {
  events: RunEvent[];
  counters: RunCounters | null;
  connected: boolean;
  done: boolean;
  error: string | null;
}

/** Subscribe to Server-Sent Events for a live generation run. */
export function useRunStream(runId: string, active: boolean = true): UseRunStreamResult {
  const [events, setEvents] = useState<RunEvent[]>([]);
  const [counters, setCounters] = useState<RunCounters | null>(null);
  const [connected, setConnected] = useState(false);
  const [done, setDone] = useState(false);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    if (!runId || !active) return;

    const es = new EventSource(`${API_BASE}/runs/${encodeURIComponent(runId)}/events`);
    setConnected(true);
    setError(null);

    const handleEvent = (raw: MessageEvent) => {
      try {
        const parsed = JSON.parse(raw.data) as RunEvent;
        setEvents((prev) => {
          if (parsed.id && prev.some((e) => e.id === parsed.id && e.event_type === parsed.event_type)) {
            return prev;
          }
          return [...prev, parsed];
        });
        if (parsed.event_type === "counters" && parsed.payload) {
          setCounters(parsed.payload as unknown as RunCounters);
        }
        if (parsed.event_type === "done") {
          setDone(true);
          if (parsed.payload?.counters) {
            setCounters(parsed.payload.counters as unknown as RunCounters);
          }
          es.close();
          setConnected(false);
        }
      } catch {
        // ignore malformed SSE frame
      }
    };

    const eventTypes = ["stage_change", "log", "gate_result", "repair_attempt", "counters", "done"];
    for (const evType of eventTypes) {
      es.addEventListener(evType, handleEvent as EventListener);
    }

    es.onerror = () => {
      setConnected(false);
      if (!done) {
        setError("Live event stream disconnected.");
      }
    };

    return () => {
      es.close();
      setConnected(false);
    };
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [runId, active]);

  return { events, counters, connected, done, error };
}
