import { useEffect, useMemo, useRef, useState } from "react";
import {
  Boxes,
  Info,
  Brain,
  BrainCircuit,
  Check,
  ChevronRight,
  CircleDot,
  Copy,
  Cpu,
  Download,
  Globe2,
  Keyboard,
  Moon,
  Palette,
  RotateCcw,
  Search,
  SlidersHorizontal,
  Smartphone,
  Sparkles,
  SquareTerminal,
  Sun,
  Telescope,
  Terminal,
  Trash2,
  Volume2,
  Wand2,
  X,
  Zap,
} from "lucide-react";
import type { Capabilities, CatalogStatus, ModelOption } from '../types';
import {
  PROVIDER_PRESETS,
  type ProviderConfig,
  type ProviderStatus,
} from '../lib/provider';
import type { AccentId, Appearance, Density, ThemeMode } from '../lib/appearance';
import { ACCENTS } from '../lib/appearance';
import type { Effort } from '../lib/replies';
import { cn } from '../utils/cn';
import { ModelGlyph, NexusMark } from "./Brand";
import { Switch } from "./ui";
import {
  clearLogs,
  formatTime,
  log,
  logsToText,
  useLogs,
  type LogLevel,
} from '../lib/logs';

export type SettingsTab = "assistant" | "provider" | "appearance" | "developer";

const CAPABILITY_ROWS: {
  key: keyof Capabilities;
  label: string;
  description: string;
  icon: typeof Globe2;
}[] = [
  { key: "webSearch", label: "Web search", description: "Ground answers in live sources", icon: Globe2 },
  { key: "deepResearch", label: "Deep research", description: "Multi-step crawl and corroboration", icon: Telescope },
  { key: "codeExecution", label: "Code interpreter", description: "Run Python in an isolated sandbox", icon: SquareTerminal },
  { key: "artifacts", label: "Artifacts", description: "Interactive previews and exports", icon: Boxes },
  { key: "memory", label: "Cognitive memory", description: "Recall decisions across threads", icon: BrainCircuit },
  { key: "extendedThinking", label: "Reasoning trace", description: "Show the steps before the answer", icon: Sparkles },
  { key: "voiceReplies", label: "Voice replies", description: "Read new answers aloud", icon: Volume2 },
];

const THEME_OPTIONS: { id: ThemeMode; label: string; icon: typeof Sun; copy: string }[] = [
  { id: "light", label: "Light", icon: Sun, copy: "Warm paper workspace" },
  { id: "dark", label: "Dark", icon: Moon, copy: "Graphite low-light canvas" },
  { id: "system", label: "System", icon: Smartphone, copy: "Follow this device" },
];

const LEVEL_STYLES: Record<LogLevel, { dot: string; text: string; chip: string; label: string }> = {
  debug: {
    dot: "bg-[#b3a99a]",
    text: "text-[#8d8476]",
    chip: "border-[#e6dfd2] bg-[#f7f2e9] text-[#8d8476]",
    label: "DEBUG",
  },
  info: {
    dot: "bg-[#3f9878]",
    text: "text-[#2f7a60]",
    chip: "border-[#d3e7de] bg-[#ecf5f0] text-[#2f7a60]",
    label: "INFO",
  },
  warn: {
    dot: "bg-[#d9a23e]",
    text: "text-[#a7771c]",
    chip: "border-[#efe1c4] bg-[#fbf3e2] text-[#a7771c]",
    label: "WARN",
  },
  error: {
    dot: "bg-[#d9572d]",
    text: "text-[#b04a26]",
    chip: "border-[#f0d0c2] bg-[#fbe9e1] text-[#b04a26]",
    label: "ERROR",
  },
};

interface SettingsDrawerProps {
  open: boolean;
  tab: SettingsTab;
  model: ModelOption;
  catalogStatus: CatalogStatus;
  modelCount: number;
  capabilities: Capabilities;
  effort: Effort;
  appearance: Appearance;
  resolvedTheme: "light" | "dark";
  provider: ProviderConfig;
  providerStatus: ProviderStatus;
  providerMessage: string;
  onProviderChange: (patch: Partial<ProviderConfig>) => void;
  onProviderPreset: (preset: string) => void;
  onTestProvider: () => void;
  onTabChange: (tab: SettingsTab) => void;
  onClose: () => void;
  onOpenModels: () => void;
  onOpenShortcuts: () => void;
  onToggleCapability: (key: keyof Capabilities) => void;
  onEffortChange: (effort: Effort) => void;
  onThemeChange: (theme: ThemeMode) => void;
  onAccentChange: (accent: AccentId) => void;
  onDensityChange: (density: Density) => void;
  onMotionChange: (motion: boolean) => void;
  onGlassChange: (glass: boolean) => void;
  onClearChat: () => void;
  onResetWorkspace: () => void;
}

