import { useEffect, useMemo, useRef, useState } from "react";
import { MessageSquare, Search, Sparkles } from "lucide-react";
import type {
  Artifact,
  Attachment,
  Capabilities,
  ChatSummary,
  ComposerMode,
  Message,
  ModelOption,
  SearchJump,
} from './types';
import { DEFAULT_CAPABILITIES, SEED_CHATS, SEED_THREADS } from './lib/data';
import { CURATED_MODELS, useModelCatalog } from './lib/models';
import { buildReply, type Effort } from './lib/replies';
import { Sidebar } from './components/Sidebar';
import { ChatHeader } from './components/ChatHeader';
import { Welcome } from './components/Welcome';
import { Composer } from './components/Composer';
import { ChatMessage } from './components/ChatMessage';
import {
  DeleteDialog,
  ModelLibrary,
  PromptLibrary,
  RenameDialog,
  ShareDialog,
  ShortcutsDialog,
  Toast,
} from './components/Overlays';
import { SettingsDrawer } from './components/SettingsDrawer';
import { CommandPalette } from './components/CommandPalette';
import { ArtifactsDialog } from './components/ArtifactsDialog';
import type { SettingsTab } from './components/SettingsDrawer';
import { useAppearance } from './lib/appearance';
import { installLogCapture, log } from './lib/logs';
import { clearWorkspace, estimateTokens, loadWorkspace, saveWorkspace } from './lib/storage';
import { CanvasPanel } from './components/CanvasPanel';
import {
  PROVIDER_PRESETS,
  streamChatCompletion,
  useProvider,
  type ChatTurn,
  type NexusSession,
  type NexusTool,
  executeTool,
  fetchSessions,
  fetchSessionMessages,
  fetchTools,
} from './lib/provider';

interface Preferences {
  modelId: string;
  capabilities: Capabilities;
  effort: Effort;
}

const PREF_KEY = "nexus.chat.preferences.v1";

function readPreferences(): Preferences {
  try {
    const raw = window.localStorage.getItem(PREF_KEY);
    if (!raw) throw new Error("empty");
    const parsed = JSON.parse(raw) as Partial<Preferences>;
    return {
      modelId:
        typeof parsed.modelId === "string" && parsed.modelId
          ? parsed.modelId
          : CURATED_MODELS[0].id,
      capabilities: { ...DEFAULT_CAPABILITIES, ...(parsed.capabilities ?? {}) },
      effort:
        parsed.effort === "fast" || parsed.effort === "deep" ? parsed.effort : "auto",
    };
  } catch {
    return {
      modelId: CURATED_MODELS[0].id,
      capabilities: DEFAULT_CAPABILITIES,
      effort: "auto",
    };
  }
}

function fileKind(file: File): Attachment["kind"] {
  if (file.type.startsWith("image/")) return "image";
  if (file.type.startsWith("audio/")) return "audio";
  if (
    file.type.includes("javascript") ||
    file.type.includes("json") ||
    /\.(ts|tsx|js|jsx|py|go|rs|css|html|sql|json|yaml|yml)$/i.test(file.name)
  ) {
    return "code";
  }
  return "document";
}

function timeLabel() {
  return new Date().toLocaleTimeString([], { hour: "2-digit", minute: "2-digit" });
}

function makeTitle(prompt: string) {
  const clean = prompt
    .replace(/^(please\s+)?(make an image:?|create an image:?|can you\s+)\s*/i, "")
    .replace(/\s+/g, " ")
    .trim();
  if (clean.length <= 54) return clean;
  const cut = clean.slice(0, 54);
  const lastSpace = cut.lastIndexOf(" ");
  return `${cut.slice(0, lastSpace > 26 ? lastSpace : 54)}…`;
}

interface ActiveStream {
  targetId: string;
  assistantId: string;
  timeouts: number[];
  interval: number | null;
  abort?: AbortController;
}

