import { useEffect, useRef, useState } from "react";
import {
  ArrowUpRight,
  BrainCircuit,
  Check,
  ChevronDown,
  Copy,
  Download,
  Expand,
  FileAudio,
  FileCode2,
  FileText,
  Globe2,
  Image as ImageIcon,
  Loader2,
  Music2,
  PanelRight,
  Pause,
  Pencil,
  Play,
  RotateCcw,
  Search,
  Sparkles,
  SquareTerminal,
  ThumbsDown,
  ThumbsUp,
  Volume2,
  X,
} from "lucide-react";
import type { Artifact, Attachment, Message, ToolCall, ToolKind } from '../types';
import { cn } from '../utils/cn';
import { Markdown } from "./Markdown";
import { NexusMark } from "./Brand";

const TOOL_META: Record<ToolKind, { icon: typeof Globe2; tint: string }> = {
  search: { icon: Search, tint: "text-[#8a6a28] bg-[#f7efdf] border-[#eadfc9]" },
  code: { icon: SquareTerminal, tint: "text-[#4f7466] bg-[#ebf3ee] border-[#d8e6de]" },
  research: { icon: Globe2, tint: "text-[#6a58a7] bg-[#f0ebfa] border-[#e1d8f2]" },
  image: { icon: ImageIcon, tint: "text-[#ad552f] bg-[#fbece4] border-[#f0d8cb]" },
  music: { icon: Music2, tint: "text-[#6a58a7] bg-[#f0ebfa] border-[#e1d8f2]" },
  memory: { icon: BrainCircuit, tint: "text-[#8a5a46] bg-[#f8eee8] border-[#ecdcd2]" },
  file: { icon: FileText, tint: "text-[#726b5d] bg-[#f2eee5] border-[#e5ded1]" },
};

function attachmentIcon(attachment: Attachment) {
  if (attachment.kind === "image") return ImageIcon;
  if (attachment.kind === "audio") return FileAudio;
  if (attachment.kind === "code") return FileCode2;
  return FileText;
}

const STEP_TONES = [
  { dot: "bg-[#e56c3f]", chip: "border-[#f0d6c7] bg-[#fbece3] text-[#b74d27]", bar: "from-[#f2a582] to-[#e05a2c]" },
  { dot: "bg-[#8168d8]", chip: "border-[#e0d8f3] bg-[#f1ecfa] text-[#6a55b8]", bar: "from-[#b6a7ec] to-[#8168d8]" },
  { dot: "bg-[#3b9878]", chip: "border-[#d3e7de] bg-[#ecf5f0] text-[#2f7a60]", bar: "from-[#92cdb6] to-[#3b9878]" },
  { dot: "bg-[#d9a23e]", chip: "border-[#efe1c4] bg-[#fbf3e2] text-[#a7771c]", bar: "from-[#eccb8f] to-[#d9a23e]" },
];

function ThinkingDots() {
  return (
    <span className="flex items-center gap-[3px]">
      {[0, 1, 2].map((index) => (
        <span
          key={index}
          className="think-dot h-[3px] w-[3px] rounded-full bg-[#b98d74]"
          style={{ animationDelay: `${index * 160}ms` }}
        />
      ))}
    </span>
  );
}

