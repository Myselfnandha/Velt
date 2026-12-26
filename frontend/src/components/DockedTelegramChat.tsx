import React, { useCallback, useEffect, useMemo, useRef, useState } from 'react';
import type { ChatInfo, ChatItem, ChatMessage, CinemaVideo } from '@/types';
import { api, toContextualError } from '@/services/api';
import { socketService } from '@/services/socket';
import { chatSyncStore, useSyncStoreVersion, useThreadSyncState } from '@/services/chatSyncStore';
import { useApp } from '@/context/AppContext';
import { formatBytes } from '@/lib/formatters';
import { safeCopyToClipboard } from '@/lib/clipboard';
import {
  classifyTelegramTarget,
  matchesChatTarget,
  normalizeHref,
  type TelegramTargetInfo,
} from '@/lib/linkUtils';
import { ErrorStateBanner, type ContextualErrorInfo } from '@/components/ErrorStateBanner';
import { ChatRichMedia } from '@/components/chat/ChatRichMedia';
import { ChatForwardModal } from '@/components/chat/ChatForwardModal';
import { ChatInfoDrawer, type ChatMediaFilterType } from '@/components/chat/ChatInfoDrawer';
import { RichMessageText } from '@/components/chat/RichMessageText';
import { Button } from '@/components/ui/button';
import { Input } from '@/components/ui/input';
import {
  ArrowDown,
  Bell,
  BellOff,
  Bookmark,
  Bot,
  Check,
  CheckCheck,
  ChevronLeft,
  Copy,
  Eye,
  Forward,
  Hash,
  Info,
  Link2,
  ListChecks,
  Maximize2,
  MessageSquare,
  Minimize2,
  PanelLeftClose,
  Paperclip,
  Pencil,
  Pin,
  Play,
  RefreshCw,
  Reply,
  Search,
  Send,
  Smile,
  Trash2,
  Upload,
  User,
  Users,
  X,
  ZoomIn,
  ZoomOut,
  Download,
} from 'lucide-react';

interface DockedTelegramChatProps {
  chat: ChatItem;
  topicId?: number | null;
  topicTitle?: string;
  allChats?: ChatItem[];
  onBackToChats: () => void;
  onClose?: () => void;
  onPlayVideo?: (video: CinemaVideo, forceBrowser?: boolean) => void;
  onPlayVlc?: (video: CinemaVideo) => void;
  onChatRead?: (chatId: string | number) => void;
  onOpenTargetChat?: (target: string, meta?: TelegramTargetInfo) => Promise<boolean> | void;
  jumpToTarget?: { chatId: string | number; messageId: number; nonce: number } | null;
  isOpeningTarget?: boolean;
  isExpanded?: boolean;
  onToggleExpand?: () => void;
  showExpandControl?: boolean;
  showBackButton?: boolean;
}

interface LightboxPhoto {
  src: string;
  title: string;
  downloadUrl?: string;
}

const QUICK_REACTIONS = ['👍', '❤️', '🔥', '😂', '👏', '😢', '🎉', '🤔'];
const COMPOSER_EMOJIS = ['😀', '😂', '❤️', '🔥', '👍', '🎉', '😍', '🤔', '👏', '😭', '🙏', '✨', '⚡', '🎬', '🎧', '📎'];

const scrollContainerToBottom = (
  container: HTMLDivElement | null,
  behavior: ScrollBehavior = 'auto',
) => {
  if (!container) return;
  container.scrollTo({ top: container.scrollHeight, behavior });
};

const getDateDivider = (isoDate?: string | null): string => {
  if (!isoDate) return '';
  const d = new Date(isoDate);
  if (Number.isNaN(d.getTime())) return '';
  const now = new Date();
  if (d.toDateString() === now.toDateString()) return 'Today';
  const yesterday = new Date(now);
  yesterday.setDate(now.getDate() - 1);
  if (d.toDateString() === yesterday.toDateString()) return 'Yesterday';
  const sameYear = d.getFullYear() === now.getFullYear();
  return d.toLocaleDateString(undefined, {
    month: 'short',
    day: 'numeric',
    year: sameYear ? undefined : 'numeric',
  });
};

const formatMsgTime = (isoDate?: string | null): string => {
  if (!isoDate) return '';
  const d = new Date(isoDate);
  if (Number.isNaN(d.getTime())) return '';
  return d.toLocaleTimeString([], { hour: '2-digit', minute: '2-digit' });
};

