import React, { useCallback, useEffect, useRef, useState } from 'react';
import type { ChatItem, CinemaVideo, ForumTopicItem } from '@/types';
import { api } from '@/services/api';
import { useApp } from '@/context/AppContext';
import type { TelegramTargetInfo } from '@/lib/linkUtils';
import { chatSyncStore, useSyncedDialogs } from '@/services/chatSyncStore';
import { useMediaQuery } from '@/lib/useMediaQuery';
import { readStorage, writeStorage } from '@/lib/clipboard';
import { DockedTelegramChat } from '@/components/DockedTelegramChat';
import { ErrorBoundary } from '@/components/ErrorBoundary';
import { ErrorStateBanner } from '@/components/ErrorStateBanner';
import { Input } from '@/components/ui/input';
import { Button } from '@/components/ui/button';
import { Badge } from '@/components/ui/badge';
import {
  Bookmark,
  Bot,
  Check,
  ChevronDown,
  ChevronRight,
  Compass,
  Hash,
  Layers,
  Loader2,
  Maximize2,
  MessageSquare,
  Minimize2,
  PanelLeftClose,
  PanelLeftOpen,
  Pin,
  RefreshCw,
  Search,
  Send,
  User,
  Users,
} from 'lucide-react';

interface DockedChannelPickerProps {
  selectedChat?: ChatItem;
  selectedChatId?: string | number;
  selectedTopicId?: number | null;
  onSelect: (chat: ChatItem) => void;
  onSelectTopic?: (chat: ChatItem, topicId: number | null, topicTitle?: string) => void;
  onClose?: () => void;
  onPlayVideo?: (video: CinemaVideo, forceBrowser?: boolean) => void;
  onPlayVlc?: (video: CinemaVideo) => void;
}

const DOCK_WIDTH_STORAGE_KEY = 'cinema_channel_dock_width';
const MIN_DOCK_WIDTH = 240;
const MAX_DOCK_WIDTH = 520;
const EXPANDED_DOCK_WIDTH = 440;

const readStoredDockWidth = (): number | null => {
  const raw = readStorage(DOCK_WIDTH_STORAGE_KEY, '');
  if (!raw) return null;
  const parsed = Number(raw);
  if (Number.isFinite(parsed) && parsed >= MIN_DOCK_WIDTH && parsed <= MAX_DOCK_WIDTH) {
    return parsed;
  }
  return null;
};