function ThinkingTrace({ message }: { message: Message }) {
  const busy = message.status === "thinking" || message.status === "streaming";
  const isComposing = message.status === "streaming";
  const steps = message.thinking ?? [];
  const [open, setOpen] = useState(busy);
  const [revealed, setRevealed] = useState(steps.length);
  const [elapsed, setElapsed] = useState(0);
  const [finalElapsed, setFinalElapsed] = useState<number | null>(null);
  const startedAt = useRef(Date.now());

  useEffect(() => {
    if (!busy) {
      setOpen(false);
      setRevealed(steps.length);
      setFinalElapsed((current) => current ?? Math.max(700, Date.now() - startedAt.current));
      return;
    }
    startedAt.current = Date.now();
    setRevealed(1);
    setFinalElapsed(null);
    const tick = window.setInterval(() => setElapsed(Date.now() - startedAt.current), 100);
    const reveal = window.setInterval(
      () => setRevealed((current) => Math.min(current + 1, steps.length)),
      520,
    );
    return () => {
      window.clearInterval(tick);
      window.clearInterval(reveal);
    };
  }, [busy, steps.length]);

  if (steps.length === 0) return null;

  const seconds = busy
    ? elapsed / 1000
    : finalElapsed
      ? finalElapsed / 1000
      : message.latency
        ? Number.parseFloat(message.latency)
        : 1.4;
  const shownSteps = busy ? steps.slice(0, Math.max(1, revealed)) : steps;

  return (
    <div className={cn("think-card mb-2.5 overflow-hidden rounded-xl", busy && "think-card-busy")}>
      <button
        type="button"
        onClick={() => setOpen((value) => !value)}
        className="focus-ring relative flex w-full items-center gap-2.5 px-2.5 py-2 text-left transition hover:bg-[#f7f2e8]"
        aria-expanded={open}
        aria-label={busy ? "Nexus reasoning in progress" : "Show reasoning trace"}
      >
        <span className="think-icon relative flex h-6 w-6 shrink-0 items-center justify-center rounded-full border border-[#eed9c9] bg-[#fdf0e6] text-[#c25c33]">
          {busy ? (
            <>
              <span className="think-pulse absolute inset-0 rounded-full" />
              <span className="think-orbit">
                <Sparkles size={11} />
              </span>
            </>
          ) : (
            <Check size={11} strokeWidth={2.6} className="text-[#3f8467]" />
          )}
        </span>
        <span className="flex min-w-0 flex-1 items-center gap-1.5">
          <span className={cn("text-[10.5px] font-semibold", busy ? "think-label" : "text-[#6e6558]")}>
            {busy
              ? isComposing
                ? "Composing the answer"
                : "Nexus is thinking"
              : `Thought for ${seconds.toFixed(1)}s`}
          </span>
          {busy && <ThinkingDots />}
          <span className="font-mono text-[8.5px] uppercase tracking-[0.08em] text-[#a49a8b]">
            {busy ? `${seconds.toFixed(1)}s · ${shownSteps.length}/${steps.length}` : `${steps.length} steps`}
          </span>
        </span>
        <ChevronDown
          size={12}
          className={cn("shrink-0 text-[#a09789] transition", open && "rotate-180")}
        />
        {busy && <span className="think-topline absolute inset-x-0 top-0 h-[2px]" />}
      </button>

      {open && (
        <div className="border-t border-[#ece5d9] px-3 py-2.5">
          {busy && (
            <div className="think-scan mb-2.5 h-[2px] w-full overflow-hidden rounded-full bg-[#efe7da]">
              <span className="think-scan-fill block h-full w-1/3 rounded-full bg-gradient-to-r from-transparent via-[#e3865b] to-transparent" />
            </div>
          )}
          <ol className="space-y-2">
            {shownSteps.map((step, index) => {
              const tone = STEP_TONES[index % STEP_TONES.length];
              return (
                <li key={`${index}-${step.slice(0, 12)}`} className="think-step flex items-start gap-2.5">
                  <span
                    className={cn(
                      "mt-[1px] flex h-[17px] w-[17px] shrink-0 items-center justify-center rounded-full border font-mono text-[7.5px] font-semibold",
                      tone.chip,
                    )}
                  >
                    {String(index + 1).padStart(2, "0")}
                  </span>
                  <span className="text-[10.5px] leading-[1.6] text-[#837a6c]">{step}</span>
                  {!busy && <Check size={9} className="ml-auto mt-[4px] shrink-0 text-[#7fa08d]" />}
                  {busy && index === shownSteps.length - 1 && (
                    <span
                      className={cn(
                        "ml-auto mt-[5px] h-1.5 w-1.5 shrink-0 rounded-full",
                        tone.dot,
                      )}
                    >
                      <span className="block h-full w-full animate-ping rounded-full bg-current opacity-40" />
                    </span>
                  )}
                </li>
              );
            })}
            {busy && revealed < steps.length && (
              <li className="think-step flex items-start gap-2.5 opacity-60">
                <span className="mt-[1px] h-[17px] w-[17px] shrink-0 rounded-full border border-dashed border-[#ded3c3]" />
                <span className="shimmer-line mt-[5px] h-2 w-[62%] rounded-full bg-[#ece4d7]" />
              </li>
            )}
          </ol>
          {busy && (
            <div className="mt-2.5 flex items-center gap-1.5 border-t border-[#f0e9dd] pt-2 font-mono text-[8px] uppercase tracking-[0.09em] text-[#a89e8f]">
              <Loader2 size={9} className="animate-spin text-[#c07850]" />
              {isComposing ? "streaming tokens to the canvas" : "reading workspace context"}
              <span className="ml-auto flex gap-1">
                {[0, 1, 2].map((index) => (
                  <span
                    key={index}
                    className="think-dot h-[3px] w-[3px] rounded-full bg-[#c4a995]"
                    style={{ animationDelay: `${index * 160}ms` }}
                  />
                ))}
              </span>
            </div>
          )}
        </div>
      )}
    </div>
  );
}

function ToolActivity({ tools }: { tools: ToolCall[] }) {
  if (tools.length === 0) return null;
  return (
    <div className="mb-3 overflow-hidden rounded-xl border border-[#e5ded1] bg-[#fdfbf6]">
      <div className="flex items-center justify-between border-b border-[#ece5d8] px-2.5 py-1.5">
        <span className="font-mono text-[8px] font-semibold uppercase tracking-[0.13em] text-[#9b9284]">
          Tool activity
        </span>
        <span className="font-mono text-[8px] text-[#a69d8f]">
          {tools.length} {tools.length === 1 ? "call" : "calls"}
        </span>
      </div>
      <div className="divide-y divide-[#f0eadf]">
        {tools.map((tool) => {
          const meta = TOOL_META[tool.kind];
          const Icon = meta.icon;
          return (
            <div key={tool.id} className="flex items-center gap-2 px-2.5 py-[7px]">
              <span
                className={cn(
                  "flex h-[22px] w-[22px] shrink-0 items-center justify-center rounded-md border",
                  meta.tint,
                )}
              >
                <Icon size={11.5} strokeWidth={1.8} />
              </span>
              <div className="min-w-0 flex-1">
                <p className="truncate text-[10.5px] font-medium leading-tight text-[#544d43]">
                  {tool.label}
                </p>
                <p className="truncate text-[9px] leading-tight text-[#a0988a]">{tool.detail}</p>
                {tool.result !== undefined && tool.result !== null && (
                  <p className="truncate text-[8.5px] leading-tight text-[#3f8467] font-mono">
                    {typeof tool.result === "string"
                      ? tool.result.slice(0, 200)
                      : JSON.stringify(tool.result).slice(0, 200)}
                  </p>
                )}
              </div>
              {tool.duration && (
                <span className="shrink-0 font-mono text-[8.5px] text-[#ada496]">
                  {tool.duration}
                </span>
              )}
              <span className="ml-0.5 flex h-3.5 w-3.5 shrink-0 items-center justify-center rounded-full bg-[#e9f2ec] text-[#3f8467]">
                <Check size={8.5} strokeWidth={2.5} />
              </span>
            </div>
          );
        })}
      </div>
    </div>
  );
}

