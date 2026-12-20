import { useState } from "react";
import {
  ArrowUpRight,
  Boxes,
  Check,
  Copy,
  Download,
  FileCode2,
  FileText,
  Image as ImageIcon,
  Sparkles,
} from "lucide-react";
import type { Artifact } from '../types';
import { cn } from '../utils/cn';
import { DialogShell } from "./Overlays";
import { PosterVisual, downloadPoster } from "./ChatMessage";

const POSTER: Artifact = {
  type: "image",
  title: "NIX-7 / Signal from the quiet",
  subtitle: "Launch study · 1200 × 860",
  palette: 0,
};

const CODE = `async def event_stream(prompt: str) -> AsyncIterator[str]:
    yield event("start")
    async for token in cortex.stream(prompt):
        yield event("token", text=token)
    yield event("done")`;

const REPORT = `# Small language models: what actually ships

## The short answer
Sub-10B models are winning in narrow, latency-sensitive workloads: routing,
classification, extraction, voice, and inline suggestions.

## Three findings
1. Distillation on your own data beats parameter chasing.
2. The orchestration layer matters more than the model size.
3. Evaluate task completion, not public benchmark scores.

## Nexus recommendation
Route intent to an 8B model, use retrieval for chat, and reserve a 70B
model for synthesis-heavy research. Track p95 latency and regeneration rate.`;

function downloadText(name: string, content: string, type = "text/markdown") {
  const blob = new Blob([content], { type });
  const url = URL.createObjectURL(blob);
  const link = document.createElement("a");
  link.href = url;
  link.download = name;
  link.click();
  URL.revokeObjectURL(url);
}

const FILTERS = ["All", "Images", "Code", "Reports"] as const;
type Filter = (typeof FILTERS)[number];

