import { useCallback, useEffect, useRef, useState } from "react";
import type { CatalogStatus, ModelOption } from '../types';

const CATALOG_ENDPOINT = "https://openrouter.ai/api/v1/models";
const CACHE_KEY = "nexus.live.model.catalog.v2";
const CACHE_TTL = 1000 * 60 * 60 * 6;
const TONES: ModelOption["tone"][] = ["coral", "violet", "mint", "amber", "graphite"];

export const CURATED_MODELS: ModelOption[] = [
  {
    id: "nexus-core",
    name: "Nexus Auto",
    provider: "Nexus",
    description: "Routes each request to the best available model for speed, context and tools.",
    speed: "512 tok/s",
    context: "128K",
    monogram: "N",
    tone: "coral",
    tags: ["Auto-routing", "Tools", "Vision"],
    recommended: true,
    free: true,
    source: "curated",
  },
  {
    id: "llama-3.3-70b",
    name: "Llama 3.3 70B",
    provider: "Groq",
    description: "Everyday answers with instant time-to-first-token.",
    speed: "394 tok/s",
    context: "128K",
    monogram: "L",
    tone: "violet",
    tags: ["Fast", "General", "Tools"],
    supportsTools: true,
    source: "curated",
  },
  {
    id: "llama-3.1-8b",
    name: "Llama 3.1 8B",
    provider: "Groq",
    description: "Low-latency drafts and quick lookups. The fastest thing in the lab.",
    speed: "1,180 tok/s",
    context: "128K",
    monogram: "L",
    tone: "mint",
    tags: ["Fastest", "Light", "Chat"],
    free: true,
    source: "curated",
  },
  {
    id: "qwen-3-32b",
    name: "Qwen 3 32B",
    provider: "Nexus",
    description: "Careful analysis, synthesis and research-heavy work.",
    speed: "286 tok/s",
    context: "128K",
    monogram: "Q",
    tone: "amber",
    tags: ["Research", "Analysis", "Reasoning"],
    source: "curated",
  },
  {
    id: "nemotron-70b",
    name: "Nemotron 70B",
    provider: "NVIDIA NIM",
    description: "Technical depth for architecture reviews and long implementation plans.",
    speed: "212 tok/s",
    context: "128K",
    monogram: "N",
    tone: "graphite",
    tags: ["Code", "Deep", "Technical"],
    source: "curated",
  },
  {
    id: "claude-sonnet",
    name: "Claude Sonnet",
    provider: "Anthropic",
    description: "Balanced reasoning and writing with an unusually good sense of structure.",
    speed: "148 tok/s",
    context: "200K",
    monogram: "C",
    tone: "coral",
    tags: ["Writing", "Code", "Long context"],
    source: "curated",
    contextLength: 200000,
  },
  {
    id: "gpt-4.1-mini",
    name: "GPT-4.1 mini",
    provider: "OpenAI",
    description: "Fast generalist with dependable tool use and vision.",
    speed: "268 tok/s",
    context: "1M",
    monogram: "G",
    tone: "mint",
    tags: ["Tools", "Vision", "Realtime"],
    source: "curated",
    contextLength: 1000000,
  },
  {
    id: "gemini-2.5-flash",
    name: "Gemini 2.5 Flash",
    provider: "Google",
    description: "Huge context, multimodal input, and a sharp latency profile.",
    speed: "340 tok/s",
    context: "1M",
    monogram: "G",
    tone: "violet",
    tags: ["Vision", "Long context", "Fast"],
    supportsVision: true,
    source: "curated",
    contextLength: 1000000,
  },
  {
    id: "deepseek-r1",
    name: "DeepSeek R1",
    provider: "DeepSeek",
    description: "Explicit long reasoning for math, algorithms and hard trade-offs.",
    speed: "96 tok/s",
    context: "128K",
    monogram: "D",
    tone: "amber",
    tags: ["Reasoning", "Math", "Deep"],
    source: "curated",
  },
  {
    id: "mistral-small",
    name: "Mistral Small 3.2",
    provider: "Mistral",
    description: "Compact, multilingual and quick to self-host.",
    speed: "310 tok/s",
    context: "128K",
    monogram: "M",
    tone: "graphite",
    tags: ["Fast", "Multilingual", "Tools"],
    source: "curated",
  },
  {
    id: "grok-3-mini",
    name: "Grok 3 mini",
    provider: "xAI",
    description: "Current-events flavored reasoning with a low-latency path.",
    speed: "224 tok/s",
    context: "131K",
    monogram: "X",
    tone: "violet",
    tags: ["Reasoning", "Search", "Fast"],
    source: "curated",
  },
  {
    id: "codestral",
    name: "Codestral",
    provider: "Mistral",
    description: "Purpose-built for code completion, refactors and fill-in-the-middle.",
    speed: "190 tok/s",
    context: "256K",
    monogram: "C",
    tone: "mint",
    tags: ["Code", "FIM", "Long context"],
    source: "curated",
  },
];

