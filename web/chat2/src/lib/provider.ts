import { useCallback, useEffect, useState } from "react";
import { log } from '../lib/logs';

export interface ProviderConfig {
  enabled: boolean;
  preset: string;
  baseUrl: string;
  model: string;
  apiKey: string;
  temperature: number;
  maxTokens: number;
  systemPrompt: string;
}

export type ProviderStatus = "idle" | "testing" | "ok" | "error";

export const PROVIDER_PRESETS: {
  id: string;
  label: string;
  baseUrl: string;
  hint: string;
  example: string;
}[] = [
  {
    id: "nexus",
    label: "Nexus (local backend)",
    baseUrl: "http://127.0.0.1:8000",
    hint: "Talks to the NEXUS API on localhost:8000 using your API key.",
    example: "auto",
  },
  {
    id: "openrouter",
    label: "OpenRouter",
    baseUrl: "https://openrouter.ai/api/v1",
    hint: "One key, 480+ models. Browser requests supported.",
    example: "anthropic/claude-3.5-sonnet",
  },
  {
    id: "groq",
    label: "Groq",
    baseUrl: "https://api.groq.com/openai/v1",
    hint: "Very low latency inference for open models.",
    example: "llama-3.3-70b-versatile",
  },
  {
    id: "openai",
    label: "OpenAI",
    baseUrl: "https://api.openai.com/v1",
    hint: "GPT models through the OpenAI-compatible API.",
    example: "gpt-4o-mini",
  },
  {
    id: "ollama",
    label: "Ollama (local)",
    baseUrl: "http://localhost:11434/v1",
    hint: "Start Ollama with OLLAMA_ORIGINS=* to allow this origin.",
    example: "llama3.2",
  },
  {
    id: "custom",
    label: "Custom",
    baseUrl: "",
    hint: "Any OpenAI-compatible /chat/completions endpoint.",
    example: "your-model-id",
  },
];

const API_KEY_STORAGE_KEY = "nexus.api_key";

/** The static API key identity NEXUS expects on every authenticated request. */
export function getApiKey(): string {
  try {
    const stored = window.localStorage.getItem(API_KEY_STORAGE_KEY);
    if (stored) return stored;
  } catch {
    /* storage unavailable */
  }
  return "sk-local-dev";
}

export function setApiKey(key: string): void {
  try {
    window.localStorage.setItem(API_KEY_STORAGE_KEY, key);
  } catch {
    /* ignore */
  }
}

export const DEFAULT_PROVIDER: ProviderConfig = {
  enabled: true,
  preset: "nexus",
  baseUrl: "http://127.0.0.1:8000",
  model: "auto",
  apiKey: getApiKey(),
  temperature: 0.7,
  maxTokens: 1200,
  systemPrompt:
    "You are Nexus, a precise engineering copilot. Answer with clear structure, markdown, and concrete examples. Prefer short paragraphs and useful code.",
};

const KEY = "nexus.chat.provider.v1";

export function readProvider(): ProviderConfig {
  try {
    const raw = window.localStorage.getItem(KEY);
    if (!raw) return DEFAULT_PROVIDER;
    const parsed = JSON.parse(raw) as Partial<ProviderConfig>;
    return {
      enabled: parsed.enabled === true,
      preset: typeof parsed.preset === "string" ? parsed.preset : "nexus",
      baseUrl: typeof parsed.baseUrl === "string" ? parsed.baseUrl : DEFAULT_PROVIDER.baseUrl,
      model: typeof parsed.model === "string" ? parsed.model : "auto",
      apiKey: typeof parsed.apiKey === "string" ? parsed.apiKey : getApiKey(),
      temperature:
        typeof parsed.temperature === "number" && parsed.temperature >= 0 && parsed.temperature <= 2
          ? parsed.temperature
          : 0.7,
      maxTokens:
        typeof parsed.maxTokens === "number" ? Math.min(Math.max(parsed.maxTokens, 64), 8000) : 1200,
      systemPrompt:
        typeof parsed.systemPrompt === "string" ? parsed.systemPrompt : DEFAULT_PROVIDER.systemPrompt,
    };
  } catch {
    return DEFAULT_PROVIDER;
  }
}