export function ArtifactsDialog({ onClose }: { onClose: () => void }) {
  const [filter, setFilter] = useState<Filter>("All");
  const [copied, setCopied] = useState(false);

  const copyCode = async () => {
    try {
      await navigator.clipboard.writeText(CODE);
      setCopied(true);
      window.setTimeout(() => setCopied(false), 1500);
    } catch {
      setCopied(false);
    }
  };

  return (
    <DialogShell
      title="Artifacts"
      subtitle="Generated files and living outputs from your Nexus workspace."
      icon={<Boxes size={15} />}
      onClose={onClose}
      width="max-w-[820px]"
      footer={
        <p className="text-[9.5px] text-[#9b9284]">
          Artifacts stay editable in their source conversations.
        </p>
      }
    >
      <div className="border-b border-line bg-[#faf7f0] px-4 py-2.5 sm:px-5">
        <div className="flex items-center gap-1">
          {FILTERS.map((entry) => (
            <button
              key={entry}
              type="button"
              onClick={() => setFilter(entry)}
              className={cn(
                "rounded-full border px-2.5 py-[4px] text-[10px] font-medium transition",
                filter === entry
                  ? "border-[#d8b7a4] bg-[#faece3] text-[#a24624]"
                  : "border-transparent text-[#867d6f] hover:bg-[#f1ece1] hover:text-ink",
              )}
            >
              {entry}
            </button>
          ))}
          <span className="ml-auto hidden items-center gap-1 font-mono text-[8px] uppercase tracking-[0.1em] text-[#a1988a] sm:flex">
            <span className="h-1 w-1 rounded-full bg-mint" /> 3 this week
          </span>
        </div>
      </div>

      <div className="grid grid-cols-1 gap-2.5 p-4 sm:grid-cols-2 sm:p-5">
        {(filter === "All" || filter === "Images") && (
          <div className="sm:col-span-2 overflow-hidden rounded-xl border border-[#e3dccf] bg-[#fffdfa]">
            <div className="flex items-center justify-between border-b border-[#eee7db] px-3 py-2">
              <div className="flex items-center gap-2">
                <span className="flex h-6 w-6 items-center justify-center rounded-md border border-[#f0d9cc] bg-[#faece3] text-[#b9522c]">
                  <ImageIcon size={12} />
                </span>
                <div>
                  <p className="text-[10.5px] font-semibold text-[#524b40]">{POSTER.title}</p>
                  <p className="font-mono text-[8px] uppercase tracking-[0.08em] text-[#a1988a]">
                    Generative direction · today
                  </p>
                </div>
              </div>
              <div className="flex items-center gap-1.5">
                <button
                  type="button"
                  onClick={() => downloadPoster(POSTER)}
                  className="focus-ring flex items-center gap-1 rounded-md border border-[#e2dbce] bg-[#fffdf8] px-2 py-1 text-[9.5px] font-medium text-[#6e6659] transition hover:border-[#d3c5b4] hover:text-ink"
                >
                  <Download size={10} /> Download SVG
                </button>
                <button
                  type="button"
                  onClick={onClose}
                  aria-label="Open poster in chat"
                  className="focus-ring flex h-6 w-6 items-center justify-center rounded border border-[#e2dbce] bg-[#fffdf8] text-[#8f8678] transition hover:text-ink"
                >
                  <ArrowUpRight size={11} />
                </button>
              </div>
            </div>
            <div className="p-2">
              <div className="aspect-[1200/620] overflow-hidden rounded-lg">
                <PosterVisual artifact={POSTER} />
              </div>
            </div>
          </div>
        )}

        {(filter === "All" || filter === "Code") && (
          <div className="flex flex-col overflow-hidden rounded-xl border border-[#e3dccf] bg-[#fffdfa]">
            <div className="flex items-center justify-between border-b border-[#eee7db] px-3 py-2">
              <div className="flex items-center gap-2">
                <span className="flex h-6 w-6 items-center justify-center rounded-md border border-[#dbe7e0] bg-[#edf4ef] text-[#4b7b66]">
                  <FileCode2 size={12} />
                </span>
                <div>
                  <p className="text-[10.5px] font-semibold text-[#524b40]">nexus_stream.py</p>
                  <p className="font-mono text-[8px] uppercase tracking-[0.08em] text-[#a1988a]">
                    Python · 34 lines
                  </p>
                </div>
              </div>
              <button
                type="button"
                onClick={copyCode}
                aria-label="Copy streaming code"
                className="focus-ring flex h-6 w-6 items-center justify-center rounded border border-[#e2dbce] bg-[#fffdf8] text-[#8f8678] transition hover:text-ink"
              >
                {copied ? <Check size={11} /> : <Copy size={11} />}
              </button>
            </div>
            <pre className="thin-scroll flex-1 overflow-x-auto bg-[#26231d] px-3 py-2.5 font-mono text-[9px] leading-[1.7] text-[#ddd5c7]">
              <code>{CODE}</code>
            </pre>
            <div className="flex items-center justify-between border-t border-[#eee7db] px-3 py-1.5">
              <span className="font-mono text-[8px] text-[#a1988a]">generated · sandbox checked</span>
              <span className="flex items-center gap-1 font-mono text-[8px] text-[#628773]">
                <span className="h-1 w-1 rounded-full bg-mint" /> 0 errors
              </span>
            </div>
          </div>
        )}

        {(filter === "All" || filter === "Reports") && (
          <div className="flex flex-col overflow-hidden rounded-xl border border-[#e3dccf] bg-[#fffdfa]">
            <div className="flex items-center justify-between border-b border-[#eee7db] px-3 py-2">
              <div className="flex items-center gap-2">
                <span className="flex h-6 w-6 items-center justify-center rounded-md border border-[#e4dcf0] bg-[#f2edfa] text-[#6f58af]">
                  <FileText size={12} />
                </span>
                <div>
                  <p className="text-[10.5px] font-semibold text-[#524b40]">Small models brief</p>
                  <p className="font-mono text-[8px] uppercase tracking-[0.08em] text-[#a1988a]">
                    Research · 4 citations
                  </p>
                </div>
              </div>
              <button
                type="button"
                onClick={() => downloadText("nexus-small-models-brief.md", REPORT)}
                aria-label="Download research brief"
                className="focus-ring flex h-6 w-6 items-center justify-center rounded border border-[#e2dbce] bg-[#fffdf8] text-[#8f8678] transition hover:text-ink"
              >
                <Download size={11} />
              </button>
            </div>
            <div className="flex-1 px-3 py-2.5">
              <p className="flex items-center gap-1 font-mono text-[7.5px] uppercase tracking-[0.1em] text-[#9b9284]">
                <Sparkles size={8} className="text-[#b68a6c]" /> Executive summary
              </p>
              <p className="mt-1 text-[10.5px] leading-[1.55] text-[#786f61]">
                Sub-10B models are winning in narrow, latency-sensitive workloads. Distillation on
                your own data beats parameter chasing, and orchestration matters more than raw
                model size.
              </p>
              <div className="mt-2 flex flex-wrap gap-1">
                {["latent.space", "arxiv.org", "hai.stanford.edu", "github.com"].map((domain) => (
                  <span
                    key={domain}
                    className="rounded border border-[#e8e1d4] bg-[#f8f4ec] px-1.5 py-[1px] font-mono text-[7.5px] text-[#918879]"
                  >
                    {domain}
                  </span>
                ))}
              </div>
            </div>
            <button
              type="button"
              onClick={onClose}
              className="flex items-center justify-between border-t border-[#eee7db] px-3 py-1.5 text-[9px] font-medium text-[#8e8577] transition hover:bg-[#faf7f0] hover:text-ink"
            >
              Open source thread
              <ArrowUpRight size={10} />
            </button>
          </div>
        )}
      </div>
    </DialogShell>
  );
}
