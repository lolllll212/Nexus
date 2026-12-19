import { useCallback, useEffect, useRef, useState } from 'react';
import { nexusChatStream, nexusJson, type ChatStreamEvent, type CompactionReport, undoFileOperation, editSystemPrompt } from '../api';
import {
  decideComputerUseApproval,
  fetchComputerUseApprovals,
  setComputerUseKillSwitch,
  type ComputerUseApproval,
  type ComputerUseKillSwitch,
} from '../api';
import {
  AUTO_MODEL_ID,
  FALLBACK_CATALOG,
  fetchModelCatalog,
  getModelById,
  getStoredCapabilities,
  getStoredModelId,
  modelSupports,
  resolveSelectedModelId,
  saveCapabilities,
  saveStoredModelId,
} from '../data/modelCatalog';
import type { MediaAttachment } from '../components/workspace/QueryConsole';
import type {
  AgentStatus,
  ChatCapabilities,
  ChatExecutionMetadata,
  ChatQualityMetadata,
  ChatSessionRecord,
  ChatSessionSummary,
  ConversationalMessage,
  ModelCatalog,
  TaskDifficulty,
} from '../types';
import {
  appendChatMessages,
  clearChatSessions,
  conversationalToStored,
  deleteChatSession,
  getChatSession,
  isWelcomeMessage,
  listChatSessions,
  newSessionId,
  renameChatSession,
  rewindChatSession,
  storedToConversational,
  summaryFromRecord,
  type HistorySource,
} from '../utils/chatHistory';
import {
  getVoicePreferences,
  saveVoicePreferences,
  speakWithStatus,
  stopAnySpeaking,
  type VoicePreferences,
} from '../utils/voiceManager';

export type StandaloneChatAction = 'GRAPH' | 'CODE' | 'RESEARCH';

interface QueuedChatCommand {
  id: string;
  query: string;
  actionType: StandaloneChatAction;
  userMessage: ConversationalMessage;
  model: string;
  capabilities: ChatCapabilities;
  sessionId: string;
  imageUrls?: string[];
}

interface CheckpointRecord {
  step: number;
  tool_id: string;
  tool_name: string;
  target: string | null;
  status: string;
  ok: boolean;
  summary: string;
  ts: number;
}

interface ArtifactRecord {
  id: string;
  kind: string;
  title: string;
  content: string;
  language: string;
  metadata: Record<string, unknown>;
  created_at: number;
}

function createChatWelcomeMessage(): ConversationalMessage {
  return {
    id: `chat-init-${Date.now()}`,
    role: 'assistant',
    content:
      'Hi, I’m Nexus Chat — the standalone Claude-style surface for practical answers, coding help, file work, repository building, research, tools, voice, and backend-saved history. What should we solve first?',
    timestamp: new Date().toLocaleTimeString(),
    toolsUsed: ['chat_ready'],
    difficulty: 'low',
    status: 'complete',
  };
}

function sanitizeThinking(text: string): string {
  if (!text) return '';
  let cleaned = text.replace(/\r\n/g, '\n');
  const finalAnswerMatch = cleaned.match(/final\s+answer\s*:/i);
  if (finalAnswerMatch?.index !== undefined) {
    cleaned = cleaned.slice(0, finalAnswerMatch.index);
  }
  return cleaned
    .split('\n')
    .filter((line) => !/TOOL_CALL\s*:/i.test(line))
    .join('\n')
    .replace(/^\s*(thought|thinking|reasoning)\s*:\s*/i, '')
    .replace(/\n{3,}/g, '\n\n')
    .trim();
}

const DEFAULT_MEDIA_QUESTION = 'Describe this visual scene and identify key elements';

/** Response of POST /api/multimodal/facts — measured values only. */
interface MediaFacts {
  ok: boolean;
  kind: 'image' | 'video' | 'audio' | 'text' | 'binary';
  filename: string;
  mime: string;
  size_bytes: number;
  sha256: string;
  notes: string[];
  image?: {
    width: number;
    height: number;
    format: string | null;
    mode: string;
    aspect_ratio: string;
    average_luminance: number;
    contrast: number;
    palette: Array<{ hex: string; rgb: number[]; percentage: number; name: string }>;
    grid_average_colors: Record<string, { average_hex: string; average_luminance: number }>;
  };
  video?: {
    container: string;
    duration_seconds?: number;
    width?: number;
    height?: number;
    aspect_ratio?: string;
  };
  text?: { characters: number; lines: number; preview: string; truncated: boolean };
  prompt_context: string;
}

/** Encode an image file as a JPEG data URL for native vision models.
 *  Downscales to 1568px so the request stays inside provider limits — the
 *  pixels themselves are untouched apart from scaling. */