interface OpenRouterModel {
  id?: string;
  name?: string;
  description?: string;
  context_length?: number;
  created?: number;
  pricing?: { prompt?: string; completion?: string };
  architecture?: {
    modality?: string;
    input_modalities?: string[];
  };
  supported_parameters?: string[];
}

const PROVIDER_LABELS: Record<string, string> = {
  openai: "OpenAI",
  anthropic: "Anthropic",
  google: "Google",
  "google-vertex": "Google",
  "meta-llama": "Meta",
  meta: "Meta",
  qwen: "Qwen",
  deepseek: "DeepSeek",
  mistralai: "Mistral",
  "x-ai": "xAI",
  groq: "Groq",
  nvidia: "NVIDIA NIM",
  cohere: "Cohere",
  microsoft: "Microsoft",
  amazon: "Amazon",
  perplexity: "Perplexity",
  nousresearch: "Nous Research",
  "nous-research": "Nous Research",
  moonshotai: "Moonshot AI",
  "z-ai": "Z.ai",
  thudm: "Zhipu",
  openrouter: "OpenRouter",
  "arcee-ai": "Arcee",
  minimax: "MiniMax",
  liquid: "Liquid AI",
  "ai21": "AI21",
  "inflection": "Inflection",
  bytedance: "ByteDance",
  "together": "Together",
  "fireworks": "Fireworks",
  "lambda": "Lambda",
  "essential-ai": "Essential AI",
  "inception": "Inception",
  "nexus": "Nexus",
};

function displayProvider(id: string) {
  const prefix = id.split("/")[0] ?? "other";
  if (PROVIDER_LABELS[prefix]) return PROVIDER_LABELS[prefix];
  return prefix
    .replace(/[-_]/g, " ")
    .replace(/\b\w/g, (character) => character.toUpperCase());
}

function toneFor(seed: string): ModelOption["tone"] {
  const hash = Array.from(seed).reduce((total, character) => total + character.charCodeAt(0), 0);
  return TONES[hash % TONES.length];
}

function formatContext(length?: number) {
  if (!length || length <= 0) return "—";
  if (length >= 1_000_000) return `${(length / 1_000_000).toFixed(length % 1_000_000 ? 1 : 0)}M`;
  if (length >= 1000) return `${Math.round(length / 1000)}K`;
  return `${length}`;
}

function priceLabel(model: OpenRouterModel) {
  const prompt = Number(model.pricing?.prompt ?? 0);
  const completion = Number(model.pricing?.completion ?? 0);
  if (!Number.isFinite(prompt) || !Number.isFinite(completion)) return "hosted";
  if (prompt === 0 && completion === 0) return "free tier";
  const perMillion = prompt * 1_000_000;
  if (perMillion < 0.01) return "<$0.01 / M";
  return `$${perMillion.toFixed(perMillion < 1 ? 2 : 1)} / M`;
}

function mapLiveModel(model: OpenRouterModel): ModelOption | null {
  if (!model.id || !model.name) return null;
  const inputs = model.architecture?.input_modalities ?? [];
  const modality = model.architecture?.modality ?? "";
  const free = priceLabel(model) === "free tier";
  const supportsTools = Boolean(model.supported_parameters?.includes("tools"));
  const supportsVision =
    inputs.includes("image") || modality.toLowerCase().includes("image");
  const contextLength =
    model.context_length ?? (model as { top_provider?: { context_length?: number } }).top_provider?.context_length;
  const tags: string[] = [];
  if (free) tags.push("Free");
  if (supportsTools) tags.push("Tools");
  if (supportsVision) tags.push("Vision");
  if (
    model.supported_parameters?.includes("reasoning") ||
    /reason|thinking|r1|o[34]/i.test(model.name)
  ) {
    tags.push("Reasoning");
  }
  if (tags.length < 3) tags.push(formatContext(contextLength));
  const rawDescription = (model.description ?? `${model.name} via OpenRouter.`)
    .replace(/\s+/g, " ")
    .trim();

  return {
    id: model.id,
    name: model.name.replace(/\s*\(free\)$/i, ""),
    provider: displayProvider(model.id),
    description:
      rawDescription.length > 132 ? `${rawDescription.slice(0, 129).trim()}…` : rawDescription,
    speed: free ? "free tier" : "API",
    context: formatContext(contextLength),
    contextLength,
    priceLabel: priceLabel(model),
    monogram: (model.name.match(/[A-Za-z0-9]/)?.[0] ?? model.id).toUpperCase(),
    tone: toneFor(model.id),
    tags: tags.slice(0, 3),
    free,
    supportsTools,
    supportsVision,
    source: "live",
  };
}