const POSTER_PALETTES = [
  {
    bg: "#f1e1cf",
    ink: "#351f17",
    accent: "#d95428",
    soft: "#f0a97a",
    line: "rgba(53,31,23,0.24)",
    css: "from-[#f6e7d6] via-[#efd6bd] to-[#e8b797]",
  },
  {
    bg: "#211f2f",
    ink: "#fbf4e8",
    accent: "#ab92ff",
    soft: "#6352a8",
    line: "rgba(255,255,255,0.24)",
    css: "from-[#2a273c] via-[#28243b] to-[#443972]",
  },
  {
    bg: "#0f312a",
    ink: "#f4f0dd",
    accent: "#edc95f",
    soft: "#257b68",
    line: "rgba(244,240,221,0.24)",
    css: "from-[#12362e] via-[#17453b] to-[#286a59]",
  },
  {
    bg: "#26231d",
    ink: "#f6eedf",
    accent: "#f0794d",
    soft: "#6e6250",
    line: "rgba(255,255,255,0.18)",
    css: "from-[#2e2a23] via-[#373127] to-[#5c4938]",
  },
];

export function PosterVisual({
  artifact,
  large = false,
}: {
  artifact: Artifact;
  large?: boolean;
}) {
  const palette = POSTER_PALETTES[(artifact.palette ?? 0) % POSTER_PALETTES.length];
  return (
    <div
      className="relative flex h-full w-full flex-col justify-between overflow-hidden p-[5%]"
      style={{ background: palette.bg, color: palette.ink }}
    >
      <div
        className="pointer-events-none absolute -right-[18%] top-[-34%] h-[105%] w-[76%] rounded-full opacity-90 blur-[1px]"
        style={{
          background: `radial-gradient(circle at 36% 40%, ${palette.soft} 0%, ${palette.accent} 44%, transparent 71%)`,
        }}
      />
      <div
        className="pointer-events-none absolute -bottom-[34%] -left-[12%] h-[74%] w-[58%] rounded-full opacity-30"
        style={{
          background: `radial-gradient(circle, ${palette.accent} 0%, transparent 68%)`,
        }}
      />
      <div
        className="pointer-events-none absolute right-[11%] top-[14%] h-[47%] w-[47%] rounded-full border"
        style={{ borderColor: palette.line }}
      />
      <div
        className="pointer-events-none absolute right-[3%] top-[5%] h-[65%] w-[65%] rounded-full border border-dashed"
        style={{ borderColor: palette.line }}
      />

      <div className="relative z-10 flex items-start justify-between">
        <div>
          <p className="font-mono text-[max(5px,0.55vw)] uppercase tracking-[0.2em] opacity-65">
            Nexus visual lab
          </p>
          <p className="mt-[2px] font-mono text-[max(4px,0.42vw)] uppercase tracking-[0.14em] opacity-45">
            Study 01 / Signal from the quiet
          </p>
        </div>
        <span
          className="flex h-[max(14px,1.65vw)] w-[max(14px,1.65vw)] items-center justify-center rounded-full text-[max(6px,0.62vw)] font-bold"
          style={{ background: palette.accent, color: palette.bg }}
        >
          N
        </span>
      </div>

      <div className="relative z-10">
        <p
          className={cn(
            "font-display font-extrabold leading-[0.87] tracking-[-0.055em]",
            large ? "text-[76px]" : "text-[clamp(27px,4.6vw,52px)]",
          )}
        >
          SIGNAL
          <br />
          FROM THE
          <br />
          <span style={{ color: palette.accent }}>QUIET.</span>
        </p>
        <div className="mt-[4%] flex items-end justify-between gap-2">
          <p className="max-w-[64%] font-mono text-[max(5px,0.48vw)] uppercase leading-[1.6] tracking-[0.12em] opacity-70">
            A warm intelligence
            <br />
            for the work that compounds.
          </p>
          <p className="font-mono text-[max(7px,0.85vw)] font-semibold tracking-[0.1em] opacity-90">
            NIX—07
          </p>
        </div>
      </div>

      <div
        className="relative z-10 mt-[3%] flex items-center justify-between border-t pt-[2.5%] font-mono text-[max(4px,0.4vw)] uppercase tracking-[0.16em] opacity-55"
        style={{ borderColor: palette.line }}
      >
        <span>Generative direction</span>
        <span>1200 × 860</span>
        <span>Nexus / 2026</span>
      </div>
    </div>
  );
}

export function downloadPoster(artifact: Artifact) {
  const palette = POSTER_PALETTES[(artifact.palette ?? 0) % POSTER_PALETTES.length];
  const svg = `<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 1200 860">
    <rect width="1200" height="860" fill="${palette.bg}"/>
    <circle cx="940" cy="200" r="390" fill="${palette.soft}" opacity="0.9"/>
    <circle cx="950" cy="210" r="280" fill="${palette.accent}" opacity="0.82"/>
    <circle cx="820" cy="220" r="300" fill="none" stroke="${palette.line}" stroke-width="2"/>
    <circle cx="900" cy="140" r="260" fill="none" stroke="${palette.line}" stroke-width="1.5" stroke-dasharray="8 12"/>
    <text x="72" y="92" font-family="monospace" font-size="17" letter-spacing="5" fill="${palette.ink}" opacity="0.65">NEXUS VISUAL LAB</text>
    <text x="72" y="122" font-family="monospace" font-size="13" letter-spacing="4" fill="${palette.ink}" opacity="0.42">STUDY 01 / SIGNAL FROM THE QUIET</text>
    <text x="66" y="470" font-family="Arial, sans-serif" font-size="156" font-weight="800" letter-spacing="-8" fill="${palette.ink}">SIGNAL</text>
    <text x="66" y="620" font-family="Arial, sans-serif" font-size="156" font-weight="800" letter-spacing="-8" fill="${palette.ink}">FROM THE</text>
    <text x="66" y="770" font-family="Arial, sans-serif" font-size="156" font-weight="800" letter-spacing="-8" fill="${palette.accent}">QUIET.</text>
    <text x="72" y="818" font-family="monospace" font-size="15" letter-spacing="3" fill="${palette.ink}" opacity="0.6">A WARM INTELLIGENCE FOR THE WORK THAT COMPOUNDS.</text>
    <line x1="72" y1="832" x2="1128" y2="832" stroke="${palette.line}"/>
  </svg>`;
  const blob = new Blob([svg], { type: "image/svg+xml" });
  const url = URL.createObjectURL(blob);
  const link = document.createElement("a");
  link.href = url;
  link.download = "nexus-nix-07-poster.svg";
  link.click();
  URL.revokeObjectURL(url);
}

