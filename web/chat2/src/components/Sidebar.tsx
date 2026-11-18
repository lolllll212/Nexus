import { useMemo, useState } from "react";
import {
  Archive,
  Boxes,
  ChevronDown,
  Pin,
  Brain,
  ChevronsUpDown,
  Cpu,
  Keyboard,
  LibraryBig,
  LogOut,
  MessageSquare,
  Moon,
  MoreHorizontal,
  Pencil,
  Plus,
  Search,
  Settings2,
  Sparkles,
  Sun,
  Terminal,
  Trash2,
  X,
} from "lucide-react";
import type { ChatSummary, HistoryGroup } from '../types';
import { cn } from '../utils/cn';
import { NexusWordmark } from "./Brand";

const GROUP_ORDER: HistoryGroup[] = ["Today", "Yesterday", "Previous 7 days"];

interface SidebarProps {
  open: boolean;
  chats: ChatSummary[];
  modelCount: number;
  liveModels: boolean;
  searchIndex: Record<string, string>;
  activeChatId: string;
  onClose: () => void;
  onNewChat: () => void;
  onSelectChat: (id: string, term?: string) => void;
  onRenameChat: (id: string) => void;
  onDeleteChat: (id: string) => void;
  onOpenModels: () => void;
  onOpenPrompts: () => void;
  onOpenArtifacts: () => void;
  onOpenDeveloper: () => void;
  onOpenSettings: () => void;
  onTogglePin: (id: string) => void;
  onToggleArchive: (id: string) => void;
  theme: "light" | "dark";
  onToggleTheme: () => void;
  onOpenShortcuts: () => void;
  onOpenPalette: () => void;
}

