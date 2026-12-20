import { useEffect, useMemo, useRef, useState, type ReactNode } from "react";
import {
  ArrowRight,
  Check,
  Copy,
  Cpu,
  Download,
  Globe2,
  Keyboard,
  Link2,
  Lock,
  RefreshCw,
  Search,
  Share2,
  Sparkles,
  Trash2,
  Wand2,
  X,
  Zap,
} from "lucide-react";
import type { CatalogStatus, ModelOption } from '../types';
import { PROMPT_LIBRARY } from '../lib/data';
import { cn } from '../utils/cn';
import { ModelGlyph, NexusMark } from "./Brand";

export function DialogShell({
  title,
  subtitle,
  icon,
  onClose,
  children,
  footer,
  width = "max-w-[690px]",
}: {
  title: string;
  subtitle?: string;
  icon?: ReactNode;
  onClose: () => void;
  children: ReactNode;
  footer?: ReactNode;
  width?: string;
}) {
  useEffect(() => {
    const onKey = (event: KeyboardEvent) => {
      if (event.key === "Escape") onClose();
    };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [onClose]);

  return (
    <div className="fixed inset-0 z-[90] flex items-center justify-center p-3 sm:p-5">
      <div
        className="fade-in absolute inset-0 bg-[#1c1812]/40 backdrop-blur-[3px]"
        onClick={onClose}
        aria-hidden="true"
      />
      <div
        role="dialog"
        aria-modal="true"
        aria-label={title}
        className={cn(
          "pop-in relative flex max-h-[88vh] w-full flex-col overflow-hidden rounded-2xl border border-[#ddd6c8] bg-[#fffdf8] shadow-[0_30px_90px_-25px_rgba(30,25,17,0.5)]",
          width,
        )}
      >
        <div className="flex shrink-0 items-start justify-between gap-3 border-b border-line px-4 py-3.5 sm:px-5">
          <div className="flex min-w-0 items-center gap-2.5">
            {icon && (
              <span className="flex h-8 w-8 shrink-0 items-center justify-center rounded-[9px] border border-[#eddccd] bg-[#fbece3] text-[#bd5129]">
                {icon}
              </span>
            )}
            <div className="min-w-0">
              <h2 className="truncate font-display text-[15px] font-bold tracking-[-0.02em] text-[#2f2b24]">
                {title}
              </h2>
              {subtitle && (
                <p className="mt-0.5 truncate text-[10.5px] text-[#948b7d]">{subtitle}</p>
              )}
            </div>
          </div>
          <button
            type="button"
            onClick={onClose}
            aria-label="Close dialog"
            className="focus-ring flex h-7 w-7 shrink-0 items-center justify-center rounded-md text-[#948b7d] transition hover:bg-[#f1ece1] hover:text-ink"
          >
            <X size={15} />
          </button>
        </div>
        <div className="thin-scroll min-h-0 flex-1 overflow-y-auto">{children}</div>
        {footer && (
          <div className="shrink-0 border-t border-line bg-[#faf7f0] px-4 py-2.5 sm:px-5">
            {footer}
          </div>
        )}
      </div>
    </div>
  );
}

type ModelSort = "recommended" | "context" | "name";

export function ModelLibrary({
  selectedModel,
  models,
  status,
  updatedAt,
  isRefreshing,
  onRefresh,
  onSelect,
  onClose,
}: {
  selectedModel: ModelOption;
  models: ModelOption[];
  status: CatalogStatus;
  updatedAt: number | null;
  isRefreshing: boolean;
  onRefresh: () => void;
  onSelect: (model: ModelOption) => void;
  onClose: () => void;
}) {
  const [query, setQuery] = useState("");
  const [provider, setProvider] = useState("All");
  const [freeOnly, setFreeOnly] = useState(false);
  const [sort, setSort] = useState<ModelSort>("recommended");
  const [visible, setVisible] = useState(14);

  const providers = useMemo(() => {
    const counts = new Map<string, number>();
    models.forEach((model) => counts.set(model.provider, (counts.get(model.provider) ?? 0) + 1));
    return Array.from(counts.entries())
      .sort((first, second) => second[1] - first[1])
      .slice(0, 10)
      .map(([name]) => name);
  }, [models]);

  const freeCount = useMemo(() => models.filter((model) => model.free).length, [models]);
  const maxContext = useMemo(
    () => models.reduce((max, model) => Math.max(max, model.contextLength ?? 0), 0),
    [models],
  );

  const filtered = useMemo(() => {
    const q = query.trim().toLowerCase();
    const list = models.filter((model) => {
      const matchesQuery =
        !q ||
        [model.name, model.provider, model.id, ...model.tags].some((value) =>
          value.toLowerCase().includes(q),
        );
      const matchesProvider = provider === "All" || model.provider === provider;
      const matchesPrice = !freeOnly || model.free;
      return matchesQuery && matchesProvider && matchesPrice;
    });
    return [...list].sort((first, second) => {
      if (sort === "name") return first.name.localeCompare(second.name);
      if (sort === "context") {
        return (second.contextLength ?? 0) - (first.contextLength ?? 0);
      }
      if (first.id === selectedModel.id) return -1;
      if (second.id === selectedModel.id) return 1;
      if (first.recommended) return -1;
      if (second.recommended) return 1;
      if (Boolean(first.free) !== Boolean(second.free)) return first.free ? -1 : 1;
      return first.name.localeCompare(second.name);
    });
  }, [models, query, provider, freeOnly, sort, selectedModel.id]);

  const shown = filtered.slice(0, visible);
  const liveLabel =
    status === "live"
      ? "live catalog"
      : status === "cached"
        ? "cached catalog"
        : status === "loading"
          ? "syncing catalog"
          : "curated fallback";

  return (
    <DialogShell
      title="Model library"
      subtitle={`${models.length} models discovered automatically · one Nexus context layer.`}
      icon={<Cpu size={15} />}
      onClose={onClose}
      width="max-w-[780px]"
      footer={
        <div className="flex flex-wrap items-center justify-between gap-2">
          <p className="flex items-center gap-1.5 font-mono text-[8.5px] uppercase tracking-[0.1em] text-[#9b9284]">
            <span
              className={cn(
                "h-1 w-1 rounded-full",
                status === "live" ? "bg-mint" : "bg-[#c9a25e]",
              )}
            />
            {status === "live" ? "Live OpenRouter catalog" : "Curated fallback catalog"}
            {updatedAt ? ` · ${new Date(updatedAt).toLocaleTimeString([], { hour: "2-digit", minute: "2-digit" })}` : ""}
          </p>
          <button
            type="button"
            onClick={onRefresh}
            disabled={isRefreshing}
            className="focus-ring flex items-center gap-1 rounded-md px-1.5 py-1 font-mono text-[9px] text-[#8c8374] transition hover:bg-[#f1eade] hover:text-ink disabled:opacity-50"
          >
            <RefreshCw size={10} className={isRefreshing ? "animate-spin" : ""} />
            {isRefreshing ? "syncing" : "sync catalog"}
          </button>
        </div>
      }
    >
      <div className="border-b border-line bg-gradient-to-br from-[#fcf2e9] to-[#faf6ee] px-4 py-4 sm:px-5">
        <div className="flex flex-wrap items-center justify-between gap-3">
          <div className="max-w-[420px]">
            <p className="flex items-center gap-1.5 font-mono text-[8.5px] font-semibold uppercase tracking-[0.14em] text-[#b55a35]">
              <Sparkles size={10} /> Nexus routing
            </p>
            <p className="mt-1 text-[12px] font-semibold text-[#423a2f]">
              One prompt, the right model for the job.
            </p>
            <p className="mt-0.5 text-[10.5px] leading-[1.55] text-[#8b8172]">
              The library discovers models automatically from the public OpenRouter catalog — so
              new releases appear without a code change.
            </p>
            <span className="mt-1.5 inline-flex items-center gap-1 rounded-full border border-[#eadfd1] bg-white/60 px-1.5 py-[2px] font-mono text-[8px] uppercase tracking-[0.08em] text-[#93897a]">
              <span
                className={cn(
                  "h-1 w-1 rounded-full",
                  status === "live" ? "animate-pulse-dot bg-mint" : "bg-[#c9a25e]",
                )}
              />
              {liveLabel}
              {isRefreshing ? " · refreshing" : ""}
            </span>
          </div>
          <div className="flex gap-2">
            {[
              { label: "Models", value: String(models.length).padStart(2, "0") },
              { label: "Free", value: String(freeCount).padStart(2, "0") },
              {
                label: "Max context",
                value:
                  maxContext >= 1_000_000
                    ? `${(maxContext / 1_000_000).toFixed(1)}M`
                    : `${Math.round(maxContext / 1000)}K`,
              },
            ].map((stat) => (
              <div
                key={stat.label}
                className="rounded-lg border border-[#eadfd1] bg-white/55 px-2.5 py-1.5 text-center"
              >
                <p className="font-mono text-[12px] font-semibold tracking-tight text-[#50483c]">
                  {stat.value}
                </p>
                <p className="font-mono text-[7.5px] uppercase tracking-[0.1em] text-[#a09585]">
                  {stat.label}
                </p>
              </div>
            ))}
          </div>
        </div>
      </div>

      <div className="p-4 sm:p-5">
        <div className="relative mb-3">
          <Search
            size={13}
            className="pointer-events-none absolute left-2.5 top-1/2 -translate-y-1/2 text-[#9c9384]"
          />
          <input
            value={query}
            onChange={(event) => setQuery(event.target.value)}
            placeholder="Search by model, provider or capability…"
            autoFocus
            className="h-9 w-full rounded-lg border border-[#e3dccf] bg-[#faf7f0] pl-8 pr-3 text-[11.5px] text-ink outline-none transition placeholder:text-[#a39a8c] focus:border-[#dcb19b] focus:bg-white focus:ring-2 focus:ring-[#ea5830]/10"
          />
        </div>

        <div className="no-bar -mx-1 mb-2 flex items-center gap-1 overflow-x-auto px-1 pb-1">
          {["All", ...providers].map((name) => (
            <button
              key={name}
              type="button"
              onClick={() => {
                setProvider(name);
                setVisible(14);
              }}
              className={cn(
                "shrink-0 rounded-full border px-2 py-[3px] font-mono text-[9px] transition",
                provider === name
                  ? "border-[#d8b7a4] bg-[#faece3] text-[#a24624]"
                  : "border-[#e6dfd2] bg-[#fffdf8] text-[#8d8476] hover:border-[#d6c9b9] hover:text-ink",
              )}
            >
              {name}
            </button>
          ))}
        </div>

        <div className="mb-3 flex flex-wrap items-center gap-2">
          <button
            type="button"
            onClick={() => {
              setFreeOnly((value) => !value);
              setVisible(14);
            }}
            className={cn(
              "focus-ring flex items-center gap-1.5 rounded-md border px-2 py-1 text-[9.5px] font-medium transition",
              freeOnly
                ? "border-[#c9decF] bg-[#eaf4ee] text-[#2f7a5d]"
                : "border-[#e4ddd0] bg-[#fffdf8] text-[#877e70] hover:border-[#d6c9b9] hover:text-ink",
            )}
          >
            <span
              className={cn(
                "flex h-2.5 w-2.5 items-center justify-center rounded-[3px] border",
                freeOnly ? "border-[#3f8467] bg-[#3f8467] text-white" : "border-[#cdc4b5]",
              )}
            >
              {freeOnly && <Check size={7} strokeWidth={3} />}
            </span>
            Free only
          </button>
          <span className="font-mono text-[9px] text-[#a09789]">
            {filtered.length} {filtered.length === 1 ? "match" : "matches"}
          </span>
          <label className="ml-auto flex items-center gap-1.5 font-mono text-[9px] uppercase tracking-[0.06em] text-[#9c9385]">
            Sort
            <select
              value={sort}
              onChange={(event) => setSort(event.target.value as ModelSort)}
              className="rounded-md border border-[#e2dbce] bg-[#fffdf8] px-1.5 py-[3px] font-sans text-[9.5px] font-medium normal-case tracking-normal text-[#5d5549] outline-none focus:border-[#d8ab93]"
            >
              <option value="recommended">Recommended</option>
              <option value="context">Largest context</option>
              <option value="name">Name</option>
            </select>
          </label>
        </div>

        <div className="space-y-1.5">
          {shown.map((model) => {
            const active = model.id === selectedModel.id;
            return (
              <div
                key={model.id}
                className={cn(
                  "group flex flex-col gap-2 rounded-xl border p-3 transition sm:flex-row sm:items-center",
                  active
                    ? "border-[#e9c8b6] bg-[#fdf5ef]"
                    : "border-[#e8e1d5] bg-[#fffdfa] hover:border-[#dcd0bf] hover:bg-[#fcfaf5]",
                )}
              >
                <ModelGlyph model={model} className="h-9 w-9 rounded-[9px] text-[13px]" />
                <div className="min-w-0 flex-1">
                  <div className="flex flex-wrap items-center gap-1.5">
                    <p className="text-[12px] font-semibold text-[#3d382f]">{model.name}</p>
                    <span className="font-mono text-[8.5px] uppercase tracking-[0.05em] text-[#a2988a]">
                      {model.provider}
                    </span>
                    {model.free && (
                      <span className="rounded bg-[#e8f4ed] px-1 py-[1px] font-mono text-[7.5px] font-semibold uppercase tracking-[0.05em] text-[#2f7a5d]">
                        free
                      </span>
                    )}
                    {model.source === "live" && (
                      <span className="flex items-center gap-1 rounded bg-[#f1eee7] px-1 py-[1px] font-mono text-[7px] uppercase tracking-[0.06em] text-[#92897b]">
                        <span className="h-1 w-1 rounded-full bg-mint" /> live
                      </span>
                    )}
                    {model.recommended && (
                      <span className="rounded bg-[#fae2d6] px-1 py-[1px] font-mono text-[7.5px] font-semibold uppercase tracking-[0.05em] text-[#ad4a25]">
                        default
                      </span>
                    )}
                    {active && (
                      <span className="flex items-center gap-1 rounded bg-[#eaf4ee] px-1 py-[1px] font-mono text-[7.5px] uppercase tracking-[0.05em] text-[#327e61]">
                        <Check size={8} /> in use
                      </span>
                    )}
                  </div>
                  <p className="mt-0.5 text-[10.5px] leading-[1.5] text-[#8d8476]">
                    {model.description}
                  </p>
                  <div className="mt-1.5 flex flex-wrap gap-1">
                    {model.tags.map((tag) => (
                      <span
                        key={tag}
                        className="rounded border border-[#e8e0d3] bg-[#f7f2e9] px-1.5 py-[1px] font-mono text-[8px] text-[#8e8577]"
                      >
                        {tag}
                      </span>
                    ))}
                  </div>
                </div>
                <div className="flex items-center gap-3 sm:flex-col sm:items-end sm:gap-1">
                  <span className="flex items-center gap-1 font-mono text-[9px] font-medium text-[#7b7365]">
                    <Zap size={9.5} className="fill-[#e2a133] text-[#e2a133]" />
                    {model.free ? "free tier" : model.priceLabel ?? model.speed}
                  </span>
                  <span className="font-mono text-[8.5px] text-[#a59c8e]">
                    {model.context} ctx
                  </span>
                  <button
                    type="button"
                    onClick={() => onSelect(model)}
                    className={cn(
                      "focus-ring mt-1 flex items-center gap-1 rounded-md border px-2.5 py-1 text-[9.5px] font-semibold transition",
                      active
                        ? "pointer-events-none border-[#e1cdbf] bg-[#f8ebE2] text-[#a84a27]"
                        : "border-[#dcd3c4] bg-[#fffdf8] text-[#5d5548] hover:border-[#c9b7a4] hover:text-ink",
                    )}
                  >
                    {active ? "Selected" : "Use model"}
                    {!active && <ArrowRight size={10} />}
                  </button>
                </div>
              </div>
            );
          })}
          {filtered.length === 0 && (
            <div className="rounded-xl border border-dashed border-[#ddd5c7] px-4 py-8 text-center">
              <p className="text-[12px] font-medium text-[#746b5e]">No matching model</p>
              <p className="mt-1 text-[10.5px] text-[#a1988a]">
                Try another provider or clear the free-only filter.
              </p>
              <button
                type="button"
                onClick={() => {
                  setQuery("");
                  setProvider("All");
                  setFreeOnly(false);
                }}
                className="mt-2 rounded-md border border-[#e2dbce] bg-[#fffdf8] px-2.5 py-1 text-[9.5px] font-medium text-[#746b5e] transition hover:text-ink"
              >
                Clear filters
              </button>
            </div>
          )}
          {filtered.length > shown.length && (
            <button
              type="button"
              onClick={() => setVisible((value) => value + 18)}
              className="flex w-full items-center justify-center gap-1.5 rounded-xl border border-dashed border-[#d8cfbf] bg-[#faf7f0]/70 py-2.5 text-[10px] font-medium text-[#7f7668] transition hover:border-[#cabbA8] hover:bg-[#faf7f0] hover:text-ink"
            >
              <RefreshCw size={10} />
              Show {Math.min(18, filtered.length - shown.length)} more ·{" "}
              {filtered.length - shown.length} remaining
            </button>
          )}
        </div>
      </div>
    </DialogShell>
  );
}

const PROMPT_CATEGORIES = ["All", "Engineering", "Research", "Creative", "Product"];

export function PromptLibrary({
  onUse,
  onClose,
}: {
  onUse: (prompt: string) => void;
  onClose: () => void;
}) {
  const [category, setCategory] = useState("All");
  const [query, setQuery] = useState("");
  const filtered = PROMPT_LIBRARY.filter(
    (prompt) =>
      (category === "All" || prompt.category === category) &&
      (prompt.title.toLowerCase().includes(query.toLowerCase()) ||
        prompt.prompt.toLowerCase().includes(query.toLowerCase())),
  );

  return (
    <DialogShell
      title="Prompt library"
      subtitle="Battle-tested starting points from the Nexus workspace."
      icon={<Wand2 size={15} />}
      onClose={onClose}
      width="max-w-[720px]"
      footer={
        <p className="text-[9.5px] text-[#9b9284]">
          Prompts drop into the composer, so you can edit before sending.
        </p>
      }
    >
      <div className="p-4 sm:p-5">
        <div className="flex flex-col gap-2 sm:flex-row sm:items-center sm:justify-between">
          <div className="no-bar flex gap-1 overflow-x-auto">
            {PROMPT_CATEGORIES.map((entry) => (
              <button
                key={entry}
                type="button"
                onClick={() => setCategory(entry)}
                className={cn(
                  "shrink-0 rounded-full border px-2.5 py-[4px] text-[10px] font-medium transition",
                  category === entry
                    ? "border-[#d8b7a4] bg-[#faece3] text-[#a24624]"
                    : "border-[#e4ddd0] bg-[#fffdf8] text-[#867d6f] hover:border-[#d8ccba] hover:text-ink",
                )}
              >
                {entry}
              </button>
            ))}
          </div>
          <div className="relative">
            <Search
              size={11}
              className="pointer-events-none absolute left-2 top-1/2 -translate-y-1/2 text-[#a1998b]"
            />
            <input
              value={query}
              onChange={(event) => setQuery(event.target.value)}
              placeholder="Search prompts"
              className="h-7 w-full rounded-md border border-[#e3dccf] bg-[#faf7f0] pl-7 pr-2 text-[10.5px] outline-none placeholder:text-[#a89f91] focus:border-[#dcb19b] focus:bg-white sm:w-[170px]"
            />
          </div>
        </div>

        <div className="mt-3 grid grid-cols-1 gap-2 sm:grid-cols-2">
          {filtered.map((prompt) => (
            <button
              key={prompt.title}
              type="button"
              onClick={() => onUse(prompt.prompt)}
              className="group flex flex-col rounded-xl border border-[#e6dfd2] bg-[#fffdfa] p-3 text-left transition hover:-translate-y-[1px] hover:border-[#dcc9b8] hover:bg-[#fffdf8] hover:shadow-[0_10px_22px_-16px_rgba(48,39,25,0.34)]"
            >
              <span className="flex w-full items-center justify-between">
                <span className="font-mono text-[7.5px] font-semibold uppercase tracking-[0.13em] text-[#b08a71]">
                  {prompt.category}
                </span>
                <ArrowRight
                  size={11}
                  className="text-[#c0b6a6] transition group-hover:translate-x-0.5 group-hover:text-[#ae4d29]"
                />
              </span>
              <span className="mt-1 text-[11.5px] font-semibold text-[#433d34]">
                {prompt.title}
              </span>
              <span className="mt-1 line-clamp-3 text-[10.5px] leading-[1.5] text-[#918879]">
                {prompt.prompt}
              </span>
            </button>
          ))}
        </div>
        {filtered.length === 0 && (
          <p className="py-10 text-center text-[11px] text-[#9a9183]">No prompts in this view.</p>
        )}
      </div>
    </DialogShell>
  );
}

export function ShareDialog({
  title,
  onExport,
  onClose,
}: {
  title: string;
  onExport: () => void;
  onClose: () => void;
}) {
  const [copied, setCopied] = useState(false);
  const [publicAccess, setPublicAccess] = useState(true);
  const [includeMemory, setIncludeMemory] = useState(false);
  const shareUrl = `https://nexus.chat/s/${Math.abs(
    Array.from(title).reduce((total, character) => total + character.charCodeAt(0), 0),
  )
    .toString(16)
    .padStart(4, "0")
    .slice(0, 4)}-8f2c`;

  const copy = async () => {
    try {
      await navigator.clipboard.writeText(shareUrl);
      setCopied(true);
      window.setTimeout(() => setCopied(false), 1800);
    } catch {
      setCopied(false);
    }
  };

  return (
    <DialogShell
      title="Share conversation"
      subtitle="A read-only link to this Nexus thread."
      icon={<Share2 size={15} />}
      onClose={onClose}
      width="max-w-[480px]"
    >
      <div className="p-4 sm:p-5">
        <div className="flex items-center gap-2 rounded-xl border border-[#e5ded1] bg-[#faf7f0] p-1 pl-2.5">
          <Link2 size={13} className="shrink-0 text-[#9c9385]" />
          <input
            readOnly
            value={shareUrl}
            aria-label="Share link"
            className="min-w-0 flex-1 bg-transparent font-mono text-[10.5px] text-[#655d51] outline-none"
          />
          <button
            type="button"
            onClick={copy}
            className="focus-ring flex shrink-0 items-center gap-1.5 rounded-lg bg-graphite px-2.5 py-1.5 text-[10px] font-semibold text-white transition hover:bg-[#35312a]"
          >
            {copied ? <Check size={11} /> : <Copy size={11} />}
            {copied ? "Copied" : "Copy link"}
          </button>
        </div>

        <div className="mt-3 overflow-hidden rounded-xl border border-[#e7e0d3]">
          <div className="flex items-center gap-2 border-b border-[#ece5d8] bg-[#fdfbf6] px-3 py-2.5">
            <span className="flex h-6 w-6 items-center justify-center rounded-md bg-[#f7e9df] text-[#b85028]">
              <Globe2 size={12} />
            </span>
            <div className="min-w-0 flex-1">
              <p className="text-[10.5px] font-medium text-[#514a3f]">Public read-only access</p>
              <p className="text-[9px] text-[#9c9385]">Anyone with the link can view this thread</p>
            </div>
            <button
              type="button"
              role="switch"
              aria-checked={publicAccess}
              aria-label="Public access"
              onClick={() => setPublicAccess((value) => !value)}
              className={cn(
                "relative h-[17px] w-[30px] shrink-0 rounded-full border transition",
                publicAccess ? "border-[#d6582e] bg-[#e9663c]" : "border-[#d9d2c4] bg-[#e9e3d8]",
              )}
            >
              <span
                className={cn(
                  "absolute top-1/2 h-[11px] w-[11px] -translate-y-1/2 rounded-full bg-white transition-all",
                  publicAccess ? "left-[16px]" : "left-[2px]",
                )}
              />
            </button>
          </div>
          <div className="flex items-center gap-2 px-3 py-2.5">
            <span className="flex h-6 w-6 items-center justify-center rounded-md bg-[#eeeee7] text-[#8d8578]">
              <Lock size={12} />
            </span>
            <div className="min-w-0 flex-1">
              <p className="text-[10.5px] font-medium text-[#514a3f]">Include cognitive memory</p>
              <p className="text-[9px] text-[#9c9385]">Off by default. Tool credentials are never shared.</p>
            </div>
            <button
              type="button"
              role="switch"
              aria-checked={includeMemory}
              aria-label="Include cognitive memory"
              onClick={() => setIncludeMemory((value) => !value)}
              className={cn(
                "relative h-[17px] w-[30px] shrink-0 rounded-full border transition",
                includeMemory ? "border-[#d6582e] bg-[#e9663c]" : "border-[#d9d2c4] bg-[#e9e3d8]",
              )}
            >
              <span
                className={cn(
                  "absolute top-1/2 h-[11px] w-[11px] -translate-y-1/2 rounded-full bg-white transition-all",
                  includeMemory ? "left-[16px]" : "left-[2px]",
                )}
              />
            </button>
          </div>
        </div>

        <button
          type="button"
          onClick={onExport}
          className="focus-ring mt-3 flex w-full items-center gap-2.5 rounded-xl border border-[#e2dbce] bg-[#fffdf8] px-3 py-2.5 text-left transition hover:border-[#d6c9b9] hover:bg-[#faf7f0]"
        >
          <span className="flex h-7 w-7 items-center justify-center rounded-lg border border-[#e7e0d3] bg-[#f8f4ec] text-[#7f7566]">
            <Download size={13} />
          </span>
          <span className="flex-1">
            <span className="block text-[10.5px] font-semibold text-[#514a3f]">
              Export as Markdown
            </span>
            <span className="block text-[9px] text-[#9c9385]">
              Transcript with model metadata and sources
            </span>
          </span>
          <ArrowRight size={12} className="text-[#b7ad9e]" />
        </button>
      </div>
    </DialogShell>
  );
}

export function ShortcutsDialog({ onClose }: { onClose: () => void }) {
  const groups = [
    {
      title: "Chat",
      items: [
        { label: "Send message", keys: ["⏎"] },
        { label: "New line in message", keys: ["⇧", "⏎"] },
        { label: "Stop generating", keys: ["Esc"] },
        { label: "New chat", keys: ["⌘", "⇧", "O"] },
        { label: "Focus composer", keys: ["/"] },
      ],
    },
    {
      title: "Workspace",
      items: [
        { label: "Command menu", keys: ["⌘", "K"] },
        { label: "Toggle sidebar", keys: ["⌘", "B"] },
        { label: "Toggle theme", keys: ["⌘", "⇧", "L"] },
        { label: "Appearance settings", keys: ["⌘", ","] },
        { label: "Developer logs", keys: ["⌘", "J"] },
        { label: "Search conversations", keys: ["⌘", "F"] },
      ],
    },
  ];

  return (
    <DialogShell
      title="Keyboard shortcuts"
      subtitle="Move at the speed of thought."
      icon={<Keyboard size={15} />}
      onClose={onClose}
      width="max-w-[560px]"
    >
      <div className="grid grid-cols-1 gap-4 p-4 sm:grid-cols-2 sm:p-5">
        {groups.map((group) => (
          <div key={group.title}>
            <p className="mb-1.5 font-mono text-[8.5px] font-semibold uppercase tracking-[0.13em] text-[#a1988a]">
              {group.title}
            </p>
            <div className="overflow-hidden rounded-xl border border-[#e6dfd2] bg-[#fffdfa]">
              {group.items.map((item) => (
                <div
                  key={item.label}
                  className="flex items-center justify-between border-b border-[#efe9dd] px-2.5 py-2 last:border-b-0"
                >
                  <span className="text-[10.5px] text-[#675f53]">{item.label}</span>
                  <span className="flex gap-1">
                    {item.keys.map((key) => (
                      <kbd
                        key={key}
                        className="flex h-[18px] min-w-[18px] items-center justify-center rounded border border-[#ded6c8] bg-[#faf7f0] px-1 font-mono text-[9px] text-[#81786b]"
                      >
                        {key}
                      </kbd>
                    ))}
                  </span>
                </div>
              ))}
            </div>
          </div>
        ))}
      </div>
    </DialogShell>
  );
}

export function RenameDialog({
  currentTitle,
  onSave,
  onClose,
}: {
  currentTitle: string;
  onSave: (title: string) => void;
  onClose: () => void;
}) {
  const [value, setValue] = useState(currentTitle);
  const inputRef = useRef<HTMLInputElement>(null);

  useEffect(() => {
    inputRef.current?.focus();
    inputRef.current?.select();
  }, []);

  const save = () => {
    const next = value.trim();
    if (next) onSave(next);
  };

  return (
    <DialogShell
      title="Rename conversation"
      subtitle="A clear title makes the thread easier to find."
      icon={<Sparkles size={15} />}
      onClose={onClose}
      width="max-w-[440px]"
      footer={
        <div className="flex justify-end gap-2">
          <button
            type="button"
            onClick={onClose}
            className="rounded-lg border border-[#e0d8ca] bg-[#fffdf8] px-3 py-1.5 text-[10.5px] font-medium text-[#6f6759] transition hover:bg-[#f7f2e9]"
          >
            Cancel
          </button>
          <button
            type="button"
            onClick={save}
            disabled={!value.trim()}
            className="rounded-lg bg-graphite px-3 py-1.5 text-[10.5px] font-semibold text-white transition hover:bg-[#35312a] disabled:opacity-40"
          >
            Save title
          </button>
        </div>
      }
    >
      <div className="p-4 sm:p-5">
        <label
          htmlFor="rename-input"
          className="mb-1.5 block font-mono text-[8.5px] font-semibold uppercase tracking-[0.12em] text-[#988f81]"
        >
          Conversation title
        </label>
        <input
          ref={inputRef}
          id="rename-input"
          value={value}
          maxLength={80}
          onChange={(event) => setValue(event.target.value)}
          onKeyDown={(event) => {
            if (event.key === "Enter") save();
          }}
          className="h-9 w-full rounded-lg border border-[#e0d8ca] bg-[#fffdf8] px-3 text-[12px] text-ink outline-none transition focus:border-[#dcb19b] focus:ring-2 focus:ring-[#ea5830]/10"
        />
        <p className="mt-1.5 text-[9px] text-[#a1988a]">{value.length}/80 characters</p>
      </div>
    </DialogShell>
  );
}

export function DeleteDialog({
  title,
  onConfirm,
  onClose,
}: {
  title: string;
  onConfirm: () => void;
  onClose: () => void;
}) {
  return (
    <DialogShell
      title="Delete conversation?"
      subtitle="This cannot be undone."
      icon={<Trash2 size={15} />}
      onClose={onClose}
      width="max-w-[420px]"
      footer={
        <div className="flex justify-end gap-2">
          <button
            type="button"
            onClick={onClose}
            className="rounded-lg border border-[#e0d8ca] bg-[#fffdf8] px-3 py-1.5 text-[10.5px] font-medium text-[#6f6759] transition hover:bg-[#f7f2e9]"
          >
            Keep it
          </button>
          <button
            type="button"
            onClick={onConfirm}
            className="rounded-lg bg-[#b54324] px-3 py-1.5 text-[10.5px] font-semibold text-white transition hover:bg-[#9e3a1e]"
          >
            Delete thread
          </button>
        </div>
      }
    >
      <div className="p-4 sm:p-5">
        <p className="text-[12px] leading-[1.6] text-[#6d6457]">
          <span className="font-semibold text-[#403a31]">“{title}”</span> will be removed from
          your local Nexus history. Any artifacts you downloaded are kept.
        </p>
      </div>
    </DialogShell>
  );
}

export function Toast({ message }: { message: string }) {
  return (
    <div className="pointer-events-none fixed bottom-5 left-1/2 z-[150] -translate-x-1/2 px-4">
      <div className="pop-in flex items-center gap-2 rounded-full border border-[#3a352d] bg-[#26231d] px-3.5 py-2 text-[11px] font-medium text-[#f7f1e5] shadow-[0_16px_40px_-12px_rgba(25,21,15,0.6)]">
        <NexusMark className="h-4 w-4 rounded-[4px]" />
        {message}
      </div>
    </div>
  );
}
