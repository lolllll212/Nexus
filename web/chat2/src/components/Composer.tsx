import {
  useEffect,
  useRef,
  useState,
  type DragEvent,
  type RefObject,
} from "react";
import {
  ArrowUp,
  Boxes,
  Brain,
  ChevronDown,
  CircleDot,
  FileAudio,
  FileCode2,
  FileText,
  Globe2,
  Image as ImageIcon,
  Mic,
  Music2,
  Paperclip,
  Search,
  SlidersHorizontal,
  Sparkles,
  Square,
  SquareTerminal,
  Telescope,
  X,
  Zap,
} from "lucide-react";
import type {
  Attachment,
  Capabilities,
  ComposerMode,
  ModelOption,
} from '../types';
import { COMPOSER_MODES } from '../lib/data';
import type { Effort } from '../lib/replies';
import { cn } from '../utils/cn';

const TOOL_OPTIONS: {
  key: keyof Capabilities;
  label: string;
  description: string;
  icon: typeof Globe2;
}[] = [
  { key: "webSearch", label: "Web search", description: "Live results with citations", icon: Globe2 },
  { key: "codeExecution", label: "Code interpreter", description: "Isolated Python sandbox", icon: SquareTerminal },
  { key: "deepResearch", label: "Deep research", description: "Multi-step source analysis", icon: Telescope },
  { key: "artifacts", label: "Artifacts", description: "Live previews and downloads", icon: Boxes },
  { key: "memory", label: "Cognitive memory", description: "Recall across your workspace", icon: Brain },
  { key: "extendedThinking", label: "Extended thinking", description: "Show the reasoning trace", icon: Sparkles },
];

const MODE_ICONS = {
  research: Telescope,
  image: ImageIcon,
  search: Search,
  music: Music2,
  code: SquareTerminal,
  auto: Sparkles,
} as const;

const BAR_HEIGHTS = [
  10, 20, 32, 18, 28, 40, 24, 14, 30, 44, 34, 20, 12, 26, 38, 46, 28, 18, 34, 22, 14, 30, 42, 24,
  16, 36, 26, 12,
];

function Switch({
  checked,
  onChange,
  label,
}: {
  checked: boolean;
  onChange: () => void;
  label: string;
}) {
  return (
    <button
      type="button"
      role="switch"
      aria-checked={checked}
      aria-label={label}
      onClick={onChange}
      className={cn(
        "relative h-[17px] w-[30px] shrink-0 rounded-full border transition-colors",
        checked
          ? "border-[#d6582e] bg-[#e9663c]"
          : "border-[#d9d2c4] bg-[#e9e3d8] hover:bg-[#e2dbcf]",
      )}
    >
      <span
        className={cn(
          "absolute top-1/2 h-[11px] w-[11px] -translate-y-1/2 rounded-full bg-white shadow-sm transition-all",
          checked ? "left-[16px]" : "left-[2px]",
        )}
      />
    </button>
  );
}

function formatSize(bytes: number) {
  if (bytes < 1024) return `${bytes} B`;
  if (bytes < 1024 * 1024) return `${Math.round(bytes / 1024)} KB`;
  return `${(bytes / (1024 * 1024)).toFixed(1)} MB`;
}

function AttachmentIcon({ attachment }: { attachment: Attachment }) {
  if (attachment.kind === "image") return <ImageIcon size={13} />;
  if (attachment.kind === "audio") return <FileAudio size={13} />;
  if (attachment.kind === "code") return <FileCode2 size={13} />;
  return <FileText size={13} />;
}

interface ComposerProps {
  variant: "hero" | "thread";
  value: string;
  onChange: (value: string) => void;
  onSend: () => void;
  isStreaming: boolean;
  onStop: () => void;
  model: ModelOption;
  mode: ComposerMode;
  onModeChange: (mode: ComposerMode) => void;
  capabilities: Capabilities;
  onToggleCapability: (key: keyof Capabilities) => void;
  effort: Effort;
  onEffortChange: (effort: Effort) => void;
  attachments: Attachment[];
  onAttachFiles: (files: FileList | null) => void;
  onRemoveAttachment: (id: string) => void;
  textareaRef: RefObject<HTMLTextAreaElement | null>;
  onOpenModels: () => void;
}