export function useProvider() {
  const [provider, setProvider] = useState<ProviderConfig>(readProvider);
  const [status, setStatus] = useState<ProviderStatus>("idle");
  const [statusMessage, setStatusMessage] = useState("Nexus backend on localhost:8000");

  useEffect(() => {
    try {
      window.localStorage.setItem(KEY, JSON.stringify(provider));
    } catch {
      // Keep the in-memory config when storage is unavailable.
    }
  }, [provider]);

  const update = useCallback((patch: Partial<ProviderConfig>) => {
    setProvider((current) => ({ ...current, ...patch }));
    setStatus("idle");
  }, []);

  const updateSilently = useCallback((patch: Partial<ProviderConfig>) => {
    setProvider((current) => ({ ...current, ...patch }));
  }, []);

  const applyPreset = useCallback((presetId: string) => {
    const preset = PROVIDER_PRESETS.find((entry) => entry.id === presetId);
    setProvider((current) => ({
      ...current,
      preset: presetId,
      baseUrl: preset?.baseUrl || current.baseUrl,
      model: preset?.id === "custom" ? current.model : "auto",
      apiKey: preset?.id === "nexus" ? getApiKey() : current.apiKey,
    }));
    setStatus("idle");
  }, []);

  const test = useCallback(async () => {
    if (!provider.baseUrl.trim()) {
      setStatus("error");
      setStatusMessage("Add a base URL first");
      return;
    }
    if (provider.preset === "nexus") {
      // NEXUS exposes a public health probe; the chat stream needs the key.
      const started = performance.now();
      try {
        const response = await fetch(
          provider.preset === "nexus"
            ? "/v1/system/health"
            : `${provider.baseUrl.replace(/\/$/, "")}/v1/system/health`,
          {
            headers: {
              "HTTP-Referer": window.location.origin,
              "X-Title": "Nexus Chat",
            },
          },
        );
        const elapsed = Math.round(performance.now() - started);
        if (response.ok) {
          setStatus("ok");
          setStatusMessage(`Nexus backend healthy · ${elapsed}ms`);
          log.info("provider", "Nexus backend reachable", `latency=${elapsed}ms`);
        } else {
          setStatus("error");
          setStatusMessage(`Nexus backend returned HTTP ${response.status}`);
        }
        return;
      } catch (error) {
        const message = error instanceof Error ? error.message : "handshake failed";
        setStatus("error");
        setStatusMessage(message.includes("Failed to fetch") ? "Backend unreachable · is it running on :8000?" : message);
        log.error("provider", "Nexus handshake failed", message);
        return;
      }
    }
    if (!provider.apiKey.trim() && provider.preset !== "ollama") {
      setStatus("error");
      setStatusMessage("Add an API key first");
      return;
    }
    setStatus("testing");
    setStatusMessage("Handshaking with provider…");
    const started = performance.now();
    try {
      const response = await fetch(`${provider.baseUrl.replace(/\/$/, "")}/models`, {
        headers: {
          ...(provider.apiKey ? { Authorization: `Bearer ${provider.apiKey}` } : {}),
          "HTTP-Referer": window.location.origin,
          "X-Title": "Nexus Chat",
        },
      });
      if (!response.ok) throw new Error(`HTTP ${response.status}`);
      const payload = (await response.json()) as { data?: unknown[]; models?: unknown[] };
      const count = payload.data?.length ?? payload.models?.length ?? 0;
      const elapsed = Math.round(performance.now() - started);
      setStatus("ok");
      setStatusMessage(
        count
          ? `Connected · ${count} models · ${elapsed}ms`
          : `Connected · ${elapsed}ms`,
      );
      log.info("provider", "Live provider connected", `models=${count} · latency=${elapsed}ms`);
    } catch (error) {
      const message = error instanceof Error ? error.message : "handshake failed";
      setStatus("error");
      setStatusMessage(
        message.includes("Failed to fetch")
          ? "Blocked by CORS or unreachable · check the URL"
          : message,
      );
      log.error("provider", "Provider handshake failed", message);
    }
  }, [provider]);

  return {
    provider,
    status,
    statusMessage,
    update,
    updateSilently,
    applyPreset,
    test,
    setStatus,
    getApiKey,
    setApiKey,
  };
}

export async function testProviderOnce(config: ProviderConfig) {
  const base = config.baseUrl.replace(/\/$/, "");
  if (config.preset === "nexus") {
    const response = await fetch("/v1/system/health", {
      headers: { "HTTP-Referer": window.location.origin, "X-Title": "Nexus Chat" },
    });
    if (!response.ok) throw new Error(`HTTP ${response.status}`);
    return (await response.json()) as { status?: string };
  }
  const response = await fetch(`${base}/models`, {
    headers: {
      ...(config.apiKey ? { Authorization: `Bearer ${config.apiKey}` } : {}),
      "HTTP-Referer": window.location.origin,
      "X-Title": "Nexus Chat",
    },
  });
  if (!response.ok) throw new Error(`HTTP ${response.status}`);
  return (await response.json()) as { data?: unknown[] };
}