export function SettingsDrawer({
  open,
  tab,
  model,
  catalogStatus,
  modelCount,
  capabilities,
  effort,
  appearance,
  resolvedTheme,
  provider,
  providerStatus,
  providerMessage,
  onProviderChange,
  onProviderPreset,
  onTestProvider,
  onTabChange,
  onClose,
  onOpenModels,
  onOpenShortcuts,
  onToggleCapability,
  onEffortChange,
  onThemeChange,
  onAccentChange,
  onDensityChange,
  onMotionChange,
  onGlassChange,
  onClearChat,
  onResetWorkspace,
}: SettingsDrawerProps) {
  const logs = useLogs();
  const [level, setLevel] = useState<"all" | LogLevel>("all");
  const [query, setQuery] = useState("");
  const [copied, setCopied] = useState(false);
  const scrollRef = useRef<HTMLDivElement>(null);

  useEffect(() => {
    if (!open) return;
    const onKey = (event: KeyboardEvent) => {
      if (event.key === "Escape") onClose();
    };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [open, onClose]);

  useEffect(() => {
    if (open) log.debug("ui", "Settings opened", `tab=${tab}`);
  }, [open, tab]);

  const filteredLogs = useMemo(() => {
    const q = query.trim().toLowerCase();
    return logs.filter((entry) => {
      const matchesLevel = level === "all" || entry.level === level;
      const matchesQuery =
        !q ||
        entry.message.toLowerCase().includes(q) ||
        entry.scope.toLowerCase().includes(q) ||
        (entry.detail ?? "").toLowerCase().includes(q);
      return matchesLevel && matchesQuery;
    });
  }, [logs, level, query]);

  const counts = useMemo(
    () => ({
      all: logs.length,
      error: logs.filter((entry) => entry.level === "error").length,
      warn: logs.filter((entry) => entry.level === "warn").length,
      info: logs.filter((entry) => entry.level === "info").length,
      debug: logs.filter((entry) => entry.level === "debug").length,
    }),
    [logs],
  );

  const copyLogs = async () => {
    try {
      await navigator.clipboard.writeText(logsToText(filteredLogs));
      setCopied(true);
      log.info("developer", "Log buffer copied", `${filteredLogs.length} entries`);
      window.setTimeout(() => setCopied(false), 1600);
    } catch {
      log.warn("developer", "Clipboard unavailable");
    }
  };

  const downloadLogs = () => {
    const body = JSON.stringify(
      {
        exportedAt: new Date().toISOString(),
        runtime: { model: model.id, catalog: catalogStatus, theme: appearance.theme },
        entries: filteredLogs,
      },
      null,
      2,
    );
    const blob = new Blob([body], { type: "application/json" });
    const url = URL.createObjectURL(blob);
    const link = document.createElement("a");
    link.href = url;
    link.download = `nexus-developer-logs-${Date.now()}.json`;
    link.click();
    URL.revokeObjectURL(url);
    log.info("developer", "Log buffer exported", `${filteredLogs.length} entries`);
  };

  if (!open) return null;

  const tabs: { id: SettingsTab; label: string; icon: typeof Palette }[] = [
    { id: "assistant", label: "Chat", icon: SlidersHorizontal },
    { id: "provider", label: "Provider", icon: Globe2 },
    { id: "appearance", label: "Theme", icon: Palette },
    { id: "developer", label: "Logs", icon: Terminal },
  ];

  return (
    <div className="fixed inset-0 z-[80] flex justify-end">
      <div
        className="fade-in absolute inset-0 bg-[#1c1812]/35 backdrop-blur-[2px]"
        onClick={onClose}
        aria-hidden="true"
      />
      <aside
        role="dialog"
        aria-modal="true"
        className="pop-in relative flex h-full w-full max-w-[436px] flex-col border-l border-[#ddd5c7] bg-[#fffdf8] shadow-[-24px_0_70px_-30px_rgba(30,25,17,0.4)]"
        aria-label="Workspace settings"
      >
        <div className="flex shrink-0 items-center justify-between border-b border-line px-4 py-3">
          <div>
            <h2 className="font-display text-[15px] font-bold tracking-[-0.02em] text-[#302c25]">
              Settings
            </h2>
            <p className="mt-0.5 font-mono text-[8.5px] uppercase tracking-[0.1em] text-[#9b9284]">
              workspace · appearance · developer
            </p>
          </div>
          <button
            type="button"
            onClick={onClose}
            aria-label="Close settings"
            className="focus-ring flex h-7 w-7 items-center justify-center rounded-md text-[#948b7d] transition hover:bg-[#f1ece1] hover:text-ink"
          >
            <X size={15} />
          </button>
        </div>

        <div className="shrink-0 border-b border-line bg-[#faf7f0] px-3 py-2">
          <div className="grid grid-cols-4 gap-1 rounded-lg border border-[#e7e0d4] bg-[#f4f0e7] p-[3px]">
            {tabs.map((entry) => {
              const Icon = entry.icon;
              return (
                <button
                  key={entry.id}
                  type="button"
                  onClick={() => onTabChange(entry.id)}
                  aria-pressed={tab === entry.id}
                  className={cn(
                    "focus-ring flex items-center justify-center gap-1.5 rounded-md py-1.5 text-[10px] font-semibold transition",
                    tab === entry.id
                      ? "bg-white text-[#a24624] shadow-[0_1px_3px_rgba(45,35,22,0.14)]"
                      : "text-[#938a7c] hover:text-[#5e574b]",
                  )}
                >
                  <Icon size={11.5} />
                  {entry.label}
                </button>
              );
            })}
          </div>
        </div>

        <div
          className={cn(
            "thin-scroll min-h-0 flex-1",
            tab === "developer" ? "flex flex-col overflow-hidden" : "overflow-y-auto",
          )}
        >
          {tab === "assistant" && (
            <>
              <div className="p-4">
                <div className="flex items-center gap-2.5 rounded-xl border border-[#eadfd2] bg-gradient-to-br from-[#fcf2e9] to-[#faf5ea] p-3">
                  <span className="flex h-9 w-9 items-center justify-center rounded-[10px] border border-[#e9c7b5] bg-gradient-to-br from-[#fff5ea] to-[#f4c5ad] font-display text-[12px] font-extrabold text-[#ad4521]">
                    NX
                  </span>
                  <div className="min-w-0 flex-1">
                    <p className="truncate text-[11.5px] font-semibold text-[#403a30]">Nixtio</p>
                    <p className="truncate text-[9.5px] text-[#978d7e]">nixtio@nexus.works</p>
                  </div>
                  <span className="flex items-center gap-1 rounded-full border border-[#e6c7b7] bg-white/60 px-2 py-[2px] font-mono text-[8px] font-semibold uppercase tracking-[0.08em] text-[#ad4a25]">
                    <NexusMark className="h-2.5 w-2.5 rounded-[2px]" /> pro
                  </span>
                </div>
              </div>

              <div className="px-4 pb-4">
                <p className="mb-1.5 font-mono text-[8.5px] font-semibold uppercase tracking-[0.13em] text-[#a1988a]">
                  Assistant
                </p>
                <div className="overflow-hidden rounded-xl border border-[#e6dfd2] bg-[#fffdfa]">
                  <button
                    type="button"
                    onClick={onOpenModels}
                    className="flex w-full items-center gap-2.5 border-b border-[#efe9dd] px-2.5 py-2.5 text-left transition hover:bg-[#faf7f0]"
                  >
                    <ModelGlyph model={model} />
                    <span className="min-w-0 flex-1">
                      <span className="block text-[10.5px] font-semibold text-[#514a3f]">Model</span>
                      <span className="block truncate font-mono text-[8.5px] text-[#a1988a]">
                        {model.name} · {model.provider} · {modelCount} available
                      </span>
                    </span>
                    <ChevronRight size={12} className="text-[#b6ad9f]" />
                  </button>
                  <div className="px-2.5 py-2.5">
                    <p className="text-[10.5px] font-semibold text-[#514a3f]">Reasoning effort</p>
                    <div className="mt-1.5 grid grid-cols-3 gap-1 rounded-lg border border-[#e7e0d4] bg-[#f8f4ec] p-[3px]">
                      {[
                        { id: "fast" as Effort, label: "Fast", icon: Zap },
                        { id: "auto" as Effort, label: "Auto", icon: CircleDot },
                        { id: "deep" as Effort, label: "Deep", icon: Brain },
                      ].map((option) => {
                        const Icon = option.icon;
                        return (
                          <button
                            key={option.id}
                            type="button"
                            onClick={() => onEffortChange(option.id)}
                            className={cn(
                              "flex items-center justify-center gap-1 rounded-md py-1.5 text-[9.5px] font-medium transition",
                              effort === option.id
                                ? "bg-white text-[#9e4324] shadow-[0_1px_2px_rgba(45,35,22,0.12)]"
                                : "text-[#938a7c] hover:text-[#5e574b]",
                            )}
                          >
                            <Icon size={10} />
                            {option.label}
                          </button>
                        );
                      })}
                    </div>
                  </div>
                </div>
              </div>

              <div className="px-4 pb-4">
                <p className="mb-1.5 font-mono text-[8.5px] font-semibold uppercase tracking-[0.13em] text-[#a1988a]">
                  Capabilities
                </p>
                <div className="overflow-hidden rounded-xl border border-[#e6dfd2] bg-[#fffdfa]">
                  {CAPABILITY_ROWS.map((row) => {
                    const Icon = row.icon;
                    return (
                      <div
                        key={row.key}
                        className="flex items-center gap-2.5 border-b border-[#efe9dd] px-2.5 py-2 last:border-b-0"
                      >
                        <span className="flex h-6 w-6 shrink-0 items-center justify-center rounded-md border border-[#e8e1d4] bg-[#f8f4ec] text-[#877d6e]">
                          <Icon size={12} strokeWidth={1.8} />
                        </span>
                        <div className="min-w-0 flex-1">
                          <p className="text-[10.5px] font-medium text-[#544d42]">{row.label}</p>
                          <p className="truncate text-[8.5px] text-[#a1988a]">{row.description}</p>
                        </div>
                        <Switch
                          checked={capabilities[row.key]}
                          onChange={() => onToggleCapability(row.key)}
                          label={row.label}
                        />
                      </div>
                    );
                  })}
                </div>
              </div>

              <div className="px-4 pb-4">
                <p className="mb-1.5 font-mono text-[8.5px] font-semibold uppercase tracking-[0.13em] text-[#a1988a]">
                  Workspace
                </p>
                <div className="overflow-hidden rounded-xl border border-[#e6dfd2] bg-[#fffdfa]">
                  <button
                    type="button"
                    onClick={onOpenShortcuts}
                    className="flex w-full items-center gap-2.5 border-b border-[#efe9dd] px-2.5 py-2.5 text-left transition hover:bg-[#faf7f0]"
                  >
                    <Keyboard size={13} className="text-[#8f8576]" />
                    <span className="flex-1 text-[10.5px] text-[#5d5549]">Keyboard shortcuts</span>
                    <ChevronRight size={11} className="text-[#b6ad9f]" />
                  </button>
                  <button
                    type="button"
                    onClick={onClearChat}
                    className="flex w-full items-center gap-2.5 border-b border-[#efe9dd] px-2.5 py-2.5 text-left transition hover:bg-[#faf7f0]"
                  >
                    <Trash2 size={13} className="text-[#8f8576]" />
                    <span className="flex-1 text-[10.5px] text-[#5d5549]">Clear this conversation</span>
                  </button>
                  <button
                    type="button"
                    onClick={onResetWorkspace}
                    className="flex w-full items-center gap-2.5 px-2.5 py-2.5 text-left transition hover:bg-[#faf7f0]"
                  >
                    <RotateCcw size={13} className="text-[#8f8576]" />
                    <span className="flex-1 text-[10.5px] text-[#5d5549]">Reset demo workspace</span>
                  </button>
                </div>
                <p className="mt-1.5 px-1 text-[8.5px] leading-[1.5] text-[#aaa192]">
                  Reset restores sample threads, default tools and the Nexus Core model. Nothing
                  leaves this browser.
                </p>
              </div>

              <div className="mx-4 mb-4 rounded-xl border border-[#e7dfd2] bg-[#f9f5ed] p-3">
                <div className="flex items-center gap-1.5">
                  <Cpu size={11} className="text-[#a6603f]" />
                  <p className="font-mono text-[8px] font-semibold uppercase tracking-[0.1em] text-[#8f8475]">
                    Cortex runtime
                  </p>
                  <span className="ml-auto flex items-center gap-1 font-mono text-[8px] uppercase tracking-[0.06em] text-[#51836c]">
                    <span className="h-1 w-1 rounded-full bg-mint" /> nominal
                  </span>
                </div>
                <div className="mt-2 grid grid-cols-3 gap-1.5">
                  {[
                    { label: "Uptime", value: "99.98%" },
                    { label: "Agents", value: "10/10" },
                    { label: "Memory", value: "12.4k" },
                  ].map((stat) => (
                    <div key={stat.label}>
                      <p className="font-mono text-[10px] font-medium text-[#5e564a]">{stat.value}</p>
                      <p className="font-mono text-[7px] uppercase tracking-[0.08em] text-[#a2998b]">
                        {stat.label}
                      </p>
                    </div>
                  ))}
                </div>
              </div>
            </>
          )}


          {tab === "provider" && (
            <div className="p-4 anim-rise">
              <div className="mb-4 rounded-xl border border-[#e7dfd2] bg-gradient-to-br from-[#fcf2e9] to-[#faf5ea] p-3">
                <div className="flex items-start gap-2">
                  <span className="flex h-7 w-7 shrink-0 items-center justify-center rounded-lg border border-[#ead9c8] bg-[#fffdf8] text-[#a05a38]">
                    <Globe2 size={13} />
                  </span>
                  <div className="min-w-0 flex-1">
                    <p className="text-[11px] font-semibold text-[#4a4237]">Live model provider</p>
                    <p className="mt-0.5 text-[9.5px] leading-[1.5] text-[#8b8172]">
                      Connect any OpenAI-compatible endpoint and Nexus will stream real answers
                      instead of the local demo engine. Keys stay in this browser.
                    </p>
                  </div>
                  <Switch
                    checked={provider.enabled}
                    onChange={() => onProviderChange({ enabled: !provider.enabled })}
                    label="Use live provider"
                  />
                </div>
                <div
                  className={cn(
                    "mt-2 flex items-center gap-1.5 rounded-md border px-2 py-1 font-mono text-[8.5px] uppercase tracking-[0.06em]",
                    providerStatus === "ok"
                      ? "border-[#cfe4d9] bg-[#eef7f1] text-[#2f7a60]"
                      : providerStatus === "error"
                        ? "border-[#f0d2c2] bg-[#fbece4] text-[#b04a26]"
                        : "border-[#e7dfd2] bg-white/60 text-[#918879]",
                  )}
                >
                  <span
                    className={cn(
                      "h-1.5 w-1.5 rounded-full",
                      providerStatus === "ok"
                        ? "bg-[#3f9878]"
                        : providerStatus === "error"
                          ? "bg-[#cf5b32]"
                          : providerStatus === "testing"
                            ? "animate-pulse bg-[#d9a23e]"
                            : "bg-[#b3a99a]",
                    )}
                  />
                  <span className="truncate normal-case tracking-normal">{providerMessage}</span>
                </div>
              </div>

              <p className="mb-1.5 font-mono text-[8.5px] font-semibold uppercase tracking-[0.13em] text-[#a1988a]">
                Preset
              </p>
              <div className="mb-3 grid grid-cols-2 gap-1.5">
                {PROVIDER_PRESETS.map((preset) => (
                  <button
                    key={preset.id}
                    type="button"
                    onClick={() => onProviderPreset(preset.id)}
                    title={preset.hint}
                    className={cn(
                      "rounded-lg border px-2 py-1.5 text-left transition",
                      provider.preset === preset.id
                        ? "border-[#dcae95] bg-[#fdf1e9]"
                        : "border-[#e4ddd0] bg-[#fffdfa] hover:border-[#d3c6b5]",
                    )}
                  >
                    <span className="flex items-center gap-1 text-[10px] font-semibold text-[#4f473c]">
                      {preset.label}
                      {provider.preset === preset.id && (
                        <Check size={9} className="ml-auto text-[#b04a26]" />
                      )}
                    </span>
                    <span className="mt-0.5 line-clamp-2 block text-[8.5px] leading-[1.4] text-[#9a9183]">
                      {preset.hint}
                    </span>
                  </button>
                ))}
              </div>

              <p className="mb-1.5 font-mono text-[8.5px] font-semibold uppercase tracking-[0.13em] text-[#a1988a]">
                Endpoint
              </p>
              <div className="space-y-2 rounded-xl border border-[#e6dfd2] bg-[#fffdfa] p-2.5">
                <label className="block">
                  <span className="mb-1 block text-[9px] font-medium text-[#7f7566]">Base URL</span>
                  <input
                    value={provider.baseUrl}
                    onChange={(event) => onProviderChange({ baseUrl: event.target.value })}
                    placeholder="https://openrouter.ai/api/v1"
                    spellCheck={false}
                    className="h-8 w-full rounded-md border border-[#e2dbce] bg-[#faf7f0] px-2 font-mono text-[10px] text-[#514a3f] outline-none focus:border-[#dcb19b] focus:bg-white"
                  />
                </label>
                <label className="block">
                  <span className="mb-1 block text-[9px] font-medium text-[#7f7566]">
                    Model ID
                  </span>
                  <input
                    value={provider.model}
                    onChange={(event) => onProviderChange({ model: event.target.value })}
                    placeholder={PROVIDER_PRESETS.find((p) => p.id === provider.preset)?.example}
                    spellCheck={false}
                    className="h-8 w-full rounded-md border border-[#e2dbce] bg-[#faf7f0] px-2 font-mono text-[10px] text-[#514a3f] outline-none focus:border-[#dcb19b] focus:bg-white"
                  />
                </label>
                <label className="block">
                  <span className="mb-1 flex items-center justify-between text-[9px] font-medium text-[#7f7566]">
                    API key
                    <span className="font-mono text-[7.5px] uppercase tracking-[0.06em] text-[#b3a99a]">
                      stored locally
                    </span>
                  </span>
                  <input
                    type="password"
                    value={provider.apiKey}
                    onChange={(event) => onProviderChange({ apiKey: event.target.value })}
                    placeholder={provider.preset === "ollama" ? "not required" : "sk-…"}
                    autoComplete="off"
                    spellCheck={false}
                    className="h-8 w-full rounded-md border border-[#e2dbce] bg-[#faf7f0] px-2 font-mono text-[10px] text-[#514a3f] outline-none focus:border-[#dcb19b] focus:bg-white"
                  />
                </label>
                <div className="grid grid-cols-2 gap-2">
                  <label className="block">
                    <span className="mb-1 block text-[9px] font-medium text-[#7f7566]">
                      Temperature · {provider.temperature.toFixed(1)}
                    </span>
                    <input
                      type="range"
                      min={0}
                      max={1.5}
                      step={0.1}
                      value={provider.temperature}
                      onChange={(event) =>
                        onProviderChange({ temperature: Number(event.target.value) })
                      }
                      className="h-8 w-full accent-[#d95b2f]"
                    />
                  </label>
                  <label className="block">
                    <span className="mb-1 block text-[9px] font-medium text-[#7f7566]">
                      Max tokens
                    </span>
                    <input
                      type="number"
                      min={64}
                      max={8000}
                      step={64}
                      value={provider.maxTokens}
                      onChange={(event) =>
                        onProviderChange({ maxTokens: Number(event.target.value) || 1200 })
                      }
                      className="h-8 w-full rounded-md border border-[#e2dbce] bg-[#faf7f0] px-2 font-mono text-[10px] text-[#514a3f] outline-none focus:border-[#dcb19b] focus:bg-white"
                    />
                  </label>
                </div>
                <label className="block">
                  <span className="mb-1 block text-[9px] font-medium text-[#7f7566]">
                    System prompt
                  </span>
                  <textarea
                    value={provider.systemPrompt}
                    onChange={(event) => onProviderChange({ systemPrompt: event.target.value })}
                    rows={3}
                    className="w-full resize-none rounded-md border border-[#e2dbce] bg-[#faf7f0] px-2 py-1.5 text-[10px] leading-[1.5] text-[#514a3f] outline-none focus:border-[#dcb19b] focus:bg-white"
                  />
                </label>
                <button
                  type="button"
                  onClick={onTestProvider}
                  disabled={providerStatus === "testing"}
                  className="flex w-full items-center justify-center gap-1.5 rounded-md bg-[#23211c] py-1.5 text-[10px] font-semibold text-[#fff7f0] transition hover:bg-[#37332b] disabled:opacity-50"
                >
                  {providerStatus === "testing" ? (
                    <>
                      <span className="h-1.5 w-1.5 animate-pulse rounded-full bg-[#6ee7b7]" />
                      Testing connection…
                    </>
                  ) : (
                    <>
                      <Zap size={10} /> Test connection
                    </>
                  )}
                </button>
              </div>

              <div className="mt-3 rounded-xl border border-[#e7dfd2] bg-[#f9f5ed] p-3">
                <p className="flex items-center gap-1.5 font-mono text-[8px] font-semibold uppercase tracking-[0.1em] text-[#8f8475]">
                  <Info size={10} /> How this works
                </p>
                <ul className="mt-1.5 space-y-1 text-[9px] leading-[1.55] text-[#948b7d]">
                  <li>• Requests go directly from this tab to your endpoint — no proxy.</li>
                  <li>• If the provider fails, Nexus falls back to the local demo engine.</li>
                  <li>• Some endpoints block browser origins (CORS). Test before relying on it.</li>
                  <li>• Keys are stored in localStorage. Use a scoped key you can rotate.</li>
                </ul>
              </div>
            </div>
          )}

          {tab === "appearance" && (
            <div className="p-4">
              <div className="mb-4 rounded-xl border border-[#eadfd2] bg-gradient-to-br from-[#fcf2e9] to-[#faf5ea] p-3">
                <p className="flex items-center gap-1.5 font-mono text-[8px] font-semibold uppercase tracking-[0.12em] text-[#b55a35]">
                  <Palette size={10} /> Live appearance
                </p>
                <p className="mt-1 text-[11px] leading-[1.55] text-[#7f7465]">
                  Theme, accent and motion apply instantly across every surface. Your choices are
                  saved to this browser.
                </p>
                <span className="mt-1.5 inline-flex items-center gap-1 rounded-full border border-[#eadfd1] bg-white/60 px-2 py-[2px] font-mono text-[8px] uppercase tracking-[0.08em] text-[#93897a]">
                  <span className="h-1 w-1 rounded-full bg-[#3f9878]" />
                  {appearance.theme} · resolved {resolvedTheme}
                </span>
              </div>

              <p className="mb-2 font-mono text-[8.5px] font-semibold uppercase tracking-[0.13em] text-[#a1988a]">
                Theme
              </p>
              <div className="grid grid-cols-3 gap-2">
                {THEME_OPTIONS.map((option) => {
                  const Icon = option.icon;
                  const active = appearance.theme === option.id;
                  const dark = option.id === "dark";
                  return (
                    <button
                      key={option.id}
                      type="button"
                      onClick={() => onThemeChange(option.id)}
                      aria-pressed={active}
                      className={cn(
                        "focus-ring group relative overflow-hidden rounded-xl border p-2 text-left transition",
                        active
                          ? "border-[#dca98d] bg-[#fdf3ec] shadow-[0_0_0_2px_rgba(234,88,48,0.1)]"
                          : "border-[#e4ddd0] bg-[#fffdfa] hover:-translate-y-[1px] hover:border-[#d4c6b4]",
                      )}
                    >
                      <span
                        className={cn(
                          "mb-1.5 flex h-[46px] w-full flex-col justify-end gap-[3px] overflow-hidden rounded-md border p-[5px]",
                          dark
                            ? "border-[#3a332a] bg-[#171410]"
                            : option.id === "system"
                              ? "border-[#ded6c8] bg-gradient-to-br from-[#faf7f0] to-[#2a251f]"
                              : "border-[#e4ddd0] bg-[#faf7f0]",
                        )}
                      >
                        <span className={cn("h-1 w-[70%] rounded-full", dark ? "bg-[#4a4034]" : "bg-[#d7cdbd]")} />
                        <span className={cn("h-1 w-[90%] rounded-full", dark ? "bg-[#332c24]" : "bg-[#e5ddcf]")} />
                        <span className={cn("h-1.5 w-[46%] rounded-full", dark ? "bg-[#e8865a]" : "bg-[#e4865c]")} />
                      </span>
                      <span className="flex items-center gap-1 text-[10px] font-semibold text-[#4a443a]">
                        <Icon size={10} /> {option.label}
                        {active && <Check size={9} className="ml-auto text-[#b04a26]" />}
                      </span>
                      <span className="mt-0.5 block text-[8px] leading-[1.3] text-[#a09789]">
                        {option.copy}
                      </span>
                    </button>
                  );
                })}
              </div>

              <p className="mb-2 mt-4 font-mono text-[8.5px] font-semibold uppercase tracking-[0.13em] text-[#a1988a]">
                Accent
              </p>
              <div className="rounded-xl border border-[#e6dfd2] bg-[#fffdfa] p-2.5">
                <div className="flex items-center justify-between">
                  {ACCENTS.map((accent) => {
                    const active = appearance.accent === accent.id;
                    return (
                      <button
                        key={accent.id}
                        type="button"
                        onClick={() => onAccentChange(accent.id)}
                        aria-pressed={active}
                        aria-label={`${accent.label} accent`}
                        className="focus-ring flex flex-col items-center gap-1 rounded-lg px-1 py-1 transition hover:bg-[#f7f2e9]"
                      >
                        <span
                          className={cn(
                            "flex h-7 w-7 items-center justify-center rounded-full border-2 transition",
                            active ? "scale-110 border-white" : "border-transparent",
                          )}
                          style={{ backgroundColor: accent.swatch, boxShadow: active ? `0 0 0 2px ${accent.swatch}` : undefined }}
                        >
                          {active && <Check size={12} className="text-white" strokeWidth={3} />}
                        </span>
                        <span className={cn("font-mono text-[7.5px] uppercase tracking-[0.05em]", active ? "text-[#7c4a33]" : "text-[#a09789]")}>
                          {accent.label}
                        </span>
                      </button>
                    );
                  })}
                </div>
              </div>

              <p className="mb-2 mt-4 font-mono text-[8.5px] font-semibold uppercase tracking-[0.13em] text-[#a1988a]">
                Interface
              </p>
              <div className="overflow-hidden rounded-xl border border-[#e6dfd2] bg-[#fffdfa]">
                <div className="border-b border-[#efe9dd] px-2.5 py-2.5">
                  <p className="text-[10.5px] font-semibold text-[#514a3f]">Density</p>
                  <div className="mt-1.5 grid grid-cols-2 gap-1 rounded-lg border border-[#e7e0d4] bg-[#f8f4ec] p-[3px]">
                    {(["comfortable", "compact"] as Density[]).map((density) => (
                      <button
                        key={density}
                        type="button"
                        onClick={() => onDensityChange(density)}
                        className={cn(
                          "rounded-md py-1.5 text-[9.5px] font-medium capitalize transition",
                          appearance.density === density
                            ? "bg-white text-[#9e4324] shadow-[0_1px_2px_rgba(45,35,22,0.12)]"
                            : "text-[#938a7c] hover:text-[#5e574b]",
                        )}
                      >
                        {density}
                      </button>
                    ))}
                  </div>
                </div>
                <div className="flex items-center gap-2.5 border-b border-[#efe9dd] px-2.5 py-2.5">
                  <Wand2 size={13} className="text-[#8f8576]" />
                  <div className="min-w-0 flex-1">
                    <p className="text-[10.5px] font-medium text-[#544d42]">Animations</p>
                    <p className="text-[8.5px] text-[#a1988a]">
                      Stream-in messages, thinking trace and transitions
                    </p>
                  </div>
                  <Switch
                    checked={appearance.motion}
                    onChange={() => onMotionChange(!appearance.motion)}
                    label="Animations"
                  />
                </div>
                <div className="flex items-center gap-2.5 px-2.5 py-2.5">
                  <Sparkles size={13} className="text-[#8f8576]" />
                  <div className="min-w-0 flex-1">
                    <p className="text-[10.5px] font-medium text-[#544d42]">Translucent surfaces</p>
                    <p className="text-[8.5px] text-[#a1988a]">Soft glass on floating panels</p>
                  </div>
                  <Switch
                    checked={appearance.glass}
                    onChange={() => onGlassChange(!appearance.glass)}
                    label="Translucent surfaces"
                  />
                </div>
              </div>

              <div className="mt-4 flex items-center gap-2 rounded-xl border border-[#e7dfd2] bg-[#f9f5ed] p-2.5">
                <span className="flex h-8 w-8 items-center justify-center rounded-lg border border-[#e4d6c5] bg-[#fffdf8] text-[#a05a38]">
                  <Palette size={14} />
                </span>
                <div className="min-w-0 flex-1">
                  <p className="text-[10px] font-semibold text-[#5b5346]">Preview the change</p>
                  <p className="text-[8.5px] text-[#a1988a]">
                    Switch back to Assistant to keep working.
                  </p>
                </div>
                <button
                  type="button"
                  onClick={onClose}
                  className="rounded-md border border-[#dcd2c2] bg-[#fffdf8] px-2 py-1 text-[9px] font-semibold text-[#6a6155] transition hover:text-ink"
                >
                  Done
                </button>
              </div>
            </div>
          )}

          {tab === "developer" && (
            <div className="flex min-h-0 flex-1 flex-col">
              <div className="border-b border-line bg-[#faf7f0] px-4 py-3">
                <div className="flex items-center justify-between">
                  <div>
                    <p className="flex items-center gap-1.5 font-mono text-[8.5px] font-semibold uppercase tracking-[0.12em] text-[#8f8475]">
                      <Terminal size={10} /> Developer logs
                    </p>
                    <p className="mt-1 text-[10.5px] text-[#8b8172]">
                      Runtime, network and UI activity captured locally.
                    </p>
                  </div>
                  <span className="flex items-center gap-1 rounded-full border border-[#d5e7de] bg-[#ecf5f0] px-2 py-[2px] font-mono text-[8px] uppercase tracking-[0.08em] text-[#2f7a60]">
                    <span className="log-live-dot h-1.5 w-1.5 rounded-full bg-[#3f9878]" />
                    live
                  </span>
                </div>
                <div className="mt-2 grid grid-cols-4 gap-1">
                  {[
                    { label: "level", value: "info" },
                    { label: "model", value: model.name },
                    { label: "catalog", value: catalogStatus },
                    { label: "theme", value: appearance.theme },
                  ].map((stat) => (
                    <div key={stat.label} className="min-w-0 rounded-md border border-[#e7e0d4] bg-white/60 px-1.5 py-1">
                      <p className="font-mono text-[6.5px] uppercase tracking-[0.08em] text-[#a1988a]">
                        {stat.label}
                      </p>
                      <p className="truncate font-mono text-[8.5px] font-medium text-[#5d5549]">
                        {stat.value}
                      </p>
                    </div>
                  ))}
                </div>
              </div>

              <div className="flex items-center gap-1.5 border-b border-line px-3 py-2">
                <div className="relative flex-1">
                  <Search size={11} className="pointer-events-none absolute left-2 top-1/2 -translate-y-1/2 text-[#9c9385]" />
                  <input
                    value={query}
                    onChange={(event) => setQuery(event.target.value)}
                    placeholder="Filter logs…"
                    aria-label="Filter developer logs"
                    className="h-7 w-full rounded-md border border-[#e2dbce] bg-[#fffdf8] pl-7 pr-2 font-mono text-[9.5px] outline-none focus:border-[#d8ab93]"
                  />
                </div>
                <button
                  type="button"
                  onClick={copyLogs}
                  title="Copy filtered logs"
                  className="focus-ring flex h-7 w-7 items-center justify-center rounded-md border border-[#e3dccf] bg-[#fffdf8] text-[#8a8173] transition hover:text-ink"
                >
                  {copied ? <Check size={11} /> : <Copy size={11} />}
                </button>
                <button
                  type="button"
                  onClick={downloadLogs}
                  title="Download logs as JSON"
                  className="focus-ring flex h-7 w-7 items-center justify-center rounded-md border border-[#e3dccf] bg-[#fffdf8] text-[#8a8173] transition hover:text-ink"
                >
                  <Download size={11} />
                </button>
                <button
                  type="button"
                  onClick={() => {
                    clearLogs();
                    log.info("developer", "Log buffer cleared", "0 entries remaining");
                  }}
                  title="Clear logs"
                  className="focus-ring flex h-7 w-7 items-center justify-center rounded-md border border-[#e3dccf] bg-[#fffdf8] text-[#a56a50] transition hover:bg-[#fbeee6] hover:text-[#a8451f]"
                >
                  <Trash2 size={11} />
                </button>
              </div>

              <div className="no-bar flex items-center gap-1 overflow-x-auto border-b border-line px-3 py-1.5">
                {(["all", "info", "warn", "error", "debug"] as const).map((entry) => (
                  <button
                    key={entry}
                    type="button"
                    onClick={() => setLevel(entry)}
                    className={cn(
                      "shrink-0 rounded-full border px-2 py-[2px] font-mono text-[8px] uppercase tracking-[0.06em] transition",
                      level === entry
                        ? "border-[#d8b7a4] bg-[#faece3] text-[#a24624]"
                        : "border-[#e5ded1] bg-[#fffdf8] text-[#948b7d] hover:text-ink",
                    )}
                  >
                    {entry} {counts[entry]}
                  </button>
                ))}
                <button
                  type="button"
                  onClick={() => log.info("developer", "Test event emitted", "manual ping from the console")}
                  className="ml-auto shrink-0 rounded-full border border-dashed border-[#d9d1c2] px-2 py-[2px] font-mono text-[8px] text-[#9a9183] transition hover:border-[#cfae96] hover:text-[#a24624]"
                >
                  + test
                </button>
              </div>

              <div ref={scrollRef} className="thin-scroll min-h-0 flex-1 overflow-y-auto bg-[#fdfbf6] px-2 py-1">
                {filteredLogs.length === 0 ? (
                  <div className="flex h-full flex-col items-center justify-center py-10 text-center">
                    <Terminal size={20} className="text-[#c9bfaf]" />
                    <p className="mt-2 text-[11px] font-medium text-[#746b5e]">No logs match</p>
                    <p className="mt-0.5 text-[9.5px] text-[#a1988a]">Adjust the level or filter.</p>
                  </div>
                ) : (
                  filteredLogs.map((entry) => {
                    const style = LEVEL_STYLES[entry.level];
                    return (
                      <div
                        key={entry.id}
                        className="log-row group flex gap-2 border-b border-[#f1ebdf] px-1 py-[6px] last:border-b-0"
                      >
                        <span className="w-[74px] shrink-0 pt-[1px] font-mono text-[8px] text-[#a89f90]">
                          {formatTime(entry.ts)}
                        </span>
                        <span className={cn("mt-[5px] h-1 w-1 shrink-0 rounded-full", style.dot)} />
                        <span className={cn("w-[34px] shrink-0 pt-[1px] font-mono text-[7.5px] font-semibold", style.text)}>
                          {style.label}
                        </span>
                        <div className="min-w-0 flex-1">
                          <p className="flex items-baseline gap-1.5 text-[9.5px] leading-[1.45] text-[#514a3f]">
                            <span className={cn("shrink-0 rounded border px-1 font-mono text-[7px] uppercase tracking-[0.04em]", style.chip)}>
                              {entry.scope}
                            </span>
                            <span className="min-w-0 break-words">{entry.message}</span>
                          </p>
                          {entry.detail && (
                            <p className="mt-[1px] break-words pl-[2px] font-mono text-[8px] leading-[1.45] text-[#a2998b]">
                              {entry.detail}
                            </p>
                          )}
                        </div>
                      </div>
                    );
                  })
                )}
              </div>

              <div className="flex items-center justify-between border-t border-line bg-[#faf7f0] px-3 py-2">
                <span className="font-mono text-[8px] uppercase tracking-[0.08em] text-[#a1988a]">
                  {filteredLogs.length}/{logs.length} entries · local only
                </span>
                <span className="font-mono text-[8px] text-[#a1988a]">
                  nexus-chat v2.4.0 · {modelCount} models
                </span>
              </div>
            </div>
          )}
        </div>

        <div className="flex shrink-0 items-center justify-between border-t border-line px-4 py-2.5">
          <span className="flex items-center gap-1.5 font-mono text-[8px] uppercase tracking-[0.1em] text-[#a89f91]">
            <span className="h-1 w-1 rounded-full bg-mint" /> Nexus Chat · v2.4
          </span>
          <span className="font-mono text-[8px] text-[#a89f91]">MIT · open source</span>
        </div>
      </aside>
    </div>
  );
}
