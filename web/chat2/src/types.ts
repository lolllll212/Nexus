export type Role = "user" | "assistant";

export type MessageStatus = "thinking" | "streaming" | "complete" | "stopped";

export type ToolKind =
  | "search"
  | "code"
  | "research"
  | "image"
  | "music"
  | "memory"
  | "file";

export interface ToolCall {
  id: string;
  kind: ToolKind;
  label: string;
  detail: string;
  duration?: string;
  running?: boolean;
  result?: unknown;
}

export interface Source {
  title: string;
  domain: string;
  url: string;
}

export type ArtifactType = "image" | "audio" | "code" | "report";

export interface Artifact {
  type: ArtifactType;
  title: string;
  subtitle?: string;
  palette?: number;
  code?: string;
  language?: string;
  duration?: string;
}

export interface Attachment {
  id: string;
  name: string;
  size: number;
  kind: "image" | "document" | "audio" | "code";
  preview?: string;
}

export interface Message {
  id: string;
  role: Role;
  content: string;
  createdAt: string;
  status: MessageStatus;
  model?: string;
  provider?: string;
  thinking?: string[];
  toolCalls?: ToolCall[];
  sources?: Source[];
  artifact?: Artifact;
  attachments?: Attachment[];
  followUps?: string[];
  latency?: string;
  tokens?: number;
  cost?: string;
  live?: boolean;
}

export type HistoryGroup = "Today" | "Yesterday" | "Previous 7 days";

export interface ChatSummary {
  id: string;
  title: string;
  group: HistoryGroup;
  updatedAt: number;
  preview?: string;
  pinned?: boolean;
  archived?: boolean;
}

export type SearchJump = {
  chatId: string;
  messageId: string;
  term: string;
  nonce: number;
};

export interface ModelOption {
  id: string;
  name: string;
  provider: string;
  description: string;
  speed: string;
  context: string;
  monogram: string;
  tone: "coral" | "violet" | "mint" | "amber" | "graphite";
  tags: string[];
  recommended?: boolean;
  contextLength?: number;
  priceLabel?: string;
  free?: boolean;
  supportsTools?: boolean;
  supportsVision?: boolean;
  source?: "curated" | "live";
}

export type CatalogStatus = "loading" | "live" | "fallback" | "cached";

export interface Capabilities {
  webSearch: boolean;
  codeExecution: boolean;
  deepResearch: boolean;
  memory: boolean;
  extendedThinking: boolean;
  artifacts: boolean;
  voiceReplies: boolean;
}

export type ComposerMode = "auto" | "research" | "image" | "search" | "music" | "code";