function ImageArtifact({
  artifact,
  onOpenArtifact,
}: {
  artifact: Artifact;
  onOpenArtifact?: (artifact: Artifact) => void;
}) {
  const [expanded, setExpanded] = useState(false);
  return (
    <>
      <div className="my-4 overflow-hidden rounded-2xl border border-[#dfd8ca] bg-[#fffdf8] shadow-[0_12px_30px_-20px_rgba(45,35,22,0.45)]">
        <div className="flex items-center justify-between border-b border-[#eae3d6] px-3 py-2">
          <div className="flex min-w-0 items-center gap-2">
            <span className="flex h-5 w-5 shrink-0 items-center justify-center rounded-md border border-[#f0d6c7] bg-[#fbece3] text-[#bd522b]">
              <ImageIcon size={11} />
            </span>
            <p className="truncate text-[10.5px] font-medium text-[#5e564a]">
              {artifact.title}
            </p>
            <span className="hidden shrink-0 rounded bg-[#f2ede2] px-1 py-[1px] font-mono text-[8px] text-[#9a9182] sm:block">
              generated
            </span>
          </div>
          <div className="flex shrink-0 items-center gap-0.5">
            {onOpenArtifact && (
              <button
                type="button"
                onClick={() => onOpenArtifact(artifact)}
                title="Open in canvas"
                className="focus-ring flex h-6 items-center gap-1 rounded border border-[#e6dccd] bg-[#fffdf8] px-1.5 text-[8.5px] font-semibold uppercase tracking-[0.04em] text-[#a06a4c] transition hover:border-[#dcbfa8] hover:text-[#a24624]"
              >
                <PanelRight size={10} /> canvas
              </button>
            )}
            <button
              type="button"
              onClick={() => setExpanded(true)}
              aria-label="Expand image"
              className="focus-ring flex h-6 w-6 items-center justify-center rounded text-[#8f8678] transition hover:bg-[#f3eee3] hover:text-ink"
            >
              <Expand size={12} />
            </button>
            <button
              type="button"
              onClick={() => downloadPoster(artifact)}
              aria-label="Download poster as SVG"
              className="focus-ring flex h-6 w-6 items-center justify-center rounded text-[#8f8678] transition hover:bg-[#f3eee3] hover:text-ink"
            >
              <Download size={12} />
            </button>
          </div>
        </div>
        <div className="p-2">
          <div className="aspect-[1200/860] overflow-hidden rounded-lg">
            <PosterVisual artifact={artifact} />
          </div>
        </div>
      </div>
      {expanded && (
        <div
          className="fixed inset-0 z-[100] flex items-center justify-center bg-[#17140f]/75 p-4 backdrop-blur-sm sm:p-10"
          onClick={() => setExpanded(false)}
        >
          <div
            className="relative w-full max-w-[1000px] overflow-hidden rounded-2xl shadow-2xl"
            onClick={(event) => event.stopPropagation()}
          >
            <div className="aspect-[1200/860]">
              <PosterVisual artifact={artifact} large />
            </div>
            <button
              type="button"
              onClick={() => setExpanded(false)}
              aria-label="Close image"
              className="absolute right-3 top-3 flex h-8 w-8 items-center justify-center rounded-full bg-black/25 text-white backdrop-blur transition hover:bg-black/40"
            >
              <X size={15} />
            </button>
          </div>
        </div>
      )}
    </>
  );
}

const WAVE = Array.from({ length: 54 }, (_, index) => 8 + ((index * 37) % 29));

