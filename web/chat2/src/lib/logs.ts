import { useSyncExternalStore } from "react";

export type LogLevel = "debug" | "info" | "warn" | "error";

export interface LogEntry {
  id: string;
  ts: number;
  level: LogLevel;
  scope: string;
  message: string;
  detail?: string;
}

const MAX_ENTRIES = 260;
const listeners = new Set<() => void>();
let sequence = 0;

function makeEntry(
  level: LogLevel,
  scope: string,
  message: string,
  detail?: string,
  age = 0,
): LogEntry {
  sequence += 1;
  return {
    id: `log-${sequence}`,
    ts: Date.now() - age,
    level,
    scope,
    message,
    detail,
  };
}

const SEED_LOGS: LogEntry[] = [
  makeEntry("info", "cortex", "Cortex runtime initialised", "mode=hybrid · providers=12 · tools=20", 42_000),
  makeEntry("debug", "boot", "Ports & adapters mounted", "LLMPort · MemoryPort · ResearchPort · ArtifactPort", 41_400),
  makeEntry("info", "memory", "Cognitive memory warm", "12,408 synapses indexed · coherence 99.4%", 38_900),
  makeEntry("debug", "agents", "Agent swarm registered", "researcher · coder · planner · browser · vision · writer +4", 34_100),
  makeEntry("info", "catalog", "Model catalog sync started", "GET openrouter.ai/api/v1/models", 12_800),
  makeEntry("debug", "ui", "Nexus Chat mounted", "theme=system · density=comfortable · motion=on", 12_200),
  makeEntry("info", "catalog", "Catalog merged with curated models", "sources: openrouter + nexus-curated", 8_600),
  makeEntry("debug", "cortex", "SSE transport ready", "endpoint=/v1/chat/stream · heartbeat=15s", 3_100),
];

let entries: LogEntry[] = SEED_LOGS;

function emit() {
  listeners.forEach((listener) => listener());
}

export function subscribeLogs(listener: () => void) {
  listeners.add(listener);
  return () => {
    listeners.delete(listener);
  };
}

export function getLogs() {
  return entries;
}

export function pushLog(
  level: LogLevel,
  scope: string,
  message: string,
  detail?: string,
) {
  entries = [makeEntry(level, scope, message, detail), ...entries].slice(0, MAX_ENTRIES);
  emit();
}

export const log = {
  debug: (scope: string, message: string, detail?: string) =>
    pushLog("debug", scope, message, detail),
  info: (scope: string, message: string, detail?: string) =>
    pushLog("info", scope, message, detail),
  warn: (scope: string, message: string, detail?: string) =>
    pushLog("warn", scope, message, detail),
  error: (scope: string, message: string, detail?: string) =>
    pushLog("error", scope, message, detail),
};

export function clearLogs() {
  entries = [];
  emit();
}

export function useLogs() {
  return useSyncExternalStore(subscribeLogs, getLogs, getLogs);
}

export function formatTime(ts: number) {
  const date = new Date(ts);
  return `${date.toTimeString().slice(0, 8)}.${String(date.getMilliseconds()).padStart(3, "0")}`;
}

export function logsToText(list: LogEntry[]) {
  return list
    .slice()
    .reverse()
    .map(
      (entry) =>
        `${formatTime(entry.ts)}  ${entry.level.toUpperCase().padEnd(5)}  [${entry.scope}] ${entry.message}${
          entry.detail ? ` — ${entry.detail}` : ""
        }`,
    )
    .join("\n");
}

function shortenUrl(url: string) {
  try {
    const parsed = new URL(url, window.location.href);
    return `${parsed.hostname}${parsed.pathname}`.slice(0, 80);
  } catch {
    return url.slice(0, 80);
  }
}

let installed = false;

/** Capture runtime + network activity for the developer console. */
export function installLogCapture() {
  if (installed || typeof window === "undefined") return;
  installed = true;

  window.addEventListener("error", (event) => {
    if (event.message) log.error("runtime", event.message, `${event.filename}:${event.lineno}`);
  });
  window.addEventListener("unhandledrejection", (event) => {
    const reason = event.reason as { message?: string } | string | undefined;
    log.error(
      "runtime",
      "Unhandled promise rejection",
      typeof reason === "string" ? reason : reason?.message ?? "unknown reason",
    );
  });
  window.addEventListener("online", () => log.info("network", "Connection restored"));
  window.addEventListener("offline", () => log.warn("network", "Connection lost · offline mode"));

  const originalFetch = window.fetch.bind(window);
  window.fetch = async (input: RequestInfo | URL, init?: RequestInit) => {
    const url =
      typeof input === "string" ? input : input instanceof URL ? input.href : input.url;
    const started = performance.now();
    try {
      const response = await originalFetch(input, init);
      const elapsed = Math.round(performance.now() - started);
      const level: LogLevel = response.ok ? "debug" : "warn";
      pushLog(
        level,
        "network",
        `${(init?.method ?? "GET").toUpperCase()} ${shortenUrl(url)}`,
        `HTTP ${response.status} · ${elapsed}ms`,
      );
      return response;
    } catch (error) {
      pushLog(
        "error",
        "network",
        `Request failed · ${shortenUrl(url)}`,
        error instanceof Error ? error.message : "network error",
      );
      throw error;
    }
  };
}