export interface ChatTurn {
  role: "system" | "user" | "assistant";
  content: string;
}

export interface StreamHandlers {
  onDelta: (delta: string) => void;
  onOpen?: () => void;
  onDone?: (full: string) => void;
  onError?: (error: Error) => void;
  /** One call per NEXUS stream event (thought / tool_call / observation / answer / done / error). */
  onEvent?: (event: { type: string; [key: string]: unknown }) => void;
}

/** NEXUS tool shape returned by /v1/tools. */
export interface NexusTool {
  id: string;
  name: string;
  description: string;
  status: string;
  use_count: number;
  success_rate: number;
  requires_approval: boolean;
  category: string;
  input_schema: Record<string, unknown>;
}

/** List every tool the NEXUS backend has registered. */
export async function fetchTools(signal?: AbortSignal): Promise<NexusTool[]> {
  const response = await fetch("/v1/tools", {
    signal,
    headers: {
      Authorization: `Bearer ${getApiKey()}`,
      "X-API-Key": getApiKey(),
      "HTTP-Referer": window.location.origin,
    },
  });
  if (!response.ok) throw new Error(`NEXUS /v1/tools returned HTTP ${response.status}`);
  const payload = (await response.json()) as NexusTool[] | { tools?: NexusTool[] };
  // NEXUS returns the tool list directly (not wrapped in { tools: [...] }).
  return Array.isArray(payload) ? payload : (payload.tools ?? []);
}

/** Execute a single NEXUS tool with the given params. */
export async function executeTool(
  toolId: string,
  params: Record<string, unknown>,
  signal?: AbortSignal,
): Promise<{ tool_id: string; result: unknown }> {
  const response = await fetch("/v1/tools/execute", {
    method: "POST",
    signal,
    headers: {
      "Content-Type": "application/json",
      Authorization: `Bearer ${getApiKey()}`,
      "X-API-Key": getApiKey(),
      "HTTP-Referer": window.location.origin,
    },
    body: JSON.stringify({ tool_id: toolId, params }),
  });
  if (!response.ok) {
    const detail = await response.text().catch(() => "");
    throw new Error(`NEXUS tool execution failed (${response.status})${detail ? ` · ${detail.slice(0, 140)}` : ""}`);
  }
  return (await response.json()) as { tool_id: string; result: unknown };
}

/** One turn inside a replayed transcript from /api/history/sessions/{id}. */
export interface SessionTranscriptMessage {
  id?: string;
  role?: string;
  content?: string;
  timestamp?: string;
  model?: string;
}

/** List the caller's durable chat sessions from /api/history/sessions. */
export interface NexusSession {
  id: string;
  title: string;
  model?: string;
  created_at?: string;
  updated_at?: string;
  message_count?: number;
  preview?: string;
  /** Present on /api/history/sessions/{id} - the replayed transcript tail. */
  messages?: SessionTranscriptMessage[];
}

export async function fetchSessions(signal?: AbortSignal): Promise<NexusSession[]> {
  const response = await fetch("/api/history/sessions", {
    signal,
    headers: {
      Authorization: `Bearer ${getApiKey()}`,
      "X-API-Key": getApiKey(),
      "HTTP-Referer": window.location.origin,
    },
  });
  if (!response.ok) {
    // History is optional; a missing store must not kill chat.
    if (response.status === 404 || response.status === 503) return [];
    throw new Error(`NEXUS /api/history/sessions returned HTTP ${response.status}`);
  }
  const payload = (await response.json()) as { sessions?: NexusSession[] };
  return payload.sessions ?? [];
}

/** Fetch one durable session's messages from /api/history/sessions/{id}. */
export async function fetchSessionMessages(
  sessionId: string,
  signal?: AbortSignal,
): Promise<NexusSession> {
  const response = await fetch(`/api/history/sessions/${sessionId}`, {
    signal,
    headers: {
      Authorization: `Bearer ${getApiKey()}`,
      "X-API-Key": getApiKey(),
      "HTTP-Referer": window.location.origin,
    },
  });
  if (!response.ok) {
    if (response.status === 404) throw new Error("Session not found");
    throw new Error(`NEXUS /api/history/sessions/${sessionId} returned HTTP ${response.status}`);
  }
  const payload = (await response.json()) as { session?: NexusSession };
  if (!payload.session) throw new Error("Session payload missing");
  return payload.session;
}

/** Strip raw `TOOL_CALL: { ... }` blocks from rendered answer text so the
 * user never sees the internal protocol markers in the final answer. */