export function Sidebar({
  open,
  chats,
  modelCount,
  liveModels,
  searchIndex,
  activeChatId,
  onClose,
  onNewChat,
  onSelectChat,
  onRenameChat,
  onDeleteChat,
  onOpenModels,
  onOpenPrompts,
  onOpenArtifacts,
  onOpenDeveloper,
  onOpenSettings,
  onTogglePin,
  onToggleArchive,
  theme,
  onToggleTheme,
  onOpenShortcuts,
  onOpenPalette,
}: SidebarProps) {
  const [query, setQuery] = useState("");
  const [menuFor, setMenuFor] = useState<string | null>(null);
  const [userMenu, setUserMenu] = useState(false);
  const [showArchive, setShowArchive] = useState(false);

  const archivedChats = useMemo(() => chats.filter((chat) => chat.archived), [chats]);
  const activeChats = useMemo(() => chats.filter((chat) => !chat.archived), [chats]);

  const filtered = useMemo(() => {
    const q = query.trim().toLowerCase();
    if (!q) return activeChats;
    return chats.filter(
      (chat) =>
        chat.title.toLowerCase().includes(q) ||
        (chat.preview ?? "").toLowerCase().includes(q) ||
        (searchIndex[chat.id] ?? "").includes(q),
    );
  }, [activeChats, query, searchIndex]);

  const pinned = useMemo(() => filtered.filter((chat) => chat.pinned), [filtered]);
  const groups = useMemo(
    () =>
      GROUP_ORDER.map((group) => ({
        group,
        items: filtered.filter((chat) => chat.group === group && !chat.pinned),
      })).filter((entry) => entry.items.length > 0),
    [filtered],
  );

  const nav = [
    {
      id: "chats",
      label: "Conversations",
      icon: MessageSquare,
      badge: `${chats.length}`,
      onClick: () => setQuery(""),
      active: true,
    },
    { id: "models", label: "Model library", icon: Cpu, onClick: onOpenModels },
    { id: "prompts", label: "Prompt library", icon: LibraryBig, onClick: onOpenPrompts },
    { id: "artifacts", label: "Artifacts", icon: Boxes, badge: "3", onClick: onOpenArtifacts },
    { id: "developer", label: "Developer console", icon: Terminal, onClick: onOpenDeveloper },
  ];

  return (
    <>
      {open && (
        <div
          className="fixed inset-0 z-30 bg-[#211e18]/30 backdrop-blur-[2px] md:hidden"
          onClick={onClose}
          aria-hidden="true"
        />
      )}
      <aside
        className={cn(
          "fixed inset-y-0 left-0 z-40 flex w-[286px] shrink-0 flex-col border-r border-[var(--color-line)] bg-sidebar transition-transform duration-300 ease-out md:relative",
          open ? "translate-x-0" : "-translate-x-full md:hidden",
        )}
        aria-label="Chat navigation"
      >
        <div className="flex items-center justify-between px-4 pb-3 pt-4">
          <NexusWordmark onClick={onNewChat} />
          <button
            type="button"
            onClick={onClose}
            aria-label="Close sidebar"
            className="focus-ring flex h-7 w-7 items-center justify-center rounded-md text-[#8b8375] transition hover:bg-[#e3ddd0] hover:text-ink"
          >
            <X size={15} />
          </button>
        </div>

        <div className="px-3">
          <button
            type="button"
            onClick={onNewChat}
            className="focus-ring group flex w-full items-center gap-2 rounded-[10px] bg-graphite px-3 py-[9px] text-[13px] font-medium text-[#f7f3e9] shadow-[0_2px_5px_rgba(35,33,28,0.16)] transition hover:bg-[#34312a] active:scale-[0.995]"
          >
            <Plus size={15} className="text-[#f5a17f] transition group-hover:rotate-90" />
            <span>New chat</span>
            <span className="ml-auto rounded-[4px] bg-white/10 px-1.5 py-[2px] font-mono text-[9px] tracking-wide text-white/55">
              ⌘ ⇧ O
            </span>
          </button>

          <div className="relative mt-2.5">
            <Search
              size={14}
              className="pointer-events-none absolute left-2.5 top-1/2 -translate-y-1/2 text-[#9a9285]"
            />
            <input
              value={query}
              onChange={(event) => setQuery(event.target.value)}
              placeholder="Search messages"
              aria-label="Search conversations and messages"
              className="h-9 w-full rounded-[11px] border border-[var(--color-line)] bg-[var(--color-surface)] pl-8 pr-14 text-[12px] text-ink outline-none transition placeholder:text-[var(--color-faint)] focus:border-[#d8a68e] focus:ring-2 focus:ring-[#ea5830]/10"
            />
            {query ? (
              <button
                type="button"
                aria-label="Clear search"
                onClick={() => setQuery("")}
                className="absolute right-2 top-1/2 flex h-5 w-5 -translate-y-1/2 items-center justify-center rounded text-[#8a8274] hover:bg-[#e8e2d6] hover:text-ink"
              >
                <X size={12} />
              </button>
            ) : (
              <button
                type="button"
                onClick={onOpenPalette}
                aria-label="Open command menu"
                className="absolute right-2 top-1/2 -translate-y-1/2 rounded border border-[#dcd5c7] bg-white/60 px-1.5 py-[2px] font-mono text-[9px] text-[#948c7f] transition hover:border-[#cfc5b3] hover:text-ink"
              >
                ⌘K
              </button>
            )}
          </div>
        </div>

        <nav className="mt-4 px-3" aria-label="Workspace">
          <div className="mb-1.5 flex items-center justify-between px-2">
            <p className="font-mono text-[8px] font-semibold uppercase tracking-[0.22em] text-[var(--color-faint)]">
              Workspace
            </p>
            <button
              type="button"
              onClick={onToggleTheme}
              title={`Switch to ${theme === "dark" ? "light" : "dark"} theme`}
              aria-label="Toggle color theme"
              className="focus-ring flex h-5 w-5 items-center justify-center rounded text-[#9b9385] transition hover:bg-[#e5dfd2] hover:text-ink"
            >
              {theme === "dark" ? <Sun size={11} /> : <Moon size={11} />}
            </button>
          </div>
          {nav.map((item) => {
            const Icon = item.icon;
            return (
              <button
                key={item.id}
                type="button"
                onClick={item.onClick}
                className={cn(
                  "focus-ring group mb-0.5 flex w-full items-center gap-2.5 rounded-lg px-2 py-[7px] text-left text-[12.5px] font-medium transition",
                  item.active
                    ? "bg-[#e5dfd2]/90 text-ink shadow-[inset_0_0_0_1px_rgba(202,194,179,0.35)]"
                    : "text-[#6c655a] hover:bg-[#e8e2d6]/70 hover:text-ink",
                )}
              >
                <Icon
                  size={14.5}
                  className={cn(item.active ? "text-[#bd4e29]" : "text-[#918a7c]")}
                  strokeWidth={1.8}
                />
                <span>{item.label}</span>
                {item.badge && (
                  <span
                    className={cn(
                      "ml-auto rounded px-1.5 py-[1px] font-mono text-[9px]",
                      item.active
                        ? "bg-[#d7d0c1] text-[#6a6255]"
                        : "bg-[#e4ded1] text-[#8b8375]",
                    )}
                  >
                    {item.badge}
                  </span>
                )}
                {item.id === "models" && (
                  <span className="ml-auto flex items-center gap-1 rounded bg-[#fae2d6] px-1.5 py-[1px] font-mono text-[8.5px] font-semibold tracking-wide text-[#b84a25]">
                    <span
                      className={cn(
                        "h-1 w-1 rounded-full",
                        liveModels ? "animate-pulse-dot bg-[#4a9a78]" : "bg-[#cf9268]",
                      )}
                    />
                    {modelCount}
                  </span>
                )}
              </button>
            );
          })}
        </nav>

        <div className="mx-3 my-3 border-t border-[#e1dbce]" />

        <div className="flex min-h-0 flex-1 flex-col">
          <div className="flex items-center justify-between px-4 pb-1.5">
            <p className="font-mono text-[8px] font-semibold uppercase tracking-[0.22em] text-[var(--color-faint)]">
              {query ? "Results" : "Recent"}
            </p>
            <button
              type="button"
              onClick={onOpenPalette}
              className="focus-ring rounded p-0.5 text-[#a39b8d] transition hover:text-ink"
              aria-label="Search all conversations"
            >
              <Search size={12.5} />
            </button>
          </div>

          <div className="thin-scroll min-h-0 flex-1 overflow-y-auto px-2.5 pb-4">
            {groups.length === 0 && (
              <div className="mx-1 mt-2 rounded-lg border border-dashed border-[#d9d1c2] px-3 py-4 text-center">
                <p className="text-[12px] font-medium text-[#7b7365]">No matches</p>
                <p className="mt-0.5 text-[10.5px] text-[#a0978a]">
                  Titles and message text are both searched.
                </p>
              </div>
            )}
            {pinned.length > 0 && !query.trim() && (
              <div className="mb-3">
                <p className="mb-1 flex items-center gap-1 px-2 text-[10px] font-medium text-[#a29a8c]">
                  <Pin size={9} className="text-[#b08968]" /> Pinned
                </p>
                {pinned.map((chat) => (
                  <div key={`pin-${chat.id}`} className="group/chat relative mb-[1px]">
                    <button
                      type="button"
                      onClick={() => onSelectChat(chat.id)}
                      title={chat.title}
                      className={cn(
                        "focus-ring flex w-full items-center gap-2 rounded-[8px] py-[6.5px] pl-2 pr-[26px] text-left transition",
                        chat.id === activeChatId
                          ? "bg-[#fffcf5] text-ink shadow-[0_1px_2px_rgba(40,35,25,0.06)] ring-1 ring-[#e0d9ca]"
                          : "text-[#5f594f] hover:bg-[#e7e1d5]/80 hover:text-ink",
                      )}
                    >
                      <Pin size={9} className="shrink-0 text-[#c08a63]" />
                      <span className="truncate text-[12.5px] font-[450] leading-[1.4]">
                        {chat.title}
                      </span>
                    </button>
                    <button
                      type="button"
                      aria-label={`Unpin ${chat.title}`}
                      onClick={() => onTogglePin(chat.id)}
                      className="focus-ring absolute right-1 top-1/2 flex h-5 w-5 -translate-y-1/2 items-center justify-center rounded text-[#a08a72] opacity-0 transition hover:bg-[#e2dbcd] hover:text-ink group-hover/chat:opacity-100"
                    >
                      <X size={11} />
                    </button>
                  </div>
                ))}
              </div>
            )}
            {groups.map(({ group, items }) => (
              <div key={group} className="mb-3">
                <p className="mb-1 px-2 text-[9.5px] font-medium uppercase tracking-[0.12em] text-[var(--color-faint)]">
                  {group}
                </p>
                {query.trim() && items.map((chat) => {
                  const body = searchIndex[chat.id] ?? "";
                  const position = body.indexOf(query.trim().toLowerCase());
                  if (position === -1) return null;
                  const snippet = body.slice(Math.max(0, position - 18), position + 62).trim();
                  return (
                    <div key={`hit-${chat.id}`} className="mb-1 rounded-md border border-[#e8e0d1] bg-[#fbf7ef]/70 px-2 py-1">
                      <p className="truncate font-mono text-[7.5px] uppercase tracking-[0.08em] text-[#b08968]">
                        in message · {chat.title}
                      </p>
                      <p className="line-clamp-2 text-[9.5px] leading-[1.45] text-[#8a8173]">
                        …{snippet.replace(/[#*_`]/g, "")}…
                      </p>
                    </div>
                  );
                })}
                {items.map((chat) => {
                  const active = chat.id === activeChatId;
                  return (
                    <div key={chat.id} className="group/chat relative mb-[1px]">
                      <button
                        type="button"
                        onClick={() => {
                          onSelectChat(chat.id, query.trim() || undefined);
                          setMenuFor(null);
                        }}
                        title={chat.title}
                        className={cn(
                          "focus-ring flex w-full items-center gap-2 rounded-[9px] py-[7px] pl-2 pr-[26px] text-left transition",
                          active
                            ? "bg-[#fffcf5] text-ink shadow-[0_1px_2px_rgba(40,35,25,0.06)] ring-1 ring-[#e0d9ca]"
                            : "text-[#5f594f] hover:bg-[#e7e1d5]/80 hover:text-ink",
                        )}
                      >
                        <span
                          className={cn(
                            "h-1.5 w-1.5 shrink-0 rounded-full transition",
                            active ? "bg-[#ea5830]" : "bg-transparent group-hover/chat:bg-[#c5bdb0]",
                          )}
                        />
                        <span className="truncate text-[12.5px] font-[450] leading-[1.4]">
                          {chat.title}
                        </span>
                      </button>
                      <button
                        type="button"
                        aria-label={`More options for ${chat.title}`}
                        onClick={(event) => {
                          event.stopPropagation();
                          setMenuFor((current) => (current === chat.id ? null : chat.id));
                        }}
                        className={cn(
                          "focus-ring absolute right-1 top-1/2 flex h-5 w-5 -translate-y-1/2 items-center justify-center rounded text-[#8c8476] transition hover:bg-[#e2dbcd] hover:text-ink",
                          menuFor === chat.id
                            ? "opacity-100"
                            : "opacity-0 group-hover/chat:opacity-100 focus:opacity-100",
                        )}
                      >
                        <MoreHorizontal size={14} />
                      </button>

                      {menuFor === chat.id && (
                        <div className="pop-in absolute right-0 top-[calc(100%+2px)] z-30 w-[150px] rounded-[10px] border border-line bg-[#fffdf8] p-1 shadow-[0_14px_36px_-14px_rgba(38,33,22,0.35)]">
                          <button
                            type="button"
                            onClick={() => {
                              setMenuFor(null);
                              onTogglePin(chat.id);
                            }}
                            className="flex w-full items-center gap-2 rounded-md px-2 py-1.5 text-left text-[11.5px] text-[#514b41] transition hover:bg-[#f3eee3]"
                          >
                            <Pin size={12} /> {chat.pinned ? "Unpin thread" : "Pin thread"}
                          </button>
                          <button
                            type="button"
                            onClick={() => {
                              setMenuFor(null);
                              onRenameChat(chat.id);
                            }}
                            className="flex w-full items-center gap-2 rounded-md px-2 py-1.5 text-left text-[11.5px] text-[#514b41] transition hover:bg-[#f3eee3]"
                          >
                            <Pencil size={12} /> Rename
                          </button>
                          <button
                            type="button"
                            onClick={() => {
                              setMenuFor(null);
                              onToggleArchive(chat.id);
                            }}
                            className="flex w-full items-center gap-2 rounded-md px-2 py-1.5 text-left text-[11.5px] text-[#514b41] transition hover:bg-[#f3eee3]"
                          >
                            <Archive size={12} /> Archive
                          </button>
                          <button
                            type="button"
                            onClick={() => {
                              setMenuFor(null);
                              onDeleteChat(chat.id);
                            }}
                            className="flex w-full items-center gap-2 rounded-md px-2 py-1.5 text-left text-[11.5px] text-[#b34527] transition hover:bg-[#fbede6]"
                          >
                            <Trash2 size={12} /> Delete
                          </button>
                        </div>
                      )}
                    </div>
                  );
                })}
              </div>
            ))}
            {archivedChats.length > 0 && (
              <div className="mt-2 border-t border-[#e4ded1] pt-2">
                <button
                  type="button"
                  onClick={() => setShowArchive((value) => !value)}
                  className="flex w-full items-center gap-1.5 rounded px-2 py-1 font-mono text-[8.5px] uppercase tracking-[0.09em] text-[#9a9183] transition hover:text-ink"
                >
                  <Archive size={10} /> archived · {archivedChats.length}
                  <ChevronDown
                    size={10}
                    className={cn("ml-auto transition", showArchive && "rotate-180")}
                  />
                </button>
                {showArchive &&
                  archivedChats.map((chat) => (
                    <div
                      key={`archive-${chat.id}`}
                      className="group/chat flex items-center gap-1 rounded px-2 py-1"
                    >
                      <button
                        type="button"
                        onClick={() => onSelectChat(chat.id)}
                        className="min-w-0 flex-1 truncate text-left text-[10.5px] text-[#8b8274] line-through decoration-[#c9c0b1] transition hover:text-ink"
                      >
                        {chat.title}
                      </button>
                      <button
                        type="button"
                        onClick={() => onToggleArchive(chat.id)}
                        className="focus-ring rounded px-1 font-mono text-[7.5px] uppercase text-[#a58a6d] opacity-0 transition hover:text-[#a24624] group-hover/chat:opacity-100"
                      >
                        restore
                      </button>
                    </div>
                  ))}
              </div>
            )}
          </div>
        </div>

        <div className="border-t border-[#e4ded1] bg-sidebar px-3 pb-2 pt-2">
          <button
            type="button"
            onClick={onOpenSettings}
            className="focus-ring block w-full rounded-xl border border-[#e0d8c9] bg-[#f7f3ea] p-2.5 text-left transition hover:border-[#d5cbb9] hover:bg-[#faf7ef]"
          >
            <div className="flex items-center gap-1.5">
              <Brain size={13} className="text-[#bd4e29]" strokeWidth={1.9} />
              <span className="text-[11px] font-semibold text-[#4b463d]">Cognitive memory</span>
              <span className="ml-auto font-mono text-[9px] text-[#978e80]">68%</span>
            </div>
            <div className="mt-2 h-[3px] overflow-hidden rounded-full bg-[#e6dfd1]">
              <div className="h-full w-[68%] rounded-full bg-gradient-to-r from-[#f29a72] to-[#e2552d]" />
            </div>
            <div className="mt-1.5 flex items-center justify-between">
              <span className="text-[9.5px] text-[#978e80]">12.4k synapses indexed</span>
              <span className="flex items-center gap-1 font-mono text-[8.5px] uppercase tracking-wide text-[#79907f]">
                <span className="h-1 w-1 animate-pulse-dot rounded-full bg-mint" /> live
              </span>
            </div>
          </button>
        </div>

        <div className="relative border-t border-[#e1dbce] px-3 py-2.5">
          <button
            type="button"
            onClick={() => setUserMenu((value) => !value)}
            className="focus-ring flex w-full items-center gap-2.5 rounded-[10px] px-1.5 py-1.5 text-left transition hover:bg-[#e8e2d6]/70"
            aria-expanded={userMenu}
          >
            <span className="flex h-8 w-8 items-center justify-center rounded-[10px] border border-[#e5c7b8] bg-gradient-to-br from-[#fff4e8] to-[#f6cdb8] font-display text-[12px] font-extrabold text-[#b14522]">
              NX
            </span>
            <span className="min-w-0 flex-1">
              <span className="block truncate text-[12px] font-semibold leading-tight text-[#35322b]">
                Nixtio
              </span>
              <span className="mt-0.5 block truncate text-[10px] text-[#948c7e]">
                Pro workspace
              </span>
            </span>
            <span className="flex items-center gap-1">
              <span className="h-1.5 w-1.5 rounded-full bg-mint" />
              <ChevronsUpDown size={13} className="text-[#958d7f]" />
            </span>
          </button>

          {userMenu && (
            <>
              <div className="fixed inset-0 z-40" onClick={() => setUserMenu(false)} />
              <div className="pop-in absolute bottom-[calc(100%+4px)] left-3 right-3 z-50 rounded-xl border border-line bg-[#fffdf8] p-1.5 shadow-[0_18px_48px_-18px_rgba(38,33,22,0.4)]">
                <div className="mb-1 flex items-center gap-2 rounded-lg bg-[#f7f2e8] px-2 py-2">
                  <Sparkles size={13} className="text-[#c04d27]" />
                  <div>
                    <p className="text-[11.5px] font-semibold text-[#423d34]">Nexus Pro</p>
                    <p className="text-[9.5px] text-[#938b7d]">All models · unlimited memory</p>
                  </div>
                </div>
                <button
                  type="button"
                  onClick={() => {
                    setUserMenu(false);
                    onOpenSettings();
                  }}
                  className="flex w-full items-center gap-2 rounded-md px-2 py-[7px] text-[11.5px] text-[#514b41] transition hover:bg-[#f3eee3]"
                >
                  <Settings2 size={13} /> Settings
                </button>
                <button
                  type="button"
                  onClick={() => {
                    setUserMenu(false);
                    onOpenShortcuts();
                  }}
                  className="flex w-full items-center gap-2 rounded-md px-2 py-[7px] text-[11.5px] text-[#514b41] transition hover:bg-[#f3eee3]"
                >
                  <Keyboard size={13} /> Keyboard shortcuts
                </button>
                <button
                  type="button"
                  onClick={() => {
                    setUserMenu(false);
                    onOpenModels();
                  }}
                  className="flex w-full items-center gap-2 rounded-md px-2 py-[7px] text-[11.5px] text-[#514b41] transition hover:bg-[#f3eee3]"
                >
                  <Cpu size={13} /> Change model
                </button>
                <div className="my-1 h-px bg-line" />
                <button
                  type="button"
                  onClick={() => setUserMenu(false)}
                  className="flex w-full items-center gap-2 rounded-md px-2 py-[7px] text-[11.5px] text-[#8f8779] transition hover:bg-[#f3eee3]"
                >
                  <LogOut size={13} /> Sign out of demo
                </button>
              </div>
            </>
          )}
        </div>

        <div className="flex items-center justify-center gap-1.5 border-t border-[#e4ded1] px-3 py-1.5">
          <span className="h-1 w-1 rounded-full bg-[#b3ab9d]" />
          <span className="font-mono text-[8.5px] uppercase tracking-[0.13em] text-[#a09788]">
            Nexus Cortex · Open source
          </span>
        </div>
      </aside>
    </>
  );
}