async function fileToVisionDataUrl(file: File, maxDimension = 1568): Promise<string> {
  const readAsDataUrl = () =>
    new Promise<string>((resolve, reject) => {
      const reader = new FileReader();
      reader.onload = () => resolve(String(reader.result ?? ''));
      reader.onerror = () => reject(reader.error ?? new Error('FileReader failed'));
      reader.readAsDataURL(file);
    });

  if (typeof createImageBitmap !== 'function') return readAsDataUrl();
  try {
    const bitmap = await createImageBitmap(file);
    const scale = Math.min(1, maxDimension / Math.max(bitmap.width, bitmap.height));
    const width = Math.max(1, Math.round(bitmap.width * scale));
    const height = Math.max(1, Math.round(bitmap.height * scale));
    const canvas = document.createElement('canvas');
    canvas.width = width;
    canvas.height = height;
    const ctx = canvas.getContext('2d');
    if (!ctx) {
      bitmap.close?.();
      return readAsDataUrl();
    }
    ctx.fillStyle = '#ffffff';
    ctx.fillRect(0, 0, width, height);
    ctx.drawImage(bitmap, 0, 0, width, height);
    bitmap.close?.();
    return canvas.toDataURL('image/jpeg', 0.85);
  } catch {
    return readAsDataUrl();
  }
}

function difficultyForQuery(query: string): TaskDifficulty {
  const q = query.toLowerCase();
  if (q.includes('security') || q.includes('critical') || q.includes('threat') || q.includes('hardening')) {
    return 'critical';
  }
  if (
    q.includes('code') ||
    q.includes('debug') ||
    q.includes('python') ||
    q.includes('typescript') ||
    q.includes('repository') ||
    q.includes('repo')
  ) {
    return 'high';
  }
  if (q.includes('research') || q.includes('compare') || q.includes('image') || q.includes('video')) {
    return 'medium';
  }
  return 'low';
}

