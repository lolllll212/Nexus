import type { ModelOption } from '../types';
import { cn } from '../utils/cn';

export function NexusMark({
  className,
  markClassName,
}: {
  className?: string;
  markClassName?: string;
}) {
  return (
    <div
      className={cn(
        "nexus-mark relative flex shrink-0 items-center justify-center rounded-[10px]",
        className,
      )}
      aria-hidden="true"
    >
      <svg viewBox="0 0 24 24" className={cn("h-[62%] w-[62%] text-white", markClassName)} fill="none">
        <path
          d="M12 2.6c.5 3.7 1.1 5.7 2.4 7 1.3 1.3 3.3 1.9 7 2.4-3.7.5-5.7 1.1-7 2.4-1.3 1.3-1.9 3.3-2.4 7-.5-3.7-1.1-5.7-2.4-7-1.3-1.3-3.3-1.9-7-2.4 3.7-.5 5.7-1.1 7-2.4 1.3-1.3 1.9-3.3 2.4-7Z"
          fill="currentColor"
        />
      </svg>
      <span className="absolute right-[18%] top-[18%] h-[13%] w-[13%] rounded-full bg-white/60" />
    </div>
  );
}

export function NexusOrb({ size = 92 }: { size?: number }) {
  return (
    <div className="orb-wrap animate-float" style={{ width: size, height: size }} aria-hidden="true">
      <div className="orb-glow" />
      <div className="orb-ring absolute inset-[-13%] rounded-full border border-dashed border-[#ddb49d]/70">
        <span className="absolute -left-[3px] top-1/2 h-1.5 w-1.5 -translate-y-1/2 rounded-full bg-[#e9784b]" />
        <span className="absolute -right-[2px] top-[26%] h-1 w-1 rounded-full bg-[#d9b7a3]" />
      </div>
      <div className="orb-ring-reverse absolute inset-[-25%] rounded-full border border-[#e7d5c8]/60">
        <span className="absolute bottom-[7%] right-[15%] h-1 w-1 rounded-full bg-[#bb9f8b]" />
      </div>
      <div className="orb relative flex h-full w-full items-center justify-center rounded-full">
        <svg viewBox="0 0 24 24" className="h-[42%] w-[42%] text-white/95" fill="none">
          <path
            d="M12 2.6c.5 3.7 1.1 5.7 2.4 7 1.3 1.3 3.3 1.9 7 2.4-3.7.5-5.7 1.1-7 2.4-1.3 1.3-1.9 3.3-2.4 7-.5-3.7-1.1-5.7-2.4-7-1.3-1.3-3.3-1.9-7-2.4 3.7-.5 5.7-1.1 7-2.4 1.3-1.3 1.9-3.3 2.4-7Z"
            fill="currentColor"
          />
        </svg>
      </div>
    </div>
  );
}

const toneMap: Record<ModelOption["tone"], string> = {
  coral: "bg-[#fbe6dc] text-[#c34a24] border-[#f3d2c3]",
  violet: "bg-[#eee9fc] text-[#6550c9] border-[#dfd7f5]",
  mint: "bg-[#e2f3ec] text-[#0b8262] border-[#ccE8dd]",
  amber: "bg-[#f9eed8] text-[#b47a15] border-[#efdfc2]",
  graphite: "bg-[#e9e7e1] text-[#3d3a32] border-[#dcd8cd]",
};

export function ModelGlyph({
  model,
  className,
}: {
  model: ModelOption;
  className?: string;
}) {
  return (
    <span
      className={cn(
        "flex h-7 w-7 shrink-0 items-center justify-center rounded-[8px] border font-display text-[12px] font-extrabold",
        toneMap[model.tone],
        className,
      )}
      aria-hidden="true"
    >
      {model.monogram}
    </span>
  );
}

export function NexusWordmark({ onClick }: { onClick?: () => void }) {
  return (
    <button
      type="button"
      onClick={onClick}
      className="focus-ring group flex items-center gap-2.5 rounded-lg text-left"
      aria-label="Nexus home"
    >
      <NexusMark className="h-8 w-8" />
      <span className="flex items-baseline gap-1.5">
        <span className="font-display text-[18px] font-extrabold tracking-[-0.045em] text-ink">
          nexus
        </span>
        <span className="rounded-[4px] border border-[#ded7c9] bg-white/50 px-1 py-[1px] font-mono text-[8.5px] font-medium uppercase tracking-[0.12em] text-[#837b6d]">
          chat
        </span>
      </span>
    </button>
  );
}
