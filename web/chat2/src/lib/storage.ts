import type { ChatSummary, Message } from '../types';

const KEY = "nexus.chat.workspace.v2";

export interface WorkspaceSnapshot {
  version: 2;
  chats: ChatSummary[];
  threads: Record<string, Message[]>;
  activeChatId: string;
  savedAt: number;
}

function stripTransient(threads: Record<string, Message[]>): Record<string, Message[]> {
  // Object URLs for staged attachments die with the tab; keep metadata only.
  return Object.fromEntries(
    Object.entries(threads).map(([id, list]) => [
      id,
      list.map((message) => ({
        ...message,
        attachments: message.attachments?.map(({ preview: _preview, ...rest }) => rest),
      })),
    ]),
  );
}

export function loadWorkspace(): WorkspaceSnapshot | null {
  try {
    const raw = window.localStorage.getItem(KEY);
    if (!raw) return null;
    const parsed = JSON.parse(raw) as Partial<WorkspaceSnapshot>;
    if (!Array.isArray(parsed.chats) || !parsed.chats.length) return null;
    if (!parsed.threads || typeof parsed.threads !== "object") return null;
    const chats = parsed.chats.filter(
      (chat): chat is ChatSummary => Boolean(chat?.id && chat?.title),
    );
    if (!chats.length) return null;
    const threads = parsed.threads as Record<string, Message[]>;
    const activeChatId =
      typeof parsed.activeChatId === "string" &&
      (parsed.activeChatId === "new" || chats.some((chat) => chat.id === parsed.activeChatId))
        ? parsed.activeChatId
        : "new";
    return {
      version: 2,
      chats,
      threads,
      activeChatId,
      savedAt: typeof parsed.savedAt === "number" ? parsed.savedAt : Date.now(),
    };
  } catch {
    return null;
  }
}

export function saveWorkspace(
  chats: ChatSummary[],
  threads: Record<string, Message[]>,
  activeChatId: string,
) {
  try {
    const snapshot: WorkspaceSnapshot = {
      version: 2,
      chats,
      threads: stripTransient(threads),
      activeChatId,
      savedAt: Date.now(),
    };
    window.localStorage.setItem(KEY, JSON.stringify(snapshot));
  } catch {
    // Quota or private mode — the session still works in memory.
  }
}

export function clearWorkspace() {
  try {
    window.localStorage.removeItem(KEY);
  } catch {
    // ignore
  }
}

export function estimateTokens(text: string) {
  return Math.ceil(text.length / 3.6);
}
