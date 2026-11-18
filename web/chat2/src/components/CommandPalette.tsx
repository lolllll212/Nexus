import { useEffect, useMemo, useRef, useState, type ReactNode } from "react";
import {
  ArrowDown,
  ArrowUp,
  CornerDownLeft,
  Cpu,
  Keyboard,
  LibraryBig,
  MessageSquare,
  Archive,
  Moon,
  Pin,
  Plus,
  Search,
  Settings2,
  Share2,
  Sparkles,
  Sun,
  Terminal,
} from "lucide-react";
import type { ChatSummary } from '../types';
import { cn } from '../utils/cn';

interface CommandPaletteProps {
  open: boolean;
  chats: ChatSummary[];
  onClose: () => void;
  onNewChat: () => void;
  onSelectChat: (id: string) => void;
  onOpenModels: () => void;
  onOpenPrompts: () => void;
  onOpenSettings: () => void;
  onOpenDeveloper: () => void;
  onOpenShortcuts: () => void;
  onOpenShare: () => void;
  theme: "light" | "dark";
  onToggleTheme: () => void;
  activeChatId: string;
  activeChat?: ChatSummary | null;
  onTogglePin: (id: string) => void;
  onToggleArchive: (id: string) => void;
}

type PaletteItem = {
  id: string;
  label: string;
  hint: string;
  group: "Actions" | "Conversations";
  icon: ReactNode;
  run: () => void;
};