function stripToolCallMarkers(text: string): string {
  return text.replace(/TOOL_CALL:\s*\{[\s\S]*?\}\s*/g, "").trim();
}

/**
 * Stream a NEXUS chat completion over SSE.
 *
 * POST /v1/chat/stream with { message, session_id, model, stream: true, temperature, max_tokens }
 * and Authorization: Bearer <api-key>. Frames are blank-line-separated; each data: line carries
 * JSON with a token/delta/content field. [DONE] ends the stream.
 */
export async function streamChatCompletion(
  config: ProviderConfig,
  turns: ChatTurn[],
  signal: AbortSignal,
  handlers: StreamHandlers,
): Promise<string> {
  const base = config.baseUrl.replace(/\/$/, "");
  // The local NEXUS backend is same-origin via the dev proxy / production host,
  // so a relative path avoids CORS preflights on the Authorization header.
  const endpoint = config.preset === "nexus" ? "/v1/chat/stream" : `${base}/v1/chat/stream`;
  const lastUser = turns[turns.length - 1];
  const sessionId = `chat2-${Date.now()}`;
  const body = {
    message: lastUser ? lastUser.content : "",
    session_id: sessionId,
    model: config.model || "auto",
    stream: true,
    temperature: config.temperature,
    max_tokens: config.maxTokens,
  };

  const response = await fetch(endpoint, {
    method: "POST",
    signal,
    headers: {
      "Content-Type": "application/json",
      Accept: "text/event-stream",
      Authorization: `Bearer ${config.apiKey || getApiKey()}`,
      "X-API-Key": config.apiKey || getApiKey(),
      "HTTP-Referer": window.location.origin,
    },
    body: JSON.stringify(body),
  });

  if (!response.ok) {
    const detail = await response.text().catch(() => "");
    throw new Error(
      `NEXUS responded ${response.status}${detail ? ` · ${detail.slice(0, 140)}` : ""}`,
    );
  }

  handlers.onOpen?.();

  if (!response.body) {
    const payload = (await response.json()) as {
      token?: string;
      delta?: string;
      content?: string;
      type?: string;
    };
    const text = stripToolCallMarkers(
      payload.token ?? payload.delta ?? payload.content ?? "",
    );
    if (!text) throw new Error("NEXUS returned an empty answer");
    handlers.onDelta(text);
    handlers.onEvent?.({ type: payload.type ?? "answer", content: text });
    handlers.onDone?.(text);
    return text;
  }

  const reader = response.body.getReader();
  const decoder = new TextDecoder();
  let buffer = "";
  let full = "";

  for (;;) {
    const { value, done } = await reader.read();
    if (done) break;
    buffer += decoder.decode(value, { stream: true });
    const lines = buffer.split("\n");
    buffer = lines.pop() ?? "";
    for (const raw of lines) {
      const line = raw.trim();
      if (!line.startsWith("data:")) continue;
      const data = line.slice(5).trim();
      if (!data || data === "[DONE]") continue;
      try {
        const event = JSON.parse(data) as {
          type?: string;
          token?: string;
          delta?: string;
          content?: string;
          error?: { message?: string };
          tool_call?: unknown;
          observation?: unknown;
          thought?: unknown;
          session_id?: string;
          model?: string;
          response_id?: string;
        };
        if (event.error?.message) throw new Error(event.error.message);

        // Feed the caller every event so the UI can render reasoning steps.
        // The backend always tags a frame; narrow before forwarding so the
        // handler's `type: string` contract holds.
        if (event.type) handlers.onEvent?.({ ...event, type: event.type });

        switch (event.type) {
          case "answer":
          case "thought": {
            let piece = event.content ?? event.delta ?? event.token ?? "";
            if (piece) {
              piece = stripToolCallMarkers(piece);
              if (piece) {
                full += piece;
                handlers.onDelta(piece);
              }
            }
            break;
          }
          case "tool_call": {
            // The NEXUS backend runs the full ReAct loop and executes tools
            // itself, emitting `observation` events with results. If a caller
            // ever wants the frontend to execute instead, call executeTool
            // here using event.tool_call.{tool_id, params}.
            break;
          }
          case "done":
            handlers.onDone?.(stripToolCallMarkers(full));
            return stripToolCallMarkers(full);
          default:
            // start / observation / metadata: no text delta.
            break;
        }
      } catch (error) {
        if (error instanceof Error && error.message && !error.message.startsWith("Unexpected")) {
          throw error;
        }
      }
    }
  }

  if (!full.trim()) throw new Error("NEXUS stream ended without content");
  handlers.onDone?.(full);
  return full;
}
