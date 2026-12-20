import { useEffect, useState } from "react";
import {
  ArrowUpRight,
  Check,
  ChevronDown,
  Command,
  Menu,
  Moon,
  PanelLeftClose,
  Settings2,
  Share2,
  Sparkles,
  Sun,
  Zap,
} from "lucide-react";
import type { CatalogStatus, ModelOption } from '../types';
import { cn } from '../utils/cn';
import { ModelGlyph } from "./Brand";

interface ChatHeaderProps {
  title: string;
  model: ModelOption;
  models: ModelOption[];
  catalogStatus: CatalogStatus;
  sidebarOpen: boolean;
  onToggleSidebar: () => void;
  onModelChange: (model: ModelOption) => void;
  onOpenModels: () => void;
  onOpenSettings: () => void;
  onOpenShare: () => void;
  onOpenPalette: () => void;
  theme: "light" | "dark";
  onToggleTheme: () => void;
}

export function ChatHeader({
  title,
  model,
  models,
  catalogStatus,
  sidebarOpen,
  onToggleSidebar,
  onModelChange,
  onOpenModels,
  onOpenSettings,
  onOpenShare,
  onOpenPalette,
  theme,
  onToggleTheme,
}: ChatHeaderProps) {
  const [menuOpen, setMenuOpen] = useState(false);

  useEffect(() => {
    if (!menuOpen) return;
    const onKey = (event: KeyboardEvent) => {
      if (event.key === "Escape") setMenuOpen(false);
    };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [menuOpen]);

  return (
    <header className="relative z-20 flex h-[62px] shrink-0 items-center justify-between gap-3 border-b border-line bg-paper/80 px-3 backdrop-blur-xl sm:px-5">
      <div className="flex min-w-0 items-center gap-2.5">
        <button
          type="button"
          onClick={onToggleSidebar}
          aria-label={sidebarOpen ? "Collapse sidebar" : "Open sidebar"}
          className="focus-ring flex h-8 w-8 shrink-0 items-center justify-center rounded-lg border border-transparent text-[#80786a] transition hover:border-line hover:bg-[#fffdf8] hover:text-ink"
        >
          <Menu size={16} className="md:hidden" />
          <span className="hidden md:block">
            {sidebarOpen ? (
              <PanelLeftClose size={16} />
            ) : (
              <PanelLeftClose size={16} className="rotate-180" />
            )}
          </span>
        </button>

        <div className="min-w-0">
          <div className="flex items-center gap-1.5">
            <span className="hidden font-mono text-[8px] font-semibold uppercase tracking-[0.22em] text-[var(--color-faint)] sm:inline">
              Nexus&nbsp;Chat
            </span>
            <span className="hidden text-[#c7bfb1] sm:inline">/</span>
            <h1 className="truncate text-[12.5px] font-semibold tracking-[-0.01em] text-[#3b3730] sm:max-w-[330px]">
              {title}
            </h1>
          </div>
        </div>
      </div>

      <div className="flex shrink-0 items-center gap-1.5">
        <div className="mr-0.5 hidden items-center gap-1.5 rounded-full border border-[#dcd5c7] bg-[#fffdf8]/80 px-2 py-[4px] xl:flex">
          <Zap size={11} className="fill-[#e8a02b] text-[#e8a02b]" />
          <span className="font-mono text-[9.5px] font-medium tracking-[0.02em] text-[#776f62]">
            {catalogStatus === "live" ? "Live catalog" : "Nexus speed"}
          </span>
          <span className="h-2.5 w-px bg-[#dfd7c9]" />
          <span
            className={cn(
              "font-mono text-[9.5px]",
              catalogStatus === "live" ? "text-[#988f81]" : "text-[#b0842f]",
            )}
            title={
              catalogStatus === "live"
                ? "Live OpenRouter catalog"
                : "Live catalog unreachable — curated models active"
            }
          >
            {catalogStatus === "live" ? "483 live" : "curated"}
          </span>
        </div>

        <button
          type="button"
          onClick={onOpenPalette}
          aria-label="Open command menu"
          className="focus-ring hidden h-8 items-center gap-1.5 rounded-lg border border-transparent px-2 text-[11.5px] font-medium text-[#756d60] transition hover:border-line hover:bg-[#fffdf8] hover:text-ink lg:flex"
        >
          <Command size={13} />
          <span className="font-mono text-[10px]">K</span>
        </button>

        <div className="relative min-w-0">
          <button
            type="button"
            onClick={() => setMenuOpen((value) => !value)}
            aria-expanded={menuOpen}
            aria-haspopup="listbox"
            className={cn(
              "focus-ring flex h-[34px] items-center gap-2 rounded-[9px] border px-2 pr-2.5 transition",
              menuOpen
                ? "border-[#d8c7b8] bg-[#fffdf8] shadow-sm"
                : "border-[#dfd8cb] bg-[#fffdf8]/75 hover:border-[#d2c8b7] hover:bg-[#fffdf8]",
            )}
          >
            <ModelGlyph model={model} className="h-[22px] w-[22px] rounded-md text-[10px]" />
            <span className="hidden max-w-[120px] truncate text-[11.5px] font-semibold text-[#423d34] sm:block">
              {model.name}
            </span>
            <span className="text-[10px] font-medium text-[#958c7e] sm:hidden">{model.monogram}</span>
            <ChevronDown
              size={12}
              className={cn("text-[#948c7e] transition", menuOpen && "rotate-180")}
            />
          </button>

          {menuOpen && (
            <>
              <div className="fixed inset-0 z-40" onClick={() => setMenuOpen(false)} />
              <div
                role="listbox"
                aria-label="Select a model"
                className="pop-in absolute right-0 top-[calc(100%+8px)] z-50 w-[332px] max-w-[calc(100vw-20px)] overflow-hidden rounded-2xl border border-line bg-[#fffdf8] shadow-[0_22px_60px_-20px_rgba(38,33,22,0.45)]"
              >
                <div className="flex items-center justify-between border-b border-line/80 px-3 py-2.5">
                  <div>
                    <p className="text-[11.5px] font-semibold text-[#39352d]">Choose a model</p>
                    <p className="mt-0.5 flex items-center gap-1.5 text-[9.5px] text-[#9a9183]">
                      <span
                        className={cn(
                          "h-1 w-1 rounded-full",
                          catalogStatus === "live" ? "bg-mint" : "bg-[#c9a25e]",
                        )}
                      />
                      {models.length} models · {catalogStatus === "live" ? "live" : "curated"}
                    </p>
                  </div>
                  <Sparkles size={14} className="text-[#d97b53]" />
                </div>
                <div className="thin-scroll max-h-[360px] overflow-y-auto p-1.5">
                  {[model, ...models.filter((option) => option.id !== model.id)].slice(0, 7).map((option) => {
                    const selected = option.id === model.id;
                    return (
                      <button
                        key={option.id}
                        type="button"
                        role="option"
                        aria-selected={selected}
                        onClick={() => {
                          onModelChange(option);
                          setMenuOpen(false);
                        }}
                        className={cn(
                          "group flex w-full items-start gap-2.5 rounded-[10px] px-2 py-2 text-left transition",
                          selected ? "bg-[#f9ede6]" : "hover:bg-[#f5f1e8]",
                        )}
                      >
                        <ModelGlyph model={option} className="mt-0.5" />
                        <span className="min-w-0 flex-1">
                          <span className="flex items-center gap-1.5">
                            <span className="truncate text-[11.5px] font-semibold text-[#3f3a32]">
                              {option.name}
                            </span>
                            {option.recommended && (
                              <span className="rounded bg-[#fae3d7] px-1 py-[1px] font-mono text-[8px] font-semibold uppercase tracking-[0.04em] text-[#b24a25]">
                                default
                              </span>
                            )}
                          </span>
                          <span className="mt-0.5 block truncate text-[10px] leading-[1.4] text-[#918879]">
                            {option.provider} · {option.context} context ·{" "}
                            {option.recommended
                              ? "best available"
                              : option.free
                                ? "free"
                                : option.priceLabel ?? option.speed}
                          </span>
                        </span>
                        {selected ? (
                          <Check size={13} className="mt-1 shrink-0 text-[#c24b25]" />
                        ) : (
                          <span className="mt-1 shrink-0 rounded border border-[#e4ded2] px-1 py-[1px] font-mono text-[8px] uppercase text-[#a39a8b] opacity-0 transition group-hover:opacity-100">
                            use
                          </span>
                        )}
                      </button>
                    );
                  })}
                </div>
                <button
                  type="button"
                  onClick={() => {
                    setMenuOpen(false);
                    onOpenModels();
                  }}
                  className="flex w-full items-center justify-between border-t border-line bg-[#faf7f0] px-3 py-2.5 text-[10.5px] font-medium text-[#6e6659] transition hover:bg-[#f5f0e5] hover:text-ink"
                >
                  Browse all {models.length} models
                  <ArrowUpRight size={12} />
                </button>
              </div>
            </>
          )}
        </div>

        <div className="mx-0.5 hidden h-4 w-px bg-line sm:block" />

        <button
          type="button"
          onClick={onToggleTheme}
          aria-label="Toggle color theme"
          title={`Switch to ${theme === "dark" ? "light" : "dark"} theme`}
          className="focus-ring flex h-8 w-8 items-center justify-center rounded-lg border border-transparent text-[#756d60] transition hover:border-line hover:bg-[#fffdf8] hover:text-ink"
        >
          <span className="theme-icon-swap" key={theme}>
            {theme === "dark" ? <Sun size={14} /> : <Moon size={14} />}
          </span>
        </button>
        <button
          type="button"
          onClick={onOpenShare}
          className="focus-ring flex h-8 items-center gap-1.5 rounded-lg border border-transparent px-2 text-[11.5px] font-medium text-[#756d60] transition hover:border-line hover:bg-[#fffdf8] hover:text-ink"
        >
          <Share2 size={14} />
          <span className="hidden sm:inline">Share</span>
        </button>
        <button
          type="button"
          onClick={onOpenSettings}
          aria-label="Open workspace settings"
          className="focus-ring flex h-8 w-8 items-center justify-center rounded-lg border border-transparent text-[#756d60] transition hover:border-line hover:bg-[#fffdf8] hover:text-ink"
        >
          <Settings2 size={15} />
        </button>
      </div>
    </header>
  );
}