export function AudioArtifact({
  artifact,
  onOpenArtifact,
}: {
  artifact: Artifact;
  onOpenArtifact?: (artifact: Artifact) => void;
}) {
  const [playing, setPlaying] = useState(false);
  const [progress, setProgress] = useState(0);
  const contextRef = useRef<AudioContext | null>(null);
  const timerRef = useRef<number | null>(null);

  useEffect(
    () => () => {
      if (timerRef.current) window.clearInterval(timerRef.current);
      void contextRef.current?.close().catch(() => undefined);
    },
    [],
  );

  const stopAudio = () => {
    if (timerRef.current) window.clearInterval(timerRef.current);
    void contextRef.current?.close().catch(() => undefined);
    contextRef.current = null;
    setPlaying(false);
    setProgress(0);
  };

  const toggle = () => {
    if (playing) {
      stopAudio();
      return;
    }
    setPlaying(true);
    setProgress(0);
    let start = Date.now();
    try {
      const Ctx =
        window.AudioContext ??
        (window as unknown as { webkitAudioContext?: typeof AudioContext }).webkitAudioContext;
      if (!Ctx) throw new Error("Audio unavailable");
      const context = new Ctx();
      contextRef.current = context;
      const master = context.createGain();
      master.gain.value = 0.075;
      master.connect(context.destination);
      const melody = [293.66, 349.23, 440, 523.25, 440, 349.23, 392, 293.66, 261.63, 329.63, 392, 523.25, 493.88, 392, 329.63, 261.63];
      melody.concat(melody).forEach((frequency, index) => {
        const oscillator = context.createOscillator();
        const gain = context.createGain();
        oscillator.type = index % 4 === 0 ? "triangle" : "sine";
        oscillator.frequency.value = frequency;
        const at = context.currentTime + index * 0.23;
        gain.gain.setValueAtTime(0.0001, at);
        gain.gain.linearRampToValueAtTime(0.62, at + 0.025);
        gain.gain.exponentialRampToValueAtTime(0.0001, at + 0.27);
        oscillator.connect(gain);
        gain.connect(master);
        oscillator.start(at);
        oscillator.stop(at + 0.3);
      });
      const bass = context.createOscillator();
      const bassGain = context.createGain();
      bass.type = "triangle";
      bass.frequency.value = 73.42;
      bassGain.gain.value = 0.23;
      bass.connect(bassGain);
      bassGain.connect(master);
      bass.start();
      bass.stop(context.currentTime + 7.6);
      start = Date.now();
    } catch {
      // Visual playback still works when audio is unavailable.
    }
    timerRef.current = window.setInterval(() => {
      const next = Math.min((Date.now() - start) / 8000, 1);
      setProgress(next);
      if (next >= 1) stopAudio();
    }, 100);
  };

  return (
    <div className="my-4 overflow-hidden rounded-2xl border border-[#e0d8ca] bg-gradient-to-br from-[#252231] via-[#2c283a] to-[#3c3350] p-3.5 text-[#f4eddf] shadow-[0_16px_36px_-22px_rgba(33,27,45,0.65)]">
      <div className="flex items-center gap-3">
        <button
          type="button"
          onClick={toggle}
          aria-label={playing ? "Pause generated audio" : "Play generated audio"}
          className="focus-ring flex h-10 w-10 shrink-0 items-center justify-center rounded-full bg-[#f3e8d7] text-[#302638] shadow-[0_6px_18px_-8px_rgba(0,0,0,0.6)] transition hover:scale-[1.04] hover:bg-white"
        >
          {playing ? <Pause size={15} fill="currentColor" /> : <Play size={15} fill="currentColor" className="ml-0.5" />}
        </button>
        <div className="min-w-0 flex-1">
          <div className="flex items-center gap-2">
            <p className="truncate font-display text-[12.5px] font-bold tracking-[-0.01em]">
              {artifact.title}
            </p>
            <span className="hidden rounded border border-white/15 bg-white/[0.07] px-1.5 py-[1px] font-mono text-[7px] uppercase tracking-[0.1em] text-[#cfc1e9] sm:block">
              generated stem
            </span>
          </div>
          <p className="mt-0.5 font-mono text-[8px] uppercase tracking-[0.1em] text-[#b9abc9]">
            {artifact.subtitle ?? "Nexus audio"} · D minor · 84 bpm
          </p>
          <div className="mt-2 flex h-7 items-end gap-[2px] overflow-hidden">
            {WAVE.map((height, index) => {
              const active = index / WAVE.length <= progress;
              return (
                <span
                  key={index}
                  className="shrink-0 rounded-sm transition-colors duration-150"
                  style={{
                    height: `${height}px`,
                    width: `${Math.max(2, 100 / WAVE.length - 1)}%`,
                    background: active ? "#e5a681" : "rgba(244,237,223,0.24)",
                  }}
                />
              );
            })}
          </div>
        </div>
        <span className="hidden shrink-0 font-mono text-[9px] text-[#d2c7c0] sm:block">
          {artifact.duration ?? "0:08"}
        </span>
      </div>
      <div className="mt-2.5 flex items-center justify-between border-t border-white/10 pt-2 font-mono text-[7.5px] uppercase tracking-[0.12em] text-[#a99dba]">
        <span className="flex items-center gap-1">
          <Volume2 size={9} /> 44.1 kHz · 16-bit
        </span>
        {onOpenArtifact ? (
          <button
            type="button"
            onClick={() => onOpenArtifact(artifact)}
            className="flex items-center gap-1 rounded border border-white/15 px-1.5 py-[2px] text-[7.5px] uppercase tracking-[0.1em] text-[#e2d5c6] transition hover:border-white/30 hover:text-white"
          >
            <PanelRight size={8} /> canvas
          </button>
        ) : (
          <span>synthesized locally</span>
        )}
      </div>
    </div>
  );
}

function CodeArtifact({
  artifact,
  onOpenArtifact,
}: {
  artifact: Artifact;
  onOpenArtifact?: (artifact: Artifact) => void;
}) {
  const [copied, setCopied] = useState(false);
  const copy = async () => {
    try {
      await navigator.clipboard.writeText(artifact.code ?? "");
      setCopied(true);
      window.setTimeout(() => setCopied(false), 1500);
    } catch {
      setCopied(false);
    }
  };
  return (
    <div className="my-3 flex items-center gap-2.5 rounded-xl border border-[#e4ddd0] bg-[#fdfbf6] p-2.5">
      <span className="flex h-8 w-8 shrink-0 items-center justify-center rounded-lg border border-[#dbe7e0] bg-[#edf4ef] text-[#4b7b66]">
        <FileCode2 size={15} />
      </span>
      <div className="min-w-0 flex-1">
        <p className="truncate text-[11px] font-semibold text-[#4c463c]">{artifact.title}</p>
        <p className="truncate font-mono text-[8.5px] uppercase tracking-[0.06em] text-[#a1988a]">
          {artifact.subtitle ?? "Generated file"}
        </p>
      </div>
      {onOpenArtifact && (
        <button
          type="button"
          onClick={() => onOpenArtifact(artifact)}
          className="focus-ring flex items-center gap-1 rounded-md border border-[#e4ddd0] bg-white/60 px-2 py-1 text-[9.5px] font-medium text-[#a06a4c] transition hover:border-[#d6cbbb] hover:text-[#a24624]"
        >
          <PanelRight size={10} /> Canvas
        </button>
      )}
      <button
        type="button"
        onClick={copy}
        className="focus-ring flex items-center gap-1 rounded-md border border-[#e4ddd0] bg-white/60 px-2 py-1 text-[9.5px] font-medium text-[#746b5e] transition hover:border-[#d6cbbb] hover:text-ink"
      >
        {copied ? <Check size={10} /> : <Copy size={10} />}
        {copied ? "Copied" : "Copy"}
      </button>
    </div>
  );
}