async function loadLiveModels(signal?: AbortSignal) {
  const response = await fetch(CATALOG_ENDPOINT, {
    signal,
    headers: { Accept: "application/json" },
  });
  if (!response.ok) throw new Error(`Catalog request failed (${response.status})`);
  const payload = (await response.json()) as { data?: OpenRouterModel[] };
  const live = (payload.data ?? [])
    .map(mapLiveModel)
    .filter((model): model is ModelOption => Boolean(model));
  if (live.length === 0) throw new Error("Catalog response was empty");
  return live;
}

interface CachedCatalog {
  models: ModelOption[];
  timestamp: number;
}

function readCache(): CachedCatalog | null {
  try {
    const raw = window.localStorage.getItem(CACHE_KEY);
    if (!raw) return null;
    const parsed = JSON.parse(raw) as CachedCatalog;
    if (!Array.isArray(parsed.models) || parsed.models.length === 0) return null;
    return parsed;
  } catch {
    return null;
  }
}

function writeCache(models: ModelOption[]) {
  try {
    window.localStorage.setItem(CACHE_KEY, JSON.stringify({ models, timestamp: Date.now() }));
  } catch {
    // A full quota shouldn't prevent the catalog from working in-memory.
  }
}

function mergeWithCurated(models: ModelOption[]) {
  const curatedIds = new Set(CURATED_MODELS.map((model) => model.id));
  return [
    ...CURATED_MODELS.map((model) => ({ ...model, source: "curated" as const })),
    ...models.filter((model) => !curatedIds.has(model.id)),
  ];
}

export function useModelCatalog() {
  const cacheRef = useRef<CachedCatalog | null>(null);
  if (cacheRef.current === null) {
    if (typeof window !== "undefined") cacheRef.current = readCache() ?? { models: [], timestamp: 0 };
  }
  const cached = cacheRef.current;

  const [models, setModels] = useState<ModelOption[]>(() =>
    cached && cached.models.length > 0 ? mergeWithCurated(cached.models) : CURATED_MODELS,
  );
  const [status, setStatus] = useState<CatalogStatus>(() =>
    cached && cached.models.length > 0 ? "cached" : "loading",
  );
  const [updatedAt, setUpdatedAt] = useState<number | null>(cached?.timestamp || null);
  const [isRefreshing, setIsRefreshing] = useState(false);
  const abortRef = useRef<AbortController | null>(null);

  const load = useCallback(async (force = false) => {
    if (abortRef.current) abortRef.current.abort();
    const controller = new AbortController();
    abortRef.current = controller;
    const timeout = window.setTimeout(() => controller.abort(), 9000);
    setIsRefreshing(true);
    try {
      const live = await loadLiveModels(controller.signal);
      setModels(mergeWithCurated(live));
      setStatus("live");
      setUpdatedAt(Date.now());
      writeCache(live);
    } catch {
      if (controller.signal.aborted && !force) {
        setStatus((current) => (current === "live" ? "live" : "fallback"));
      } else {
        setStatus((current) => (current === "cached" ? "cached" : "fallback"));
      }
    } finally {
      window.clearTimeout(timeout);
      setIsRefreshing(false);
    }
  }, []);

  useEffect(() => {
    const cachedCatalog = readCache();
    const stale = !cachedCatalog || Date.now() - cachedCatalog.timestamp > CACHE_TTL;
    if (cachedCatalog && cachedCatalog.models.length > 0) {
      setModels(mergeWithCurated(cachedCatalog.models));
      setUpdatedAt(cachedCatalog.timestamp);
      setStatus("cached");
    }
    if (stale || !cachedCatalog) void load();
    return () => abortRef.current?.abort();
  }, [load]);

  const refresh = useCallback(() => {
    void load(true);
  }, [load]);

  return { models, status, updatedAt, isRefreshing, refresh };
}
