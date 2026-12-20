import type { ReactNode } from "react";
import {
  ArrowUpRight,
  Blocks,
  Code2,
  Cpu,
  GitBranch,
  Sparkles,
  Telescope,
  Zap,
} from "lucide-react";
import { SUGGESTIONS } from '../lib/data';
import type { ComposerMode } from '../types';
import { cn } from '../utils/cn';
import { NexusOrb } from "./Brand";

const iconMap = {
  telescope: Telescope,
  blocks: Blocks,
  code: Code2,
  sparkles: Sparkles,
};

const toneMap = {
  violet: "border-[#e3dbf6] bg-[#f2eefb] text-[#6c54cd]",
  coral: "border-[#f5d9cb] bg-[#fcf0e9] text-[#cf582d]",
  mint: "border-[#d3e9df] bg-[#edf7f2] text-[#0d8a68]",
  amber: "border-[#f1e2c8] bg-[#fbf4e6] text-[#b98219]",
};

const modeById: Record<string, ComposerMode> = {
  research: "research",
  build: "code",
  code: "code",
  create: "image",
};

function greetingForTime() {
  const hour = new Date().getHours();
  if (hour < 5) return "Still up";
  if (hour < 12) return "Good morning";
  if (hour < 18) return "Good afternoon";
  return "Good evening";
}

const SPEC = [
  { value: "483", label: "models routed", icon: Cpu },
  { value: "0.21s", label: "first token", icon: Zap },
  { value: "20+", label: "tools on tap", icon: Blocks },
  { value: "128K", label: "context window", icon: GitBranch },
];

interface WelcomeProps {
  composer: ReactNode;
  modelCount: number;
  liveModels: boolean;
  onSuggestion: (prompt: string, mode: ComposerMode) => void;
  onOpenPrompts: () => void;
}

export function Welcome({
  composer,
  modelCount,
  liveModels,
  onSuggestion,
  onOpenPrompts,
}: WelcomeProps) {
  const specs = [
    { ...SPEC[0], value: String(modelCount).padStart(3, "0") },
    SPEC[1],
    SPEC[2],
    SPEC[3],
  ];

  return (
    <div className="welcome-ambient canvas-glow page-in relative min-h-full overflow-hidden px-4 pb-10 pt-12 sm:px-6 sm:pt-16">
      <div className="relative z-10 mx-auto flex w-full max-w-[860px] flex-col items-center">
        {/* Eyebrow */}
        <div className="anim-rise flex items-center gap-3">
          <NexusOrb size={52} />
          <div>
            <p className="font-mono text-[8.5px] font-semibold uppercase tracking-[0.28em] text-[var(--color-faint)]">
              Nexus&nbsp;/&nbsp;Cortex
            </p>
            <p className="mt-1 flex items-center gap-1.5 font-mono text-[8.5px] uppercase tracking-[0.12em] text-[var(--color-faint)]">
              <span
                className={cn(
                  "h-1.5 w-1.5 rounded-full",
                  liveModels ? "status-dot bg-[#2f9c78]" : "bg-[#c9a25e]",
                )}
              />
              {liveModels ? "live catalog connected" : "curated catalog"}
              <span className="opacity-40">·</span>
              10 agents ready
            </p>
          </div>
        </div>

        {/* Headline */}
        <h1 className="anim-rise anim-rise-1 display-xl mt-7 text-center">
          <span className="block text-[var(--color-ink)]">{greetingForTime()},</span>
          <span className="thin block">
            ready to build <span className="accent">something real.</span>
          </span>
        </h1>

        <p className="anim-rise anim-rise-2 mt-5 max-w-[520px] text-center text-[13px] leading-[1.7] text-[var(--color-muted)] sm:text-[14px]">
          Research, code, create and remember — with a workspace that keeps the thread,
          shows its work, and never loses your place.
        </p>

        {/* Spec rail */}
        <div className="anim-rise anim-rise-3 spec-rail mt-8">
          {specs.map((spec) => {
            const Icon = spec.icon;
            return (
              <div key={spec.label}>
                <div className="flex items-center gap-1.5">
                  <Icon size={11} className="text-[var(--color-accent)]" strokeWidth={2} />
                  <span className="spec-value">{spec.value}</span>
                </div>
                <p className="spec-label">{spec.label}</p>
              </div>
            );
          })}
        </div>

        {/* Composer */}
        <div className="anim-rise anim-rise-4 mt-9 w-full">{composer}</div>

        {/* Suggestion index */}
        <div className="mt-11 w-full">
          <div className="rule-cap mb-4">
            <span>Start with a spark</span>
          </div>

          <div className="grid grid-cols-1 gap-2.5 sm:grid-cols-2">
            {SUGGESTIONS.map((suggestion, index) => {
              const Icon = iconMap[suggestion.icon];
              return (
                <button
                  key={suggestion.id}
                  type="button"
                  onClick={() => onSuggestion(suggestion.prompt, modeById[suggestion.id] ?? "auto")}
                  style={{ animationDelay: `${index * 55}ms` }}
                  className="spark-card group relative flex items-start gap-3 overflow-hidden rounded-2xl border border-[var(--color-line)] bg-[var(--color-card)] p-4 text-left transition-all duration-300 rise-in hover:-translate-y-[2px] hover:border-[#dcc7b6] hover:shadow-[0_18px_36px_-22px_rgba(68,55,35,0.5)]"
                >
                  <span className="card-index">{String(index + 1).padStart(2, "0")}</span>
                  <span
                    className={cn(
                      "mt-[1px] flex h-9 w-9 shrink-0 items-center justify-center rounded-xl border",
                      toneMap[suggestion.tone],
                    )}
                  >
                    <Icon size={15} strokeWidth={1.9} />
                  </span>
                  <span className="min-w-0 flex-1 pr-6">
                    <span className="block font-mono text-[7.5px] font-semibold uppercase tracking-[0.18em] text-[var(--color-faint)]">
                      {suggestion.label}
                    </span>
                    <span className="mt-1 block text-[13px] font-semibold leading-[1.3] tracking-[-0.015em] text-[var(--color-ink)]">
                      {suggestion.title}
                    </span>
                    <span className="mt-1.5 block text-[10.5px] leading-[1.5] text-[var(--color-muted)]">
                      {suggestion.description}
                    </span>
                  </span>
                  <ArrowUpRight
                    size={13}
                    className="mt-[2px] shrink-0 text-[#c3b9aa] transition-all duration-300 group-hover:-translate-y-0.5 group-hover:translate-x-0.5 group-hover:text-[var(--color-accent)]"
                  />
                </button>
              );
            })}
          </div>

          <button
            type="button"
            onClick={onOpenPrompts}
            className="focus-ring group mx-auto mt-6 flex items-center gap-2 rounded-full border border-[var(--color-line)] bg-[var(--color-card)] px-4 py-2 text-[11px] font-medium text-[var(--color-muted)] transition hover:border-[#d9bda9] hover:text-[var(--color-accent)]"
          >
            <Sparkles size={12} />
            Browse the prompt library
            <ArrowUpRight
              size={11}
              className="transition-transform group-hover:-translate-y-0.5 group-hover:translate-x-0.5"
            />
          </button>
        </div>

        <div className="rule-cap mt-10 opacity-70">
          <span>open source · dual-loop cognition · built for the operator</span>
        </div>
      </div>
    </div>
  );
}