export const DockedTelegramChat: React.FC<DockedTelegramChatProps> = ({
  chat,
  topicId = null,
  topicTitle,
  allChats = [],
  onBackToChats,
  onClose,
  onPlayVideo,
  onPlayVlc,
  onChatRead,
  onOpenTargetChat,
  jumpToTarget,
  isOpeningTarget = false,
  isExpanded = false,
  onToggleExpand,
  showExpandControl = true,
  showBackButton = true,
}) => {
  const { addToast, v3User } = useApp();
  useSyncStoreVersion();
  const { scopeKey } = chatSyncStore.resolveScopeForChat(chat);
  const thread = useThreadSyncState(chat);
  const syncHealth = chatSyncStore.getSyncHealth();
  // prefer the canonical peer id so aliased chat handles share one cache slot
  const effectiveChatId = chat.canonical_peer_id ?? chat.id;

  const [filteredMessages, setFilteredMessages] = useState<ChatMessage[]>([]);
  const [filteredHasMore, setFilteredHasMore] = useState(false);
  const [filteredLoading, setFilteredLoading] = useState(false);
  const [chatInfo, setChatInfo] = useState<ChatInfo | null>(null);
  const [loadingInfo, setLoadingInfo] = useState(false);
  const [showInfo, setShowInfo] = useState(false);
  const [localLoading, setLocalLoading] = useState(false);
  const [loadingOlder, setLoadingOlder] = useState(false);
  const [errorInfo, setErrorInfo] = useState<ContextualErrorInfo | null>(null);

  const [inputText, setInputText] = useState('');
  const [sending, setSending] = useState(false);
  const [uploadProgress, setUploadProgress] = useState<number | null>(null);
  const [pendingFile, setPendingFile] = useState<File | null>(null);
  const [sendAsDocument, setSendAsDocument] = useState(false);
  const [silentSend, setSilentSend] = useState(false);
  const [isDraggingFile, setIsDraggingFile] = useState(false);

  const [replyToMsg, setReplyToMsg] = useState<ChatMessage | null>(null);
  const [editingMsg, setEditingMsg] = useState<ChatMessage | null>(null);
  const [forwardMsg, setForwardMsg] = useState<ChatMessage | null>(null);
  const [forwarding, setForwarding] = useState(false);
  const [reactTargetId, setReactTargetId] = useState<number | null>(null);
  const [showEmojiPicker, setShowEmojiPicker] = useState(false);
  const [joiningOrLeaving, setJoiningOrLeaving] = useState(false);
  const [highlightedMsgId, setHighlightedMsgId] = useState<number | null>(null);

  const [isSearchOpen, setSearchOpen] = useState(false);
  const [searchQuery, setSearchQuery] = useState('');
  const [serverSearchQuery, setServerSearchQuery] = useState('');
  const [mediaFilter, setMediaFilter] = useState<ChatMediaFilterType>('all');

  const [copiedId, setCopiedId] = useState<number | null>(null);
  const [showScrollBottom, setShowScrollBottom] = useState(false);
  const [lightboxPhoto, setLightboxPhoto] = useState<LightboxPhoto | null>(null);
  const [zoomLevel, setZoomLevel] = useState(1);
  const [contextMenu, setContextMenu] = useState<{ msg: ChatMessage; x: number; y: number } | null>(null);
  const [selectedMsgIds, setSelectedMsgIds] = useState<Set<number>>(new Set());
  const contextMenuRef = useRef<HTMLDivElement | null>(null);

  const containerRef = useRef<HTMLDivElement | null>(null);
  const bottomRef = useRef<HTMLDivElement | null>(null);
  const fileInputRef = useRef<HTMLInputElement | null>(null);
  const composerRef = useRef<HTMLTextAreaElement | null>(null);
  const activeChatIdRef = useRef<string | number>(chat.id);
  const showScrollBottomRef = useRef(false);
  useEffect(() => {
    showScrollBottomRef.current = showScrollBottom;
  }, [showScrollBottom]);

  const isSelectMode = selectedMsgIds.size > 0;

  useEffect(() => {
    if (!contextMenu) return;
    const handleOutside = (e: MouseEvent) => {
      if (contextMenuRef.current && !contextMenuRef.current.contains(e.target as Node)) {
        setContextMenu(null);
      }
    };
    const handleEsc = (e: KeyboardEvent) => {
      if (e.key === 'Escape') setContextMenu(null);
    };
    window.addEventListener('mousedown', handleOutside);
    window.addEventListener('keydown', handleEsc);
    return () => {
      window.removeEventListener('mousedown', handleOutside);
      window.removeEventListener('keydown', handleEsc);
    };
  }, [contextMenu]);

  const toggleSelectMsg = useCallback((msgId: number) => {
    setSelectedMsgIds((prev) => {
      const next = new Set(prev);
      if (next.has(msgId)) next.delete(msgId);
      else next.add(msgId);
      return next;
    });
  }, []);

  const handleCopyMessageLink = useCallback(
    async (msg: ChatMessage) => {
      const username = (chat.username || '').replace(/^@/, '').trim();
      let link = '';
      if (username) {
        link = `https://t.me/${username}/${msg.id}`;
      } else {
        const rawId = String(effectiveChatId).replace(/^-100/, '').replace(/^-/, '');
        link = `https://t.me/c/${rawId}/${msg.id}`;
      }
      const ok = await safeCopyToClipboard(link);
      if (ok) {
        addToast({ type: 'success', title: 'Link Copied', message: link });
      }
    },
    [chat.username, effectiveChatId, addToast]
  );

  const hasTopicFilter = typeof topicId === 'number' && topicId > 0;
  const isFilteredView = Boolean(serverSearchQuery.trim() || mediaFilter !== 'all' || hasTopicFilter);
  const messages = useMemo(
    () => (isFilteredView ? filteredMessages : thread.orderedMessages),
    [isFilteredView, filteredMessages, thread.orderedMessages]
  );

  const handleBatchCopySelected = useCallback(async () => {
    const selected = messages.filter((m) => selectedMsgIds.has(m.id) && m.text);
    const text = selected.map((m) => m.text).join('\n\n');
    if (!text) return;
    const ok = await safeCopyToClipboard(text);
    if (ok) {
      addToast({ type: 'success', title: 'Copied', message: `${selected.length} message(s) copied.` });
      setSelectedMsgIds(new Set());
    }
  }, [messages, selectedMsgIds, addToast]);
  const hasMore = isFilteredView ? filteredHasMore : thread.hasMoreOlder;
  const loading = isFilteredView ? filteredLoading : localLoading && messages.length === 0;

  const PAGE_SIZE = 40;

  const loadMessages = useCallback(
    async (
      chatId: string | number,
      silent = false,
      searchTerm = serverSearchQuery,
      filterType: ChatMediaFilterType = mediaFilter
    ) => {
      const targetScope = chatSyncStore.resolveScopeForChat({
        id: chatId,
        type: chat.type,
        canonical_peer_id: chat.canonical_peer_id,
        account_id: chat.account_id,
        aliases: chat.aliases,
      }).scopeKey;
      const mfParam = filterType !== 'all' ? filterType : undefined;
      const hasFilter = Boolean((searchTerm || '').trim() || mfParam || hasTopicFilter);

      if (!silent) {
        if (hasFilter) setFilteredLoading(true);
        else setLocalLoading(true);
        setErrorInfo(null);
      }

      try {
        if (hasFilter) {
          const res = await api.getChatMessages(
            chatId,
            PAGE_SIZE,
            0,
            searchTerm || undefined,
            mfParam,
            undefined,
            hasTopicFilter ? topicId : undefined
          );
          if (String(activeChatIdRef.current) !== String(chatId)) return;
          const chronological = [...(res.messages || [])].reverse();
          setFilteredMessages(chronological);
          setFilteredHasMore((res.messages || []).length >= PAGE_SIZE);
          if (!silent) {
            setTimeout(() => {
              scrollContainerToBottom(containerRef.current, 'auto');
              setShowScrollBottom(false);
            }, 60);
          }
          return;
        }

        if (chatSyncStore.getThread(targetScope).initialLoaded && silent) {
          await chatSyncStore.reconcileThread(targetScope, 'manual_silent');
          return;
        }

        const res = await api.getChatMessages(chatId, PAGE_SIZE, 0, undefined, undefined, {
          reconcileRecent: 40,
        });
        if (String(activeChatIdRef.current) !== String(chatId)) return;
        chatSyncStore.applyMessagesResponse(targetScope, res);
        if (!silent) {
          setTimeout(() => {
            scrollContainerToBottom(containerRef.current, 'auto');
            setShowScrollBottom(false);
            chatSyncStore.clearNewJumpCounter(targetScope);
          }, 60);
        }
      } catch (err: any) {
        if (String(activeChatIdRef.current) !== String(chatId)) return;
        if (!silent) {
          setErrorInfo(toContextualError(err, `Chat Messages (${chat.name})`, 'Unable to load Telegram messages.'));
        }
      } finally {
        if (!silent && String(activeChatIdRef.current) === String(chatId)) {
          setFilteredLoading(false);
          setLocalLoading(false);
        }
      }
    },
    [serverSearchQuery, mediaFilter, hasTopicFilter, topicId, chat.name, chat.type, chat.canonical_peer_id, chat.account_id, chat.aliases]
  );

  const loadInfo = useCallback(async (chatId: string | number) => {
    setLoadingInfo(true);
    try {
      const info = await api.getChatInfo(chatId);
      if (String(activeChatIdRef.current) === String(chatId)) {
        setChatInfo(info);
      }
    } catch {
    } finally {
      if (String(activeChatIdRef.current) === String(chatId)) {
        setLoadingInfo(false);
      }
    }
  }, []);

  const onChatReadRef = useRef(onChatRead);
  useEffect(() => {
    onChatReadRef.current = onChatRead;
  }, [onChatRead]);
  const initialUnreadRef = useRef(chat.unread_count);

  const chatIdentityId = chat.id;
  const chatIdentityCanon = chat.canonical_peer_id;
  const chatIdentityAcct = chat.account_id;
  const chatIdentityAliases = chat.aliases;
  const chatIdentityType = chat.type;
  const chatIdentityName = chat.name;
  const jumpToTargetRef = useRef(jumpToTarget);
  const handledJumpNonceRef = useRef<number | null>(null);
  useEffect(() => {
    jumpToTargetRef.current = jumpToTarget;
  }, [jumpToTarget]);

  const hasPendingJumpForCurrentChat = useCallback(() => {
    const jt = jumpToTargetRef.current;
    if (!jt || handledJumpNonceRef.current === jt.nonce) return false;
    const tid = String(jt.chatId);
    return (
      tid === String(chatIdentityId) ||
      tid === String(effectiveChatId) ||
      tid === String(chatIdentityCanon ?? '')
    );
  }, [chatIdentityId, effectiveChatId, chatIdentityCanon]);

  useEffect(() => {
    activeChatIdRef.current = chatIdentityId;
    let cancelled = false;
    const targetScope =
      chatSyncStore.setActiveThread({
        id: chatIdentityId,
        canonical_peer_id: chatIdentityCanon,
        account_id: chatIdentityAcct,
        aliases: chatIdentityAliases,
        type: chatIdentityType,
      }) || scopeKey;

    void (async () => {
      await Promise.resolve();
      if (cancelled) return;
      setChatInfo(null);
      setReplyToMsg(null);
      setEditingMsg(null);
      setPendingFile(null);
      setServerSearchQuery('');
      setSearchQuery('');
      setMediaFilter('all');
      setFilteredMessages([]);
      setErrorInfo(null);

      if (hasTopicFilter) {
        setFilteredLoading(true);
        try {
          const res = await api.getChatMessages(
            effectiveChatId,
            PAGE_SIZE,
            0,
            undefined,
            undefined,
            undefined,
            topicId
          );
          if (cancelled) return;
          const chronological = [...(res.messages || [])].reverse();
          setFilteredMessages(chronological);
          setFilteredHasMore((res.messages || []).length >= PAGE_SIZE);
          setTimeout(() => {
            if (!cancelled && !hasPendingJumpForCurrentChat()) {
              scrollContainerToBottom(containerRef.current, 'auto');
              setShowScrollBottom(false);
            }
          }, 60);
        } catch (err: any) {
          if (!cancelled) {
            setErrorInfo(toContextualError(err, `Chat Messages (${chatIdentityName})`, 'Unable to load Telegram messages.'));
          }
        } finally {
          if (!cancelled) {
            setFilteredLoading(false);
          }
        }
      } else {
        const existingThread = chatSyncStore.getThread(targetScope);
        if (existingThread.initialLoaded) {
          void chatSyncStore.reconcileThread(targetScope, 'chat_switch_back');
          setTimeout(() => {
            if (!cancelled && !showScrollBottomRef.current && !hasPendingJumpForCurrentChat()) {
              scrollContainerToBottom(containerRef.current, 'auto');
            }
          }, 40);
        } else {
          setLocalLoading(true);
          try {
            const res = await api.getChatMessages(effectiveChatId, PAGE_SIZE, 0);
            if (cancelled) return;
            chatSyncStore.applyMessagesResponse(targetScope, res);
            setTimeout(() => {
              if (!cancelled && !hasPendingJumpForCurrentChat()) {
                scrollContainerToBottom(containerRef.current, 'auto');
                setShowScrollBottom(false);
                chatSyncStore.clearNewJumpCounter(targetScope);
              }
            }, 60);
          } catch (err: any) {
            if (!cancelled) {
              setErrorInfo(toContextualError(err, `Chat Messages (${chatIdentityName})`, 'Unable to load Telegram messages.'));
            }
          } finally {
            if (!cancelled) {
              setLocalLoading(false);
            }
          }
        }
      }

      void loadInfo(effectiveChatId);
      if (initialUnreadRef.current && initialUnreadRef.current > 0) {
        const curMsgs = chatSyncStore.getThread(targetScope).orderedMessages;
        const maxId = curMsgs.length > 0 ? curMsgs[curMsgs.length - 1].id : 0;
        void api
          .markChatRead(effectiveChatId, maxId)
          .then(() => {
            chatSyncStore.markDialogUnreadZero(effectiveChatId);
            onChatReadRef.current?.(chatIdentityId);
          })
          .catch(() => {});
      }
    })();

    return () => {
      cancelled = true;
      chatSyncStore.setActiveThread(null);
    };
  }, [
    chatIdentityId,
    chatIdentityCanon,
    chatIdentityAcct,
    chatIdentityAliases,
    chatIdentityType,
    chatIdentityName,
    effectiveChatId,
    hasTopicFilter,
    topicId,
    scopeKey,
    loadInfo,
    hasPendingJumpForCurrentChat,
  ]);

  const latestRenderedId = messages.length > 0 ? messages[messages.length - 1].id : 0;
  const prevRenderedTailRef = useRef<number>(0);
  useEffect(() => {
    if (latestRenderedId !== prevRenderedTailRef.current && latestRenderedId > 0) {
      const wasInitial = prevRenderedTailRef.current === 0;
      prevRenderedTailRef.current = latestRenderedId;
      if (!wasInitial && !showScrollBottomRef.current) {
        requestAnimationFrame(() => scrollContainerToBottom(containerRef.current, 'smooth'));
      }
    }
  }, [latestRenderedId]);

  useEffect(() => {
    if (!lightboxPhoto) return;
    const onKey = (e: KeyboardEvent) => {
      if (e.key === 'Escape') {
        e.preventDefault();
        e.stopPropagation();
        e.stopImmediatePropagation();
        setLightboxPhoto(null);
        setZoomLevel(1);
      }
    };
    window.addEventListener('keydown', onKey, true);
    return () => window.removeEventListener('keydown', onKey, true);
  }, [lightboxPhoto]);

  const loadOlderMessages = async () => {
    if (loadingOlder || messages.length === 0) return;
    const oldestId = messages.find((m) => m.id > 0)?.id ?? messages[0].id;
    if (!oldestId || oldestId <= 0) return;
    const el = containerRef.current;
    const prevScrollHeight = el?.scrollHeight || 0;
    const prevScrollTop = el?.scrollTop || 0;
    setLoadingOlder(true);
    try {
      const mfParam = mediaFilter !== 'all' ? mediaFilter : undefined;
      const res = await api.getChatMessages(
        effectiveChatId,
        PAGE_SIZE,
        oldestId,
        serverSearchQuery || undefined,
        mfParam,
        undefined,
        hasTopicFilter ? topicId : undefined
      );
      if (String(activeChatIdRef.current) !== String(chat.id)) return;
      const olderChronological = [...(res.messages || [])].reverse();
      if (isFilteredView) {
        if (olderChronological.length === 0) {
          setFilteredHasMore(false);
          return;
        }
        setFilteredMessages((prev) => {
          const seen = new Set(prev.map((m) => m.id));
          return [...olderChronological.filter((m) => !seen.has(m.id)), ...prev];
        });
        setFilteredHasMore(olderChronological.length >= PAGE_SIZE);
      } else {
        chatSyncStore.applyMessagesResponse(scopeKey, res, { isOlderPrepend: true });
      }
      requestAnimationFrame(() => {
        if (containerRef.current) {
          const newScrollHeight = containerRef.current.scrollHeight;
          containerRef.current.scrollTop = prevScrollTop + (newScrollHeight - prevScrollHeight);
        }
      });
    } catch (err: any) {
      addToast({ type: 'error', title: 'History Load Failed', message: err?.message || 'Could not load older messages.' });
    } finally {
      setLoadingOlder(false);
    }
  };

  const jumpToMessage = useCallback(
    (targetId: number) => {
      const el = document.getElementById(`tg-msg-${targetId}`);
      if (el) {
        el.scrollIntoView({ behavior: 'smooth', block: 'center' });
        setHighlightedMsgId(targetId);
        setTimeout(() => setHighlightedMsgId((cur) => (cur === targetId ? null : cur)), 1800);
      } else {
        addToast({
          type: 'info',
          title: 'Message Earlier in History',
          message: `Message #${targetId} is earlier in history — use "Load older messages" at the top to reveal it.`,
        });
      }
    },
    [addToast]
  );

  useEffect(() => {
    if (!jumpToTarget || loading || messages.length === 0) return;
    if (handledJumpNonceRef.current === jumpToTarget.nonce) return;

    const targetIdStr = String(jumpToTarget.chatId);
    const sameChat =
      targetIdStr === String(chat.id) ||
      targetIdStr === String(effectiveChatId) ||
      targetIdStr === String(chat.canonical_peer_id ?? '');
    if (!sameChat) return;

    handledJumpNonceRef.current = jumpToTarget.nonce;
    const timer = window.setTimeout(() => {
      jumpToMessage(jumpToTarget.messageId);
    }, 80);
    return () => window.clearTimeout(timer);
  }, [jumpToTarget, loading, messages.length, chat.id, effectiveChatId, chat.canonical_peer_id, jumpToMessage]);

  const handleScroll = () => {
    const el = containerRef.current;
    if (!el) return;
    const distanceFromBottom = el.scrollHeight - el.scrollTop - el.clientHeight;
    const nextScrolledUp = distanceFromBottom > 120;
    setShowScrollBottom(nextScrolledUp);
    chatSyncStore.setScrolledUp(scopeKey, nextScrolledUp);
  };

  const scrollToBottom = () => {
    scrollContainerToBottom(containerRef.current, 'smooth');
    setShowScrollBottom(false);
    chatSyncStore.clearNewJumpCounter(scopeKey);
  };

  const handleSendOrEdit = async (e?: React.FormEvent) => {
    if (e) e.preventDefault();
    if (sending) return;

    if (pendingFile) {
      setSending(true);
      setUploadProgress(5);
      try {
        const res = await api.sendChatFileWithProgress(effectiveChatId, pendingFile, {
          caption: inputText.trim() || undefined,
          replyToMsgId: replyToMsg?.id,
          asDocument: sendAsDocument,
          silent: silentSend,
          onProgress: (pct) => setUploadProgress(pct),
        });
        setPendingFile(null);
        setInputText('');
        setReplyToMsg(null);
        if (res.message) {
          chatSyncStore.patchMessageObject(scopeKey, res.message);
        }
        setTimeout(() => scrollToBottom(), 60);
      } catch (err: any) {
        addToast({ type: 'error', title: 'Upload Failed', message: err?.message || 'Failed to upload file.' });
      } finally {
        setSending(false);
        setUploadProgress(null);
      }
      return;
    }

    const trimmed = inputText.trim();
    if (!trimmed) return;

    if (editingMsg) {
      setSending(true);
      try {
        await api.editChatMessage(effectiveChatId, editingMsg.id, trimmed);
        chatSyncStore.patchMessageTextLocally(scopeKey, editingMsg.id, trimmed);
        setEditingMsg(null);
        setInputText('');
      } catch (err: any) {
        addToast({ type: 'error', title: 'Edit Failed', message: err?.message || 'Could not edit message.' });
      } finally {
        setSending(false);
      }
      return;
    }

    setSending(true);
    const usedReply = replyToMsg;
    const nonce = chatSyncStore.addOptimisticMessage(scopeKey, trimmed, usedReply?.id ?? null);
    setInputText('');
    setReplyToMsg(null);
    setTimeout(() => scrollToBottom(), 20);

    try {
      const hasOptions = Boolean(usedReply?.id || silentSend);
      const res = hasOptions
        ? await api.sendChatMessage(effectiveChatId, trimmed, {
            replyToMsgId: usedReply?.id,
            silent: silentSend,
            clientNonce: nonce,
          })
        : await api.sendChatMessage(effectiveChatId, trimmed, { clientNonce: nonce });

      if (res.success) {
        chatSyncStore.confirmOptimisticSend(scopeKey, nonce, {
          message_id: res.message_id,
          message: res.message,
        });
      } else {
        chatSyncStore.markOptimisticFailed(scopeKey, nonce);
      }
    } catch (err: any) {
      chatSyncStore.markOptimisticFailed(scopeKey, nonce);
      addToast({ type: 'error', title: 'Send Failed', message: err?.message || 'Could not send message.' });
    } finally {
      setSending(false);
    }
  };

  const handleDeleteMessage = async (msg: ChatMessage, skipConfirm = false) => {
    if (!skipConfirm && typeof window !== 'undefined') {
      const confirmed = window.confirm('Delete this message for everyone? This cannot be undone.');
      if (!confirmed) return;
    }
    try {
      await api.deleteChatMessage(effectiveChatId, msg.id, true);
      chatSyncStore.removeMessageLocally(scopeKey, msg.id);
    } catch (err: any) {
      addToast({ type: 'error', title: 'Delete Failed', message: err?.message || 'Unable to delete message.' });
    }
  };

  const handleToggleReaction = async (msg: ChatMessage, emoji: string) => {
    const existingChosen = msg.reactions?.find((r) => r.emoji === emoji && r.chosen);
    const nextEmoji = existingChosen ? null : emoji;
    setReactTargetId(null);
    try {
      await api.reactChatMessage(effectiveChatId, msg.id, nextEmoji);
      void chatSyncStore.reconcileThread(scopeKey, 'reaction_update');
    } catch (err: any) {
      addToast({ type: 'error', title: 'Reaction Failed', message: err?.message || 'Could not react.' });
    }
  };

  const handlePinMessage = async (msgId: number, unpin = false) => {
    try {
      await api.pinChatMessage(effectiveChatId, msgId, unpin);
      void loadInfo(effectiveChatId);
      void chatSyncStore.reconcileThread(scopeKey, 'pin_update');
      addToast({ type: 'success', title: unpin ? 'Unpinned' : 'Pinned', message: unpin ? 'Message unpinned.' : 'Message pinned in chat.' });
    } catch (err: any) {
      addToast({ type: 'error', title: 'Pin Failed', message: err?.message || 'Could not pin/unpin message.' });
    }
  };

  const handleForwardToTarget = async (targetChatId: string | number, targetName: string) => {
    if (!forwardMsg || forwarding) return;
    setForwarding(true);
    try {
      await api.forwardChatMessage(effectiveChatId, forwardMsg.id, targetChatId);
      setForwardMsg(null);
      addToast({ type: 'success', title: 'Forwarded', message: `Forwarded to ${targetName}.` });
    } catch (err: any) {
      addToast({ type: 'error', title: 'Forward Failed', message: err?.message || 'Unable to forward message.' });
    } finally {
      setForwarding(false);
    }
  };

  const handleQuickSaveMessage = async (msg: ChatMessage) => {
    try {
      await api.forwardChatMessage(effectiveChatId, msg.id, 'me');
      addToast({ type: 'success', title: 'Saved', message: 'Forwarded to Saved Messages.' });
    } catch (err: any) {
      addToast({ type: 'error', title: 'Save Failed', message: err?.message || 'Unable to save message.' });
    }
  };

  const handleVotePoll = async (msg: ChatMessage, optionId: string) => {
    try {
      const res = await api.voteChatPoll(effectiveChatId, msg.id, [optionId]);
      if (res.message) {
        chatSyncStore.patchMessageObject(scopeKey, res.message);
      } else {
        void chatSyncStore.reconcileThread(scopeKey, 'poll_vote');
      }
    } catch (err: any) {
      addToast({ type: 'error', title: 'Vote Failed', message: err?.message || 'Could not submit poll vote.' });
    }
  };

  const handleClickInlineButton = async (msg: ChatMessage, row: number, col: number, url?: string | null) => {
    if (url) {
      const normalized = normalizeHref(url, { allowBareDomain: false });
      if (!normalized) return;
      const target = classifyTelegramTarget(normalized);
      if (target.kind === 'chat') {
        if (target.messageId && matchesChatTarget(chat, target)) {
          jumpToMessage(target.messageId);
          return;
        }
        if (onOpenTargetChat) {
          await onOpenTargetChat(target.query, target);
          return;
        }
      }
      window.open(normalized, '_blank', 'noopener,noreferrer');
      return;
    }
    try {
      const res = await api.clickChatButton(effectiveChatId, msg.id, row, col);
      if (res.message) {
        addToast({ type: 'info', title: 'Bot Response', message: res.message });
      }
      if (res.updated_message) {
        chatSyncStore.patchMessageObject(scopeKey, res.updated_message);
      }
      if (!socketService.isConnected) {
        void chatSyncStore.reconcileThread(scopeKey, 'button_click');
      }
    } catch (err: any) {
      addToast({ type: 'error', title: 'Action Failed', message: err?.message || 'Button action failed.' });
    }
  };

  const handleTriggerFdm = async (msg: ChatMessage) => {
    try {
      await api.triggerFdm(chat.id, msg.id, msg.media?.file_name || `file_${msg.id}`);
      addToast({ type: 'success', title: 'Sent to Downloader', message: msg.media?.file_name || `Message #${msg.id}` });
    } catch (err: any) {
      addToast({ type: 'error', title: 'Download Trigger Failed', message: err?.message || 'Unable to send to FDM.' });
    }
  };

  const handleJoinOrLeave = async (join: boolean) => {
    setJoiningOrLeaving(true);
    try {
      if (join) {
        await api.joinChat(chat.id);
      } else {
        await api.leaveChat(chat.id);
      }
      void loadInfo(chat.id);
      addToast({ type: 'success', title: join ? 'Joined' : 'Left', message: join ? `Joined ${chat.name}` : `Left ${chat.name}` });
    } catch (err: any) {
      addToast({ type: 'error', title: 'Action Failed', message: err?.message || 'Membership update failed.' });
    } finally {
      setJoiningOrLeaving(false);
    }
  };

  const handleCopyText = async (msg: ChatMessage) => {
    if (!msg.text) return;
    const ok = await safeCopyToClipboard(msg.text);
    if (!ok) {
      addToast({ type: 'error', title: 'Copy Failed', message: 'Unable to copy message.' });
      return;
    }
    setCopiedId(msg.id);
    setTimeout(() => setCopiedId((cur) => (cur === msg.id ? null : cur)), 1600);
  };

  const buildVideoFromMessage = (msg: ChatMessage): CinemaVideo => ({
    chat_id: chat.id,
    message_id: msg.id,
    filename: msg.media?.file_name || `video_${msg.id}.mp4`,
    size: msg.media?.file_size || 0,
    duration: msg.media?.duration || 0,
    thumb_url: msg.media?.thumb_url || `/stream/${encodeURIComponent(String(chat.id))}/${msg.id}/thumb`,
    date: msg.date || undefined,
  });

  const handleDownloadMedia = async (e: React.MouseEvent, msgId: number, filename: string) => {
    e.preventDefault();
    e.stopPropagation();
    const url = await api.buildMediaAccessUrl('dl', chat.id, msgId, filename, Boolean(v3User), 'download');
    const a = document.createElement('a');
    a.href = url;
    a.download = filename;
    document.body.appendChild(a);
    a.click();
    a.remove();
  };

  const handleOpenPhotoLightbox = async (msg: ChatMessage) => {
    const fname = msg.media?.file_name || `photo_${msg.id}.jpg`;
    const downloadUrl = msg.media?.download_url
      ? msg.media.download_url
      : await api.buildMediaAccessUrl('dl', chat.id, msg.id, fname, Boolean(v3User), 'download');
    setZoomLevel(1);
    setLightboxPhoto({
      src: msg.media?.media_url || msg.media?.thumb_url || `/stream/${encodeURIComponent(String(chat.id))}/${msg.id}/thumb`,
      title: msg.media?.file_name || `Photo #${msg.id}`,
      downloadUrl,
    });
  };

  const handlePlayMessageVideo = async (msg: ChatMessage) => {
    const vid = buildVideoFromMessage(msg);
    if (onPlayVideo) {
      onPlayVideo(vid, true);
    } else if (msg.media?.stream_url) {
      const url = await api.buildMediaAccessUrl('stream', chat.id, msg.id, msg.media.file_name || 'video.mp4', Boolean(v3User), 'stream');
      window.open(url, '_blank', 'noopener,noreferrer');
    }
  };

  const handleVlcMessageVideo = async (msg: ChatMessage) => {
    const vid = buildVideoFromMessage(msg);
    if (onPlayVlc) {
      onPlayVlc(vid);
    } else if (msg.media?.stream_url) {
      const url = await api.buildMediaAccessUrl('stream', chat.id, msg.id, msg.media.file_name || 'video.mp4', Boolean(v3User), 'stream');
      window.location.href = `vlc://${url}`;
    }
  };

  const displayedMessages = useMemo(() => {
    if (!searchQuery.trim() || serverSearchQuery) return messages;
    const q = searchQuery.trim().toLowerCase();
    return messages.filter((m) => {
      const textHit = m.text?.toLowerCase().includes(q);
      const senderHit = m.sender_name?.toLowerCase().includes(q);
      const fileHit = m.media?.file_name?.toLowerCase().includes(q);
      return Boolean(textHit || senderHit || fileHit);
    });
  }, [messages, searchQuery, serverSearchQuery]);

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
      default:
        return <User className="w-3.5 h-3.5 text-blue-600 dark:text-blue-400" />;
    }
  };

  return (
    <div
      className="relative flex-1 min-h-0 min-w-0 flex flex-col gap-1.5"
      onDragOver={(e) => {
        e.preventDefault();
        setIsDraggingFile(true);
      }}
      onDragLeave={() => setIsDraggingFile(false)}
      onDrop={(e) => {
        e.preventDefault();
        setIsDraggingFile(false);
        const f = e.dataTransfer?.files?.[0];
        if (f) setPendingFile(f);
      }}
    >
      <div className="flex items-center justify-between gap-1 pb-1.5 border-b border-border/50 shrink-0 px-0.5">
        <div className="flex items-center gap-1.5 min-w-0 flex-1">
          {showBackButton && (
            <button
              type="button"
              onClick={onBackToChats}
              className="h-7 px-1.5 rounded-md flex items-center gap-0.5 text-[11px] font-medium text-muted-foreground hover:text-foreground hover:bg-muted/60 transition-colors cursor-pointer shrink-0"
              title="Back to Telegram Chats"
              aria-label="Back to Telegram Chats"
            >
              <ChevronLeft className="w-3.5 h-3.5" />
            </button>
          )}

          <button
            type="button"
            onClick={() => setShowInfo((v) => !v)}
            className="flex items-center gap-1.5 min-w-0 flex-1 text-left cursor-pointer hover:opacity-90"
            title="View chat info & shared media"
          >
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
              <div className="text-xs font-semibold text-foreground truncate leading-tight flex items-center gap-1.5">
                <span className="truncate">{chat.name}</span>
                {hasTopicFilter && topicTitle && (
                  <span className="inline-flex items-center gap-0.5 text-[10px] font-medium px-1.5 py-0 rounded-full bg-primary/15 text-primary truncate max-w-[110px] shrink-0">
                    <Hash className="w-2.5 h-2.5 shrink-0" />
                    <span className="truncate">{topicTitle}</span>
                  </span>
                )}
                <span
                  data-testid="sync-health-dot"
                  data-sync-health={thread.reconciling ? 'reconciling' : syncHealth}
                  title={`Sync status: ${thread.reconciling ? 'reconciling' : syncHealth}`}
                  className={`inline-block w-1.5 h-1.5 rounded-full shrink-0 ${
                    thread.reconciling
                      ? 'bg-sky-400 animate-pulse'
                      : syncHealth === 'live'
                      ? 'bg-emerald-500'
                      : syncHealth === 'degraded'
                      ? 'bg-amber-500 animate-pulse'
                      : 'bg-rose-500'
                  }`}
                />
              </div>
              <div className="text-[10px] text-muted-foreground truncate leading-tight">
                {chatInfo?.participants_count
                  ? `${chatInfo.participants_count.toLocaleString()} members`
                  : chat.username
                  ? `@${chat.username}`
                  : chat.type.replace('_', ' ')}
              </div>
            </div>
          </button>
        </div>

        <div className="flex items-center gap-0.5 shrink-0">
          <Button
            type="button"
            variant="ghost"
            size="sm"
            onClick={() => setShowInfo((v) => !v)}
            className={`h-7 w-7 p-0 cursor-pointer ${showInfo ? 'text-primary bg-primary/10' : 'text-muted-foreground hover:text-foreground'}`}
            title="Chat info & shared media"
            aria-label="Chat info & shared media"
          >
            <Info className="w-3.5 h-3.5" />
          </Button>
          <Button
            type="button"
            variant="ghost"
            size="sm"
            onClick={() => setSearchOpen((v) => !v)}
            className={`h-7 w-7 p-0 cursor-pointer ${isSearchOpen ? 'text-primary bg-primary/10' : 'text-muted-foreground hover:text-foreground'}`}
            title="Search inside chat"
            aria-label="Search inside chat"
          >
            <Search className="w-3.5 h-3.5" />
          </Button>
          <Button
            type="button"
            variant="ghost"
            size="sm"
            onClick={() => void loadMessages(chat.id, false)}
            disabled={loading || isOpeningTarget}
            className="h-7 w-7 p-0 text-muted-foreground hover:text-foreground cursor-pointer"
            title={isOpeningTarget ? 'Opening Telegram link...' : 'Refresh messages'}
            aria-label={isOpeningTarget ? 'Opening Telegram link' : 'Refresh messages'}
          >
            <RefreshCw className={`w-3.5 h-3.5 ${loading || isOpeningTarget ? 'animate-spin text-primary' : ''}`} />
          </Button>
          {showExpandControl && onToggleExpand && (
            <Button
              type="button"
              variant="ghost"
              size="sm"
              onClick={onToggleExpand}
              className="h-7 w-7 p-0 text-muted-foreground hover:text-foreground cursor-pointer"
              title={isExpanded ? 'Compact dock width' : 'Widen Telegram dock'}
              aria-label={isExpanded ? 'Compact dock width' : 'Widen Telegram dock'}
            >
              {isExpanded ? <Minimize2 className="w-3.5 h-3.5" /> : <Maximize2 className="w-3.5 h-3.5" />}
            </Button>
          )}
          {onClose && (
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

      {showInfo && (
        <ChatInfoDrawer
          chat={chat}
          chatInfo={chatInfo}
          loadingInfo={loadingInfo}
          mediaFilter={mediaFilter}
          joiningOrLeaving={joiningOrLeaving}
          onSelectMediaFilter={(mf) => {
            setMediaFilter(mf);
            void loadMessages(chat.id, false, serverSearchQuery, mf);
          }}
          onMarkRead={() => {
            const maxId = messages.length > 0 ? messages[messages.length - 1].id : 0;
            void api.markChatRead(chat.id, maxId).then(() => {
              onChatRead?.(chat.id);
              addToast({ type: 'success', title: 'Marked as Read', message: chat.name });
            });
          }}
          onJoinOrLeave={handleJoinOrLeave}
          onOpenTargetChat={onOpenTargetChat}
          onClose={() => setShowInfo(false)}
        />
      )}

      {chatInfo?.pinned_message && (
        <div className="flex items-center justify-between gap-1.5 px-2 py-1 rounded-lg bg-primary/10 border border-primary/25 text-[10px] shrink-0">
          <button
            type="button"
            onClick={() => jumpToMessage(chatInfo.pinned_message!.id)}
            className="flex items-center gap-1.5 min-w-0 flex-1 text-left cursor-pointer hover:text-primary"
          >
            <Pin className="w-3 h-3 text-primary shrink-0 rotate-45" />
            <span className="font-semibold text-primary shrink-0">Pinned:</span>
            <span className="truncate text-foreground">
              {chatInfo.pinned_message.text || chatInfo.pinned_message.media?.file_name || 'Media message'}
            </span>
          </button>
          <button
            type="button"
            onClick={() => void handlePinMessage(chatInfo.pinned_message!.id, true)}
            className="text-muted-foreground hover:text-foreground cursor-pointer shrink-0"
            title="Unpin message"
            aria-label="Unpin message"
          >
            <X className="w-3 h-3" />
          </button>
        </div>
      )}

      {isSearchOpen && (
        <form
          onSubmit={(e) => {
            e.preventDefault();
            setServerSearchQuery(searchQuery.trim());
            void loadMessages(chat.id, false, searchQuery.trim(), mediaFilter);
          }}
          className="flex items-center gap-1 shrink-0"
        >
          <div className="relative flex-1">
            <Search className="w-3 h-3 absolute left-2 top-1/2 -translate-y-1/2 text-muted-foreground" />
            <Input
              value={searchQuery}
              onChange={(e) => {
                setSearchQuery(e.target.value);
                if (!e.target.value.trim() && serverSearchQuery) {
                  setServerSearchQuery('');
                  void loadMessages(chat.id, false, '', mediaFilter);
                }
              }}
              placeholder="Filter or press Enter to search Telegram..."
              className="pl-7 pr-6 h-7 text-xs bg-background/60"
              autoFocus
            />
            {searchQuery && (
              <button
                type="button"
                onClick={() => {
                  setSearchQuery('');
                  if (serverSearchQuery) {
                    setServerSearchQuery('');
                    void loadMessages(chat.id, false, '', mediaFilter);
                  }
                }}
                className="absolute right-1.5 top-1/2 -translate-y-1/2 text-muted-foreground hover:text-foreground cursor-pointer"
                aria-label="Clear message filter"
              >
                <X className="w-3 h-3" />
              </button>
            )}
          </div>
          <Button type="submit" size="sm" variant="secondary" className="h-7 px-2 text-[10px] cursor-pointer shrink-0">
            Find
          </Button>
        </form>
      )}

      {isDraggingFile && (
        <div className="absolute inset-2 z-20 rounded-xl border-2 border-dashed border-primary bg-primary/10 backdrop-blur-xs flex flex-col items-center justify-center gap-2 pointer-events-none">
          <Upload className="w-6 h-6 text-primary animate-bounce" />
          <span className="text-xs font-semibold text-primary">Drop file to send in Telegram</span>
        </div>
      )}

      <div className="relative flex-1 min-h-0 min-w-0 flex flex-col">
        <div
          ref={containerRef}
          onScroll={handleScroll}
          className="flex-1 min-h-0 min-w-0 overflow-y-auto overflow-x-hidden space-y-2 pr-1 py-1 scrollbar-thin cinema-scroll-smooth"
        >
          {hasMore && !searchQuery && (
            <div className="flex justify-center pb-1">
              <button
                type="button"
                onClick={loadOlderMessages}
                disabled={loadingOlder}
                className="text-[10px] px-2.5 py-1 rounded-full bg-muted/60 hover:bg-muted text-muted-foreground hover:text-foreground transition-colors cursor-pointer disabled:opacity-50"
              >
                {loadingOlder ? 'Loading older...' : 'Load older messages'}
              </button>
            </div>
          )}

          {loading && messages.length === 0 ? (
            <div className="p-6 text-center text-xs text-muted-foreground space-y-2">
              <RefreshCw className="w-4 h-4 mx-auto animate-spin text-primary" />
              <div className="w-32 h-1 mx-auto rounded-full bg-muted overflow-hidden">
                <div className="h-full bg-primary rounded-full tg-progress-indeterminate" />
              </div>
              <div>Loading Telegram chat...</div>
            </div>
          ) : errorInfo ? (
            <ErrorStateBanner
              compact
              error={errorInfo}
              onRetry={() => void loadMessages(chat.id, false)}
            />
          ) : displayedMessages.length === 0 ? (
            <div className="p-6 text-center text-xs text-muted-foreground">
              {searchQuery || mediaFilter !== 'all' ? 'No messages match current filter.' : 'No recent messages in this chat.'}
            </div>
          ) : (
            displayedMessages.map((msg, idx) => {
              const prevMsg = idx > 0 ? displayedMessages[idx - 1] : null;
              const curDivider = getDateDivider(msg.date);
              const prevDivider = prevMsg ? getDateDivider(prevMsg.date) : '';
              const showDivider = Boolean(curDivider && curDivider !== prevDivider);

              const dlUrl = msg.media?.download_url
                ? msg.media.download_url
                : `/dl/${encodeURIComponent(String(chat.id))}/${msg.id}/${encodeURIComponent(msg.media?.file_name || `file_${msg.id}`)}`;

              return (
                <React.Fragment key={msg.id}>
                  {showDivider && (
                    <div className="flex justify-center my-1">
                      <span className="text-[9px] font-medium px-2 py-0.5 rounded-full bg-muted/70 text-muted-foreground border border-border/40">
                        {curDivider}
                      </span>
                    </div>
                  )}

                  <div
                    id={`tg-msg-${msg.id}`}
                    className={`w-full min-w-0 flex flex-col ${msg.out ? 'items-end' : 'items-start'}`}
                    onClick={isSelectMode ? () => toggleSelectMsg(msg.id) : undefined}
                  >
                    <div
                      onContextMenu={(e) => {
                        e.preventDefault();
                        e.stopPropagation();
                        setContextMenu({ msg, x: e.clientX, y: e.clientY });
                      }}
                      className={`group relative min-w-0 max-w-[88%] rounded-xl px-2.5 py-1.5 border shadow-2xs space-y-1.5 text-left transition-all ${
                        isSelectMode ? 'cursor-pointer' : ''
                      } ${
                        selectedMsgIds.has(msg.id)
                          ? 'ring-2 ring-sky-500 bg-sky-500/15 border-sky-500/40'
                          : highlightedMsgId === msg.id
                          ? 'ring-2 ring-primary'
                          : ''
                      } ${
                        msg.out
                          ? 'bg-primary/15 border-primary/30 text-foreground rounded-br-xs'
                          : 'bg-background/75 border-border/60 text-foreground rounded-bl-xs'
                      }`}
                    >
                      {!msg.out && msg.sender_name && (
                        <div className="text-[10px] font-semibold text-primary truncate leading-tight">
                          {msg.sender_name}
                        </div>
                      )}

                      {msg.forward_from && (
                        <div className="text-[9px] text-sky-500 flex items-center gap-1 italic truncate">
                          <Forward className="w-2.5 h-2.5 shrink-0" />
                          <span className="truncate">Forwarded from {msg.forward_from}</span>
                        </div>
                      )}

                      {(msg.reply_preview || msg.reply_to_msg_id) && (
                        <button
                          type="button"
                          onClick={() => msg.reply_to_msg_id && jumpToMessage(msg.reply_to_msg_id)}
                          className="w-full text-left pl-1.5 border-l-2 border-primary/70 bg-muted/30 rounded-r px-1.5 py-0.5 text-[9px] hover:bg-muted/50 cursor-pointer"
                        >
                          <div className="font-semibold text-primary truncate">
                            {msg.reply_preview?.sender_name || `Reply #${msg.reply_to_msg_id}`}
                          </div>
                          {msg.reply_preview?.text && (
                            <div className="text-muted-foreground truncate">{msg.reply_preview.text}</div>
                          )}
                        </button>
                      )}

                      <ChatRichMedia
                        chatId={chat.id}
                        msg={msg}
                        dlUrl={dlUrl}
                        onPlayVideo={handlePlayMessageVideo}
                        onPlayVlc={handleVlcMessageVideo}
                        onOpenPhoto={handleOpenPhotoLightbox}
                        onDownloadMedia={handleDownloadMedia}
                        onTriggerFdm={handleTriggerFdm}
                        onVotePoll={handleVotePoll}
                        onClickInlineButton={handleClickInlineButton}
                      />

                      {msg.text && (
                        <div className="text-[11px] leading-relaxed whitespace-pre-wrap break-words text-left min-w-0 max-w-full">
                          <RichMessageText
                            text={msg.text}
                            entities={msg.entities}
                            currentChat={chat}
                            onOpenTargetChat={onOpenTargetChat}
                            onJumpToMessage={jumpToMessage}
                          />
                        </div>
                      )}

                      {msg.reactions && msg.reactions.length > 0 && (
                        <div className="flex items-center gap-1 flex-wrap pt-0.5">
                          {msg.reactions.map((rx) => (
                            <button
                              key={rx.emoji}
                              type="button"
                              onClick={() => void handleToggleReaction(msg, rx.emoji)}
                              className={`inline-flex items-center gap-1 px-1.5 py-0.2 rounded-full text-[10px] border cursor-pointer transition-colors ${
                                rx.chosen
                                  ? 'bg-primary/20 border-primary/50 text-foreground font-semibold'
                                  : 'bg-muted/50 border-border/50 text-muted-foreground hover:text-foreground'
                              }`}
                            >
                              <span>{rx.emoji}</span>
                              <span className="font-mono text-[9px]">{rx.count}</span>
                            </button>
                          ))}
                        </div>
                      )}

                      {reactTargetId === msg.id && (
                        <div className="flex items-center gap-1 flex-wrap p-1 rounded-lg bg-card border border-border shadow-md">
                          {QUICK_REACTIONS.map((em) => (
                            <button
                              key={em}
                              type="button"
                              onClick={() => void handleToggleReaction(msg, em)}
                              className="text-xs px-1 py-0.5 rounded hover:bg-muted cursor-pointer"
                            >
                              {em}
                            </button>
                          ))}
                        </div>
                      )}

                      <div className="flex flex-wrap items-center justify-between gap-1.5 text-[10px] text-muted-foreground/80">
                        <div className="flex flex-wrap items-center gap-1.5 opacity-0 group-hover:opacity-100 focus-within:opacity-100 transition-opacity">
                          <button
                            type="button"
                            onClick={() => {
                              setEditingMsg(null);
                              setReplyToMsg(msg);
                              composerRef.current?.focus();
                            }}
                            className="p-1 rounded hover:bg-muted/70 hover:text-primary cursor-pointer"
                            title="Reply"
                            aria-label="Reply"
                          >
                            <Reply className="w-3.5 h-3.5" />
                          </button>
                          <button
                            type="button"
                            onClick={() => setReactTargetId((cur) => (cur === msg.id ? null : msg.id))}
                            className="p-1 rounded hover:bg-muted/70 hover:text-amber-400 cursor-pointer"
                            title="React"
                            aria-label="React"
                          >
                            <Smile className="w-3.5 h-3.5" />
                          </button>
                          <button
                            type="button"
                            onClick={() => setForwardMsg(msg)}
                            className="p-1 rounded hover:bg-muted/70 hover:text-sky-400 cursor-pointer"
                            title="Forward"
                            aria-label="Forward"
                          >
                            <Forward className="w-3.5 h-3.5" />
                          </button>
                          <button
                            type="button"
                            onClick={() => void handleQuickSaveMessage(msg)}
                            className="p-1 rounded hover:bg-muted/70 hover:text-sky-400 cursor-pointer"
                            title="Save to Saved Messages"
                            aria-label="Save to Saved Messages"
                          >
                            <Bookmark className="w-3.5 h-3.5" />
                          </button>
                          <button
                            type="button"
                            onClick={() => void handlePinMessage(msg.id, Boolean(msg.pinned))}
                            className="p-1 rounded hover:bg-muted/70 hover:text-primary cursor-pointer"
                            title={msg.pinned ? 'Unpin' : 'Pin'}
                            aria-label={msg.pinned ? 'Unpin' : 'Pin'}
                          >
                            <Pin className="w-3.5 h-3.5" />
                          </button>
                          {msg.text && (
                            <button
                              type="button"
                              onClick={() => void handleCopyText(msg)}
                              className="p-1 rounded hover:bg-muted/70 hover:text-foreground cursor-pointer"
                              title="Copy message"
                              aria-label="Copy message"
                            >
                              {copiedId === msg.id ? (
                                <Check className="w-3.5 h-3.5 text-emerald-400" />
                              ) : (
                                <Copy className="w-3.5 h-3.5" />
                              )}
                            </button>
                          )}
                          {msg.out && msg.text && (
                            <button
                              type="button"
                              onClick={() => {
                                setReplyToMsg(null);
                                setEditingMsg(msg);
                                setInputText(msg.text || '');
                                composerRef.current?.focus();
                              }}
                              className="p-1 rounded hover:bg-muted/70 hover:text-amber-400 cursor-pointer"
                              title="Edit"
                              aria-label="Edit message"
                            >
                              <Pencil className="w-3.5 h-3.5" />
                            </button>
                          )}
                          {msg.out && (
                            <button
                              type="button"
                              onClick={() => void handleDeleteMessage(msg)}
                              className="p-1 rounded hover:bg-muted/70 hover:text-destructive cursor-pointer"
                              title="Delete"
                              aria-label="Delete message"
                            >
                              <Trash2 className="w-3.5 h-3.5" />
                            </button>
                          )}
                        </div>

                        <div className="flex items-center gap-1.5 ml-auto shrink-0 text-[10px]">
                          {msg.edited && <span className="italic opacity-75">edited</span>}
                          {typeof msg.views === 'number' && msg.views > 0 && (
                            <span className="inline-flex items-center gap-0.5 font-mono">
                              <Eye className="w-3 h-3" />
                              {msg.views >= 1000 ? `${(msg.views / 1000).toFixed(1)}k` : msg.views}
                            </span>
                          )}
                          <span className="font-mono">{formatMsgTime(msg.date)}</span>
                          {msg.out && <CheckCheck className="w-3 h-3 text-sky-400" />}
                        </div>
                      </div>
                    </div>
                  </div>
                </React.Fragment>
              );
            })
          )}
          <div ref={bottomRef} />
        </div>

        {(showScrollBottom || thread.unreadNewWhileScrolledUp > 0) && (
          <button
            type="button"
            onClick={scrollToBottom}
            data-testid="chat-jump-to-latest"
            className={`absolute bottom-2 right-2 h-7 ${
              thread.unreadNewWhileScrolledUp > 0 ? 'px-2.5 gap-1' : 'w-7'
            } rounded-full bg-primary text-primary-foreground shadow-lg flex items-center justify-center hover:scale-105 transition-transform cursor-pointer z-10 text-[10px] font-semibold`}
            title="Scroll to latest message"
            aria-label="Scroll to latest message"
          >
            <ArrowDown className="w-3.5 h-3.5 shrink-0" />
            {thread.unreadNewWhileScrolledUp > 0 && (
              <span>{thread.unreadNewWhileScrolledUp} new</span>
            )}
          </button>
        )}
      </div>

      {isSelectMode && (
        <div className="flex items-center justify-between gap-2 px-2.5 py-1.5 rounded-lg bg-sky-500/10 border border-sky-500/30 text-xs shrink-0">
          <span className="font-semibold text-sky-600 dark:text-sky-400">
            {selectedMsgIds.size} selected
          </span>
          <div className="flex items-center gap-1">
            <Button
              type="button"
              size="sm"
              variant="ghost"
              onClick={() => void handleBatchCopySelected()}
              className="h-6 px-2 text-[10px] gap-1 cursor-pointer"
            >
              <Copy className="w-3 h-3" />
              <span>Copy</span>
            </Button>
            <Button
              type="button"
              size="sm"
              variant="ghost"
              onClick={() => {
                const first = messages.find((m) => selectedMsgIds.has(m.id));
                if (first) setForwardMsg(first);
              }}
              className="h-6 px-2 text-[10px] gap-1 cursor-pointer"
            >
              <Forward className="w-3 h-3" />
              <span>Forward</span>
            </Button>
            <Button
              type="button"
              size="sm"
              variant="ghost"
              onClick={async () => {
                const toDelete = messages.filter((m) => selectedMsgIds.has(m.id) && m.out);
                if (toDelete.length === 0) return;
                if (typeof window !== 'undefined') {
                  const confirmed = window.confirm(
                    `Delete ${toDelete.length} selected message${toDelete.length === 1 ? '' : 's'} for everyone? This cannot be undone.`,
                  );
                  if (!confirmed) return;
                }
                for (const m of toDelete) {
                  await handleDeleteMessage(m, true);
                }
                setSelectedMsgIds(new Set());
              }}
              className="h-6 px-2 text-[10px] gap-1 text-destructive hover:text-destructive cursor-pointer"
            >
              <Trash2 className="w-3 h-3" />
              <span>Delete</span>
            </Button>
            <Button
              type="button"
              size="sm"
              variant="ghost"
              onClick={() => setSelectedMsgIds(new Set())}
              className="h-6 w-6 p-0 cursor-pointer"
              title="Cancel selection"
            >
              <X className="w-3 h-3" />
            </Button>
          </div>
        </div>
      )}

      {(replyToMsg || editingMsg) && (
        <div className="flex items-center justify-between gap-2 px-2 py-1 rounded-md bg-muted/60 border-l-2 border-primary text-[10px] shrink-0">
          <div className="min-w-0">
            <span className="font-semibold text-primary">
              {editingMsg ? 'Editing message' : `Replying to ${replyToMsg?.sender_name}`}
            </span>
            <p className="text-muted-foreground truncate">
              {(editingMsg || replyToMsg)?.text || (editingMsg || replyToMsg)?.media?.file_name || 'Media'}
            </p>
          </div>
          <button
            type="button"
            onClick={() => {
              setReplyToMsg(null);
              if (editingMsg) {
                setEditingMsg(null);
                setInputText('');
              }
            }}
            className="text-muted-foreground hover:text-foreground cursor-pointer shrink-0"
            aria-label="Cancel reply or edit"
          >
            <X className="w-3.5 h-3.5" />
          </button>
        </div>
      )}

      {pendingFile && (
        <div className="px-2 py-1.5 rounded-lg bg-muted/50 border border-border/60 space-y-1 text-[10px] shrink-0">
          <div className="flex items-center justify-between gap-2">
            <span className="font-medium truncate">
              {pendingFile.name} ({formatBytes(pendingFile.size)})
            </span>
            <div className="flex items-center gap-2 shrink-0">
              <label className="flex items-center gap-1 cursor-pointer text-muted-foreground">
                <input
                  type="checkbox"
                  checked={sendAsDocument}
                  onChange={(e) => setSendAsDocument(e.target.checked)}
                />
                <span>As file</span>
              </label>
              <button
                type="button"
                onClick={() => setPendingFile(null)}
                disabled={sending}
                className="text-muted-foreground hover:text-destructive cursor-pointer"
                aria-label="Remove attachment"
              >
                <X className="w-3 h-3" />
              </button>
            </div>
          </div>
          {uploadProgress !== null && (
            <div role="progressbar" aria-valuenow={uploadProgress} className="w-full h-1.5 rounded-full bg-muted overflow-hidden">
              <div className="h-full bg-primary transition-[width] duration-150" style={{ width: `${uploadProgress}%` }} />
            </div>
          )}
        </div>
      )}

      {showEmojiPicker && (
        <div className="flex items-center gap-1 flex-wrap p-1.5 rounded-lg bg-muted/60 border border-border/60 shrink-0">
          {COMPOSER_EMOJIS.map((em) => (
            <button
              key={em}
              type="button"
              onClick={() => {
                setInputText((prev) => `${prev}${em}`);
                composerRef.current?.focus();
              }}
              className="text-sm px-1 rounded hover:bg-background cursor-pointer"
            >
              {em}
            </button>
          ))}
        </div>
      )}

      <form onSubmit={(e) => void handleSendOrEdit(e)} className="flex items-end gap-1 pt-1 border-t border-border/50 shrink-0">
        <input
          ref={fileInputRef}
          type="file"
          className="hidden"
          onChange={(e) => {
            const f = e.target.files?.[0];
            if (f) setPendingFile(f);
            e.target.value = '';
          }}
        />
        <Button
          type="button"
          variant="ghost"
          size="sm"
          disabled={sending || Boolean(editingMsg)}
          onClick={() => fileInputRef.current?.click()}
          className="h-7 w-7 p-0 text-muted-foreground hover:text-foreground shrink-0 cursor-pointer"
          title="Attach file, photo, video, or audio"
          aria-label="Attach file"
        >
          <Paperclip className="w-3.5 h-3.5" />
        </Button>
        <Button
          type="button"
          variant="ghost"
          size="sm"
          onClick={() => setShowEmojiPicker((v) => !v)}
          className={`h-7 w-7 p-0 shrink-0 cursor-pointer ${showEmojiPicker ? 'text-primary' : 'text-muted-foreground hover:text-foreground'}`}
          title="Insert emoji"
          aria-label="Insert emoji"
        >
          <Smile className="w-3.5 h-3.5" />
        </Button>
        <textarea
          ref={composerRef}
          rows={1}
          value={inputText}
          onChange={(e) => setInputText(e.target.value)}
          onKeyDown={(e) => {
            if (e.key === 'Enter' && !e.shiftKey) {
              e.preventDefault();
              void handleSendOrEdit();
            }
          }}
          placeholder={
            pendingFile
              ? 'Add caption...'
              : editingMsg
              ? 'Edit message...'
              : 'Message in Telegram...'
          }
          disabled={sending}
          className="min-h-[28px] max-h-20 py-1 px-2 text-xs bg-background/70 border border-input rounded-md flex-1 min-w-0 resize-none focus-visible:outline-none focus-visible:ring-1 focus-visible:ring-ring"
        />
        <Button
          type="button"
          variant="ghost"
          size="sm"
          onClick={() => setSilentSend((v) => !v)}
          className={`h-7 w-7 p-0 shrink-0 cursor-pointer ${silentSend ? 'text-amber-500' : 'text-muted-foreground hover:text-foreground'}`}
          title={silentSend ? 'Silent send ON' : 'Notify recipient'}
          aria-label="Toggle silent send"
        >
          {silentSend ? <BellOff className="w-3 h-3" /> : <Bell className="w-3 h-3" />}
        </Button>
        <Button
          type="submit"
          size="sm"
          disabled={sending || (!inputText.trim() && !pendingFile)}
          className="h-7 w-7 p-0 shrink-0 cursor-pointer"
          title={editingMsg ? 'Save edit' : 'Send Telegram message'}
          aria-label={editingMsg ? 'Save edit' : 'Send Telegram message'}
        >
          {editingMsg ? <Check className="w-3 h-3" /> : <Send className="w-3 h-3" />}
        </Button>
      </form>

      {forwardMsg && (
        <ChatForwardModal
          chats={allChats}
          sourceChatId={chat.id}
          forwarding={forwarding}
          onSelectTarget={(dst, name) => void handleForwardToTarget(dst, name)}
          onClose={() => setForwardMsg(null)}
        />
      )}

      {contextMenu && (
        <div
          ref={contextMenuRef}
          style={{
            left: `${Math.min(contextMenu.x, Math.max(8, (typeof window !== 'undefined' ? window.innerWidth : 1200) - 220))}px`,
            top: `${Math.min(contextMenu.y, Math.max(8, (typeof window !== 'undefined' ? window.innerHeight : 800) - 360))}px`,
          }}
          className="fixed z-[80] w-52 rounded-xl border border-border/80 bg-popover/95 backdrop-blur-xl shadow-2xl p-1.5 text-xs text-popover-foreground animate-in fade-in zoom-in-95 duration-100"
          onContextMenu={(e) => e.preventDefault()}
        >
          <div className="flex items-center justify-between gap-0.5 px-1 py-1 mb-1 border-b border-border/60">
            {QUICK_REACTIONS.slice(0, 7).map((em) => (
              <button
                key={em}
                type="button"
                onClick={() => {
                  void handleToggleReaction(contextMenu.msg, em);
                  setContextMenu(null);
                }}
                className="text-sm px-1 py-0.5 rounded-md hover:bg-muted transition-transform hover:scale-110 cursor-pointer"
              >
                {em}
              </button>
            ))}
          </div>

          <button
            type="button"
            onClick={() => {
              setEditingMsg(null);
              setReplyToMsg(contextMenu.msg);
              setContextMenu(null);
              composerRef.current?.focus();
            }}
            className="w-full flex items-center gap-2 px-2 py-1.5 rounded-lg hover:bg-muted text-left cursor-pointer"
          >
            <Reply className="w-3.5 h-3.5 text-muted-foreground" />
            <span>Reply</span>
          </button>

          {contextMenu.msg.out && contextMenu.msg.text && (
            <button
              type="button"
              onClick={() => {
                setReplyToMsg(null);
                setEditingMsg(contextMenu.msg);
                setInputText(contextMenu.msg.text || '');
                setContextMenu(null);
                composerRef.current?.focus();
              }}
              className="w-full flex items-center gap-2 px-2 py-1.5 rounded-lg hover:bg-muted text-left cursor-pointer"
            >
              <Pencil className="w-3.5 h-3.5 text-muted-foreground" />
              <span>Edit</span>
            </button>
          )}

          {contextMenu.msg.text && (
            <button
              type="button"
              onClick={() => {
                void handleCopyText(contextMenu.msg);
                setContextMenu(null);
              }}
              className="w-full flex items-center gap-2 px-2 py-1.5 rounded-lg hover:bg-muted text-left cursor-pointer"
            >
              <Copy className="w-3.5 h-3.5 text-muted-foreground" />
              <span>Copy Text</span>
            </button>
          )}

          <button
            type="button"
            onClick={() => {
              void handleCopyMessageLink(contextMenu.msg);
              setContextMenu(null);
            }}
            className="w-full flex items-center gap-2 px-2 py-1.5 rounded-lg hover:bg-muted text-left cursor-pointer"
          >
            <Link2 className="w-3.5 h-3.5 text-muted-foreground" />
            <span>Copy Message Link</span>
          </button>

          <button
            type="button"
            onClick={() => {
              setForwardMsg(contextMenu.msg);
              setContextMenu(null);
            }}
            className="w-full flex items-center gap-2 px-2 py-1.5 rounded-lg hover:bg-muted text-left cursor-pointer"
          >
            <Forward className="w-3.5 h-3.5 text-muted-foreground" />
            <span>Forward</span>
          </button>

          <button
            type="button"
            onClick={() => {
              void handleQuickSaveMessage(contextMenu.msg);
              setContextMenu(null);
            }}
            className="w-full flex items-center gap-2 px-2 py-1.5 rounded-lg hover:bg-muted text-left cursor-pointer"
          >
            <Bookmark className="w-3.5 h-3.5 text-muted-foreground" />
            <span>Save to Saved Messages</span>
          </button>

          <button
            type="button"
            onClick={() => {
              void handlePinMessage(contextMenu.msg.id, Boolean(contextMenu.msg.pinned));
              setContextMenu(null);
            }}
            className="w-full flex items-center gap-2 px-2 py-1.5 rounded-lg hover:bg-muted text-left cursor-pointer"
          >
            <Pin className="w-3.5 h-3.5 text-muted-foreground" />
            <span>{contextMenu.msg.pinned ? 'Unpin Message' : 'Pin Message'}</span>
          </button>

          <button
            type="button"
            onClick={() => {
              toggleSelectMsg(contextMenu.msg.id);
              setContextMenu(null);
            }}
            className="w-full flex items-center gap-2 px-2 py-1.5 rounded-lg hover:bg-muted text-left cursor-pointer"
          >
            <ListChecks className="w-3.5 h-3.5 text-muted-foreground" />
            <span>{selectedMsgIds.has(contextMenu.msg.id) ? 'Deselect' : 'Select'}</span>
          </button>

          {contextMenu.msg.media && (
            <>
              <div className="my-1 border-t border-border/60" />
              {contextMenu.msg.media.is_video && (
                <>
                  <button
                    type="button"
                    onClick={() => {
                      handlePlayMessageVideo(contextMenu.msg);
                      setContextMenu(null);
                    }}
                    className="w-full flex items-center gap-2 px-2 py-1.5 rounded-lg hover:bg-muted text-left cursor-pointer"
                  >
                    <Play className="w-3.5 h-3.5 text-primary" />
                    <span>Play Video</span>
                  </button>
                  <button
                    type="button"
                    onClick={() => {
                      handleVlcMessageVideo(contextMenu.msg);
                      setContextMenu(null);
                    }}
                    className="w-full flex items-center gap-2 px-2 py-1.5 rounded-lg hover:bg-muted text-left cursor-pointer"
                  >
                    <Play className="w-3.5 h-3.5 text-amber-500" />
                    <span>Open in VLC</span>
                  </button>
                </>
              )}
              <button
                type="button"
                onClick={(e) => {
                  const m = contextMenu.msg;
                  void handleDownloadMedia(e, m.id, m.media?.file_name || `file_${m.id}`);
                  setContextMenu(null);
                }}
                className="w-full flex items-center gap-2 px-2 py-1.5 rounded-lg hover:bg-muted text-left cursor-pointer"
              >
                <Download className="w-3.5 h-3.5 text-muted-foreground" />
                <span>Download</span>
              </button>
            </>
          )}

          {contextMenu.msg.out && (
            <>
              <div className="my-1 border-t border-border/60" />
              <button
                type="button"
                onClick={() => {
                  void handleDeleteMessage(contextMenu.msg);
                  setContextMenu(null);
                }}
                className="w-full flex items-center gap-2 px-2 py-1.5 rounded-lg hover:bg-destructive/15 text-destructive text-left cursor-pointer"
              >
                <Trash2 className="w-3.5 h-3.5" />
                <span>Delete</span>
              </button>
            </>
          )}
        </div>
      )}

      {lightboxPhoto && (
        <div
          role="dialog"
          aria-modal="true"
          aria-label={lightboxPhoto.title}
          className="fixed inset-0 z-50 bg-black/85 backdrop-blur-sm flex flex-col items-center justify-center p-4"
          onClick={() => {
            setLightboxPhoto(null);
            setZoomLevel(1);
          }}
        >
          <div
            className="flex items-center gap-2 mb-3 bg-card/90 border border-border/60 rounded-full px-3 py-1"
            onClick={(e) => e.stopPropagation()}
          >
            <span className="text-xs font-medium text-foreground max-w-[180px] truncate">{lightboxPhoto.title}</span>
            <button
              type="button"
              onClick={() => setZoomLevel((z) => Math.max(0.5, z - 0.25))}
              className="p-1 text-muted-foreground hover:text-foreground cursor-pointer"
              title="Zoom out"
              aria-label="Zoom out"
            >
              <ZoomOut className="w-3.5 h-3.5" />
            </button>
            <button
              type="button"
              onClick={() => setZoomLevel((z) => Math.min(3, z + 0.25))}
              className="p-1 text-muted-foreground hover:text-foreground cursor-pointer"
              title="Zoom in"
              aria-label="Zoom in"
            >
              <ZoomIn className="w-3.5 h-3.5" />
            </button>
            {lightboxPhoto.downloadUrl && (
              <a
                href={lightboxPhoto.downloadUrl}
                download
                className="p-1 text-muted-foreground hover:text-primary"
                title="Download photo"
                aria-label="Download photo"
              >
                <Download className="w-3.5 h-3.5" />
              </a>
            )}
            <button
              type="button"
              onClick={() => {
                setLightboxPhoto(null);
                setZoomLevel(1);
              }}
              className="p-1 text-muted-foreground hover:text-destructive cursor-pointer"
              title="Close preview"
              aria-label="Close photo preview"
            >
              <X className="w-3.5 h-3.5" />
            </button>
          </div>
          <img
            src={lightboxPhoto.src}
            alt={lightboxPhoto.title}
            onClick={(e) => e.stopPropagation()}
            style={{ transform: `scale(${zoomLevel})` }}
            className="max-w-[90vw] max-h-[80vh] rounded-xl shadow-2xl object-contain transition-transform"
          />
        </div>
      )}
    </div>
  );
};