export function useStandaloneChatController() {
  const [modelCatalog, setModelCatalog] = useState<ModelCatalog>(FALLBACK_CATALOG);
  const [selectedModelId, setSelectedModelId] = useState<string>(() => getStoredModelId());
  const [capabilities, setCapabilities] = useState<ChatCapabilities>(() => getStoredCapabilities());
  const [voicePreferences, setVoicePreferences] = useState<VoicePreferences>(() => getVoicePreferences());
  const [agentStatus, setAgentStatus] = useState<AgentStatus>('idle');
  const [speakingMessageId, setSpeakingMessageId] = useState<string | null>(null);
  const [messages, setMessages] = useState<ConversationalMessage[]>(() => [createChatWelcomeMessage()]);
  const [sessions, setSessions] = useState<ChatSessionSummary[]>([]);
  const [historySource, setHistorySource] = useState<HistorySource>('local');
  const [currentSessionId, setCurrentSessionId] = useState<string>(() => newSessionId());
  const [isHistoryLoading, setIsHistoryLoading] = useState(false);
  const [queuedCount, setQueuedCount] = useState(0);
  const [checkpoints, setCheckpoints] = useState<CheckpointRecord[]>([]);
  const [artifacts, setArtifacts] = useState<ArtifactRecord[]>([]);
  // Latest context-compaction report from the stream, or null when none has
  // happened this turn. Cleared on every new turn so a stale pill never lies.
  const [compaction, setCompaction] = useState<CompactionReport | null>(null);
  const [animatingTool, setAnimatingTool] = useState<{ toolId: string; toolName: string; target: string | null } | null>(null);
  const [attachments, setAttachments] = useState<MediaAttachment[]>([]);
  const [attachError, setAttachError] = useState<string>('');
  // Desktop actions waiting for a human decision, and the brake state.
  // The agent can ask to move the mouse or type; only a person can say yes.
  const [computerApprovals, setComputerApprovals] = useState<ComputerUseApproval[]>([]);
  const [computerKillSwitch, setComputerKillSwitch] = useState<ComputerUseKillSwitch | null>(null);
  const [computerUseEnabled, setComputerUseEnabled] = useState<boolean>(false);
  const [computerUseError, setComputerUseError] = useState<string>('');

  const commandQueueRef = useRef<QueuedChatCommand[]>([]);
  const startTimeRef = useRef<number>(0);
  // Tokens the provider reports for THIS turn. Stats belong to the message that
  // produced them; a shared counter painted every bubble "0 tok / 0.0s".
  const turnTokensRef = useRef(0);
  const isProcessingRef = useRef(false);
  const activeControllerRef = useRef<AbortController | null>(null);
  const speechGatesQueueRef = useRef(false);
  const selectedModelIdRef = useRef(selectedModelId);
  const modelCatalogRef = useRef(modelCatalog);
  const capabilitiesRef = useRef(capabilities);
  const voicePreferencesRef = useRef(voicePreferences);
  const currentSessionIdRef = useRef(currentSessionId);
  const agentStatusRef = useRef(agentStatus);
  const stopSpeakingRef = useRef<() => void>(() => {});
  const messagesRef = useRef(messages);

  useEffect(() => {
    selectedModelIdRef.current = selectedModelId;
  }, [selectedModelId]);

  useEffect(() => {
    modelCatalogRef.current = modelCatalog;
  }, [modelCatalog]);

  useEffect(() => {
    capabilitiesRef.current = capabilities;
  }, [capabilities]);

  useEffect(() => {
    voicePreferencesRef.current = voicePreferences;
  }, [voicePreferences]);

  useEffect(() => {
    currentSessionIdRef.current = currentSessionId;
  }, [currentSessionId]);

  useEffect(() => {
    messagesRef.current = messages;
  }, [messages]);

  useEffect(() => {
    agentStatusRef.current = agentStatus;
    if (agentStatus !== 'speaking') setSpeakingMessageId(null);
  }, [agentStatus]);

  useEffect(
    () => () => {
      activeControllerRef.current?.abort();
      stopAnySpeaking();
    },
    [],
  );

  // ---- Computer use: the desktop gate -------------------------------------
  //
  // The agent may ask to drive the desktop. Every such request waits for a
  // human decision, so the surface has to show it. We poll while the turn is
  // running (and while something is pending) so the approval card appears as
  // soon as the request exists.
  const pollComputerUse = useCallback(async () => {
    try {
      const payload = await fetchComputerUseApprovals();
      setComputerApprovals(payload.approvals || []);
      setComputerKillSwitch(payload.kill_switch || null);
      setComputerUseEnabled(Boolean(payload.enabled));
      setComputerUseError('');
    } catch (err: any) {
      // A deployment without the gate configured is not an error worth
      // shouting about - the panel simply stays empty.
      setComputerUseError(String(err?.message || err));
    }
  }, []);

  useEffect(() => {
    void pollComputerUse();
  }, [pollComputerUse]);

  useEffect(() => {
    const streaming = agentStatus === 'thinking';
    if (!streaming && computerApprovals.length === 0) return;
    const timer = window.setInterval(() => {
      void pollComputerUse();
    }, 1500);
    return () => window.clearInterval(timer);
  }, [agentStatus, computerApprovals.length, pollComputerUse]);

  const handleComputerApproval = useCallback(
    async (requestId: string, decision: 'approved' | 'denied') => {
      try {
        await decideComputerUseApproval(requestId, decision);
        await pollComputerUse();
      } catch (err: any) {
        setComputerUseError(String(err?.message || err));
      }
    },
    [pollComputerUse],
  );

  const handleComputerKillSwitch = useCallback(
    async (engaged: boolean) => {
      try {
        await setComputerUseKillSwitch(
          engaged,
          engaged ? 'pulled from the chat surface' : '',
        );
        await pollComputerUse();
      } catch (err: any) {
        setComputerUseError(String(err?.message || err));
      }
    },
    [pollComputerUse],
  );

  const handleModelChange = useCallback((modelId: string) => {
    const saved = saveStoredModelId(modelId);
    selectedModelIdRef.current = saved;
    setSelectedModelId(saved);
  }, []);

  const handleCapabilitiesChange = useCallback((next: ChatCapabilities) => {
    const saved = saveCapabilities(next);
    capabilitiesRef.current = saved;
    setCapabilities(saved);
    if (!saved.voiceReplies && agentStatusRef.current === 'speaking') {
      stopSpeakingRef.current();
    }
  }, []);

  const handleVoicePreferencesChange = useCallback((preferences: VoicePreferences) => {
    const saved = saveVoicePreferences(preferences);
    voicePreferencesRef.current = saved;
    setVoicePreferences(saved);
  }, []);

  const refreshHistory = useCallback(async (): Promise<void> => {
    setIsHistoryLoading(true);
    try {
      const result = await listChatSessions('', 100);
      setSessions(result.sessions);
      setHistorySource(result.source);
    } finally {
      setIsHistoryLoading(false);
    }
  }, []);

  const upsertSessionSummary = useCallback((record: ChatSessionRecord) => {
    const summary = summaryFromRecord(record);
    setSessions((prev) =>
      [summary, ...prev.filter((session) => session.id !== summary.id)].sort(
        (a, b) => new Date(b.updated_at).getTime() - new Date(a.updated_at).getTime(),
      ),
    );
  }, []);

  const startFreshSession = useCallback((): string => {
    const sessionId = newSessionId();
    currentSessionIdRef.current = sessionId;
    setCurrentSessionId(sessionId);
    setMessages([createChatWelcomeMessage()]);
    setSpeakingMessageId(null);
    return sessionId;
  }, []);

  const prepareForSessionSwitch = useCallback((): boolean => {
    if (commandQueueRef.current.length > 0) return false;
    if (agentStatusRef.current === 'thinking' || agentStatusRef.current === 'listening') return false;
    if (isProcessingRef.current && !speechGatesQueueRef.current) return false;
    if (agentStatusRef.current === 'speaking') stopSpeakingRef.current();
    return !isProcessingRef.current;
  }, []);

  const handleNewChat = useCallback(async (): Promise<boolean> => {
    if (!prepareForSessionSwitch()) return false;
    startFreshSession();
    return true;
  }, [prepareForSessionSwitch, startFreshSession]);

  const handleOpenSession = useCallback(
    async (sessionId: string): Promise<boolean> => {
      if (sessionId === currentSessionIdRef.current && sessions.some((session) => session.id === sessionId)) {
        return true;
      }
      if (!prepareForSessionSwitch()) return false;

      setIsHistoryLoading(true);
      try {
        const result = await getChatSession(sessionId);
        if (!result.session) return false;
        setHistorySource(result.source);
        currentSessionIdRef.current = result.session.id;
        setCurrentSessionId(result.session.id);
        const restored = result.session.messages.map(storedToConversational);
        setMessages(restored.length > 0 ? restored : [createChatWelcomeMessage()]);
        setSpeakingMessageId(null);
        return true;
      } finally {
        setIsHistoryLoading(false);
      }
    },
    [prepareForSessionSwitch, sessions],
  );

  const handleRenameSession = useCallback(
    async (sessionId: string, title: string): Promise<boolean> => {
      const result = await renameChatSession(sessionId, title);
      if (!result.session) return false;
      setHistorySource(result.source);
      upsertSessionSummary(result.session);
      return true;
    },
    [upsertSessionSummary],
  );

  const handleDeleteSession = useCallback(
    async (sessionId: string): Promise<boolean> => {
      const deletingCurrent = sessionId === currentSessionIdRef.current;
      if (deletingCurrent && !prepareForSessionSwitch()) return false;

      const result = await deleteChatSession(sessionId);
      if (!result.deleted) return false;
      setHistorySource(result.source);
      setSessions((prev) => prev.filter((session) => session.id !== sessionId));
      if (deletingCurrent) startFreshSession();
      return true;
    },
    [prepareForSessionSwitch, startFreshSession],
  );

  const handleClearHistory = useCallback(async (): Promise<boolean> => {
    if (!prepareForSessionSwitch()) return false;
    const result = await clearChatSessions();
    setHistorySource(result.source);
    setSessions([]);
    startFreshSession();
    return true;
  }, [prepareForSessionSwitch, startFreshSession]);

  useEffect(() => {
    let cancelled = false;
    void fetchModelCatalog().then((catalog) => {
      if (cancelled) return;
      setModelCatalog(catalog);
      const resolved = resolveSelectedModelId(catalog, selectedModelIdRef.current);
      selectedModelIdRef.current = resolved;
      setSelectedModelId(resolved);
      saveStoredModelId(resolved);
    });
    return () => {
      cancelled = true;
    };
  }, []);

  useEffect(() => {
    void refreshHistory();
  }, [refreshHistory]);

  const processNextCommand = useCallback(() => {
    if (commandQueueRef.current.length === 0) {
      isProcessingRef.current = false;
      activeControllerRef.current = null;
      setQueuedCount(0);
      setAgentStatus('idle');
      return;
    }

    const next = commandQueueRef.current.shift()!;
    setQueuedCount(commandQueueRef.current.length);
    const generationController = new AbortController();
    activeControllerRef.current = generationController;
    isProcessingRef.current = true;
    setAgentStatus('thinking');
    startTimeRef.current = Date.now();

    setCheckpoints([]);
    setArtifacts([]);
    setCompaction(null);
    turnTokensRef.current = 0;

    const diff = difficultyForQuery(next.query);
    const userMsg = next.userMessage;
    const assistantId = `ai-${next.id}`;
    const initialModelSource = next.model === 'auto' ? 'nexus-default' : 'nvidia-nim';

    setMessages((prev) => [
      ...prev,
      {
        id: assistantId,
        role: 'assistant',
        content: 'Connecting to Nexus…',
        timestamp: new Date().toLocaleTimeString(),
        toolsUsed: [],
        difficulty: diff,
        model: next.model,
        modelSource: initialModelSource,
        thinking: '',
        status: 'streaming',
      },
    ]);

    void (async () => {
      let finalAnswer = '';
      let finalModel = next.model;
      let finalModelSource = initialModelSource;
      let thinkingTrace = '';
      let streamSucceeded = false;
      let generationStopped = false;
      let finalExecution: ChatExecutionMetadata | undefined;
      let finalQuality: ChatQualityMetadata | undefined;
      const toolsUsed = new Set<string>();

      try {
        let answerReceived = false;
        await nexusChatStream(
          next.query,
          next.actionType === 'CODE' ? 'coding' : 'general',
          (event) => {
            if (event.model) finalModel = event.model;
            if (event.model_source) finalModelSource = event.model_source;
            if (event.execution) finalExecution = event.execution;
            if (event.quality) finalQuality = event.quality;
            if (event.type === 'tool_call' && event.tool_id) toolsUsed.add(event.tool_id);

            if (event.type === 'checkpoint' && event.step != null) {
              const step = event.step;
              setCheckpoints((prev) => [
                ...prev,
                {
                  step,
                  tool_id: event.tool_id || 'tool',
                  tool_name: event.tool_name || 'tool',
                  target: event.target ?? null,
                  status: event.status || 'done',
                  ok: event.ok !== false,
                  summary: event.summary || '',
                  ts: event.ts || Date.now(),
                },
              ]);
            }

            if (event.type === 'artifact' && event.artifact) {
              const artifact = event.artifact;
              setArtifacts((prev) => [...prev, artifact]);
            }

            // Context compaction is visible while it happens: the backend emits
            // `start` before folding old observations and `done` with the real
            // counts, so the pill shows live progress instead of a spinner.
            if (event.type === 'compaction' && event.phase) {
              const dropped = event.dropped ?? 0;
              const kept = event.kept ?? 0;
              setCompaction({
                phase: event.phase,
                dropped,
                kept,
                total: event.total ?? dropped + kept,
                trigger: event.trigger || 'token_budget',
                summary_chars: event.summary_chars ?? 0,
                used_llm: event.used_llm === true,
                elapsed_ms: event.elapsed_ms ?? 0,
                ts: event.ts || Date.now(),
              });
            }

            if (event.type === 'tool_start') {
              setAnimatingTool({
                toolId: event.tool_id || '',
                toolName: event.tool_name || 'tool',
                target: event.target ?? null,
              });
            }

            if (event.type === 'tool_end') {
              setAnimatingTool(null);
            }

            if (event.type === 'metadata') {
              let reportedTokens = 0;
              (event.usage || []).forEach((u) => {
                if (u && typeof u.total_tokens === 'number') reportedTokens += u.total_tokens;
              });
              turnTokensRef.current += reportedTokens;
              const tokens = turnTokensRef.current;
              const elapsedSeconds = Number(
                ((Date.now() - startTimeRef.current) / 1000).toFixed(1),
              );
              setMessages((prev) =>
                prev.map((item) =>
                  item.id === assistantId
                    ? {
                        ...item,
                        tokens,
                        elapsedSeconds,
                        execution: finalExecution,
                        quality: finalQuality,
                      }
                    : item,
                ),
              );
            }

            if (event.type === 'thought' && next.capabilities.extendedThinking && event.content) {
              const piece = sanitizeThinking(event.content);
              if (piece) {
                if (!thinkingTrace || piece.startsWith(thinkingTrace)) {
                  thinkingTrace = piece;
                } else if (!thinkingTrace.includes(piece)) {
                  thinkingTrace = `${thinkingTrace}\n\n${piece}`;
                }
              }
            }

            if (
              event.type === 'start' ||
              event.type === 'thought' ||
              event.type === 'tool_call' ||
              event.type === 'quality_repair' ||
              event.type === 'continuation'
            ) {
              setMessages((prev) =>
                prev.map((item) =>
                  item.id === assistantId
                    ? {
                        ...item,
                        content:
                          event.type === 'thought'
                            ? 'Nexus is reasoning…'
                            : event.type === 'quality_repair'
                              ? 'Nexus is verifying and improving the answer…'
                              : event.type === 'continuation'
                                ? 'Nexus is finishing the answer it had only planned…'
                                : 'Nexus is working…',
                        toolsUsed: [...toolsUsed],
                        model: finalModel,
                        modelSource: finalModelSource,
                        thinking: thinkingTrace,
                        status: 'streaming',
                      }
                    : item,
                ),
              );
            }

            if (event.type === 'answer') {
              answerReceived = true;
              finalAnswer = event.content || '';
              setMessages((prev) =>
                prev.map((item) =>
                  item.id === assistantId
                    ? {
                        ...item,
                        content: finalAnswer,
                        toolsUsed: [...toolsUsed],
                        model: finalModel,
                        modelSource: finalModelSource,
                        thinking: thinkingTrace,
                        status: 'streaming',
                      }
                    : item,
                ),
              );
            }
          },
          {
            model: next.model,
            effort: next.capabilities.effort,
            sessionId: next.capabilities.memory ? next.sessionId : undefined,
            extendedThinking: next.capabilities.extendedThinking,
            deepResearch: next.capabilities.deepResearch,
            artifacts: next.capabilities.artifacts,
            toolChoice: next.capabilities.toolChoice,
            image_urls: next.imageUrls,
            signal: generationController.signal,
          },
        );
        if (!answerReceived) throw new Error('Nexus stream ended without an answer.');
        streamSucceeded = true;
      } catch (error) {
        const aborted =
          generationController.signal.aborted ||
          (error instanceof DOMException && error.name === 'AbortError') ||
          (error instanceof Error && error.name === 'AbortError');
        generationStopped = aborted;

        if (aborted) {
          finalAnswer = finalAnswer.trim()
            ? `${finalAnswer.trim()}\n\n_Generation stopped._`
            : 'Generation stopped before an answer arrived.';
          setMessages((prev) =>
            prev.map((item) =>
              item.id === assistantId
                ? { ...item, content: finalAnswer, status: 'stopped', thinking: thinkingTrace }
                : item,
            ),
          );
        } else {
          const message = error instanceof Error ? error.message : 'Unknown stream error.';
          finalAnswer = '';
          setMessages((prev) =>
            prev.map((item) =>
              item.id === assistantId
                ? { ...item, content: `Nexus stream failed: ${message}`, status: 'error' }
                : item,
            ),
          );
        }
      } finally {
        if (activeControllerRef.current === generationController) {
          activeControllerRef.current = null;
        }
      }

      if (streamSucceeded) {
        setMessages((prev) =>
          prev.map((item) =>
            item.id === assistantId
              ? { ...item, status: 'complete', execution: finalExecution, quality: finalQuality }
              : item,
          ),
        );
      }

      if (streamSucceeded || generationStopped) {
        const finalAssistantMessage: ConversationalMessage = {
          id: assistantId,
          role: 'assistant',
          content: finalAnswer,
          timestamp: new Date().toLocaleTimeString(),
          toolsUsed: [...toolsUsed],
          difficulty: diff,
          model: finalModel,
          modelSource: finalModelSource,
          thinking: thinkingTrace,
          execution: finalExecution,
          quality: finalQuality,
          status: generationStopped ? 'stopped' : 'complete',
        };
        try {
          const historyResult = await appendChatMessages(
            next.sessionId,
            [conversationalToStored(userMsg), conversationalToStored(finalAssistantMessage)],
            { model: finalModel },
          );
          setHistorySource(historyResult.source);
          if (historyResult.session) upsertSessionSummary(historyResult.session);
        } catch {
          // History has a local fallback; never let persistence hide the answer.
        }
      }

      if (streamSucceeded && next.capabilities.voiceReplies && finalAnswer.trim()) {
        speechGatesQueueRef.current = true;
        setSpeakingMessageId(assistantId);
        let speechSettled = false;
        const finishSpeech = () => {
          if (speechSettled) return;
          speechSettled = true;
          speechGatesQueueRef.current = false;
          setSpeakingMessageId(null);
          processNextCommand();
        };
        const started = speakWithStatus(
          finalAnswer,
          setAgentStatus,
          finishSpeech,
          voicePreferencesRef.current,
        );
        if (!started) finishSpeech();
      } else {
        window.setTimeout(processNextCommand, 350);
      }
    })();
  }, [upsertSessionSummary]);

  const sendMessage = useCallback(
    async (message: string, actionType: StandaloneChatAction = 'GRAPH', files: File[] = []) => {
      const cleanQuery = message.trim();

      // Attachments: upload each file to the facts route and build the prompt
      // from measurements only. Binary bytes never enter the prompt, and the
      // image pixels are handed to the model as a data-URL vision block when
      // the selected model can actually see them.
      let mediaContext = '';
      const imageUrls: string[] = [];
      if (files.length > 0) {
        setAttachError('');
        const oversized = files.find((f) => f.size > 8 * 1024 * 1024);
        if (oversized) {
          setAttachError(`${oversized.name} exceeds the 8 MB limit`);
          return;
        }

        const errors: string[] = [];
        const factsList: MediaFacts[] = [];
        for (const file of files) {
          try {
            const fd = new FormData();
            fd.append('file', file, file.name);
            factsList.push(
              await nexusJson<MediaFacts>('/api/multimodal/facts', { method: 'POST', body: fd }),
            );
          } catch (err: any) {
            errors.push(`${file.name}: ${err?.message ?? 'upload failed'}`);
          }
        }

        if (factsList.length) {
          mediaContext =
            'Attached files — measurements taken from the uploaded bytes:\n\n' +
            factsList.map((facts) => facts.prompt_context).join('\n\n');
        }

        const images = files.filter((f) => f.type.startsWith('image/'));
        const selectedModel = getModelById(modelCatalogRef.current.models, selectedModelIdRef.current);
        const visionEnabled =
          selectedModelIdRef.current === AUTO_MODEL_ID || modelSupports(selectedModel, 'vision');
        if (images.length && visionEnabled) {
          for (const image of images) {
            try {
              imageUrls.push(await fileToVisionDataUrl(image));
            } catch {
              errors.push(`${image.name}: could not be encoded for vision`);
            }
          }
        } else if (images.length) {
          mediaContext +=
            '\n\nNote: the selected model cannot see images, so the pixels were not inspected. ' +
            'Do not invent visual details; answer from the measurements above and say what is unknown.';
        }

        if (errors.length) {
          setAttachError(errors.join('; '));
          mediaContext += `\n\nAttachments that could not be read: ${errors.join('; ')}`;
        }

        setAttachments(
          files.map((f) => ({
            id: `att-${Date.now()}-${Math.random().toString(36).slice(2, 7)}`,
            file: f,
            kind: f.type.startsWith('image/')
              ? 'image'
              : f.type.startsWith('video/')
                ? 'video'
                : f.type.startsWith('audio/')
                  ? 'audio'
                  : 'doc',
            previewUrl: f.type.startsWith('image/') || f.type.startsWith('video/') ? URL.createObjectURL(f) : null,
          })),
        );
      }

      const fullMessage = mediaContext ? `${mediaContext}\n\n---\n\nUser question: ${cleanQuery}` : cleanQuery;

      if (!fullMessage.trim()) return;

      const capabilitySnapshot: ChatCapabilities = {
        ...capabilitiesRef.current,
        deepResearch: capabilitiesRef.current.deepResearch || actionType === 'RESEARCH',
      };
      const commandId = `cmd-${Date.now()}-${Math.random().toString(36).slice(2, 9)}`;
      // The model receives the measured context; the transcript shows what the
      // operator actually typed (plus the attached file names).
      const displayQuery =
        cleanQuery ||
        (files.length ? `Attached: ${files.map((f) => f.name).join(', ')}` : 'Attached files');
      const userMessage: ConversationalMessage = {
        id: `usr-${commandId}`,
        role: 'user',
        content: displayQuery,
        timestamp: new Date().toLocaleTimeString(),
      };

      setMessages((prev) => [...prev, userMessage]);
      commandQueueRef.current.push({
        id: commandId,
        query: fullMessage,
        actionType,
        userMessage,
        model: selectedModelIdRef.current,
        capabilities: capabilitySnapshot,
        sessionId: currentSessionIdRef.current,
        imageUrls,
      });
      setQueuedCount(commandQueueRef.current.length);

      if (!isProcessingRef.current) processNextCommand();
    },
    [processNextCommand],
  );

  /** True while a turn is streaming; rewinding mid-answer would corrupt the transcript. */
  const canRewind = useCallback(() => !isProcessingRef.current, []);

  /**
   * Claude-style rewind: drop `anchorId` and every turn after it.
   *
   * The local transcript is trimmed immediately so the UI never shows a turn
   * that is already gone server-side, then the stored session is rewound. The
   * anchor is returned so callers can put its text back in the composer.
   */
  const rewindFrom = useCallback(
    async (anchorId: string): Promise<ConversationalMessage | null> => {
      const current = messagesRef.current;
      const index = current.findIndex((message) => message.id === anchorId);
      if (index < 0) return null;
      const anchor = current[index];
      // The stored transcript holds only persisted turns: no greeting, and no
      // turn that failed before the backend could write it. Counting the same
      // messages keeps `keep` aligned with what the store actually holds.
      const persisted = current.filter(
        (message) => !isWelcomeMessage(message) && message.status !== 'error',
      );
      const keep = persisted.findIndex((message) => message.id === anchorId);
      if (keep < 0) return null;
      setMessages(current.slice(0, index));
      try {
        const result = await rewindChatSession(currentSessionIdRef.current, { keep });
        setHistorySource(result.source);
        if (result.session) upsertSessionSummary(result.session);
      } catch {
        // History has a local fallback; the visible transcript is already trimmed.
      }
      return anchor;
    },
    [upsertSessionSummary],
  );

  /**
   * Retract a prompt: the turn, its answer and everything after it disappear and
   * the prompt text is handed back so the operator can edit and resend it.
   */
  const undoPrompt = useCallback(
    async (messageId: string): Promise<string | null> => {
      if (!canRewind()) return null;
      const anchor = await rewindFrom(messageId);
      return anchor ? anchor.content : null;
    },
    [canRewind, rewindFrom],
  );

  /** Edit a sent prompt: drop it and its answer, then send the edited text. */
  const editSentPrompt = useCallback(
    async (messageId: string, newContent: string): Promise<boolean> => {
      if (!canRewind()) return false;
      const trimmed = newContent.trim();
      if (!trimmed) return false;
      const anchor = await rewindFrom(messageId);
      if (!anchor) return false;
      await sendMessage(trimmed);
      return true;
    },
    [canRewind, rewindFrom, sendMessage],
  );

  /** Regenerate the last answer from the prompt that produced it. */
  const regenerateLast = useCallback(async (): Promise<boolean> => {
    if (!canRewind()) return false;
    const current = messagesRef.current;
    for (let index = current.length - 1; index >= 0; index -= 1) {
      const message = current[index];
      if (message.role !== 'user') continue;
      const prompt = message.content;
      const anchor = await rewindFrom(message.id);
      if (!anchor) return false;
      await sendMessage(prompt);
      return true;
    }
    return false;
  }, [canRewind, rewindFrom, sendMessage]);

  const stopGeneration = useCallback(() => {
    activeControllerRef.current?.abort();
  }, []);

  const undoFileOp = useCallback(async () => {
    if (!currentSessionIdRef.current) return;
    try {
      const result = await undoFileOperation(currentSessionIdRef.current);
      if (result.ok) {
        // Remove the last checkpoint from UI
        setCheckpoints((prev) => prev.slice(0, -1));
      }
    } catch {
      // Undo failures are surfaced by the backend error response.
    }
  }, []);

  const editPrompt = useCallback(async () => {
    if (!currentSessionIdRef.current) return;
    const next = window.prompt('Edit the system prompt for this session:', '');
    if (next === null || next.trim() === '') return;
    try {
      await editSystemPrompt(currentSessionIdRef.current, next.trim());
    } catch {
      // Edit-prompt failures are surfaced by the backend error response.
    }
  }, []);

  const handleAttachFiles = useCallback((files: File[]) => {
    if (!files.length) return;
    setAttachError('');
    const valid: File[] = [];
    for (const f of files) {
      const sizeMB = f.size / (1024 * 1024);
      if (sizeMB > 8) {
        setAttachError(`${f.name} exceeds the 8 MB limit`);
        return;
      }
      valid.push(f);
    }
    setAttachments(
      valid.map((f) => ({
        id: `att-${Date.now()}-${Math.random().toString(36).slice(2, 7)}`,
        file: f,
        kind: f.type.startsWith('image/')
          ? 'image'
          : f.type.startsWith('video/')
            ? 'video'
            : f.type.startsWith('audio/')
              ? 'audio'
              : 'doc',
        previewUrl: URL.createObjectURL(f),
      }))
    );
  }, []);

  const removeAttachment = useCallback((id: string) => {
    setAttachments((prev) => {
      const target = prev.find((a) => a.id === id);
      if (target?.previewUrl) URL.revokeObjectURL(target.previewUrl);
      return prev.filter((a) => a.id !== id);
    });
  }, []);

  const clearAttachments = useCallback(() => {
    setAttachments((prev) => {
      prev.forEach((a) => {
        if (a.previewUrl) URL.revokeObjectURL(a.previewUrl);
      });
      return [];
    });
    setAttachError('');
  }, []);

  const stopSpeaking = useCallback(() => {
    const shouldResumeQueue = speechGatesQueueRef.current;
    speechGatesQueueRef.current = false;
    stopAnySpeaking();
    setSpeakingMessageId(null);
    setAgentStatus('idle');
    if (shouldResumeQueue) processNextCommand();
  }, [processNextCommand]);

  useEffect(() => {
    stopSpeakingRef.current = stopSpeaking;
  }, [stopSpeaking]);

  const speakMessage = useCallback(
    (message: ConversationalMessage) => {
      if (!message.content.trim()) return;
      const shouldResumeQueue = speechGatesQueueRef.current;
      setSpeakingMessageId(message.id);
      let speechSettled = false;
      const finishSpeech = () => {
        if (speechSettled) return;
        speechSettled = true;
        setSpeakingMessageId(null);
        if (shouldResumeQueue) {
          speechGatesQueueRef.current = false;
          processNextCommand();
        }
      };
      const started = speakWithStatus(
        message.content,
        setAgentStatus,
        finishSpeech,
        voicePreferencesRef.current,
      );
      if (!started) finishSpeech();
    },
    [processNextCommand],
  );

  return {
    messages,
    isStreaming: agentStatus === 'thinking',
    onSendMessage: sendMessage,
    onStopGeneration: stopGeneration,
    onUndoPrompt: undoPrompt,
    onEditSentPrompt: editSentPrompt,
    onRegenerate: regenerateLast,
    queuedCount,
    checkpoints,
    artifacts,
    compaction,
    animatingTool,
    undoFileOp,
    editPrompt,
    modelCatalog,
    selectedModelId,
    onModelChange: handleModelChange,
    capabilities,
    onCapabilitiesChange: handleCapabilitiesChange,
    voicePreferences,
    onVoicePreferencesChange: handleVoicePreferencesChange,
    agentStatus,
    onAgentStatusChange: setAgentStatus,
    speakingMessageId,
    onSpeakMessage: speakMessage,
    onStopSpeaking: stopSpeaking,
    sessions,
    historySource,
    currentSessionId,
    isHistoryLoading,
    onRefreshHistory: refreshHistory,
    onNewChat: handleNewChat,
    onOpenSession: handleOpenSession,
    onRenameSession: handleRenameSession,
    onDeleteSession: handleDeleteSession,
    onClearHistory: handleClearHistory,
    attachments,
    attachError,
    onAttachFiles: handleAttachFiles,
    onRemoveAttachment: removeAttachment,
    onClearAttachments: clearAttachments,
    computerApprovals,
    computerKillSwitch,
    computerUseEnabled,
    computerUseError,
    onComputerApproval: handleComputerApproval,
    onComputerKillSwitch: handleComputerKillSwitch,
  };
}