function ArtifactView({
  artifact,
  onOpenArtifact,
}: {
  artifact: Artifact;
  onOpenArtifact?: (artifact: Artifact) => void;
}) {
  if (artifact.type === "image") {
    return <ImageArtifact artifact={artifact} onOpenArtifact={onOpenArtifact} />;
  }
  if (artifact.type === "audio") {
    return <AudioArtifact artifact={artifact} onOpenArtifact={onOpenArtifact} />;
  }
  return <CodeArtifact artifact={artifact} onOpenArtifact={onOpenArtifact} />;
}

const TOPIC_LEXICON: { label: string; pattern: RegExp; tone: string }[] = [
  { label: "Retrieval", pattern: /\b(rag|retrieval|rerank\w*)\b/i, tone: "border-[#f2d6c6] bg-[#fceee5] text-[#b04a26]" },
  { label: "Vector search", pattern: /\b(vector search|embedding|qdrant|pgvector|nearest neighbour)\b/i, tone: "border-[#e0d8f3] bg-[#f2edfa] text-[#6550b3]" },
  { label: "Evaluation", pattern: /\b(eval\w*|benchmark\w*|recall@|p95|latency)\b/i, tone: "border-[#d1e7dd] bg-[#ecf5f0] text-[#2f7c60]" },
  { label: "Architecture", pattern: /\b(architecture|adapter|port|boundary|hexagonal|refactor)\b/i, tone: "border-[#efe0c3] bg-[#fbf3e3] text-[#a2741b]" },
  { label: "Inference", pattern: /\b(inference|gpu|lpu|tok(en)?s?( per second)?|throughput|provider)\b/i, tone: "border-[#e3d9ef] bg-[#f5effa] text-[#7453a4]" },
  { label: "Nexus", pattern: /\b(nexus|cortex|subcortex|nix-?7)\b/i, tone: "border-[#f0d2c1] bg-[#fbe9df] text-[#aa4521]" },
  { label: "Python", pattern: /\b(python|fastapi|asyncio|code|implementation|api)\b/i, tone: "border-[#d5e2e8] bg-[#eef4f6] text-[#3c6c7d]" },
  { label: "Memory", pattern: /\b(memory|synapse|knowledge graph|recall|context)\b/i, tone: "border-[#e7ddcb] bg-[#f9f3e5] text-[#8d6f32]" },
  { label: "Product", pattern: /\b(users?|product|launch|experience|brand|narrative)\b/i, tone: "border-[#f1d8cd] bg-[#fbeee6] text-[#b05a35]" },
];

function extractTopics(content: string) {
  return TOPIC_LEXICON.filter((topic) => topic.pattern.test(content)).slice(0, 4);
}