export function CommandPalette({
  open,
  chats,
  onClose,
  onNewChat,
  onSelectChat,
  onOpenModels,
  onOpenPrompts,
  onOpenSettings,
  onOpenDeveloper,
  onOpenShortcuts,
  onOpenShare,
  theme,
  onToggleTheme,
  activeChatId,
  activeChat,
  onTogglePin,
  onToggleArchive,
}: CommandPaletteProps) {
  const [query, setQuery] = useState("");
  const [activeIndex, setActiveIndex] = useState(0);
  const inputRef = useRef<HTMLInputElement>(null);

  useEffect(() => {
    if (!open) return;
    setQuery("");
    setActiveIndex(0);
    const timer = window.setTimeout(() => inputRef.current?.focus(), 30);
    return () => window.clearTimeout(timer);
  }, [open]);

  useEffect(() => {
    if (!open) return;
    const onKey = (event: KeyboardEvent) => {
      if (event.key === "Escape") onClose();
    };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [open, onClose]);

  const items = useMemo<PaletteItem[]>(() => {
    const actions: PaletteItem[] = [
      {
        id: "new",
        label: "Start a new conversation",
        hint: "⌘ ⇧ O",
        group: "Actions",
        icon: <Plus size={13} />,
        run: onNewChat,
      },
      {
        id: "models",
        label: "Browse the model library",
        hint: "5 models",
        group: "Actions",
        icon: <Cpu size={13} />,
        run: onOpenModels,
      },
      {
        id: "prompts",
        label: "Open prompt library",
        hint: "6 prompts",
        group: "Actions",
        icon: <LibraryBig size={13} />,
        run: onOpenPrompts,
      },
      {
        id: "theme",
        label: `Switch to ${theme === "dark" ? "light" : "dark"} theme`,
        hint: "appearance",
        group: "Actions",
        icon: theme === "dark" ? <Sun size={13} /> : <Moon size={13} />,
        run: onToggleTheme,
      },
      {
        id: "developer",
        label: "Open developer logs",
        hint: "runtime",
        group: "Actions",
        icon: <Terminal size={13} />,
        run: onOpenDeveloper,
      },
      {
        id: "settings",
        label: "Workspace settings",
        hint: "⌘ ,",
        group: "Actions",
        icon: <Settings2 size={13} />,
        run: onOpenSettings,
      },
      {
        id: "share",
        label: "Share this conversation",
        hint: "read-only link",
        group: "Actions",
        icon: <Share2 size={13} />,
        run: onOpenShare,
      },
      {
        id: "shortcuts",
        label: "Keyboard shortcuts",
        hint: "?",
        group: "Actions",
        icon: <Keyboard size={13} />,
        run: onOpenShortcuts,
      },
    ];
    const recent: PaletteItem[] = chats.slice(0, 5).map((chat) => ({
      id: `chat-${chat.id}`,
      label: chat.title,
      hint: chat.group,
      group: "Conversations",
      icon: <MessageSquare size={13} />,
      run: () => onSelectChat(chat.id),
    }));
    return [...actions, ...recent];
  }, [
    chats,
    onNewChat,
    onOpenModels,
    onOpenPrompts,
    onOpenSettings,
    onOpenShare,
    onOpenShortcuts,
    onSelectChat,
    onOpenDeveloper,
    onToggleTheme,
    theme,
    activeChatId,
    activeChat,
    onTogglePin,
    onToggleArchive,
  ]);

  const filtered = useMemo(() => {
    const q = query.trim().toLowerCase();
    if (!q) return items;
    return items.filter(
      (item) =>
        item.label.toLowerCase().includes(q) ||
        item.hint.toLowerCase().includes(q) ||
        item.group.toLowerCase().includes(q),
    );
  }, [items, query]);

  if (!open) return null;

  const runItem = (item: PaletteItem) => {
    onClose();
    item.run();
  };

  const actions = filtered.filter((item) => item.group === "Actions");
  const conversations = filtered.filter((item) => item.group === "Conversations");
  const ordered = [...actions, ...conversations];

  return (
    <div className="fixed inset-0 z-[120] flex items-start justify-center px-3 pt-[10vh] sm:pt-[14vh]">
      <div
        className="fade-in absolute inset-0 bg-[#1c1812]/35 backdrop-blur-[3px]"
        onClick={onClose}
        aria-hidden="true"
      />
      <div
        role="dialog"
        aria-modal="true"
        aria-label="Command menu"
        className="pop-in relative w-full max-w-[560px] overflow-hidden rounded-2xl border border-[#dcd5c8] bg-[#fffdf8] shadow-[0_30px_90px_-25px_rgba(30,25,17,0.5)]"
      >
        <div className="flex items-center gap-2 border-b border-line px-3.5 py-3">
          <Search size={15} className="shrink-0 text-[#a09788]" />
          <input
            ref={inputRef}
            value={query}
            onChange={(event) => {
              setQuery(event.target.value);
              setActiveIndex(0);
            }}
            onKeyDown={(event) => {
              if (event.key === "ArrowDown") {
                event.preventDefault();
                setActiveIndex((index) => Math.min(index + 1, ordered.length - 1));
              }
              if (event.key === "ArrowUp") {
                event.preventDefault();
                setActiveIndex((index) => Math.max(index - 1, 0));
              }
              if (event.key === "Enter" && ordered[activeIndex]) {
                event.preventDefault();
                runItem(ordered[activeIndex]);
              }
            }}
            placeholder="Search chats, models or actions…"
            aria-label="Search commands"
            className="min-w-0 flex-1 bg-transparent text-[13px] text-ink outline-none placeholder:text-[#a39a8b]"
          />
          <span className="flex gap-1">
            <span className="rounded border border-[#ded6c8] bg-[#faf7f0] px-1.5 py-[2px] font-mono text-[8.5px] text-[#938a7c]">
              ESC
            </span>
          </span>
        </div>

        <div className="thin-scroll max-h-[min(54vh,400px)] overflow-y-auto p-1.5">
          {filtered.length === 0 && (
            <div className="flex flex-col items-center px-4 py-10 text-center">
              <Sparkles size={18} className="text-[#c6a892]" />
              <p className="mt-2 text-[12px] font-medium text-[#6e6558]">No results</p>
              <p className="mt-1 text-[10px] text-[#a09789]">
                Try “models”, “share” or a conversation title.
              </p>
            </div>
          )}
          {actions.length > 0 && (
            <div className="mb-1">
              <p className="px-2.5 pb-1 pt-1.5 font-mono text-[8px] font-semibold uppercase tracking-[0.13em] text-[#a89f90]">
                Actions
              </p>
              {actions.map((item) => (
                <PaletteRow
                  key={item.id}
                  item={item}
                  active={ordered[activeIndex]?.id === item.id}
                  onHover={() => setActiveIndex(ordered.findIndex((entry) => entry.id === item.id))}
                  onSelect={() => runItem(item)}
                />
              ))}
            </div>
          )}
          {conversations.length > 0 && (
            <div>
              <p className="px-2.5 pb-1 pt-1.5 font-mono text-[8px] font-semibold uppercase tracking-[0.13em] text-[#a89f90]">
                Conversations
              </p>
              {conversations.map((item) => (
                <PaletteRow
                  key={item.id}
                  item={item}
                  active={ordered[activeIndex]?.id === item.id}
                  onHover={() => setActiveIndex(ordered.findIndex((entry) => entry.id === item.id))}
                  onSelect={() => runItem(item)}
                />
              ))}
            </div>
          )}
        </div>

        <div className="flex items-center justify-between border-t border-line bg-[#faf7f0] px-3 py-2">
          <span className="flex items-center gap-2 font-mono text-[8px] uppercase tracking-[0.08em] text-[#a09789]">
            <span className="flex items-center gap-1">
              <ArrowUp size={9} />
              <ArrowDown size={9} /> navigate
            </span>
            <span className="flex items-center gap-1">
              <CornerDownLeft size={9} /> open
            </span>
          </span>
          <span className="font-mono text-[8px] uppercase tracking-[0.1em] text-[#b2a899]">
            Nexus command
          </span>
        </div>
      </div>
    </div>
  );
}

function PaletteRow({
  item,
  active,
  onHover,
  onSelect,
}: {
  item: PaletteItem;
  active: boolean;
  onHover: () => void;
  onSelect: () => void;
}) {
  return (
    <button
      type="button"
      onMouseEnter={onHover}
      onClick={onSelect}
      className={cn(
        "flex w-full items-center gap-2.5 rounded-lg px-2.5 py-[7px] text-left transition",
        active ? "bg-[#f4ecdf]" : "hover:bg-[#f8f4ec]",
      )}
    >
      <span
        className={cn(
          "flex h-6 w-6 shrink-0 items-center justify-center rounded-md border",
          active
            ? "border-[#e9d5c4] bg-[#faece2] text-[#b54c26]"
            : "border-[#e8e1d4] bg-[#f8f4ec] text-[#8b8172]",
        )}
      >
        {item.icon}
      </span>
      <span className="min-w-0 flex-1 truncate text-[11.5px] font-medium text-[#4d463c]">
        {item.label}
      </span>
      <span className="shrink-0 font-mono text-[8.5px] text-[#a49b8c]">{item.hint}</span>
      {active && <CornerDownLeft size={10} className="shrink-0 text-[#a97a60]" />}
    </button>
  );
}
