import React, { useCallback, useEffect, useState } from 'react';
import type { CompactionReport, ComputerUseApproval } from '../api';
import { ClaudeChatWorkspace } from '../components/ClaudeChatWorkspace';
import { useStandaloneChatController } from './useStandaloneChatController';

const COMPACTION_DONE_VISIBLE_MS = 8000;

function compactionDetail(report: CompactionReport): string {
  const folded = `${report.dropped} message${report.dropped === 1 ? '' : 's'}`;
  if (report.phase === 'start') {
    return `folding ${folded} · keeping ${report.kept}`;
  }
  const source = report.used_llm ? 'LLM summary' : 'fallback summary';
  return `${folded} folded · ${source} · ${report.elapsed_ms} ms`;
}

/**
 * Live context-compaction indicator.
 *
 * The ReAct loop's prompt trimming used to be invisible: the UI showed a
 * generic "working" state while the backend folded old tool observations. The
 * stream now carries `compaction` frames, so this pill shows the fold as it
 * happens and then the exact result (messages folded, summary source, elapsed)
 * before fading out. `start` stays until the matching `done` arrives.
 */
const CompactionPill: React.FC<{ report: CompactionReport | null }> = ({ report }) => {
  const [shown, setShown] = useState<CompactionReport | null>(null);

  useEffect(() => {
    if (!report) {
      setShown(null);
      return;
    }
    setShown(report);
    if (report.phase !== 'done') return;
    const timer = window.setTimeout(() => setShown(null), COMPACTION_DONE_VISIBLE_MS);
    return () => window.clearTimeout(timer);
  }, [report]);

  if (!shown) return null;

  const running = shown.phase === 'start';

  return (
    <div className="pointer-events-none absolute left-1/2 top-[76px] z-30 -translate-x-1/2">
      <div
        role="status"
        aria-live="polite"
        className={`flex items-center gap-2.5 rounded-full border px-3.5 py-1.5 text-[12px] shadow-sm backdrop-blur ${
          running
            ? 'border-[#e8d5c4] bg-[#fdf8f3]/95 text-[#8a4b2c]'
            : 'border-[#d8e3d5] bg-[#f5faf3]/95 text-[#3f6b46]'
        }`}
      >
        <span
          aria-hidden
          className={`h-1.5 w-1.5 rounded-full ${
            running ? 'animate-pulse bg-[#d97757]' : 'bg-[#4f8b58]'
          }`}
        />
        <span className="font-medium">
          {running ? 'Compacting context' : 'Context compacted'}
        </span>
        <span className={running ? 'text-[#a4745c]' : 'text-[#6b8a70]'}>
          {compactionDetail(shown)}
        </span>
      </div>
    </div>
  );
};

/**
 * The computer-use panel: pending desktop actions and the kill switch.
 *
 * The agent can drive the operator's desktop, so every action it asks for
 * lands here as a card with the exact action spelled out. Nothing happens
 * until a person presses Approve - and the brake on the right stops
 * everything at once, even the actions already waiting.
 */