function stripMarkdown(text: string) {
  return text
    .replace(/```[\s\S]*?```/g, " code block. ")
    .replace(/[#>*_`|]/g, "")
    .replace(/\[(.*?)\]\(.*?\)/g, "$1")
    .replace(/\s+/g, " ")
    .trim();
}

interface ChatMessageProps {
  message: Message;
  isLast: boolean;
  canRegenerate: boolean;
  onRegenerate: () => void;
  onFollowUp: (prompt: string) => void;
  onOpenArtifact?: (artifact: Artifact) => void;
  onEditMessage?: (id: string) => void;
  highlighted?: boolean;
}

export function ChatMessage({
  message,
  isLast,
  canRegenerate,
  onRegenerate,
  onFollowUp,
  onOpenArtifact,
  onEditMessage,
  highlighted = false,
}: ChatMessageProps) {
  const [copied, setCopied] = useState(false);
  const [feedback, setFeedback] = useState<"up" | "down" | null>(null);
  const [speaking, setSpeaking] = useState(false);

  useEffect(
    () => () => {
      if (speaking) window.speechSynthesis?.cancel();
    },
    [speaking],
  );

  const copyMessage = async () => {
    try {
      await navigator.clipboard.writeText(message.content);
      setCopied(true);
      window.setTimeout(() => setCopied(false), 1500);
    } catch {
      setCopied(false);
    }
  };

  const speak = () => {
    if (!("speechSynthesis" in window)) return;
    if (speaking) {
      window.speechSynthesis.cancel();
      setSpeaking(false);
      return;
    }
    const utterance = new SpeechSynthesisUtterance(stripMarkdown(message.content));
    utterance.rate = 1.04;
    utterance.pitch = 0.98;
    utterance.onend = () => setSpeaking(false);
    utterance.onerror = () => setSpeaking(false);
    setSpeaking(true);
    window.speechSynthesis.speak(utterance);
  };

  if (message.role === "user") {
    return (
      <div
        data-mid={message.id}
        className={cn(
          "group/user rise-in flex flex-col items-end",
          highlighted && "search-hit rounded-xl",
        )}
      >
        {message.attachments && message.attachments.length > 0 && (
          <div className="mb-2 flex max-w-[85%] flex-wrap justify-end gap-1.5">
            {message.attachments.map((attachment) => {
              const Icon = attachmentIcon(attachment);
              return (
                <span
                  key={attachment.id}
                  className="flex items-center gap-1.5 rounded-lg border border-[#ded7ca] bg-[#fffdf8] px-2 py-1.5 text-[10px] text-[#6c6457]"
                >
                  {attachment.preview ? (
                    <img src={attachment.preview} alt="" className="h-5 w-5 rounded object-cover" />
                  ) : (
                    <Icon size={12} className="text-[#988f81]" />
                  )}
                  <span className="max-w-[150px] truncate">{attachment.name}</span>
                </span>
              );
            })}
          </div>
        )}
        <div className="max-w-[86%] rounded-2xl rounded-tr-[5px] border border-[#e0d8c9] bg-[#eae4d8] px-3.5 py-2.5 text-[13.5px] leading-[1.6] text-[#2d2a23] shadow-[0_1px_2px_rgba(38,33,22,0.03)] sm:max-w-[78%] sm:text-[14px]">
          <p className="whitespace-pre-wrap">{message.content}</p>
        </div>
        <div className="mr-1 mt-1 flex items-center gap-1.5">
          {onEditMessage && (
            <button
              type="button"
              onClick={() => onEditMessage(message.id)}
              aria-label="Edit and resend this message"
              className="focus-ring flex items-center gap-1 rounded px-1 py-[1px] font-mono text-[8.5px] text-[#a89f91] opacity-0 transition hover:bg-[#eae4d8] hover:text-[#544d42] group-hover/user:opacity-100 focus:opacity-100"
            >
              <Pencil size={9} /> edit
            </button>
          )}
          <span className="font-mono text-[8.5px] text-[#a89f91]">{message.createdAt}</span>
        </div>
      </div>
    );
  }

  const busy = message.status === "thinking" || message.status === "streaming";
  const modelLabel = message.model ?? "Nexus Core";
  const providerLabel = message.provider ?? "Nexus";

  return (
    <div className="rise-in group/message">
      <div className="mb-2 flex items-center gap-2">
        <span className={cn("relative inline-flex", busy && "avatar-live")}>
          <NexusMark className="h-[22px] w-[22px] rounded-[7px]" />
        </span>
        <span className="font-display text-[12px] font-bold tracking-[-0.01em] text-[#353128]">
          Nexus
        </span>
        <span className="hidden items-center gap-1 rounded border border-[#e5ded1] bg-[#fbf8f1] px-1.5 py-[1.5px] font-mono text-[8px] text-[#918878] sm:flex">
          {modelLabel}
          <span className="text-[#c4bcae]">·</span>
          {providerLabel}
        </span>
        <span className="font-mono text-[8.5px] text-[#aca395]">{message.createdAt}</span>
        {message.status === "stopped" && (
          <span className="rounded bg-[#f2ede3] px-1.5 py-[1px] font-mono text-[8px] uppercase tracking-wide text-[#92897b]">
            stopped
          </span>
        )}
      </div>

      <div className="pl-[30px]">
        <ThinkingTrace message={message} />
        {message.toolCalls && <ToolActivity tools={message.toolCalls} />}

        {message.status === "thinking" && message.content.length === 0 && (
          <div className="mb-1 max-w-[420px] overflow-hidden rounded-xl border border-[#eae2d5] bg-[#fdfbf6] p-3">
            <div className="flex items-center gap-2">
              <Loader2 size={12} className="animate-spin text-[#c25a30]" />
              <span className="text-[10.5px] font-medium text-[#7d7466]">Nexus is thinking</span>
              <span className="ml-auto flex gap-1">
                <span className="h-1 w-1 animate-bounce rounded-full bg-[#c8a794] [animation-delay:0ms]" />
                <span className="h-1 w-1 animate-bounce rounded-full bg-[#c8a794] [animation-delay:140ms]" />
                <span className="h-1 w-1 animate-bounce rounded-full bg-[#c8a794] [animation-delay:280ms]" />
              </span>
            </div>
            <div className="mt-2.5 space-y-1.5">
              <div className="shimmer-line h-1.5 w-[92%] rounded-full bg-[#eee7db]" />
              <div className="shimmer-line h-1.5 w-[76%] rounded-full bg-[#eee7db]" />
              <div className="flex gap-1.5">
                <div className="shimmer-line h-1.5 w-[38%] rounded-full bg-[#eee7db]" />
                <div className="shimmer-line h-1.5 w-[31%] rounded-full bg-[#eee7db]" />
              </div>
            </div>
          </div>
        )}

        {message.content && (
          <div className="answer-rail relative">
            <Markdown>{message.content}</Markdown>
            {message.status === "streaming" && (
              <span className="stream-caret" aria-label="Nexus is responding" />
            )}
          </div>
        )}

        {message.artifact && (
          <ArtifactView artifact={message.artifact} onOpenArtifact={onOpenArtifact} />
        )}

        {message.sources && message.sources.length > 0 && (
          <div className="mt-4">
            <div className="mb-1.5 flex items-center gap-1.5">
              <Globe2 size={10} className="text-[#9a9183]" />
              <span className="font-mono text-[8.5px] font-semibold uppercase tracking-[0.12em] text-[#9a9183]">
                Sources · {message.sources.length}
              </span>
            </div>
            <div className="grid grid-cols-1 gap-1.5 sm:grid-cols-2">
              {message.sources.map((source) => (
                <a
                  key={`${source.domain}-${source.title}`}
                  href={source.url}
                  target="_blank"
                  rel="noreferrer noopener"
                  className="focus-ring group/source flex items-center gap-2 rounded-lg border border-[#e6dfd2] bg-[#fdfbf6] px-2 py-1.5 transition hover:border-[#d9cbbb] hover:bg-[#fffdf8]"
                >
                  <span className="flex h-5 w-5 shrink-0 items-center justify-center rounded border border-[#e7e0d3] bg-white font-mono text-[8px] font-semibold uppercase text-[#9b8069]">
                    {source.domain.charAt(0)}
                  </span>
                  <span className="min-w-0 flex-1">
                    <span className="block truncate text-[10px] font-medium leading-tight text-[#574f44]">
                      {source.title}
                    </span>
                    <span className="block truncate font-mono text-[8px] leading-tight text-[#a79e8f]">
                      {source.domain}
                    </span>
                  </span>
                  <ArrowUpRight
                    size={10}
                    className="shrink-0 text-[#b8ae9f] transition group-hover/source:text-[#a94a28]"
                  />
                </a>
              ))}
            </div>
          </div>
        )}

        {message.status === "complete" && extractTopics(message.content).length > 0 && (
          <div className="mt-3 flex flex-wrap items-center gap-1">
            <span className="mr-0.5 font-mono text-[7.5px] font-semibold uppercase tracking-[0.13em] text-[#aea596]">
              Key topics
            </span>
            {extractTopics(message.content).map((topic) => (
              <button
                key={topic.label}
                type="button"
                onClick={() => onFollowUp(`Go deeper on ${topic.label.toLowerCase()} for this thread.`)}
                className={cn(
                  "focus-ring rounded-full border px-2 py-[2.5px] font-mono text-[8.5px] font-medium tracking-[0.02em] transition hover:-translate-y-[1px] hover:shadow-[0_3px_8px_-4px_rgba(60,45,25,0.3)]",
                  topic.tone,
                )}
              >
                {topic.label}
              </button>
            ))}
          </div>
        )}

        {isLast && message.status === "complete" && message.followUps && message.followUps.length > 0 && (
          <div className="mt-4 flex flex-wrap gap-1.5">
            {message.followUps.map((followUp) => (
              <button
                key={followUp}
                type="button"
                onClick={() => onFollowUp(followUp)}
                className="focus-ring flex items-center gap-1.5 rounded-full border border-[#e3dccf] bg-[#fffdf8]/80 px-2.5 py-[5px] text-[10px] font-medium text-[#6f675a] transition hover:border-[#dcbbaa] hover:bg-[#fcf3ec] hover:text-[#9d4323]"
              >
                <Sparkles size={9.5} className="text-[#bd8d72]" />
                {followUp}
              </button>
            ))}
          </div>
        )}

        <div
          className={cn(
            "mt-3 flex min-h-[24px] flex-wrap items-center gap-0.5 transition-opacity",
            message.status === "thinking" && "hidden",
          )}
        >
          <button
            type="button"
            onClick={copyMessage}
            title="Copy answer"
            aria-label="Copy answer"
            className="focus-ring flex h-6 items-center gap-1 rounded px-1.5 text-[#9c9385] transition hover:bg-[#eee8dc] hover:text-[#504a3f]"
          >
            {copied ? <Check size={12} /> : <Copy size={12} />}
            <span className="font-mono text-[8.5px]">{copied ? "copied" : "copy"}</span>
          </button>
          <button
            type="button"
            onClick={() => setFeedback((current) => (current === "up" ? null : "up"))}
            title="Helpful"
            aria-label="Mark answer helpful"
            className={cn(
              "focus-ring flex h-6 w-6 items-center justify-center rounded transition hover:bg-[#eee8dc]",
              feedback === "up" ? "text-[#2d8565]" : "text-[#9c9385] hover:text-[#504a3f]",
            )}
          >
            <ThumbsUp size={11.5} />
          </button>
          <button
            type="button"
            onClick={() => setFeedback((current) => (current === "down" ? null : "down"))}
            title="Not helpful"
            aria-label="Mark answer not helpful"
            className={cn(
              "focus-ring flex h-6 w-6 items-center justify-center rounded transition hover:bg-[#eee8dc]",
              feedback === "down" ? "text-[#bd4d2a]" : "text-[#9c9385] hover:text-[#504a3f]",
            )}
          >
            <ThumbsDown size={11.5} />
          </button>
          {canRegenerate && (
            <button
              type="button"
              onClick={onRegenerate}
              title="Regenerate"
              aria-label="Regenerate answer"
              className="focus-ring flex h-6 items-center gap-1 rounded px-1.5 text-[#9c9385] transition hover:bg-[#eee8dc] hover:text-[#504a3f]"
            >
              <RotateCcw size={11.5} />
              <span className="font-mono text-[8.5px]">retry</span>
            </button>
          )}
          <button
            type="button"
            onClick={speak}
            title={speaking ? "Stop reading" : "Read aloud"}
            aria-label={speaking ? "Stop reading answer" : "Read answer aloud"}
            className={cn(
              "focus-ring flex h-6 w-6 items-center justify-center rounded transition hover:bg-[#eee8dc]",
              speaking ? "text-[#bd4d2a]" : "text-[#9c9385] hover:text-[#504a3f]",
            )}
          >
            <Volume2 size={11.5} />
          </button>

          <div className="ml-auto flex items-center gap-2 font-mono text-[8px] text-[#afa698]">
            {message.status === "streaming" ? (
            <span className="flex items-center gap-1.5 text-[#b08a72]">
              <Loader2 size={9} className="animate-spin" /> writing
            </span>
          ) : (
            <>
              {message.tokens && <span>{message.tokens.toLocaleString()} tok</span>}
              {message.latency && (
                <span className="hidden sm:inline">{message.latency} ttft</span>
              )}
              <span className="hidden rounded border border-[#e5ded1] px-1 py-[1px] sm:inline">
                {providerLabel}
              </span>
            </>
          )}
          </div>
        </div>
      </div>
    </div>
  );
}