/** Keep partially streamed markdown from showing an unfinished code fence. */
function stabilizeStreaming(text: string) {
  const fences = (text.match(/```/g) ?? []).length;
  if (fences % 2 === 1) {
    const last = text.lastIndexOf("```");
    return text.slice(0, Math.max(last, 0));
  }
  return text;
}

export default function App() {
  const boot = useRef<Preferences | null>(null);
  if (!boot.current) boot.current = readPreferences();
  const catalog = useModelCatalog();
  const appearance = useAppearance();
  const provider = useProvider();
  const hasRestoredModel = useRef(false);
  const lastCatalogStatus = useRef<string>("");
  const bootLogged = useRef(false);

  const savedWorkspaceRef = useRef<ReturnType<typeof loadWorkspace> | null>(null);
  if (savedWorkspaceRef.current === null) savedWorkspaceRef.current = loadWorkspace();
  const savedWorkspace = savedWorkspaceRef.current;

  const [chats, setChats] = useState<ChatSummary[]>(
    () => savedWorkspace?.chats ?? SEED_CHATS,
  );
  const [threads, setThreads] = useState<Record<string, Message[]>>(() => ({
    ...(savedWorkspace?.threads ?? SEED_THREADS),
    new: savedWorkspace?.threads?.new ?? [],
  }));
  const [activeChatId, setActiveChatId] = useState(
    () => savedWorkspace?.activeChatId ?? "new",
  );
  const [sidebarOpen, setSidebarOpen] = useState(
    () => typeof window !== "undefined" && window.innerWidth >= 1024,
  );
  const [model, setModel] = useState<ModelOption>(
    () =>
      CURATED_MODELS.find((entry) => entry.id === boot.current?.modelId) ??
      CURATED_MODELS[0],
  );
  const [capabilities, setCapabilities] = useState<Capabilities>(
    () => boot.current?.capabilities ?? DEFAULT_CAPABILITIES,
  );
  const [effort, setEffort] = useState<Effort>(() => boot.current?.effort ?? "auto");

  const [tools, setTools] = useState<NexusTool[]>([]);
  const [sessions, setSessions] = useState<NexusSession[]>([]);
  const [toolResults, setToolResults] = useState<Record<string, unknown>>({});

  const [input, setInput] = useState("");
  const [mode, setMode] = useState<ComposerMode>("auto");
  const [attachments, setAttachments] = useState<Attachment[]>([]);
  const [isStreaming, setIsStreaming] = useState(false);
  const [toast, setToast] = useState<string | null>(null);
  const [canvasArtifact, setCanvasArtifact] = useState<Artifact | null>(null);
  const [searchJump, setSearchJump] = useState<SearchJump | null>(null);

  const [modelsOpen, setModelsOpen] = useState(false);
  const [promptsOpen, setPromptsOpen] = useState(false);
  const [artifactsOpen, setArtifactsOpen] = useState(false);
  const [settingsOpen, setSettingsOpen] = useState(false);
  const [settingsTab, setSettingsTab] = useState<SettingsTab>("assistant");
  const [shareOpen, setShareOpen] = useState(false);
  const [shortcutsOpen, setShortcutsOpen] = useState(false);
  const [paletteOpen, setPaletteOpen] = useState(false);
  const [renameTarget, setRenameTarget] = useState<ChatSummary | null>(null);
  const [deleteTarget, setDeleteTarget] = useState<ChatSummary | null>(null);

  const streamRef = useRef<ActiveStream | null>(null);
  const scrollRef = useRef<HTMLDivElement>(null);
  const textareaRef = useRef<HTMLTextAreaElement>(null);
  const toastTimerRef = useRef<number | null>(null);

  const currentMessages = threads[activeChatId] ?? [];
  const activeChat = chats.find((chat) => chat.id === activeChatId);
  const currentTitle =
    activeChat?.title ?? (currentMessages.length > 0 ? "Conversation" : "New conversation");
  const isEmpty = currentMessages.length === 0;

  const contextTokens = useMemo(
    () => currentMessages.reduce((total, message) => total + estimateTokens(message.content), 0),
    [currentMessages],
  );
  const contextLimit = model.contextLength ?? 128_000;
  const contextRatio = Math.min(contextTokens / contextLimit, 1);

  const searchIndex = useMemo(
    () =>
      Object.fromEntries(
        Object.entries(threads).map(([id, list]) => [
          id,
          list
            .map((message) => `${message.content} ${(message.toolCalls ?? []).map((tool) => tool.label).join(" ")}`)
            .join(" ")
            .toLowerCase(),
        ]),
      ) as Record<string, string>,
    [threads],
  );

  const notify = (message: string) => {
    setToast(message);
    if (toastTimerRef.current) window.clearTimeout(toastTimerRef.current);
    toastTimerRef.current = window.setTimeout(() => setToast(null), 2600);
  };

  useEffect(() => {
    try {
      window.localStorage.setItem(
        PREF_KEY,
        JSON.stringify({ modelId: model.id, capabilities, effort }),
      );
    } catch {
      // Preferences are a convenience; storage may be unavailable.
    }
  }, [model.id, capabilities, effort]);

  useEffect(() => {
    installLogCapture();
  }, []);

  // Load the backend's registered tools and the caller's durable sessions so
  // chat2 can show and run real NEXUS tools instead of only the demo engine.
  useEffect(() => {
    let cancelled = false;
    void (async () => {
      try {
        const [toolList, sessionList] = await Promise.all([
          fetchTools().catch(() => [] as NexusTool[]),
          fetchSessions().catch(() => [] as NexusSession[]),
        ]);
        if (!cancelled) {
          setTools(toolList);
          setSessions(sessionList);
          // Merge durable backend sessions into the chat list so past
          // conversations can be reopened and continued.
          if (sessionList.length > 0) {
            const now = Date.now();
            setChats((previous) => {
              const existingIds = new Set(previous.map((c) => c.id));
              const merged = sessionList
                .filter((s) => !existingIds.has(s.id))
                .map((s) => ({
                  id: s.id,
                  title: s.title || "Conversation",
                  group: "Previous 7 days" as const,
                  updatedAt: s.updated_at ? new Date(s.updated_at).getTime() : now,
                  preview: s.preview,
                  pinned: false,
                  archived: false,
                }));
              return [...merged, ...previous];
            });
          }
        }
      } catch {
        // Tools/sessions are enhancements; chat works without them.
      }
    })();
    return () => {
      cancelled = true;
    };
  }, []);

  // Persist the whole workspace so conversations survive a reload.
  useEffect(() => {
    const timer = window.setTimeout(() => {
      saveWorkspace(chats, threads, activeChatId);
    }, 400);
    return () => window.clearTimeout(timer);
  }, [chats, threads, activeChatId]);

  useEffect(() => {
    if (bootLogged.current) return;
    bootLogged.current = true;
    log.info(
      "cortex",
      "Client session started",
      `model=${model.id} · providers=12 · preferences restored`,
    );
    log.debug("ui", "Appearance applied", "theme + density + motion restored from local storage");
  }, [model.id]);

  useEffect(() => {
    if (lastCatalogStatus.current === catalog.status) return;
    lastCatalogStatus.current = catalog.status;
    if (catalog.status === "live") {
      log.info(
        "catalog",
        `Model catalog synced · ${catalog.models.length} models`,
        "source=openrouter · merged with curated defaults",
      );
    } else if (catalog.status === "cached") {
      log.debug(
        "catalog",
        `Loaded cached catalog · ${catalog.models.length} models`,
        "refreshing in background",
      );
    } else if (catalog.status === "fallback") {
      log.warn(
        "catalog",
        "Live catalog unavailable · using curated fallback",
        `${catalog.models.length} models from the local registry`,
      );
    }
  }, [catalog.status, catalog.models.length]);

  const openSettings = (tab: SettingsTab = "assistant") => {
    setSettingsTab(tab);
    setSettingsOpen(true);
    log.debug("ui", "Settings requested", `tab=${tab}`);
  };

  // Restore a previously selected model once the live catalog has resolved it.
  useEffect(() => {
    if (hasRestoredModel.current) return;
    const savedId = boot.current?.modelId;
    const match = catalog.models.find((entry) => entry.id === savedId);
    if (match) {
      hasRestoredModel.current = true;
      setModel((current) => (current.id === match.id ? current : match));
    }
  }, [catalog.models]);

  useEffect(
    () => () => {
      if (toastTimerRef.current) window.clearTimeout(toastTimerRef.current);
      const active = streamRef.current;
      if (active) {
        active.timeouts.forEach((timer) => window.clearTimeout(timer));
        if (active.interval) window.clearInterval(active.interval);
      }
    },
    [],
  );

  useEffect(() => {
    const element = scrollRef.current;
    if (element) element.scrollTop = element.scrollHeight;
  }, [currentMessages]);

  const stopGeneration = (announce = true) => {
    const active = streamRef.current;
    if (!active) return;
    active.abort?.abort();
    active.timeouts.forEach((timer) => window.clearTimeout(timer));
    if (active.interval) window.clearInterval(active.interval);
    setThreads((previous) => {
      const list = previous[active.targetId] ?? [];
      return {
        ...previous,
        [active.targetId]: list.map((message) =>
          message.id === active.assistantId
            ? {
                ...message,
                status: "stopped" as const,
                content: message.content || "Generation stopped before an answer arrived.",
              }
            : message,
        ),
      };
    });
    streamRef.current = null;
    setIsStreaming(false);
    if (announce) {
      log.warn("cortex", "Generation stopped by operator", "upstream stream aborted · partial answer kept");
      notify("Generation stopped");
    }
  };

  const handleSend = (overrideText?: string, requestedMode?: ComposerMode) => {
    const text = (overrideText ?? input).trim();
    if (!text || isStreaming) return;
    const selectedMode = requestedMode ?? mode;
    const reply = buildReply(text, selectedMode, capabilities, effort);
    const isNew = activeChatId === "new";
    const targetId = isNew ? `chat-${Date.now()}` : activeChatId;
    const createdAt = timeLabel();
    const assistantId = `assistant-${Date.now()}`;
    const previousMessages = isNew ? [] : (threads[activeChatId] ?? []);

    const outgoingAttachments = attachments.length > 0 ? [...attachments] : undefined;
    const userMessage: Message = {
      id: `user-${Date.now()}`,
      role: "user",
      content: text,
      createdAt,
      status: "complete",
      attachments: outgoingAttachments,
    };
    const assistantMessage: Message = {
      id: assistantId,
      role: "assistant",
      content: "",
      createdAt,
      status: "thinking",
      thinking: reply.thinking,
      model: model.name,
      provider: model.provider,
    };

    setThreads((previous) => {
      const existing = isNew ? (previous.new ?? []) : (previous[targetId] ?? []);
      return {
        ...previous,
        ...(isNew ? { new: [] } : {}),
        [targetId]: [...existing, userMessage, assistantMessage],
      };
    });
    if (isNew) setActiveChatId(targetId);
    setSearchJump(null);

    setChats((previous) => {
      const existing = previous.find((chat) => chat.id === targetId);
      let title = existing?.title ?? makeTitle(text);
      // Keep the history scannable: never show two identical thread titles.
      if (!existing) {
        const taken = new Set(previous.map((chat) => chat.title));
        if (taken.has(title)) {
          let suffix = 2;
          while (taken.has(`${title} (${suffix})`)) suffix += 1;
          title = `${title} (${suffix})`;
        }
      }
      const entry: ChatSummary = {
        id: targetId,
        title,
        group: "Today",
        updatedAt: Date.now(),
        preview: text.slice(0, 90),
        pinned: existing?.pinned,
        archived: false,
      };
      return [entry, ...previous.filter((chat) => chat.id !== targetId)];
    });

    setInput("");
    setMode("auto");
    setAttachments([]);
    setIsStreaming(true);
    log.debug(
      "cortex",
      "Prompt dispatched",
      `mode=${selectedMode} · model=${model.id} · ${text.length} chars · ${reply.tools.length} tool${
        reply.tools.length === 1 ? "" : "s"
      } planned`,
    );
    if (window.innerWidth < 768) setSidebarOpen(false);

    const patchAssistant = (patch: Partial<Message>) =>
      setThreads((previous) => ({
        ...previous,
        [targetId]: (previous[targetId] ?? []).map((message) =>
          message.id === assistantId ? { ...message, ...patch } : message,
        ),
      }));

    const finishStream = () => {
      if (streamRef.current?.assistantId === assistantId) {
        streamRef.current = null;
        setIsStreaming(false);
      }
    };

    const timers: number[] = [];
    const runSimulated = (note?: string) => {
      streamRef.current = { targetId, assistantId, timeouts: timers, interval: null };
      const toolTimer = window.setTimeout(() => {
        patchAssistant({
          status: "streaming",
          toolCalls: reply.tools,
          live: false,
          model: model.name,
          provider: model.provider,
          thinking: reply.thinking,
          ...(note
            ? {
                thinking: [
                  ...reply.thinking,
                  "Live provider was unreachable — answered with the local Nexus engine.",
                ],
              }
            : {}),
        });
        let index = 0;
        const interval = window.setInterval(() => {
          index = Math.min(index + 16, reply.content.length);
          patchAssistant({ content: reply.content.slice(0, index) });
          if (index >= reply.content.length) {
            window.clearInterval(interval);
            patchAssistant({
              status: "complete",
              content: reply.content,
              toolCalls: reply.tools,
              sources: reply.sources,
              artifact: reply.artifact,
              followUps: reply.followUps,
              latency: `${(0.14 + Math.random() * 0.12).toFixed(2)}s`,
              tokens: Math.round(reply.content.length / 3.6) + 96,
              live: false,
            });
            log.info(
              "cortex",
              "Answer streamed to completion",
              `${Math.round(reply.content.length / 3.6) + 96} tokens · ${
                reply.tools.length
              } tool calls · ${reply.sources?.length ?? 0} sources`,
            );
            streamRef.current = null;
            setIsStreaming(false);
          }
        }, 20);
        if (streamRef.current) streamRef.current.interval = interval;
      }, note ? 120 : 470);
      timers.push(toolTimer);
    };

    const config = provider.provider;
    const useLive =
      config.enabled &&
      config.baseUrl.trim().length > 0 &&
      config.model.trim().length > 0 &&
      (config.apiKey.trim().length > 0 || config.preset === "ollama");

    if (!useLive) {
      runSimulated();
      return;
    }

    const providerLabel =
      PROVIDER_PRESETS.find((preset) => preset.id === config.preset)?.label ?? "Live provider";
    const controller = new AbortController();
    streamRef.current = {
      targetId,
      assistantId,
      timeouts: timers,
      interval: null,
      abort: controller,
    };
    patchAssistant({
      status: "thinking",
      live: true,
      model: config.model,
      provider: providerLabel,
      thinking: [],
    });

    const turns: ChatTurn[] = previousMessages
      .filter((message) => message.content.trim().length > 0)
      .slice(-40)
      .map((message) => ({
        role: message.role === "user" ? ("user" as const) : ("assistant" as const),
        content: message.content,
      }));
    turns.push({ role: "user", content: text });

    const started = performance.now();
    let full = "";
    log.info(
      "provider",
      "Live request opened",
      `${providerLabel} · model=${config.model} · ${turns.length} turns`,
    );

    void (async () => {
      let fellBack = false;
      try {
        await streamChatCompletion(config, turns, controller.signal, {
          onOpen: () =>
            patchAssistant({
              status: "streaming",
              live: true,
              toolCalls: [
                {
                  id: `live-${Date.now()}`,
                  kind: "code",
                  label: "Live provider stream",
                  detail: `${providerLabel} · ${config.model}`,
                  duration: "streaming",
                },
              ],
            }),
          onDelta: (delta) => {
            full += delta;
            patchAssistant({
              status: "streaming",
              content: stabilizeStreaming(full),
              live: true,
            });
          },
          onEvent: (event) => {
            if (event.type === "tool_call" && event.tool_call) {
              const call = event.tool_call as { id?: string; name?: string; arguments?: unknown };
              patchAssistant((prev) => ({
                ...prev,
                toolCalls: [
                  ...(prev.toolCalls ?? []),
                  {
                    id: call.id ?? `tool-${Date.now()}`,
                    kind: "code",
                    label: String(call.name ?? "tool"),
                    detail: JSON.stringify(call.arguments ?? {}).slice(0, 120),
                    duration: "streaming",
                    running: true,
                  },
                ],
              }));
            }
            if (event.type === "observation" && event.observation) {
              const obs = event.observation as {
                tool_id?: string;
                output?: unknown;
              };
              const targetId = obs.tool_id ?? `obs-${Date.now()}`;
              patchAssistant((prev) => ({
                ...prev,
                toolCalls: (prev.toolCalls ?? []).map((tool) =>
                  tool.id === targetId
                    ? { ...tool, running: false, result: obs.output, duration: "done" }
                    : tool,
                ),
              }));
              setToolResults((previous) => ({
                ...previous,
                [targetId]: obs.output,
              }));
            }
          },
        });
        const elapsed = ((performance.now() - started) / 1000).toFixed(2);
        patchAssistant({
          status: "complete",
          content: full,
          live: true,
          model: config.model,
          provider: providerLabel,
          latency: `${elapsed}s`,
          tokens: estimateTokens(full),
          toolCalls: [
            {
              id: `live-${Date.now()}`,
              kind: "code",
              label: "Live provider stream",
              detail: `${providerLabel} · ${config.model}`,
              duration: `${elapsed}s`,
            },
          ],
          followUps: ["Go deeper on this", "Show the implementation", "What are the trade-offs?"],
        });
        log.info(
          "provider",
          "Live answer complete",
          `${estimateTokens(full)} tokens · ${elapsed}s · ${providerLabel}`,
        );
      } catch (error) {
        if (controller.signal.aborted) return;
        fellBack = true;
        const message = error instanceof Error ? error.message : "unknown provider error";
        log.warn("provider", "Live stream failed · falling back", message);
        notify("Provider unavailable · answered with the local engine");
        patchAssistant({
          live: false,
          provider: model.provider,
          model: model.name,
          thinking: reply.thinking,
          content: "",
          toolCalls: [],
        });
        streamRef.current = null;
        runSimulated("fallback");
      } finally {
        if (!fellBack) finishStream();
      }
    })();
  };

  const handleNewChat = () => {
    stopGeneration(false);
    setActiveChatId("new");
    setThreads((previous) => ({ ...previous, new: [] }));
    setInput("");
    setAttachments([]);
    setMode("auto");
    if (window.innerWidth < 768) setSidebarOpen(false);
  };

  const handleSelectChat = async (id: string, term?: string) => {
    stopGeneration(false);
    setActiveChatId(id);
    setInput("");
    setAttachments([]);
    setMode("auto");

    // If this is a durable backend session not yet loaded locally, restore
    // its transcript from /api/history/sessions/{id}.
    const backendSession = sessions.find((s) => s.id === id);
    if (backendSession && !threads[id]) {
      try {
        const session = await fetchSessionMessages(id);
        const messages: Message[] = (session.messages ?? []).map((m) => ({
          id: m.id ?? `msg-${Date.now()}`,
          role: m.role === "assistant" ? ("nexus" as const) : ("user" as const),
          content: m.content ?? "",
          createdAt: new Date(m.timestamp ?? session.updated_at ?? Date.now()),
          metadata: m.model ? { model: m.model } : {},
        }));
        setThreads((previous) => ({ ...previous, [id]: messages }));
      } catch {
        // If the transcript can't be restored, start fresh.
        setThreads((previous) => ({ ...previous, [id]: [] }));
      }
    }

    if (term) {
      const needle = term.toLowerCase();
      const hit = (threads[id] ?? []).find((message) =>
        message.content.toLowerCase().includes(needle),
      );
      if (hit) {
        setSearchJump({ chatId: id, messageId: hit.id, term, nonce: Date.now() });
        log.debug("search", `Jumped to match for “${term}”`, `thread=${id} · message=${hit.id}`);
      } else {
        setSearchJump(null);
      }
    } else {
      setSearchJump(null);
    }
    log.debug("chat", "Conversation opened", `thread=${id}`);
    if (window.innerWidth < 768) setSidebarOpen(false);
  };

  useEffect(() => {
    if (!searchJump) return;
    const timer = window.setTimeout(() => {
      document
        .querySelector(`[data-mid="${searchJump.messageId}"]`)
        ?.scrollIntoView({ behavior: "smooth", block: "center" });
    }, 200);
    return () => window.clearTimeout(timer);
  }, [searchJump, activeChatId]);

  const handleRegenerate = () => {
    if (isStreaming) return;
    const list = threads[activeChatId] ?? [];
    const lastUserIndex = [...list].reverse().findIndex((message) => message.role === "user");
    if (lastUserIndex === -1) return;
    const index = list.length - 1 - lastUserIndex;
    const prompt = list[index].content;
    setThreads((previous) => ({
      ...previous,
      [activeChatId]: (previous[activeChatId] ?? []).slice(0, index),
    }));
    window.setTimeout(() => handleSend(prompt), 0);
  };

  const handleTogglePin = (id: string) => {
    setChats((previous) =>
      previous.map((chat) => (chat.id === id ? { ...chat, pinned: !chat.pinned } : chat)),
    );
    const target = chats.find((chat) => chat.id === id);
    log.info("chat", `${target?.pinned ? "Unpinned" : "Pinned"} conversation`, target?.title ?? id);
    notify(target?.pinned ? "Thread unpinned" : "Thread pinned to the top");
  };

  const handleToggleArchive = (id: string) => {
    setChats((previous) =>
      previous.map((chat) => (chat.id === id ? { ...chat, archived: !chat.archived } : chat)),
    );
    const target = chats.find((chat) => chat.id === id);
    if (target && !target.archived && activeChatId === id) setActiveChatId("new");
    log.info("chat", `${target?.archived ? "Restored" : "Archived"} conversation`, target?.title ?? id);
    notify(target?.archived ? "Thread restored" : "Thread archived");
  };

  const handleEditMessage = (id: string) => {
    const list = threads[activeChatId] ?? [];
    const index = list.findIndex((message) => message.id === id);
    if (index === -1) return;
    const target = list[index];
    if (target.role !== "user") return;
    stopGeneration(false);
    setInput(target.content);
    setAttachments(target.attachments ?? []);
    setThreads((previous) => ({
      ...previous,
      [activeChatId]: (previous[activeChatId] ?? []).slice(0, index),
    }));
    log.debug(
      "ui",
      "Message reopened for editing",
      `branch point=${index} · ${list.length - index} message${list.length - index === 1 ? "" : "s"} truncated`,
    );
    notify("Editing prompt · sending will branch the thread");
    window.setTimeout(() => textareaRef.current?.focus(), 60);
  };

  const handleOpenArtifact = (artifact: Artifact) => {
    setCanvasArtifact(artifact);
    log.debug("artifacts", "Artifact opened in canvas", `${artifact.type} · ${artifact.title}`);
  };

  const handleAttachFiles = (files: FileList | null) => {
    if (!files || files.length === 0) return;
    const next = Array.from(files)
      .slice(0, 5)
      .map((file) => ({
        id: `file-${Date.now()}-${Math.random().toString(36).slice(2, 7)}`,
        name: file.name,
        size: file.size,
        kind: fileKind(file),
        preview: file.type.startsWith("image/") ? URL.createObjectURL(file) : undefined,
      }));
    setAttachments((previous) => [...previous, ...next].slice(0, 5));
    next.forEach((attachment) =>
      log.debug("files", `Attachment staged · ${attachment.name}`, `${attachment.kind} · ${attachment.size} bytes`),
    );
    notify(`${next.length} file${next.length > 1 ? "s" : ""} attached`);
  };

  const handleRemoveAttachment = (id: string) => {
    setAttachments((previous) => {
      const target = previous.find((attachment) => attachment.id === id);
      if (target?.preview) URL.revokeObjectURL(target.preview);
      return previous.filter((attachment) => attachment.id !== id);
    });
  };

  const handleToggleCapability = (key: keyof Capabilities) => {
    setCapabilities((previous) => {
      const next = { ...previous, [key]: !previous[key] };
      const labels: Record<keyof Capabilities, string> = {
        webSearch: "Web search",
        codeExecution: "Code interpreter",
        deepResearch: "Deep research",
        memory: "Cognitive memory",
        extendedThinking: "Reasoning trace",
        artifacts: "Artifacts",
        voiceReplies: "Voice replies",
      };
      notify(`${labels[key]} ${next[key] ? "enabled" : "disabled"}`);
      return next;
    });
  };

  const handleModelSelect = (option: ModelOption) => {
    setModel(option);
    log.info(
      "catalog",
      `Model switched · ${option.name}`,
      `provider=${option.provider} · context=${option.context} · source=${option.source ?? "curated"}`,
    );
    notify(`Now thinking with ${option.name}`);
  };

  const handleResetWorkspace = () => {
    stopGeneration(false);
    clearWorkspace();
    setCanvasArtifact(null);
    setChats(SEED_CHATS);
    setThreads({ ...SEED_THREADS, new: [] });
    setActiveChatId("new");
    setModel(CURATED_MODELS[0]);
    setCapabilities(DEFAULT_CAPABILITIES);
    setEffort("auto");
    setInput("");
    setAttachments([]);
    setMode("auto");
    setSettingsOpen(false);
    log.info("workspace", "Demo workspace reset", "local storage cleared · seed threads restored");
    notify("Nexus demo workspace reset");
  };

  const handleClearChat = () => {
    stopGeneration(false);
    if (activeChatId !== "new") {
      setChats((previous) => previous.filter((chat) => chat.id !== activeChatId));
      setThreads((previous) => {
        const next = { ...previous };
        delete next[activeChatId];
        return next;
      });
      setActiveChatId("new");
    }
    setInput("");
    setAttachments([]);
    setSettingsOpen(false);
    notify("Conversation cleared");
  };

  const handleExport = () => {
    const transcript = currentMessages
      .map((message) => {
        const author = message.role === "user" ? "You" : `Nexus (${message.model ?? "Nexus Core"})`;
        const calls =
          message.toolCalls && message.toolCalls.length > 0
            ? `\n\n_Tools: ${message.toolCalls.map((tool) => tool.label).join(", ")}_`
            : "";
        const sources =
          message.sources && message.sources.length > 0
            ? `\n\nSources:\n${message.sources.map((source) => `- [${source.title}](${source.url})`).join("\n")}`
            : "";
        return `## ${author}\n\n${message.content}${calls}${sources}`;
      })
      .join("\n\n---\n\n");
    const body = `# ${currentTitle}\n\n_Exported from Nexus Chat · ${new Date().toLocaleString()}_\n\n${transcript || "_No messages in this conversation yet._"}\n`;
    const blob = new Blob([body], { type: "text/markdown" });
    const url = URL.createObjectURL(blob);
    const link = document.createElement("a");
    link.href = url;
    link.download = `${currentTitle.toLowerCase().replace(/[^a-z0-9]+/g, "-").slice(0, 48) || "nexus-chat"}.md`;
    link.click();
    URL.revokeObjectURL(url);
    log.info("share", "Transcript exported", `format=markdown · ${currentMessages.length} messages`);
    notify("Transcript exported as Markdown");
  };

  useEffect(() => {
    const onKeyDown = (event: KeyboardEvent) => {
      const modifier = event.metaKey || event.ctrlKey;
      const key = event.key.toLowerCase();
      if (modifier && key === "k") {
        event.preventDefault();
        setPaletteOpen(true);
      } else if (modifier && key === "b") {
        event.preventDefault();
        setSidebarOpen((value) => !value);
      } else if (modifier && event.shiftKey && key === "o") {
        event.preventDefault();
        handleNewChat();
      } else if (modifier && key === ",") {
        event.preventDefault();
        openSettings("appearance");
      } else if (modifier && key === "j") {
        event.preventDefault();
        openSettings("developer");
      } else if (modifier && event.shiftKey && key === "l") {
        event.preventDefault();
        appearance.toggleTheme();
      } else if (modifier && key === "f") {
        event.preventDefault();
        setPaletteOpen(true);
      } else if (!modifier && event.key === "/") {
        const target = event.target as HTMLElement | null;
        const isField =
          target?.tagName === "INPUT" ||
          target?.tagName === "TEXTAREA" ||
          target?.isContentEditable;
        if (!isField) {
          event.preventDefault();
          textareaRef.current?.focus();
        }
      }
    };
    window.addEventListener("keydown", onKeyDown);
    return () => window.removeEventListener("keydown", onKeyDown);
  });

  const composerProps = {
    value: input,
    onChange: setInput,
    onSend: () => handleSend(),
    isStreaming,
    onStop: () => stopGeneration(),
    model,
    mode,
    onModeChange: setMode,
    capabilities,
    onToggleCapability: handleToggleCapability,
    effort,
    onEffortChange: setEffort,
    attachments,
    onAttachFiles: handleAttachFiles,
    onRemoveAttachment: handleRemoveAttachment,
    textareaRef,
    onOpenModels: () => setModelsOpen(true),
  };

  return (
    <div className="flex h-dvh w-full overflow-hidden bg-paper text-ink">
      <Sidebar
        open={sidebarOpen}
        chats={chats}
        modelCount={catalog.models.length}
        liveModels={catalog.status === "live"}
        searchIndex={searchIndex}
        activeChatId={activeChatId}
        onClose={() => setSidebarOpen(false)}
        onNewChat={handleNewChat}
        onSelectChat={handleSelectChat}
        onRenameChat={(id) => {
          const target = chats.find((chat) => chat.id === id) ?? null;
          setRenameTarget(target);
        }}
        onDeleteChat={(id) => {
          const target = chats.find((chat) => chat.id === id) ?? null;
          setDeleteTarget(target);
        }}
        onOpenModels={() => setModelsOpen(true)}
        onOpenPrompts={() => setPromptsOpen(true)}
        onOpenArtifacts={() => setArtifactsOpen(true)}
        onOpenSettings={() => openSettings("assistant")}
        onTogglePin={handleTogglePin}
        onToggleArchive={handleToggleArchive}
        onOpenDeveloper={() => openSettings("developer")}
        onOpenShortcuts={() => setShortcutsOpen(true)}
        onOpenPalette={() => setPaletteOpen(true)}
        theme={appearance.resolvedTheme}
        onToggleTheme={appearance.toggleTheme}
      />

      <main className="flex min-w-0 flex-1 flex-col">
        <ChatHeader
          title={currentTitle}
          model={model}
          models={catalog.models}
          catalogStatus={catalog.status}
          sidebarOpen={sidebarOpen}
          onToggleSidebar={() => setSidebarOpen((value) => !value)}
          onModelChange={handleModelSelect}
          onOpenModels={() => setModelsOpen(true)}
          onOpenSettings={() => openSettings("assistant")}
          onOpenShare={() => setShareOpen(true)}
          onOpenPalette={() => setPaletteOpen(true)}
          theme={appearance.resolvedTheme}
          onToggleTheme={appearance.toggleTheme}
        />

        {isEmpty ? (
          <div className="thin-scroll min-h-0 flex-1 overflow-y-auto">
            <Welcome
              composer={<Composer variant="hero" {...composerProps} />}
              modelCount={catalog.models.length}
              liveModels={catalog.status === "live"}
              onSuggestion={(prompt, suggestionMode) => handleSend(prompt, suggestionMode)}
              onOpenPrompts={() => setPromptsOpen(true)}
            />
          </div>
        ) : (
          <>
            <div ref={scrollRef} className="thin-scroll min-h-0 flex-1 overflow-y-auto">
              <div key={activeChatId} className="canvas-glow page-in min-h-full px-3 pb-7 pt-6 sm:px-6 sm:pt-8">
                <div className="thread-list mx-auto w-full max-w-[770px] space-y-8">
                  {searchJump?.chatId === activeChatId && (
                    <div className="flex items-center gap-2 rounded-lg border border-[#ecd9c9] bg-[#fdf3ea] px-3 py-2">
                      <Search size={12} className="text-[#b0502a]" />
                      <p className="min-w-0 flex-1 truncate text-[10.5px] text-[#8a5a42]">
                        Match highlighted for{" "}
                        <span className="font-semibold">“{searchJump.term}”</span>
                      </p>
                      <button
                        type="button"
                        onClick={() => setSearchJump(null)}
                        className="rounded px-1.5 py-0.5 font-mono text-[8px] uppercase tracking-[0.06em] text-[#a08a76] transition hover:bg-[#f6e5d8] hover:text-ink"
                      >
                        dismiss
                      </button>
                    </div>
                  )}
                  {currentMessages.map((message, index) => (
                    <ChatMessage
                      key={message.id}
                      message={message}
                      isLast={index === currentMessages.length - 1}
                      canRegenerate={
                        !isStreaming &&
                        message.role === "assistant" &&
                        index === currentMessages.length - 1
                      }
                      onRegenerate={handleRegenerate}
                      onFollowUp={(prompt) => handleSend(prompt, "auto")}
                      onOpenArtifact={handleOpenArtifact}
                      onEditMessage={handleEditMessage}
                      highlighted={
                        searchJump?.chatId === activeChatId &&
                        searchJump.messageId === message.id
                      }
                    />
                  ))}
                  <div className="flex flex-wrap items-center justify-between gap-2 border-t border-line/70 pt-3">
                    <span className="flex items-center gap-2 font-mono text-[8px] uppercase tracking-[0.11em] text-[#a89f91]">
                      <MessageSquare size={9} /> {currentMessages.length} messages
                      <span className="text-[#c9c0b1]">·</span>
                      <span className="flex items-center gap-1.5 normal-case tracking-normal">
                        <span className="relative h-[3px] w-16 overflow-hidden rounded-full bg-[#e7e0d3]">
                          <span
                            className="absolute inset-y-0 left-0 rounded-full bg-gradient-to-r from-[#f0a177] to-[#e0552c] transition-all duration-500"
                            style={{ width: `${Math.max(contextRatio * 100, 3)}%` }}
                          />
                        </span>
                        <span className="tabular-nums">
                          {contextTokens >= 1000
                            ? `${(contextTokens / 1000).toFixed(1)}K`
                            : contextTokens}{" "}
                          / {model.context}
                        </span>
                      </span>
                    </span>
                    <span className="flex items-center gap-1.5 font-mono text-[8px] uppercase tracking-[0.11em] text-[#a89f91]">
                      <span className="h-1 w-1 rounded-full bg-mint" />
                      saved locally
                      <span className="text-[#c9c0b1]">·</span>
                      <Sparkles size={9} className="text-[#c38161]" /> Nexus Cortex
                    </span>
                  </div>
                </div>
              </div>
            </div>
            <div className="shrink-0 bg-gradient-to-t from-paper via-paper to-paper/0 px-3 pb-2 pt-1 sm:px-6">
              <div className="mx-auto w-full max-w-[770px]">
                <Composer variant="thread" {...composerProps} />
              </div>
            </div>
          </>
        )}
      </main>

      {modelsOpen && (
        <ModelLibrary
          selectedModel={model}
          models={catalog.models}
          status={catalog.status}
          updatedAt={catalog.updatedAt}
          isRefreshing={catalog.isRefreshing}
          onRefresh={catalog.refresh}
          onSelect={(option) => {
            handleModelSelect(option);
            setModelsOpen(false);
          }}
          onClose={() => setModelsOpen(false)}
        />
      )}
      {promptsOpen && (
        <PromptLibrary
          onUse={(prompt) => {
            setInput(prompt);
            setPromptsOpen(false);
            window.setTimeout(() => textareaRef.current?.focus(), 60);
          }}
          onClose={() => setPromptsOpen(false)}
        />
      )}
      {artifactsOpen && <ArtifactsDialog onClose={() => setArtifactsOpen(false)} />}
      {shortcutsOpen && <ShortcutsDialog onClose={() => setShortcutsOpen(false)} />}
      {shareOpen && (
        <ShareDialog
          title={currentTitle}
          onExport={handleExport}
          onClose={() => setShareOpen(false)}
        />
      )}
      {renameTarget && (
        <RenameDialog
          currentTitle={renameTarget.title}
          onClose={() => setRenameTarget(null)}
          onSave={(title) => {
            setChats((previous) =>
              previous.map((chat) => (chat.id === renameTarget.id ? { ...chat, title } : chat)),
            );
            setRenameTarget(null);
            notify("Conversation renamed");
          }}
        />
      )}
      {deleteTarget && (
        <DeleteDialog
          title={deleteTarget.title}
          onClose={() => setDeleteTarget(null)}
          onConfirm={() => {
            stopGeneration(false);
            setChats((previous) => previous.filter((chat) => chat.id !== deleteTarget.id));
            setThreads((previous) => {
              const next = { ...previous };
              delete next[deleteTarget.id];
              return next;
            });
            if (activeChatId === deleteTarget.id) setActiveChatId("new");
            setDeleteTarget(null);
            notify("Conversation deleted");
          }}
        />
      )}
      <SettingsDrawer
        open={settingsOpen}
        tab={settingsTab}
        provider={provider.provider}
        providerStatus={provider.status}
        providerMessage={provider.statusMessage}
        onProviderChange={provider.update}
        onProviderPreset={provider.applyPreset}
        onTestProvider={provider.test}
        model={model}
        catalogStatus={catalog.status}
        modelCount={catalog.models.length}
        capabilities={capabilities}
        effort={effort}
        appearance={appearance.appearance}
        resolvedTheme={appearance.resolvedTheme}
        onTabChange={setSettingsTab}
        onClose={() => setSettingsOpen(false)}
        onOpenModels={() => setModelsOpen(true)}
        onOpenShortcuts={() => setShortcutsOpen(true)}
        onToggleCapability={handleToggleCapability}
        onEffortChange={setEffort}
        onThemeChange={appearance.setTheme}
        onAccentChange={appearance.setAccent}
        onDensityChange={appearance.setDensity}
        onMotionChange={appearance.setMotion}
        onGlassChange={appearance.setGlass}
        onClearChat={handleClearChat}
        onResetWorkspace={handleResetWorkspace}
      />
      <CommandPalette
        open={paletteOpen}
        chats={chats}
        onClose={() => setPaletteOpen(false)}
        onNewChat={handleNewChat}
        onSelectChat={handleSelectChat}
        onOpenModels={() => setModelsOpen(true)}
        onOpenPrompts={() => setPromptsOpen(true)}
        onOpenSettings={() => openSettings("assistant")}
        onOpenDeveloper={() => openSettings("developer")}
        onOpenShortcuts={() => setShortcutsOpen(true)}
        onOpenShare={() => setShareOpen(true)}
        theme={appearance.resolvedTheme}
        onToggleTheme={appearance.toggleTheme}
        activeChatId={activeChatId}
        activeChat={activeChat}
        onTogglePin={handleTogglePin}
        onToggleArchive={handleToggleArchive}
      />
      <CanvasPanel
        artifact={canvasArtifact}
        model={model.name}
        onClose={() => setCanvasArtifact(null)}
        onPrompt={(prompt) => handleSend(prompt, "auto")}
      />
      {toast && <Toast message={toast} />}
    </div>
  );
}