export function Composer({
  variant,
  value,
  onChange,
  onSend,
  isStreaming,
  onStop,
  model,
  mode,
  onModeChange,
  capabilities,
  onToggleCapability,
  effort,
  onEffortChange,
  attachments,
  onAttachFiles,
  onRemoveAttachment,
  textareaRef,
  onOpenModels,
}: ComposerProps) {
  const [toolsOpen, setToolsOpen] = useState(false);
  const [effortOpen, setEffortOpen] = useState(false);
  const [voiceOpen, setVoiceOpen] = useState(false);
  const [voiceSeconds, setVoiceSeconds] = useState(0);
  const [isDragging, setIsDragging] = useState(false);
  const fileRef = useRef<HTMLInputElement>(null);
  const cardRef = useRef<HTMLDivElement>(null);

  const activeMode = COMPOSER_MODES.find((entry) => entry.id === mode);
  const placeholder = activeMode?.placeholder ?? "Ask Nexus anything…";

  useEffect(() => {
    const textarea = textareaRef.current;
    if (!textarea) return;
    textarea.style.height = "auto";
    textarea.style.height = `${Math.min(textarea.scrollHeight, 190)}px`;
  }, [value, textareaRef]);

  useEffect(() => {
    if (!voiceOpen) return;
    setVoiceSeconds(0);
    const timer = window.setInterval(() => setVoiceSeconds((valueNow) => valueNow + 1), 1000);
    return () => window.clearInterval(timer);
  }, [voiceOpen]);

  const finishVoice = () => {
    const transcript =
      mode === "research"
        ? "Research the latest approaches to agent memory and give me a cited brief."
        : mode === "image"
          ? "Make a warm, editorial launch poster for NIX-7 with coral gradients and orbital geometry."
          : "Help me turn these notes into a clear implementation plan with the trade-offs spelled out.";
    onChange(value.trim() ? `${value.trim()} ${transcript}` : transcript);
    setVoiceOpen(false);
    window.setTimeout(() => textareaRef.current?.focus(), 40);
  };

  const handleKeyDown = (event: React.KeyboardEvent<HTMLTextAreaElement>) => {
    if (event.key === "Enter" && !event.shiftKey && !event.nativeEvent.isComposing) {
      event.preventDefault();
      if (!isStreaming && value.trim()) onSend();
    }
  };

  const handleDrop = (event: DragEvent<HTMLDivElement>) => {
    event.preventDefault();
    setIsDragging(false);
    if (event.dataTransfer.files.length > 0) onAttachFiles(event.dataTransfer.files);
  };

  const isHero = variant === "hero";
  const activeTools = TOOL_OPTIONS.filter((tool) => capabilities[tool.key]).length;

  return (
    <div className="w-full">
      <div className="no-bar -mr-3 mb-2 flex items-center gap-1 overflow-x-auto px-0.5 pb-0.5 pr-3 sm:mr-0 sm:gap-1.5 sm:pr-0">
        <span className="mr-1 hidden shrink-0 font-mono text-[8px] font-semibold uppercase tracking-[0.18em] text-[#a39a8c] sm:block">
          Mode
        </span>
        {COMPOSER_MODES.map((entry) => {
          const Icon = MODE_ICONS[entry.id];
          const selected = mode === entry.id;
          return (
            <button
              key={entry.id}
              type="button"
              onClick={() => onModeChange(selected ? "auto" : entry.id)}
              title={entry.description}
              className={cn(
                "focus-ring flex shrink-0 items-center gap-1.5 rounded-full border px-2.5 py-[5px] text-[10px] font-medium tracking-[-0.005em] transition-all duration-200 sm:px-3 sm:text-[10.5px]",
                selected
                  ? "border-transparent bg-[#e9663c] text-white shadow-[0_4px_12px_-4px_rgba(200,72,36,0.5)]"
                  : "pill-ghost text-[#7b7365]",
              )}
            >
              <Icon size={11.5} strokeWidth={selected ? 2 : 1.8} />
              {entry.short}
              {selected && <X size={10} className="ml-0.5 opacity-60" />}
            </button>
          );
        })}
        <button
          type="button"
          onClick={() => setToolsOpen((open) => !open)}
          className="focus-ring ml-auto hidden shrink-0 items-center gap-1 rounded-full px-1.5 py-[4px] text-[9.5px] text-[#9a9183] transition hover:text-ink sm:flex"
        >
          <SlidersHorizontal size={10.5} />
          {activeTools} active
        </button>
      </div>

      <div
        ref={cardRef}
        onDragOver={(event) => {
          event.preventDefault();
          setIsDragging(true);
        }}
        onDragLeave={(event) => {
          if (!cardRef.current?.contains(event.relatedTarget as Node)) setIsDragging(false);
        }}
        onDrop={handleDrop}
        data-streaming={isStreaming ? "true" : "false"}
        className={cn(
          "soft-card composer-shell relative rounded-[18px] transition-shadow focus-within:shadow-[0_2px_4px_rgba(38,33,22,0.04),0_20px_48px_-22px_rgba(155,67,35,0.28)]",
          isDragging && "border-[#e29573] ring-2 ring-[#e97a4d]/15",
          isStreaming && "composer-streaming",
        )}
      >
        {isDragging && (
          <div className="pointer-events-none absolute inset-0 z-20 flex items-center justify-center rounded-[18px] border-2 border-dashed border-[#e57e51] bg-[#fff7f0]/92">
            <span className="flex items-center gap-2 text-[12px] font-semibold text-[#ad4924]">
              <Paperclip size={14} /> Drop files into Nexus
            </span>
          </div>
        )}

        <div className="relative z-10 px-3 pt-3 sm:px-4">
          {attachments.length > 0 && (
            <div className="mb-2 flex flex-wrap gap-1.5">
              {attachments.map((attachment) => (
                <span
                  key={attachment.id}
                  className="group flex max-w-[210px] items-center gap-2 rounded-lg border border-[#e3dccf] bg-[#f7f3ea] py-1 pl-1 pr-1.5"
                >
                  {attachment.preview ? (
                    <img
                      src={attachment.preview}
                      alt=""
                      className="h-6 w-6 rounded object-cover"
                    />
                  ) : (
                    <span className="flex h-6 w-6 items-center justify-center rounded bg-[#ebe5d9] text-[#7c7365]">
                      <AttachmentIcon attachment={attachment} />
                    </span>
                  )}
                  <span className="min-w-0">
                    <span className="block max-w-[145px] truncate text-[10.5px] font-medium text-[#4d473d]">
                      {attachment.name}
                    </span>
                    <span className="block font-mono text-[8px] text-[#a0978a]">
                      {formatSize(attachment.size)}
                    </span>
                  </span>
                  <button
                    type="button"
                    onClick={() => onRemoveAttachment(attachment.id)}
                    aria-label={`Remove ${attachment.name}`}
                    className="focus-ring ml-auto flex h-4 w-4 items-center justify-center rounded text-[#9a9183] hover:bg-[#e7e0d3] hover:text-ink"
                  >
                    <X size={10} />
                  </button>
                </span>
              ))}
            </div>
          )}

          {voiceOpen ? (
            <div className="flex min-h-[64px] flex-col justify-center py-1">
              <div className="flex items-center gap-2">
                <span className="flex h-[18px] items-center gap-1 rounded-full bg-[#fbe6dd] px-2 font-mono text-[8.5px] font-semibold uppercase tracking-[0.1em] text-[#b84625]">
                  <span className="h-1.5 w-1.5 animate-pulse rounded-full bg-[#e0552c]" />
                  listening
                </span>
                <span className="font-mono text-[10px] text-[#938b7d]">
                  0:{voiceSeconds.toString().padStart(2, "0")}
                </span>
                <span className="ml-auto text-[10px] text-[#a39a8c]">whisper-flow</span>
              </div>
              <div className="mt-3 flex h-8 items-center gap-[3px] overflow-hidden">
                {BAR_HEIGHTS.map((height, index) => (
                  <span
                    key={index}
                    className="voice-bar shrink-0"
                    style={{
                      height: `${height}px`,
                      animationDelay: `${(index % 9) * 0.09}s`,
                      opacity: index > 22 ? 0.4 : 1,
                    }}
                  />
                ))}
                <span className="ml-2 truncate font-mono text-[10.5px] text-[#b0a799]">
                  start speaking…
                </span>
              </div>
              <div className="mt-2 flex items-center gap-2">
                <button
                  type="button"
                  onClick={() => setVoiceOpen(false)}
                  className="rounded-md px-2 py-1 text-[10.5px] font-medium text-[#8e8577] transition hover:bg-[#f1ece1] hover:text-ink"
                >
                  Cancel
                </button>
                <button
                  type="button"
                  onClick={finishVoice}
                  className="flex items-center gap-1.5 rounded-md bg-graphite px-2.5 py-1 text-[10.5px] font-semibold text-white transition hover:bg-[#37332b]"
                >
                  <Square size={9} fill="currentColor" /> Stop & transcribe
                </button>
              </div>
            </div>
          ) : (
            <textarea
              ref={textareaRef}
              value={value}
              onChange={(event) => onChange(event.target.value)}
              onKeyDown={handleKeyDown}
              onPaste={(event) => {
                if (event.clipboardData.files.length > 0) {
                  onAttachFiles(event.clipboardData.files);
                }
              }}
              rows={1}
              placeholder={placeholder}
              aria-label="Message Nexus"
              className={cn(
                "thin-scroll block w-full resize-none border-0 bg-transparent p-0 text-[14px] leading-[1.55] text-ink outline-none placeholder:text-[#a29a8c] sm:text-[14.5px]",
                isHero ? "min-h-[58px]" : "min-h-[38px]",
              )}
              style={{ maxHeight: 190 }}
            />
          )}
        </div>

        <div className="relative z-10 flex items-center justify-between gap-2 px-2.5 pb-2.5 pt-1.5 sm:px-3">
          <div className="flex items-center gap-0.5">
            <input
              ref={fileRef}
              type="file"
              multiple
              className="hidden"
              onChange={(event) => {
                onAttachFiles(event.target.files);
                event.target.value = "";
              }}
            />
            <button
              type="button"
              onClick={() => fileRef.current?.click()}
              aria-label="Attach files"
              title="Attach files"
              className="focus-ring flex h-8 w-8 items-center justify-center rounded-lg text-[#877f71] transition hover:bg-[#f2eee5] hover:text-ink"
            >
              <Paperclip size={15.5} />
            </button>

            <div className="relative">
              <button
                type="button"
                onClick={() => {
                  setToolsOpen((open) => !open);
                  setEffortOpen(false);
                }}
                aria-expanded={toolsOpen}
                className={cn(
                  "focus-ring flex h-8 items-center gap-1.5 rounded-lg px-2 text-[11px] font-medium transition",
                  toolsOpen
                    ? "bg-[#f2ebe0] text-ink"
                    : "text-[#7b7365] hover:bg-[#f2eee5] hover:text-ink",
                )}
              >
                <SlidersHorizontal size={14} />
                <span className="hidden sm:inline">Tools</span>
                <span className="flex h-3.5 min-w-3.5 items-center justify-center rounded-full bg-[#e8e1d5] px-1 font-mono text-[8px] text-[#7e7567]">
                  {activeTools}
                </span>
              </button>

              {toolsOpen && (
                <>
                  <div className="fixed inset-0 z-40" onClick={() => setToolsOpen(false)} />
                  <div className="pop-in absolute bottom-[calc(100%+8px)] left-0 z-50 w-[286px] max-w-[calc(100vw-30px)] overflow-hidden rounded-xl border border-line bg-[#fffdf8] shadow-[0_20px_55px_-18px_rgba(38,33,22,0.4)]">
                    <div className="flex items-center justify-between border-b border-line/80 px-3 py-2.5">
                      <div>
                        <p className="text-[11.5px] font-semibold text-[#3f3a32]">Tools & context</p>
                        <p className="text-[9.5px] text-[#9a9183]">Available to this conversation</p>
                      </div>
                      <span className="flex items-center gap-1 font-mono text-[8px] uppercase tracking-[0.1em] text-[#799083]">
                        <span className="h-1 w-1 rounded-full bg-mint" /> ready
                      </span>
                    </div>
                    <div className="p-1.5">
                      {TOOL_OPTIONS.map((tool) => {
                        const Icon = tool.icon;
                        return (
                          <div
                            key={tool.key}
                            className="flex items-center gap-2.5 rounded-lg px-2 py-[7px] transition hover:bg-[#f8f4ec]"
                          >
                            <span className="flex h-6 w-6 shrink-0 items-center justify-center rounded-md border border-[#e7dfd2] bg-[#f6f1e7] text-[#807666]">
                              <Icon size={12.5} strokeWidth={1.8} />
                            </span>
                            <span className="min-w-0 flex-1">
                              <span className="block text-[11px] font-medium text-[#474138]">
                                {tool.label}
                              </span>
                              <span className="block truncate text-[9.5px] text-[#9a9183]">
                                {tool.description}
                              </span>
                            </span>
                            <Switch
                              checked={capabilities[tool.key]}
                              onChange={() => onToggleCapability(tool.key)}
                              label={tool.label}
                            />
                          </div>
                        );
                      })}
                    </div>
                    <button
                      type="button"
                      onClick={() => {
                        setToolsOpen(false);
                        onOpenModels();
                      }}
                      className="flex w-full items-center justify-between border-t border-line bg-[#faf7f0] px-3 py-2 text-[9.5px] font-medium text-[#877e70] transition hover:text-ink"
                    >
                      Running on {model.name} · {model.context} context
                      <span className="font-mono text-[8.5px]">{model.speed}</span>
                    </button>
                  </div>
                </>
              )}
            </div>

            <span className="mx-0.5 h-4 w-px bg-[#e7e0d3]" />

            <button
              type="button"
              onClick={() => {
                setVoiceOpen((open) => !open);
                setToolsOpen(false);
                setEffortOpen(false);
              }}
              aria-label="Dictate a message"
              title="Dictate a message"
              className={cn(
                "focus-ring flex h-8 w-8 items-center justify-center rounded-lg transition",
                voiceOpen
                  ? "bg-[#fbe6dd] text-[#c24b25]"
                  : "text-[#877f71] hover:bg-[#f2eee5] hover:text-ink",
              )}
            >
              <Mic size={15} />
            </button>
          </div>

          <div className="flex items-center gap-1">
            <div className="relative">
              <button
                type="button"
                onClick={() => {
                  setEffortOpen((open) => !open);
                  setToolsOpen(false);
                }}
                aria-expanded={effortOpen}
                className={cn(
                  "focus-ring hidden h-8 items-center gap-1 rounded-lg px-2 text-[10.5px] font-medium transition sm:flex",
                  effortOpen ? "bg-[#f2ebe0] text-ink" : "text-[#877f71] hover:bg-[#f2eee5] hover:text-ink",
                )}
              >
                {effort === "fast" ? (
                  <Zap size={12} />
                ) : effort === "deep" ? (
                  <Brain size={12.5} />
                ) : (
                  <CircleDot size={12} />
                )}
                <span className="capitalize">{effort}</span>
                <ChevronDown size={10} />
              </button>

              {effortOpen && (
                <>
                  <div className="fixed inset-0 z-40" onClick={() => setEffortOpen(false)} />
                  <div className="pop-in absolute bottom-[calc(100%+8px)] right-0 z-50 w-[234px] rounded-xl border border-line bg-[#fffdf8] p-1.5 shadow-[0_20px_55px_-18px_rgba(38,33,22,0.4)]">
                    <p className="px-2 pb-1.5 pt-1 font-mono text-[8.5px] font-semibold uppercase tracking-[0.12em] text-[#9c9385]">
                      Reasoning effort
                    </p>
                    {[
                      { id: "fast" as Effort, label: "Fast", copy: "Shortest path, lowest latency", icon: Zap },
                      { id: "auto" as Effort, label: "Auto", copy: "Nexus picks per request", icon: CircleDot },
                      { id: "deep" as Effort, label: "Deep", copy: "More verification, slower", icon: Brain },
                    ].map((option) => {
                      const Icon = option.icon;
                      return (
                        <button
                          key={option.id}
                          type="button"
                          onClick={() => {
                            onEffortChange(option.id);
                            setEffortOpen(false);
                          }}
                          className={cn(
                            "flex w-full items-center gap-2.5 rounded-lg px-2 py-2 text-left transition",
                            effort === option.id ? "bg-[#f9ede6]" : "hover:bg-[#f6f1e8]",
                          )}
                        >
                          <Icon size={13} className="text-[#9a6a54]" />
                          <span>
                            <span className="block text-[11px] font-semibold text-[#443e35]">
                              {option.label}
                            </span>
                            <span className="block text-[9.5px] text-[#9a9183]">{option.copy}</span>
                          </span>
                          {effort === option.id && (
                            <span className="ml-auto h-1.5 w-1.5 rounded-full bg-[#d5552c]" />
                          )}
                        </button>
                      );
                    })}
                  </div>
                </>
              )}
            </div>

            <span className="mx-0.5 hidden h-4 w-px bg-[#e7e0d3] sm:block" />

            <button
              type="button"
              onClick={() => {
                if (isStreaming) onStop();
                else onSend();
              }}
              disabled={!isStreaming && !value.trim()}
              aria-label={isStreaming ? "Stop generating" : "Send message"}
              className={cn(
                "focus-ring ml-0.5 flex h-9 w-9 items-center justify-center rounded-[11px] transition-all duration-200",
                isStreaming
                  ? "bg-graphite text-[#fff7f0] hover:bg-[#35322b]"
                  : value.trim()
                    ? "bg-accent text-white shadow-[0_5px_14px_-6px_rgba(212,67,30,0.8)] hover:bg-accent-deep active:scale-95"
                    : "bg-[#ece6da] text-[#b3aa9c]",
              )}
            >
              {isStreaming ? <Square size={11} fill="currentColor" /> : <ArrowUp size={16} strokeWidth={2.2} />}
            </button>
          </div>
        </div>
      </div>

      <div className="mt-2 flex items-center justify-between gap-2 px-1">
        <button
          type="button"
          onClick={onOpenModels}
          className="focus-ring flex min-w-0 items-center gap-1.5 rounded text-[9.5px] text-[#9b9284] transition hover:text-[#5f584d]"
        >
          <span className="h-1 w-1 rounded-full bg-mint" />
          <span className="truncate">{model.name}</span>
          <span className="hidden sm:inline">· {model.context} context</span>
        </button>
        <span className="hidden shrink-0 font-mono text-[9px] text-[#a79e90] sm:block">
          {isHero ? "⏎ to send · ⇧⏎ for a new line" : "Nexus can make mistakes. Verify what matters."}
        </span>
      </div>
    </div>
  );
}