const ComputerUsePanel: React.FC<{
  approvals: ComputerUseApproval[];
  killSwitch: { engaged: boolean; reason: string } | null;
  enabled: boolean;
  error: string;
  onDecision: (requestId: string, decision: 'approved' | 'denied') => void;
  onKillSwitch: (engaged: boolean) => void;
}> = ({ approvals, killSwitch, enabled, error, onDecision, onKillSwitch }) => {
  const engaged = Boolean(killSwitch?.engaged);
  const pending = approvals.filter((item) => !item.decision);

  if (!enabled && pending.length === 0 && !engaged) return null;

  return (
    <div className="pointer-events-none absolute right-4 top-[76px] z-30 flex w-[340px] flex-col gap-2">
      <div className="pointer-events-auto rounded-2xl border border-[#e2ddd2] bg-white/95 p-3 shadow-lg backdrop-blur">
        <div className="flex items-center justify-between gap-2">
          <span className="text-[11px] font-semibold uppercase tracking-[0.14em] text-[#6f6a5e]">
            Desktop control
          </span>
          <button
            type="button"
            data-testid="computer-use-kill-switch"
            aria-pressed={engaged}
            onClick={() => onKillSwitch(!engaged)}
            className={`rounded-full px-2.5 py-1 text-[11px] font-medium transition-colors ${
              engaged
                ? 'bg-[#b23b3b] text-white hover:bg-[#993232]'
                : 'border border-[#d9d3c6] bg-[#f6f3ec] text-[#6f6a5e] hover:bg-[#eee9df]'
            }`}
          >
            {engaged ? 'Stop desktop control' : 'Desktop control on'}
          </button>
        </div>
        {engaged && (
          <p className="mt-2 text-[11px] leading-snug text-[#b23b3b]">
            The kill switch is engaged - every desktop action is refused.
            {killSwitch?.reason ? ` (${killSwitch.reason})` : ''}
          </p>
        )}
        {error && <p className="mt-2 text-[11px] text-[#a4745c]">{error}</p>}
      </div>

      {pending.map((request) => (
        <div
          key={request.request_id}
          data-testid="computer-use-approval"
          className="pointer-events-auto rounded-2xl border border-[#e8d5c4] bg-[#fdf8f3]/95 p-3 shadow-lg backdrop-blur"
        >
          <div className="text-[11px] font-semibold uppercase tracking-[0.14em] text-[#8a4b2c]">
            Desktop action needs approval
          </div>
          <p className="mt-1.5 text-[12px] leading-snug text-[#3c372f]">
            {request.action?.summary || request.action?.kind}
          </p>
          {request.action?.reason && (
            <p className="mt-1 text-[11px] text-[#8a8377]">{request.action.reason}</p>
          )}
          <div className="mt-2.5 flex items-center gap-2">
            <button
              type="button"
              data-testid="computer-use-approve"
              onClick={() => onDecision(request.request_id, 'approved')}
              className="rounded-lg bg-[#4f8b58] px-3 py-1.5 text-[12px] font-medium text-white transition-colors hover:bg-[#3f6b46]"
            >
              Approve
            </button>
            <button
              type="button"
              data-testid="computer-use-deny"
              onClick={() => onDecision(request.request_id, 'denied')}
              className="rounded-lg border border-[#d9d3c6] bg-white px-3 py-1.5 text-[12px] font-medium text-[#6f6a5e] transition-colors hover:bg-[#f1ece3]"
            >
              Deny
            </button>
          </div>
        </div>
      ))}
    </div>
  );
};

/**
 * Standalone Chat surface.
 *
 * This app deliberately does not import the Workplace OS shell (`../App`),
 * graph/HUD state, or workspace navigation. It only composes the shared
 * Claude-style chat workspace with the chat controller, so `/chat.html` can be
 * developed, loaded, and troubleshot independently from Workplace OS at `/`.
 */
export const ChatApp: React.FC = () => {
  const chat = useStandaloneChatController();

  const openWorkplaceOS = useCallback(() => {
    window.location.assign('/');
  }, []);

  return (
    <div className="relative h-screen w-screen overflow-hidden bg-[#f7f5ef] text-[#262624]">
      <CompactionPill report={chat.compaction} />
      <ComputerUsePanel
        approvals={chat.computerApprovals || []}
        killSwitch={chat.computerKillSwitch}
        enabled={chat.computerUseEnabled}
        error={chat.computerUseError}
        onDecision={(requestId, decision) => {
          void chat.onComputerApproval?.(requestId, decision);
        }}
        onKillSwitch={(engaged) => {
          void chat.onComputerKillSwitch?.(engaged);
        }}
      />
      <ClaudeChatWorkspace {...chat} onClose={openWorkplaceOS} />
    </div>
  );
};