export const DockedChannelPicker: React.FC<DockedChannelPickerProps> = ({
  selectedChat,
  selectedChatId,
  selectedTopicId,
  onSelect,
  onSelectTopic,
  onClose,
  onPlayVideo,
  onPlayVlc,
}) => {
  const { addToast } = useApp();
  const { dialogs: syncedDialogs } = useSyncedDialogs();
  const [localChatsFallback, setLocalChatsFallback] = useState<ChatItem[]>([]);
  const chats = syncedDialogs.length > 0 ? syncedDialogs : localChatsFallback;
  const setChats = useCallback(
    (updater: ChatItem[] | ((prev: ChatItem[]) => ChatItem[])) => {
      if (typeof updater === 'function') {
        const next = updater(chatSyncStore.getDialogs());
        chatSyncStore.setDialogs(next);
        setLocalChatsFallback(next);
      } else {
        chatSyncStore.setDialogs(updater);
        setLocalChatsFallback(updater);
      }
    },
    []
  );
  const [loading, setLoading] = useState(false);
  const [loadError, setLoadError] = useState<string | null>(null);
  const [search, setSearch] = useState('');
  const [filter, setFilter] = useState<'all' | 'channel' | 'user' | 'group' | 'bot' | 'saved' | 'contact'>('all');
  const [unreadOnly, setUnreadOnly] = useState(false);
  const [resolvingTarget, setResolvingTarget] = useState(false);
  const [resolveError, setResolveError] = useState<string | null>(null);
  const [activeConversation, setActiveConversation] = useState<ChatItem | null>(null);
  const [expandedForumIds, setExpandedForumIds] = useState<Set<string>>(() => new Set());
  const [topicsByChatId, setTopicsByChatId] = useState<Record<string, ForumTopicItem[]>>({});
  const [topicsLoadingByChatId, setTopicsLoadingByChatId] = useState<Record<string, boolean>>({});
  const [topicsErrorByChatId, setTopicsErrorByChatId] = useState<Record<string, string | null>>({});
  const [activeTopic, setActiveTopic] = useState<{
    chatId: string;
    topicId: number | null;
    title?: string;
  } | null>(null);
  const [pendingJumpTarget, setPendingJumpTarget] = useState<{
    chatId: string | number;
    messageId: number;
    nonce: number;
  } | null>(null);

  useEffect(() => {
    const handleLocateInChat = async (e: Event) => {
      const detail = (e as CustomEvent<{ chatId: string | number; messageId: number; chatTitle?: string }>).detail;
      if (!detail?.chatId || !detail?.messageId) return;
      const targetIdStr = String(detail.chatId);
      let targetChat = chats.find(
        (c) => String(c.id) === targetIdStr || (c.canonical_peer_id && String(c.canonical_peer_id) === targetIdStr)
      );
      if (!targetChat) {
        try {
          const res = await api.resolveChat(targetIdStr, false);
          if (res?.chat) {
            targetChat = res.chat;
            setChats((prev) =>
              prev.some((c) => String(c.id) === String(res.chat.id)) ? prev : [res.chat, ...prev]
            );
          }
        } catch {
          targetChat = {
            id: detail.chatId,
            name: detail.chatTitle || targetIdStr,
            title: detail.chatTitle || targetIdStr,
            type: 'channel',
            unread_count: 0,
          } as ChatItem;
        }
      }
      if (targetChat) {
        setPendingJumpTarget({
          chatId: targetChat.id,
          messageId: detail.messageId,
          nonce: Date.now(),
        });
        setActiveConversation(targetChat);
        onSelect(targetChat);
      }
    };
    window.addEventListener('tg:locate-in-chat', handleLocateInChat);
    return () => window.removeEventListener('tg:locate-in-chat', handleLocateInChat);
  }, [chats, onSelect, setChats]);
  const [isExpanded, setIsExpanded] = useState(false);
  const [customWidth, setCustomWidth] = useState<number | null>(readStoredDockWidth);
  const [isResizing, setIsResizing] = useState(false);

  const asideRef = useRef<HTMLElement | null>(null);
  const searchInputRef = useRef<HTMLInputElement | null>(null);
  const triggerElementRef = useRef<HTMLElement | null>(null);
  const dragCleanupRef = useRef<(() => void) | null>(null);
  const isDesktop = useMediaQuery('(min-width: 1024px)');
  const isMobileOverlay = !isDesktop && Boolean(onClose);

  useEffect(() => {
    return () => {
      dragCleanupRef.current?.();
      dragCleanupRef.current = null;
    };
  }, []);

  useEffect(() => {
    if (!isMobileOverlay) return;

    triggerElementRef.current = (document.activeElement && document.activeElement !== document.body)
      ? (document.activeElement as HTMLElement)
      : document.querySelector<HTMLElement>('button[aria-label="Open Channels & Chats Sidebar"]');

    const timer = setTimeout(() => {
      if (searchInputRef.current) {
        searchInputRef.current.focus();
      } else if (asideRef.current) {
        const firstFocusable = asideRef.current.querySelector<HTMLElement>(
          'button:not([disabled]), [href], input:not([disabled]), select:not([disabled]), [tabindex]:not([tabindex="-1"])'
        );
        firstFocusable?.focus();
      }
    }, 50);

    const handleKeyDown = (e: KeyboardEvent) => {
      if (e.key === 'Escape') {
        e.preventDefault();
        onClose?.();
        return;
      }

      if (e.key === 'Tab' && asideRef.current) {
        const focusable = Array.from(asideRef.current.querySelectorAll<HTMLElement>(
          'button:not([disabled]), [href], input:not([disabled]), select:not([disabled]), textarea:not([disabled]), [tabindex]:not([tabindex="-1"])'
        )).filter((el) => el.offsetParent !== null || el.getClientRects().length > 0);
        if (focusable.length === 0) return;
        const first = focusable[0];
        const last = focusable[focusable.length - 1];

        if (!asideRef.current.contains(document.activeElement)) {
          e.preventDefault();
          first.focus();
          return;
        }

        if (e.shiftKey) {
          if (document.activeElement === first) {
            e.preventDefault();
            last.focus();
          }
        } else {
          if (document.activeElement === last) {
            e.preventDefault();
            first.focus();
          }
        }
      }
    };

    window.addEventListener('keydown', handleKeyDown);
    let restoreTimer: ReturnType<typeof setTimeout> | null = null;
    return () => {
      clearTimeout(timer);
      if (restoreTimer) clearTimeout(restoreTimer);
      window.removeEventListener('keydown', handleKeyDown);
      restoreTimer = setTimeout(() => {
        const btn = (triggerElementRef.current && triggerElementRef.current.isConnected)
          ? triggerElementRef.current
          : document.querySelector<HTMLElement>('button[aria-label="Open Channels & Chats Sidebar"]');
        btn?.focus();
      }, 80);
    };
  }, [isMobileOverlay, onClose]);

  const fetchForumTopics = useCallback(async (chatId: string | number, force = false) => {
    const key = String(chatId);
    if (!force && Object.prototype.hasOwnProperty.call(topicsByChatId, key)) {
      return;
    }
    setTopicsLoadingByChatId((prev) => ({ ...prev, [key]: true }));
    setTopicsErrorByChatId((prev) => ({ ...prev, [key]: null }));
    try {
      const list = await api.getChatTopics(chatId);
      setTopicsByChatId((prev) => ({ ...prev, [key]: Array.isArray(list) ? list : [] }));
    } catch (err: any) {
      setTopicsErrorByChatId((prev) => ({
        ...prev,
        [key]: err?.message || 'Failed to load topics.',
      }));
    } finally {
      setTopicsLoadingByChatId((prev) => ({ ...prev, [key]: false }));
    }
  }, [topicsByChatId]);

  const toggleForumExpanded = useCallback((chat: ChatItem) => {
    const key = String(chat.id);
    setExpandedForumIds((prev) => {
      const next = new Set(prev);
      if (next.has(key)) {
        next.delete(key);
      } else {
        next.add(key);
        void fetchForumTopics(chat.id, false);
      }
      return next;
    });
  }, [fetchForumTopics]);

  const loadChats = useCallback(async (forceRefresh = false) => {
    setLoading(true);
    setLoadError(null);
    const fetchStartedAt = Date.now();
    try {
      const data = await api.getChats(forceRefresh);
      chatSyncStore.setDialogs(data, fetchStartedAt);
      const nextDialogs = chatSyncStore.getDialogs();
      setLocalChatsFallback(nextDialogs);
      setActiveConversation((cur) => {
        if (!cur) return cur;
        const fresh = nextDialogs.find((c) => String(c.id) === String(cur.id));
        return fresh ? { ...cur, ...fresh } : cur;
      });
      if (forceRefresh) {
        const expandedKeys = Array.from(expandedForumIds);
        setTopicsByChatId((prev) => {
          const retained: Record<string, ForumTopicItem[]> = {};
          for (const k of expandedKeys) {
            if (prev[k]) retained[k] = prev[k];
          }
          return retained;
        });
        for (const k of expandedKeys) {
          void fetchForumTopics(k, true);
        }
      }
    } catch (e: any) {
      setLoadError(e?.message || 'Failed to load chats.');
    } finally {
      setLoading(false);
    }
  }, [expandedForumIds, fetchForumTopics]);

  useEffect(() => {
    let active = true;
    chatSyncStore.ensureStarted();
    void (async () => {
      if (!active) return;
      setLoading(true);
      setLoadError(null);
      const fetchStartedAt = Date.now();
      try {
        const data = await api.getChats(false);
        if (active) {
          chatSyncStore.setDialogs(data, fetchStartedAt);
          setLocalChatsFallback(chatSyncStore.getDialogs());
        }
      } catch (e: any) {
        if (active) setLoadError(e?.message || 'Failed to load chats.');
      } finally {
        if (active) setLoading(false);
      }
    })();

    return () => {
      active = false;
    };
  }, []);

  const persistWidth = useCallback((width: number | null) => {
    setCustomWidth(width);
    if (width === null) {
      writeStorage(DOCK_WIDTH_STORAGE_KEY, '');
    } else {
      writeStorage(DOCK_WIDTH_STORAGE_KEY, String(width));
    }
  }, []);

  const getMaxAllowedWidth = () => {
    const rightDockWidth = document.getElementById('continue-watching-dock')?.getBoundingClientRect().width || 0;
    return Math.max(
      MIN_DOCK_WIDTH,
      Math.min(MAX_DOCK_WIDTH, window.innerWidth - rightDockWidth - 420)
    );
  };

  const handleResizePointerDown = (e: React.PointerEvent<HTMLDivElement>) => {
    if (!isDesktop || !asideRef.current) return;
    e.preventDefault();
    dragCleanupRef.current?.();
    const startX = e.clientX;
    const startWidth = asideRef.current.getBoundingClientRect().width;
    setIsResizing(true);

    const maxAllowedForViewport = getMaxAllowedWidth();

    const handlePointerMove = (moveEvent: PointerEvent) => {
      const delta = moveEvent.clientX - startX;
      const nextWidth = Math.round(
        Math.max(MIN_DOCK_WIDTH, Math.min(maxAllowedForViewport, startWidth + delta))
      );
      setCustomWidth(nextWidth);
    };

    const cleanupDrag = () => {
      window.removeEventListener('pointermove', handlePointerMove);
      window.removeEventListener('pointerup', handlePointerUp);
      window.removeEventListener('pointercancel', handlePointerUp);
      dragCleanupRef.current = null;
    };

    const handlePointerUp = (upEvent: PointerEvent) => {
      cleanupDrag();
      setIsResizing(false);

      const delta = upEvent.clientX - startX;
      const finalWidth = Math.round(
        Math.max(MIN_DOCK_WIDTH, Math.min(maxAllowedForViewport, startWidth + delta))
      );
      persistWidth(finalWidth);
    };

    dragCleanupRef.current = cleanupDrag;
    window.addEventListener('pointermove', handlePointerMove);
    window.addEventListener('pointerup', handlePointerUp);
    window.addEventListener('pointercancel', handlePointerUp);
  };

  const handleResizeKeyDown = (e: React.KeyboardEvent<HTMLDivElement>) => {
    if (!isDesktop || !asideRef.current) return;
    const current = customWidth ?? Math.round(asideRef.current.getBoundingClientRect().width);
    const maxAllowed = getMaxAllowedWidth();
    if (e.key === 'ArrowRight') {
      e.preventDefault();
      persistWidth(Math.min(maxAllowed, current + 20));
    } else if (e.key === 'ArrowLeft') {
      e.preventDefault();
      persistWidth(Math.max(MIN_DOCK_WIDTH, current - 20));
    } else if (e.key === 'Home') {
      e.preventDefault();
      persistWidth(null);
      setIsExpanded(false);
    }
  };

  const filteredChats = chats.filter((c) => {
    const matchesSearch =
      c.name.toLowerCase().includes(search.toLowerCase()) ||
      (c.username && c.username.toLowerCase().includes(search.toLowerCase()));

    if (!matchesSearch) return false;
    if (unreadOnly && !(c.unread_count && c.unread_count > 0)) return false;

    if (filter === 'all') {
      if (search.trim()) return true;
      return c.type !== 'contact' && !c.is_contact;
    }
    if (filter === 'saved') return c.type === 'saved_messages';
    if (filter === 'channel') return c.type === 'channel' || c.type === 'supergroup';
    if (filter === 'user') return c.type === 'user';
    if (filter === 'group') return c.type === 'group' || c.type === 'supergroup';
    if (filter === 'bot') return c.type === 'bot';
    if (filter === 'contact') return c.type === 'contact' || Boolean(c.is_contact);

    return true;
  });

  const looksLikeTelegramHandle =
    /^(?:@|(?:https?:\/\/)?(?:www\.)?(?:t\.me|telegram\.me|telegram\.dog)\/|tg:\/\/)/i.test(search.trim());

  const handleOpenChat = (chat: ChatItem) => {
    setPendingJumpTarget(null);
    setActiveTopic(null);
    onSelect(chat);
    setActiveConversation(chat);
  };

  const handleOpenTopic = (chat: ChatItem, topicId: number | null, topicTitle?: string) => {
    setPendingJumpTarget(null);
    setActiveTopic({ chatId: String(chat.id), topicId, title: topicTitle });
    onSelect(chat);
    onSelectTopic?.(chat, topicId, topicTitle);
    setActiveConversation(chat);
  };

  const handleResolveAndOpen = useCallback(
    async (query: string, join = false, targetMeta?: TelegramTargetInfo): Promise<boolean> => {
      const clean = query.trim();
      if (!clean) return false;
      setResolvingTarget(true);
      setResolveError(null);
      try {
        const res = await api.resolveChat(clean, join);
        if (res?.chat) {
          setChats((prev) => {
            if (prev.some((c) => String(c.id) === String(res.chat.id))) return prev;
            return [res.chat, ...prev];
          });
          const targetMsgId = res.message_id ?? targetMeta?.messageId;
          if (targetMsgId && targetMsgId > 0) {
            setPendingJumpTarget({
              chatId: res.chat.id,
              messageId: targetMsgId,
              nonce: Date.now(),
            });
          } else {
            setPendingJumpTarget(null);
          }
          setActiveConversation(res.chat);
          onSelect(res.chat);
          return true;
        }
        return false;
      } catch (err: any) {
        const errMsg = err?.message || `Could not open ${clean}`;
        setResolveError(errMsg);
        addToast({ type: 'error', title: 'Could Not Open Link', message: errMsg });
        return false;
      } finally {
        setResolvingTarget(false);
      }
    },
    [addToast, onSelect, setChats]
  );

  const handleChatRead = useCallback((chatId: string | number) => {
    chatSyncStore.markDialogUnreadZero(chatId);
    setActiveConversation((cur) =>
      cur && String(cur.id) === String(chatId) && cur.unread_count
        ? { ...cur, unread_count: 0 }
        : cur
    );
  }, []);

  const getChatIcon = (type: ChatItem['type']) => {
    switch (type) {
      case 'saved_messages':
        return <Bookmark className="w-3.5 h-3.5 text-sky-600 dark:text-sky-400" />;
      case 'channel':
        return <Hash className="w-3.5 h-3.5 text-emerald-600 dark:text-emerald-400" />;
      case 'supergroup':
      case 'group':
        return <Users className="w-3.5 h-3.5 text-violet-600 dark:text-violet-400" />;
      case 'bot':
        return <Bot className="w-3.5 h-3.5 text-cyan-600 dark:text-cyan-400" />;
      case 'user':
        return <MessageSquare className="w-3.5 h-3.5 text-amber-600 dark:text-amber-400" />;
      case 'contact':
        return <User className="w-3.5 h-3.5 text-blue-600 dark:text-blue-400" />;
      default:
        return <MessageSquare className="w-3.5 h-3.5 text-muted-foreground" />;
    }
  };

  const isPhoneModal = isDesktop && isExpanded;

  const desktopWidthClasses = isPhoneModal
    ? 'fixed inset-0 z-50 flex items-center justify-center bg-black/55 backdrop-blur-sm p-3 sm:p-5'
    : 'static z-auto w-[21%] min-w-[240px] max-w-[310px] p-0 bg-transparent shadow-none';

  const desktopInlineStyle: React.CSSProperties | undefined =
    isDesktop && customWidth !== null && !isPhoneModal
      ? { width: `${customWidth}px`, minWidth: `${MIN_DOCK_WIDTH}px`, maxWidth: `${MAX_DOCK_WIDTH}px` }
      : undefined;

  return (
    <>
      {onClose && (
        <div
          className="fixed inset-0 bg-black/60 backdrop-blur-xs z-40 lg:hidden"
          onClick={onClose}
          aria-hidden="true"
        />
      )}

      <aside
        id="telegram-chat-dock"
        ref={asideRef}
        role={isMobileOverlay || isPhoneModal ? 'dialog' : undefined}
        aria-modal={isMobileOverlay || isPhoneModal ? 'true' : undefined}
        aria-label="Channels & Chats Drawer"
        style={desktopInlineStyle}
        onClick={isPhoneModal ? () => setIsExpanded(false) : undefined}
        className={`${
          isDesktop
            ? desktopWidthClasses
            : 'fixed inset-y-0 left-0 z-50 w-[88vw] max-w-[380px] p-2 bg-background/95 backdrop-blur-xl shadow-2xl'
        } shrink-0 h-full flex flex-col min-h-0 transition-none animate-in slide-in-from-left-3 duration-200 ${
          isResizing ? 'select-none' : ''
        }`}
      >
        <div
          onClick={isPhoneModal ? (e) => e.stopPropagation() : undefined}
          className={`relative flex flex-col min-h-0 space-y-1.5 ${
            isPhoneModal
              ? 'h-[min(88vh,860px)] aspect-[9/19.5] w-auto max-w-[94vw] min-w-[340px] p-2.5 pt-2 rounded-[2rem] border-2 border-border/80 bg-card/95 backdrop-blur-xl shadow-2xl overflow-hidden'
              : 'h-full p-2 rounded-xl border border-border/70 bg-card/85 backdrop-blur-xl shadow-xs'
          }`}
        >
          {isPhoneModal && (
            <div className="flex items-center justify-center pb-0.5 shrink-0" aria-hidden="true">
              <div className="w-16 h-1 rounded-full bg-muted-foreground/30" />
            </div>
          )}
          {activeConversation ? (
            <div className="flex-1 min-h-0 flex gap-1.5 overflow-hidden">
              <div
                aria-label="Quick switch chats"
                className="w-12 shrink-0 flex flex-col items-center gap-2 py-1.5 px-1.5 border-r border-border/50 overflow-y-auto scrollbar-none"
              >
                <button
                  type="button"
                  onClick={() => {
                    setPendingJumpTarget(null);
                    setActiveConversation(null);
                  }}
                  title="All Telegram Chats"
                  aria-label="All Telegram Chats"
                  className="w-8 h-8 rounded-xl flex items-center justify-center text-muted-foreground hover:text-foreground hover:bg-muted/70 transition-colors cursor-pointer shrink-0 border border-border/60 bg-background/40"
                >
                  <PanelLeftOpen className="w-4 h-4" />
                </button>
                <div className="w-6 h-px bg-border/50 shrink-0" />
                {(filteredChats.some((c) => String(c.id) === String(activeConversation.id))
                  ? filteredChats
                  : [activeConversation, ...filteredChats]
                ).map((railChat) => {
                  const isRailActive = String(railChat.id) === String(activeConversation.id);
                  const unreadCount = Number(railChat.unread_count || 0);
                  const unreadLabel = unreadCount > 99 ? '99+' : String(unreadCount);
                  return (
                    <button
                      key={railChat.id}
                      type="button"
                      onClick={() => handleOpenChat(railChat)}
                      title={railChat.name}
                      aria-label={railChat.name}
                      aria-current={isRailActive ? 'true' : undefined}
                      className={`relative w-8 h-8 flex items-center justify-center transition-all duration-150 cursor-pointer shrink-0 ${
                        isRailActive
                          ? 'rounded-xl ring-2 ring-primary ring-offset-2 ring-offset-card bg-primary/15 shadow-sm'
                          : 'rounded-full hover:rounded-xl opacity-85 hover:opacity-100 bg-accent/60'
                      }`}
                    >
                      <div
                        className={`relative w-full h-full overflow-hidden flex items-center justify-center transition-[border-radius] duration-150 ${
                          isRailActive ? 'rounded-xl' : 'rounded-full hover:rounded-xl'
                        }`}
                      >
                        {getChatIcon(railChat.type)}
                        {railChat.photo_url && (
                          <img
                            key={railChat.photo_url}
                            src={railChat.photo_url}
                            alt=""
                            className="absolute inset-0 w-full h-full object-cover"
                            onError={(e) => {
                              (e.currentTarget as HTMLElement).style.display = 'none';
                            }}
                          />
                        )}
                      </div>
                      {unreadCount > 0 && !isRailActive && (
                        <span
                          aria-hidden="true"
                          className="absolute -top-1 -right-1 min-w-[16px] h-4 px-1 rounded-full bg-sky-500 text-white text-[9px] font-bold leading-none flex items-center justify-center ring-2 ring-card shadow-xs"
                        >
                          {unreadLabel}
                        </span>
                      )}
                    </button>
                  );
                })}
              </div>

              <div className="flex-1 min-w-0 min-h-0 flex flex-col">
                <ErrorBoundary
                  compact
                  context={`Telegram Chat (${activeConversation.name})`}
                  onReset={() => setActiveConversation(null)}
                >
                  <DockedTelegramChat
                    key={`${String(activeConversation.id)}:${activeTopic?.chatId === String(activeConversation.id) ? (activeTopic.topicId ?? 'all') : 'all'}`}
                    chat={activeConversation}
                    topicId={activeTopic?.chatId === String(activeConversation.id) ? activeTopic.topicId : null}
                    topicTitle={activeTopic?.chatId === String(activeConversation.id) ? activeTopic.title : undefined}
                    allChats={chats}
                    showBackButton={false}
                    onBackToChats={() => {
                      setPendingJumpTarget(null);
                      setActiveConversation(null);
                    }}
                    onClose={isMobileOverlay ? onClose : undefined}
                    onPlayVideo={onPlayVideo}
                    onPlayVlc={onPlayVlc}
                    onChatRead={handleChatRead}
                    onOpenTargetChat={(target, meta) => handleResolveAndOpen(target, false, meta)}
                    jumpToTarget={pendingJumpTarget}
                    isOpeningTarget={resolvingTarget}
                    isExpanded={isExpanded}
                    onToggleExpand={() => {
                      setIsExpanded((v) => !v);
                      if (!isExpanded && customWidth !== null && customWidth < EXPANDED_DOCK_WIDTH) {
                        persistWidth(null);
                      }
                    }}
                    showExpandControl={isDesktop}
                  />
                </ErrorBoundary>
              </div>
            </div>
          ) : (
            <>
              <div className="flex items-center justify-between pb-1.5 border-b border-border/50 shrink-0 px-0.5">
                <div className="flex items-center gap-1.5 min-w-0">
                  <Send className="w-3.5 h-3.5 text-sky-600 dark:text-sky-400 shrink-0" />
                  <h3 className="text-xs font-semibold text-foreground truncate">Telegram Chats</h3>
                  <Badge variant="outline" className="text-[10px] h-4 px-1.5 border-primary/30 text-primary bg-primary/10 font-mono shrink-0">
                    {filteredChats.length}
                  </Badge>
                </div>
                <div className="flex items-center gap-0.5 shrink-0">
                  <button
                    type="button"
                    onClick={() => setUnreadOnly((v) => !v)}
                    aria-pressed={unreadOnly}
                    title={unreadOnly ? 'Showing unread chats only' : 'Filter unread chats'}
                    className={`h-7 px-1.5 rounded-md text-[10px] font-semibold transition-colors cursor-pointer ${
                      unreadOnly
                        ? 'bg-primary/15 text-primary border border-primary/30'
                        : 'text-muted-foreground hover:text-foreground hover:bg-muted/60'
                    }`}
                  >
                    Unread
                  </button>
                  <Button
                    variant="ghost"
                    size="sm"
                    onClick={() => loadChats(true)}
                    disabled={loading}
                    aria-label="Refresh dialogs"
                    className="h-7 w-7 p-0 text-muted-foreground hover:text-foreground cursor-pointer"
                    title="Refresh dialogs"
                  >
                    <RefreshCw className={`w-3.5 h-3.5 ${loading ? 'animate-spin' : ''}`} />
                  </Button>
                  {isDesktop && (
                    <Button
                      variant="ghost"
                      size="sm"
                      onClick={() => setIsExpanded((v) => !v)}
                      aria-label={isExpanded ? 'Compact dock width' : 'Open phone-ratio Telegram'}
                      className="h-7 w-7 p-0 text-muted-foreground hover:text-foreground cursor-pointer"
                      title={isExpanded ? 'Compact dock width' : 'Open phone-ratio Telegram'}
                    >
                      {isExpanded ? <Minimize2 className="w-3.5 h-3.5" /> : <Maximize2 className="w-3.5 h-3.5" />}
                    </Button>
                  )}
                  {isMobileOverlay && onClose && (
                    <button
                      type="button"
                      onClick={onClose}
                      className="p-1.5 min-w-[36px] min-h-[36px] sm:min-w-[28px] sm:min-h-[28px] flex items-center justify-center rounded-md text-muted-foreground hover:text-foreground hover:bg-muted/60 transition-colors cursor-pointer"
                      title="Close Telegram Chat Dock (Ctrl+B)"
                      aria-label="Close channels sidebar"
                    >
                      <PanelLeftClose className="w-4 h-4" />
                    </button>
                  )}
                </div>
              </div>

              <div className="relative shrink-0">
                <Search className="w-3 h-3 absolute left-2 top-1/2 -translate-y-1/2 text-muted-foreground" />
                <Input
                  ref={searchInputRef}
                  aria-label="Search chats and channels"
                  placeholder="Search chats, @user, or t.me link..."
                  value={search}
                  onChange={(e) => {
                    setSearch(e.target.value);
                    if (resolveError) setResolveError(null);
                  }}
                  onKeyDown={(e) => {
                    if (e.key === 'Enter' && looksLikeTelegramHandle) {
                      e.preventDefault();
                      void handleResolveAndOpen(search, false);
                    }
                  }}
                  className="pl-7 h-7 text-xs bg-background/60"
                />
              </div>

              {looksLikeTelegramHandle && (
                <button
                  type="button"
                  disabled={resolvingTarget}
                  onClick={() => void handleResolveAndOpen(search, false)}
                  className="w-full px-2 py-1.5 rounded-lg bg-sky-500/10 hover:bg-sky-500/20 border border-sky-500/30 text-[11px] font-medium text-sky-600 dark:text-sky-400 flex items-center justify-between gap-2 cursor-pointer shrink-0"
                >
                  <span className="flex items-center gap-1.5 truncate">
                    {resolvingTarget ? (
                      <Loader2 className="w-3 h-3 animate-spin shrink-0" />
                    ) : (
                      <Compass className="w-3 h-3 shrink-0" />
                    )}
                    <span className="truncate">Open {search.trim()} in Telegram</span>
                  </span>
                  <ChevronRight className="w-3 h-3 shrink-0" />
                </button>
              )}

              {resolveError && (
                <p className="text-[10px] text-destructive px-1 shrink-0">{resolveError}</p>
              )}

              <div className="flex items-center gap-1 flex-wrap pb-0.5 shrink-0">
                {(
                  [
                    { id: 'all', label: 'All' },
                    { id: 'channel', label: 'Channels' },
                    { id: 'user', label: 'Chats' },
                    { id: 'group', label: 'Groups' },
                    { id: 'bot', label: 'Bots' },
                    { id: 'saved', label: 'Saved' },
                    { id: 'contact', label: 'Contacts' },
                  ] as const
                ).map((tab) => (
                  <button
                    type="button"
                    key={tab.id}
                    onClick={() => setFilter(tab.id)}
                    className={`text-[11px] px-2 py-0.5 min-h-[28px] rounded-full whitespace-nowrap transition-colors cursor-pointer flex items-center justify-center shrink-0 ${
                      filter === tab.id
                        ? 'bg-primary text-primary-foreground font-semibold shadow-xs'
                        : 'bg-muted/50 text-muted-foreground hover:text-foreground hover:bg-muted font-medium'
                    }`}
                  >
                    {tab.label}
                  </button>
                ))}
              </div>

              <div className="flex-1 min-h-0 overflow-y-auto space-y-1 pr-1 scrollbar-thin cinema-scroll-smooth">
                {loadError && chats.length === 0 ? (
                  <div className="p-2">
                    <ErrorStateBanner
                      compact
                      error={{
                        title: 'Dialogs Unavailable',
                        message: loadError,
                        context: 'Telegram Chat Dock',
                        endpoint: 'GET /api/chats',
                      }}
                      onRetry={() => void loadChats(true)}
                    />
                  </div>
                ) : loading && chats.length === 0 ? (
                  <div className="p-8 text-center text-xs text-muted-foreground space-y-2.5">
                    <RefreshCw className="w-4 h-4 mx-auto animate-spin text-primary" />
                    <div className="w-32 h-1 mx-auto rounded-full bg-muted overflow-hidden">
                      <div className="h-full bg-primary rounded-full tg-progress-indeterminate" />
                    </div>
                    <div>Loading channels...</div>
                  </div>
                ) : filteredChats.length === 0 ? (
                  <div className="p-6 text-center text-xs text-muted-foreground">
                    No matching channels found.
                  </div>
                ) : (
                  filteredChats.map((chat) => {
                    const currentId = selectedChat?.id ?? selectedChatId;
                    const isSelected =
                      String(chat.id) === String(currentId) ||
                      ((currentId === 'me' || currentId === 'self') && chat.type === 'saved_messages') ||
                      String(chat.id).replace(/^-100/, '').replace(/^-/, '') === String(currentId).replace(/^-100/, '').replace(/^-/, '');
                    const isUnread = Boolean(chat.unread_count && chat.unread_count > 0);
                    const isForum = Boolean(chat.is_forum);
                    const chatKey = String(chat.id);
                    const isForumExpanded = isForum && expandedForumIds.has(chatKey);
                    const forumTopics = isForum ? topicsByChatId[chatKey] || [] : [];
                    const isTopicsLoading = isForum && Boolean(topicsLoadingByChatId[chatKey]);
                    const topicsError = isForum ? topicsErrorByChatId[chatKey] : null;
                    const currentTopicForChat: number | null | undefined =
                      isSelected && selectedTopicId !== undefined
                        ? selectedTopicId
                        : activeTopic?.chatId === chatKey
                          ? activeTopic.topicId
                          : undefined;

                    const rowInner = (
                      <>
                        <div className="flex items-center gap-2 min-w-0">
                          <div className="relative w-7 h-7 rounded-full bg-accent flex items-center justify-center shrink-0 overflow-hidden">
                            {getChatIcon(chat.type)}
                            {chat.photo_url && (
                              <img
                                key={chat.photo_url}
                                src={chat.photo_url}
                                alt=""
                                className="absolute inset-0 w-full h-full object-cover"
                                onError={(e) => {
                                  (e.currentTarget as HTMLElement).style.display = 'none';
                                }}
                              />
                            )}
                          </div>
                          <div className="min-w-0">
                            <div className="text-xs font-medium truncate flex items-center gap-1.5">
                              {isUnread && <span className="w-2 h-2 rounded-full bg-sky-400 shrink-0" aria-hidden="true" />}
                              <span className={`truncate ${isSelected ? 'text-primary font-semibold' : isUnread ? 'font-semibold text-foreground' : 'text-foreground'}`}>
                                {chat.name}
                              </span>
                              {chat.pinned && <Pin className="w-2.5 h-2.5 text-muted-foreground rotate-45 shrink-0" />}
                              {chat.type === 'bot' && (
                                <Badge variant="outline" className="text-[10px] px-1 py-0 h-3.5 border-cyan-500/40 text-cyan-700 dark:text-cyan-400 bg-cyan-500/15 font-semibold tracking-wide">
                                  BOT
                                </Badge>
                              )}
                            </div>
                            <div className="text-[11px] text-muted-foreground truncate">
                              {chat.username
                                ? `@${chat.username}`
                                : isForum
                                  ? 'Forum Group'
                                  : chat.type === 'user'
                                    ? 'Direct Chat'
                                    : chat.type === 'contact'
                                      ? 'Contact'
                                      : chat.type.replace('_', ' ')}
                            </div>
                          </div>
                        </div>

                        <div className="flex items-center gap-1 shrink-0">
                          {isUnread ? (
                            <span className="text-[10px] bg-sky-500 text-white font-bold px-1.5 min-w-[20px] h-5 rounded-full flex items-center justify-center shadow-xs shadow-sky-500/30">
                              {chat.unread_count}
                            </span>
                          ) : null}
                          {isSelected && <Check className="w-3.5 h-3.5 text-primary" />}
                          {!isForum && (
                            <ChevronRight className="w-3 h-3 text-muted-foreground/60 opacity-0 group-hover:opacity-100 transition-opacity" />
                          )}
                        </div>
                      </>
                    );

                    if (!isForum) {
                      return (
                        <button
                          key={chat.id}
                          type="button"
                          onClick={() => handleOpenChat(chat)}
                          className={`group w-full text-left p-1.5 rounded-lg flex items-center justify-between gap-2 transition-all cursor-pointer ${
                            isSelected
                              ? 'bg-primary/15 text-foreground border-l-2 border-primary shadow-2xs'
                              : isUnread
                                ? 'bg-sky-500/[0.08] hover:bg-sky-500/[0.14] border-l-2 border-sky-400/80 text-foreground'
                                : 'hover:bg-accent/50 text-muted-foreground hover:text-foreground'
                          }`}
                        >
                          {rowInner}
                        </button>
                      );
                    }

                    return (
                      <div key={chat.id} className="space-y-0.5">
                        <div
                          className={`group w-full rounded-lg flex items-center justify-between gap-1 transition-all ${
                            isSelected
                              ? 'bg-primary/15 text-foreground border-l-2 border-primary shadow-2xs'
                              : isUnread
                                ? 'bg-sky-500/[0.08] hover:bg-sky-500/[0.14] border-l-2 border-sky-400/80 text-foreground'
                                : 'hover:bg-accent/50 text-muted-foreground hover:text-foreground'
                          }`}
                        >
                          <button
                            type="button"
                            onClick={() => handleOpenChat(chat)}
                            className="flex-1 min-w-0 text-left p-1.5 pr-0.5 flex items-center justify-between gap-2 cursor-pointer"
                          >
                            {rowInner}
                          </button>
                          <button
                            type="button"
                            onClick={(e) => {
                              e.stopPropagation();
                              toggleForumExpanded(chat);
                            }}
                            aria-expanded={isForumExpanded}
                            aria-label={`${isForumExpanded ? 'Collapse' : 'Expand'} topics for ${chat.name}`}
                            title={isForumExpanded ? 'Collapse topics' : 'Show forum topics'}
                            className="h-7 w-7 mr-0.5 shrink-0 rounded-md flex items-center justify-center text-muted-foreground hover:text-foreground hover:bg-background/60 transition-colors cursor-pointer"
                          >
                            {isTopicsLoading ? (
                              <Loader2 className="w-3.5 h-3.5 animate-spin text-primary" />
                            ) : isForumExpanded ? (
                              <ChevronDown className="w-3.5 h-3.5" />
                            ) : (
                              <ChevronRight className="w-3.5 h-3.5" />
                            )}
                          </button>
                        </div>

                        {isForumExpanded && (
                          <div
                            role="group"
                            aria-label={`Topics in ${chat.name}`}
                            className="ml-4 pl-2.5 border-l border-border/70 space-y-0.5 py-0.5"
                          >
                            <button
                              type="button"
                              onClick={() => handleOpenTopic(chat, null, 'All Topics')}
                              className={`w-full text-left px-2 py-1 rounded-md flex items-center justify-between gap-2 text-[11px] transition-colors cursor-pointer ${
                                isSelected && (currentTopicForChat === null || currentTopicForChat === undefined)
                                  ? 'bg-primary/15 text-primary font-semibold'
                                  : 'text-muted-foreground hover:text-foreground hover:bg-accent/50'
                              }`}
                            >
                              <span className="flex items-center gap-1.5 min-w-0">
                                <Layers className="w-3 h-3 shrink-0 opacity-80" />
                                <span className="truncate">All Topics</span>
                              </span>
                            </button>

                            {isTopicsLoading && forumTopics.length === 0 ? (
                              <div className="px-2 py-1.5 text-[10px] text-muted-foreground flex items-center gap-1.5">
                                <Loader2 className="w-3 h-3 animate-spin text-primary" />
                                <span>Loading topics...</span>
                              </div>
                            ) : topicsError ? (
                              <div className="px-2 py-1 text-[10px] text-destructive flex items-center justify-between gap-2">
                                <span className="truncate">{topicsError}</span>
                                <button
                                  type="button"
                                  onClick={() => void fetchForumTopics(chat.id, true)}
                                  className="underline hover:opacity-80 shrink-0 cursor-pointer"
                                >
                                  Retry
                                </button>
                              </div>
                            ) : forumTopics.length === 0 ? (
                              <div className="px-2 py-1 text-[10px] text-muted-foreground">
                                No topics found.
                              </div>
                            ) : (
                              forumTopics.map((topic) => {
                                const isTopicActive = isSelected && currentTopicForChat === topic.id;
                                const topicUnread = Number(topic.unread_count || 0);
                                return (
                                  <button
                                    key={topic.id}
                                    type="button"
                                    onClick={() => handleOpenTopic(chat, topic.id, topic.title)}
                                    className={`w-full text-left px-2 py-1 rounded-md flex items-center justify-between gap-2 text-[11px] transition-colors cursor-pointer ${
                                      isTopicActive
                                        ? 'bg-primary/15 text-primary font-semibold'
                                        : topicUnread > 0
                                          ? 'text-foreground font-medium hover:bg-sky-500/[0.12]'
                                          : 'text-muted-foreground hover:text-foreground hover:bg-accent/50'
                                    }`}
                                  >
                                    <span className="flex items-center gap-1.5 min-w-0">
                                      <Hash className="w-3 h-3 shrink-0 opacity-75" />
                                      <span className="truncate">{topic.title}</span>
                                    </span>
                                    {topicUnread > 0 && (
                                      <span className="text-[9px] bg-sky-500 text-white font-bold px-1.5 min-w-[16px] h-4 rounded-full flex items-center justify-center shrink-0">
                                        {topicUnread > 99 ? '99+' : topicUnread}
                                      </span>
                                    )}
                                  </button>
                                );
                              })
                            )}
                          </div>
                        )}
                      </div>
                    );
                  })
                )}
              </div>
            </>
          )}

          {isDesktop && (
            <div
              role="separator"
              tabIndex={0}
              aria-orientation="vertical"
              aria-label="Resize Telegram chat dock"
              aria-valuemin={MIN_DOCK_WIDTH}
              aria-valuemax={MAX_DOCK_WIDTH}
              aria-valuenow={customWidth ?? undefined}
              onPointerDown={handleResizePointerDown}
              onDoubleClick={() => {
                setIsExpanded(false);
                persistWidth(null);
              }}
              onKeyDown={handleResizeKeyDown}
              title="Drag to resize chat dock (double-click to reset)"
              className="hidden lg:flex items-center justify-center absolute top-2 bottom-2 -right-2 w-2.5 cursor-col-resize group z-20 focus:outline-none"
            >
              <div
                className={`w-0.5 h-10 rounded-full transition-all ${
                  isResizing
                    ? 'bg-sky-400 h-16 shadow-[0_0_8px_rgba(56,189,248,0.6)]'
                    : 'bg-border/60 group-hover:bg-sky-400/80 group-hover:h-14 group-focus-visible:bg-sky-400'
                }`}
              />
            </div>
          )}
        </div>
      </aside>
    </>
  );
};
