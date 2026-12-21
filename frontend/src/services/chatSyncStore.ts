/**
 * Normalized Frontend Sync Store (Sync & Messaging v2)
 *
 * Replaces destructive message-array replacement with a single event-driven,
 * normalized peer/account store featuring:
 * - Scope keying by `(accountId, canonicalPeerId)` + alias mapping
 * - Idempotent message upsert, edit patching, and deletion tombstones
 * - Optimistic outgoing message reconciliation with live/HTTP acks
 * - Independent `highestObservedId` vs `reconciledBoundaryId`
 * - Single-flight deduplicated reconciliation & rapid-navigation epoch guards
 * - Incremental `chats:dialog_delta` patching without full dialog list replacement
 * - Event-driven primary sync with bounded visibility-aware adaptive fallback polling
 */

import { useSyncExternalStore } from 'react';
import type { ChatItem, ChatMessage, ChatMessagesResponse, ChatSyncMeta } from '@/types';
import { api } from './api';
import { socketService } from './socket';

export type SyncHealth = 'live' | 'reconciling' | 'degraded' | 'offline';

export interface ThreadSyncState {
  scopeKey: string;
  accountId: string;
  canonicalPeerId: string;
  aliases: Set<string>;
  messagesById: Map<number, ChatMessage>;
  optimisticByNonce: Map<string, ChatMessage>;
  orderedMessages: ChatMessage[];
  deletedIds: Set<number>;
  incompleteIds: Set<number>;
  msgRevisions: Map<number, number>;
  highestObservedId: number;
  reconciledBoundaryId: number;
  nextCursor: number;
  hasMoreOlder: boolean;
  hasMoreForward: boolean;
  lastRevision: number;
  unreadNewWhileScrolledUp: number;
  isScrolledUp: boolean;
  initialLoaded: boolean;
  loading: boolean;
  loadingOlder: boolean;
  reconciling: boolean;
  error: string | null;
  lastSyncedAt: number;
}

const DEFAULT_PAGE_SIZE = 40;
const ADAPTIVE_BACKOFF_MS = [5000, 10000, 20000, 30000];
const VISIBILITY_STALE_MS = 2500;
const MAX_CACHED_THREADS = 24;

function normalizeAccount(accountId?: string | number | null): string {
  if (accountId === undefined || accountId === null || accountId === '') {
    return socketService.activeAccountId || 'default';
  }
  return String(accountId);
}

export function buildScopeKey(accountId: string, canonicalPeerId: string): string {
  return `${accountId}::${canonicalPeerId}`;
}

function createEmptyThread(scopeKey: string, accountId: string, canonicalPeerId: string): ThreadSyncState {
  return {
    scopeKey,
    accountId,
    canonicalPeerId,
    aliases: new Set([canonicalPeerId]),
    messagesById: new Map(),
    optimisticByNonce: new Map(),
    orderedMessages: [],
    deletedIds: new Set(),
    incompleteIds: new Set(),
    msgRevisions: new Map(),
    highestObservedId: 0,
    reconciledBoundaryId: 0,
    nextCursor: 0,
    hasMoreOlder: true,
    hasMoreForward: false,
    lastRevision: 0,
    unreadNewWhileScrolledUp: 0,
    isScrolledUp: false,
    initialLoaded: false,
    loading: false,
    loadingOlder: false,
    reconciling: false,
    error: null,
    lastSyncedAt: 0,
  };
}

function rebuildOrderedMessages(thread: ThreadSyncState): ChatMessage[] {
  const confirmed = Array.from(thread.messagesById.values()).sort((a, b) => a.id - b.id);
  if (thread.optimisticByNonce.size === 0) {
    return confirmed;
  }
  const optimistic = Array.from(thread.optimisticByNonce.values()).sort((a, b) => a.id - b.id);
  return [...confirmed, ...optimistic];
}

function sortDialogsInPlace(list: ChatItem[]): ChatItem[] {
  const pinned = list.filter((c) => Boolean(c.pinned));
  const others = list.filter((c) => !c.pinned);
  others.sort((a, b) => Number(b.last_message_date || 0) - Number(a.last_message_date || 0));
  return [...pinned, ...others];
}

function parseEditDateMs(editDate?: string | null): number {
  if (!editDate) return 0;
  const parsed = Date.parse(editDate);
  return Number.isFinite(parsed) ? parsed : 0;
}

class ChatSyncStore {
  private threads = new Map<string, ThreadSyncState>();
  // alias within an account (`accountId::alias` or `*::alias`) -> canonical scopeKey
  private aliasIndex = new Map<string, string>();
  // Latest delta watermark per dialog key (`accountId::canonicalPeerId`) to beat stale full snapshots
  private dialogDeltaWatermarks = new Map<
    string,
    { patch: Partial<ChatItem>; lastMessageDate: number; rev: number; updatedAt: number }
  >();
  private inFlightRequests = new Map<string, Promise<void>>();
  private listeners = new Set<() => void>();
  private dialogs: ChatItem[] = [];
  private dialogsVersion = 0;
  private version = 0;

  private activeScopeKey: string | null = null;
  private activeEpoch = 0;
  private syncHealth: SyncHealth = 'live';
  private mtprotoDegraded = false;
  private started = false;
  private unsubs: Array<() => void> = [];
  private pollTimer: ReturnType<typeof setTimeout> | null = null;
  private pollAttempt = 0;
  private lastHiddenAt = 0;
  private socketDisconnectedSince = 0;
  private accountEpoch = 0;
  private hydrationControllers = new Map<string, AbortController>();
  private hydrationTimers = new Map<string, ReturnType<typeof setTimeout>>();
  private hydrationAttempts = new Map<string, number>();

  // Exposed counters for observability & performance benchmarks
  public stats = {
    reconcileCalls: 0,
    dedupedReconciles: 0,
    wsMessagesApplied: 0,
    wsEditsApplied: 0,
    wsDeletesApplied: 0,
    dialogDeltasApplied: 0,
    fallbackPollsExecuted: 0,
    hydrationCalls: 0,
    hydratedMessagesApplied: 0,
    staleHydrationsRejected: 0,
    canceledHydrations: 0,
  };

  subscribe = (fn: () => void): (() => void) => {
    this.ensureStarted();
    this.listeners.add(fn);
    return () => {
      this.listeners.delete(fn);
    };
  };

  getVersion = (): number => this.version;
  getDialogsVersion = (): number => this.dialogsVersion;
  getDialogs = (): ChatItem[] => this.dialogs;
  getSyncHealth = (): SyncHealth => this.syncHealth;

  private emitChange(): void {
    this.version += 1;
    this.listeners.forEach((fn) => fn());
  }

  ensureStarted(): void {
    if (this.started || typeof window === 'undefined') return;
    this.started = true;

    this.unsubs.push(
      socketService.onChatMessageNew((ev) => this.handleIncomingNewMessage(ev)),
      socketService.onChatMessageEdited((ev) => this.handleIncomingEditedMessage(ev)),
      socketService.onChatMessageDeleted((ev) => this.handleIncomingDeletedMessages(ev)),
      socketService.onChatReadUpdated((ev) => this.handleReadUpdated(ev)),
      socketService.onDialogDelta((ev) => this.handleDialogDelta(ev)),
      socketService.onDialogUpdate((ev) => this.handleLegacyFullDialogUpdate(ev)),
      socketService.onConnectionChange((connected) => this.handleSocketConnectionChange(connected)),
      socketService.onNetworkStatus((ev) => {
        if (ev?.online) {
          this.syncHealth = socketService.isConnected ? 'reconciling' : 'degraded';
          void this.reconcileActive('network_online');
        } else {
          this.syncHealth = 'offline';
          this.stopFallbackPolling();
          this.emitChange();
        }
      }),
      socketService.onSyncRecovery((ev) => {
        if (ev?.sync_health === 'live') {
          this.mtprotoDegraded = false;
        }
        if (ev?.reconcile_recommended !== false) {
          void this.reconcileActive('sync_recovery');
        }
      }),
      socketService.onSyncRecoveryStarted(() => {
        this.syncHealth = 'reconciling';
        this.emitChange();
      }),
      socketService.onSyncHealthChanged((ev) => {
        const h = String(ev?.sync_health || '').toLowerCase();
        if (h === 'degraded' || h === 'disconnected') {
          this.mtprotoDegraded = true;
          this.syncHealth = typeof navigator !== 'undefined' && !navigator.onLine ? 'offline' : 'degraded';
          this.evaluatePollingNeed();
          this.emitChange();
        } else if (h === 'recovering') {
          this.syncHealth = 'reconciling';
          this.emitChange();
        } else if (h === 'live') {
          this.mtprotoDegraded = false;
          if (socketService.isConnected) {
            this.syncHealth = 'live';
            this.pollAttempt = 0;
            this.stopFallbackPolling();
          }
          this.emitChange();
        }
      }),
      socketService.onSyncReconcileRequired(() => {
        this.syncHealth = 'reconciling';
        void this.reconcileActive('cursor_expired');
      }),
      socketService.onSyncAccountChanged((ev) => {
        this.resetForAccountChange(String(ev?.reason || 'socket_account_changed'));
      }),
      api.onAccountReset((reason) => {
        this.resetForAccountChange(reason);
      })
    );

    const onVisibility = () => {
      if (document.visibilityState === 'hidden') {
        this.lastHiddenAt = Date.now();
        this.stopFallbackPolling();
      } else {
        const hiddenDuration = this.lastHiddenAt > 0 ? Date.now() - this.lastHiddenAt : VISIBILITY_STALE_MS + 1;
        this.lastHiddenAt = 0;
        if (hiddenDuration >= VISIBILITY_STALE_MS && this.activeScopeKey) {
          socketService.emitSyncResume();
          void this.reconcileActive('visibility_restored');
        }
        if (this.activeScopeKey) {
          const activeThread = this.threads.get(this.activeScopeKey);
          if (activeThread && activeThread.incompleteIds.size > 0) {
            void this.hydrateIncomplete(this.activeScopeKey, 'visibility_restored');
          }
        }
        this.evaluatePollingNeed();
      }
    };

    const onOnline = () => {
      if (this.activeScopeKey) {
        socketService.emitSyncResume();
        void this.reconcileActive('browser_online');
        const activeThread = this.threads.get(this.activeScopeKey);
        if (activeThread && activeThread.incompleteIds.size > 0) {
          void this.hydrateIncomplete(this.activeScopeKey, 'browser_online');
        }
      }
    };

    const onOffline = () => {
      this.syncHealth = 'offline';
      this.stopFallbackPolling();
      this.emitChange();
    };

    document.addEventListener('visibilitychange', onVisibility);
    window.addEventListener('online', onOnline);
    window.addEventListener('offline', onOffline);

    this.unsubs.push(
      () => document.removeEventListener('visibilitychange', onVisibility),
      () => window.removeEventListener('online', onOnline),
      () => window.removeEventListener('offline', onOffline)
    );
  }

  destroy(): void {
    this.stopFallbackPolling();
    this.cancelAllHydrations();
    for (const u of this.unsubs) {
      try {
        u();
      } catch {
        // Ignore teardown issues
      }
    }
    this.unsubs = [];
    this.started = false;
  }

  private cancelAllHydrations(): void {
    for (const timer of this.hydrationTimers.values()) {
      clearTimeout(timer);
    }
    this.hydrationTimers.clear();
    for (const ctrl of this.hydrationControllers.values()) {
      if (!ctrl.signal.aborted) {
        ctrl.abort();
        this.stats.canceledHydrations += 1;
      }
    }
    this.hydrationControllers.clear();
    this.hydrationAttempts.clear();
  }

  resetForAccountChange(_reason: string): void {
    this.accountEpoch += 1;
    this.stopFallbackPolling();
    this.cancelAllHydrations();
    for (const key of Array.from(this.inFlightRequests.keys())) {
      if (key.startsWith('hydrate:') || key.startsWith('rec:')) {
        this.inFlightRequests.delete(key);
      }
    }
    this.threads.clear();
    this.aliasIndex.clear();
    this.dialogDeltaWatermarks.clear();
    this.dialogs = [];
    this.activeScopeKey = null;
    this.syncHealth = 'degraded';
    this.emitChange();
  }

  getIncompleteIds(scopeKey: string): number[] {
    const t = this.threads.get(scopeKey);
    return t ? Array.from(t.incompleteIds).sort((a, b) => a - b) : [];
  }

  resolveScopeForChat(chat: Pick<ChatItem, 'id' | 'canonical_peer_id' | 'account_id' | 'aliases' | 'type'>): {
    scopeKey: string;
    accountId: string;
    canonicalPeerId: string;
    aliases: string[];
  } {
    const accountId = normalizeAccount(chat.account_id);
    const canonicalPeerId = String(chat.canonical_peer_id || chat.id);
    const scopeKey = buildScopeKey(accountId, canonicalPeerId);
    const aliases = [canonicalPeerId, String(chat.id), ...(chat.aliases || [])];
    if (chat.type === 'saved_messages' && !aliases.includes('me')) {
      aliases.push('me');
    }
    for (const a of aliases) {
      if (!a) continue;
      this.aliasIndex.set(buildScopeKey(accountId, String(a)), scopeKey);
      this.aliasIndex.set(`*::${String(a)}`, scopeKey);
    }
    return { scopeKey, accountId, canonicalPeerId, aliases };
  }

  private lookupScopeKey(rawChatId: string | number | null | undefined, accountId?: string | number | null, aliases?: string[]): string | null {
    if (rawChatId === undefined || rawChatId === null) return null;
    const acct = normalizeAccount(accountId);
    const candidates = [String(rawChatId), ...(aliases || [])];
    for (const cand of candidates) {
      const exact = buildScopeKey(acct, cand);
      if (this.threads.has(exact)) return exact;
      const indexed = this.aliasIndex.get(exact) || this.aliasIndex.get(`*::${cand}`);
      if (indexed && this.threads.has(indexed)) return indexed;
    }
    return buildScopeKey(acct, String(rawChatId));
  }

  getThread(scopeKey: string, accountId = 'default', canonicalPeerId = ''): ThreadSyncState {
    let t = this.threads.get(scopeKey);
    if (!t) {
      t = createEmptyThread(scopeKey, accountId, canonicalPeerId || scopeKey.split('::')[1] || '');
      this.threads.set(scopeKey, t);
      this.trimThreadCache();
    }
    return t;
  }

  private trimThreadCache(): void {
    if (this.threads.size <= MAX_CACHED_THREADS) return;
    for (const k of this.threads.keys()) {
      if (k === this.activeScopeKey) continue;
      this.threads.delete(k);
      if (this.threads.size <= MAX_CACHED_THREADS) break;
    }
  }

  setActiveThread(chat: Pick<ChatItem, 'id' | 'canonical_peer_id' | 'account_id' | 'aliases' | 'type'> | null): string | null {
    this.ensureStarted();
    this.activeEpoch += 1;
    if (!chat) {
      this.activeScopeKey = null;
      this.stopFallbackPolling();
      this.emitChange();
      return null;
    }
    const { scopeKey, accountId, canonicalPeerId, aliases } = this.resolveScopeForChat(chat);
    const thread = this.getThread(scopeKey, accountId, canonicalPeerId);
    aliases.forEach((a) => thread.aliases.add(a));
    this.activeScopeKey = scopeKey;
    this.pollAttempt = 0;
    this.evaluatePollingNeed();
    this.emitChange();
    if (thread.incompleteIds.size > 0) {
      void this.hydrateIncomplete(scopeKey, 'thread_activated');
    }
    return scopeKey;
  }

  setScrolledUp(scopeKey: string, isScrolledUp: boolean): void {
    const thread = this.threads.get(scopeKey);
    if (!thread) return;
    if (thread.isScrolledUp === isScrolledUp && (isScrolledUp || thread.unreadNewWhileScrolledUp === 0)) {
      return;
    }
    thread.isScrolledUp = isScrolledUp;
    if (!isScrolledUp) {
      thread.unreadNewWhileScrolledUp = 0;
    }
    this.emitChange();
  }

  clearNewJumpCounter(scopeKey: string): void {
    const thread = this.threads.get(scopeKey);
    if (!thread) return;
    thread.unreadNewWhileScrolledUp = 0;
    thread.isScrolledUp = false;
    this.emitChange();
  }

  private mutateThread(scopeKey: string, fn: (t: ThreadSyncState) => boolean): void {
    const thread = this.threads.get(scopeKey);
    if (!thread) return;
    const changed = fn(thread);
    if (changed) {
      thread.orderedMessages = rebuildOrderedMessages(thread);
      this.emitChange();
    }
  }

  private clampReconciledBoundary(thread: ThreadSyncState, candidate: number): number {
    if (thread.incompleteIds.size === 0) return candidate;
    const minIncomplete = Math.min(...thread.incompleteIds);
    return Math.min(candidate, Math.max(0, minIncomplete - 1));
  }

  private applySyncMeta(thread: ThreadSyncState, meta?: ChatSyncMeta): void {
    if (!meta) return;
    if (typeof meta.highest_observed_id === 'number') {
      thread.highestObservedId = Math.max(thread.highestObservedId, meta.highest_observed_id);
    }
    if (typeof meta.reconciled_boundary_id === 'number') {
      const bounded = this.clampReconciledBoundary(thread, meta.reconciled_boundary_id);
      thread.reconciledBoundaryId = Math.max(thread.reconciledBoundaryId, bounded);
    }
    if (typeof meta.next_cursor === 'number' && meta.next_cursor > 0) {
      thread.nextCursor = Math.max(thread.nextCursor, meta.next_cursor);
    }
    if (typeof meta.has_more_forward === 'boolean') {
      thread.hasMoreForward = thread.incompleteIds.size > 0 ? true : meta.has_more_forward;
    } else if (thread.incompleteIds.size > 0) {
      thread.hasMoreForward = true;
    }
    if (typeof meta.revision === 'number') {
      thread.lastRevision = Math.max(thread.lastRevision, meta.revision);
    }
  }

  private upsertSingleMessage(
    thread: ThreadSyncState,
    incoming: ChatMessage,
    source: 'http' | 'ws' | 'edit' | 'hydrate',
    evRev?: number
  ): boolean {
    if (!incoming || typeof incoming.id !== 'number' || incoming.id <= 0) return false;
    if (thread.deletedIds.has(incoming.id)) {
      thread.incompleteIds.delete(incoming.id);
      return false;
    }

    // Reconcile matching optimistic message if this confirmed outgoing message matches it
    if (incoming.out && thread.optimisticByNonce.size > 0) {
      for (const [nonce, opt] of thread.optimisticByNonce.entries()) {
        const sameNonce = Boolean(incoming.client_nonce && incoming.client_nonce === nonce);
        const sameText = (opt.text || '').trim() === (incoming.text || '').trim();
        if (sameNonce || sameText) {
          thread.optimisticByNonce.delete(nonce);
          break;
        }
      }
    }

    const prev = thread.messagesById.get(incoming.id);
    const prevRev = thread.msgRevisions.get(incoming.id) || 0;
    const prevEditMs = parseEditDateMs(prev?.edit_date);
    const inEditMs = parseEditDateMs(incoming.edit_date);
    const incomingTruncated = Boolean(incoming.text_truncated);

    if (prev) {
      const isOlderStaleEdit =
        (prev.edited && !incoming.edited) ||
        (prevEditMs > 0 && inEditMs > 0 && inEditMs < prevEditMs) ||
        (typeof evRev === 'number' && prevRev > 0 && evRev < prevRev && source !== 'http' && source !== 'hydrate');

      if (isOlderStaleEdit) {
        // Never allow an older/unedited arrival or reverse-order edit to overwrite a newer edit
        if (!prev.text_truncated) {
          thread.incompleteIds.delete(incoming.id);
        }
        const preserved: ChatMessage = {
          ...prev,
          delivery_state: 'confirmed',
        };
        thread.messagesById.set(incoming.id, preserved);
        thread.highestObservedId = Math.max(thread.highestObservedId, incoming.id);
        return false;
      }

      // Never overwrite a complete locally cached message with a legacy truncated replay of same/older revision
      if (!prev.text_truncated && incomingTruncated) {
        const isStrictlyNewer =
          (!prev.edited && Boolean(incoming.edited)) ||
          inEditMs > prevEditMs ||
          (typeof evRev === 'number' && prevRev > 0 && evRev > prevRev);
        if (!isStrictlyNewer) {
          thread.incompleteIds.delete(incoming.id);
          return false;
        }
      }
    }

    const merged: ChatMessage = prev
      ? {
          ...prev,
          ...incoming,
          entities: incoming.text !== undefined ? incoming.entities : (incoming.entities ?? prev.entities),
          delivery_state: 'confirmed',
        }
      : { ...incoming, delivery_state: 'confirmed' };

    if (incomingTruncated) {
      merged.text_truncated = true;
      thread.incompleteIds.add(incoming.id);
      thread.hasMoreForward = true;
      thread.reconciledBoundaryId = this.clampReconciledBoundary(thread, thread.reconciledBoundaryId);
    } else {
      delete merged.text_truncated;
      thread.incompleteIds.delete(incoming.id);
    }

    if (typeof evRev === 'number') {
      thread.msgRevisions.set(incoming.id, Math.max(prevRev, evRev));
    }
    thread.messagesById.set(incoming.id, merged);
    thread.highestObservedId = Math.max(thread.highestObservedId, incoming.id);
    return true;
  }

  private upsertMessageList(
    thread: ThreadSyncState,
    msgs: ChatMessage[],
    source: 'http' | 'ws' | 'edit' | 'hydrate'
  ): boolean {
    let anyChanged = false;
    for (const m of msgs) {
      if (this.upsertSingleMessage(thread, m, source)) {
        anyChanged = true;
      }
    }
    return anyChanged;
  }

  /**
   * Applies an initial or scrollback `api.getChatMessages` response without clobbering
   * loaded scrollback or violating rapid-navigation epoch guards.
   */
  applyMessagesResponse(
    scopeKey: string,
    resp: ChatMessagesResponse,
    opts: { replaceWindow?: boolean; isOlderPrepend?: boolean; isForwardDelta?: boolean; epoch?: number } = {}
  ): void {
    const accountId = normalizeAccount(resp.account_id);
    const canonicalPeerId = String(resp.canonical_peer_id || resp.chat_id);
    const thread = this.getThread(scopeKey, accountId, canonicalPeerId);

    if (resp.aliases) {
      resp.aliases.forEach((a) => {
        thread.aliases.add(a);
        this.aliasIndex.set(buildScopeKey(accountId, a), scopeKey);
        this.aliasIndex.set(`*::${a}`, scopeKey);
      });
    }

    const msgs = Array.isArray(resp.messages) ? resp.messages : [];
    const editedUpdates = Array.isArray(resp.edited_updates) ? resp.edited_updates : [];

    // Do NOT wipe loaded scrollback when initial/refresh runs unless thread had never loaded yet
    this.upsertMessageList(thread, msgs, 'http');
    if (editedUpdates.length > 0) {
      this.upsertMessageList(thread, editedUpdates, 'edit');
    }

    if (opts.isOlderPrepend) {
      thread.hasMoreOlder = msgs.length >= DEFAULT_PAGE_SIZE;
    } else if (!thread.initialLoaded) {
      thread.hasMoreOlder = msgs.length >= DEFAULT_PAGE_SIZE;
    }

    this.applySyncMeta(thread, resp.sync_meta);
    if (!resp.sync_meta && msgs.length > 0) {
      const topId = Math.max(...msgs.map((m) => m.id));
      thread.highestObservedId = Math.max(thread.highestObservedId, topId);
      if (!opts.isOlderPrepend) {
        thread.reconciledBoundaryId = Math.max(
          thread.reconciledBoundaryId,
          this.clampReconciledBoundary(thread, topId)
        );
      }
    }

    if (opts.epoch === undefined || opts.epoch === this.activeEpoch || this.activeScopeKey === scopeKey) {
      thread.loading = false;
      thread.loadingOlder = false;
      thread.error = null;
    }
    thread.initialLoaded = true;
    thread.lastSyncedAt = Date.now();
    thread.orderedMessages = rebuildOrderedMessages(thread);
    this.emitChange();
  }

  /**
   * Registers an optimistic outgoing message before HTTP completion so UI updates instantaneously
   * and cleanly reconciles when HTTP response OR live WS echo arrives first.
   */
  addOptimisticMessage(scopeKey: string, text: string, replyToMsgId?: number | null): string {
    const thread = this.getThread(scopeKey);
    const clientNonce = `nonce_${Date.now()}_${Math.random().toString(36).slice(2, 8)}`;
    const syntheticId = -(Date.now() % 1000000000);
    const optMsg: ChatMessage = {
      id: syntheticId,
      date: new Date().toISOString(),
      text,
      out: true,
      sender_name: 'You',
      reply_to_msg_id: replyToMsgId ?? undefined,
      client_nonce: clientNonce,
      delivery_state: 'sending',
    };
    thread.optimisticByNonce.set(clientNonce, optMsg);
    thread.orderedMessages = rebuildOrderedMessages(thread);
    this.emitChange();
    return clientNonce;
  }

  confirmOptimisticSend(
    scopeKey: string,
    clientNonce: string,
    ack: { message_id?: number; message?: ChatMessage | null }
  ): void {
    const thread = this.threads.get(scopeKey);
    if (!thread) return;
    thread.optimisticByNonce.delete(clientNonce);
    if (ack.message) {
      this.upsertSingleMessage(thread, { ...ack.message, client_nonce: clientNonce }, 'http');
    } else if (ack.message_id && ack.message_id > 0) {
      // Wait for or trigger reconciliation if full message wasn't returned
      thread.highestObservedId = Math.max(thread.highestObservedId, ack.message_id);
      if (!thread.messagesById.has(ack.message_id)) {
        void this.reconcileThread(scopeKey, 'optimistic_ack');
      }
    }
    thread.orderedMessages = rebuildOrderedMessages(thread);
    this.emitChange();
  }

  markOptimisticFailed(scopeKey: string, clientNonce: string): void {
    const thread = this.threads.get(scopeKey);
    if (!thread) return;
    const opt = thread.optimisticByNonce.get(clientNonce);
    if (opt) {
      thread.optimisticByNonce.set(clientNonce, { ...opt, delivery_state: 'failed' });
      thread.orderedMessages = rebuildOrderedMessages(thread);
      this.emitChange();
    }
  }

  removeMessageLocally(scopeKey: string, msgId: number): void {
    this.mutateThread(scopeKey, (t) => {
      t.deletedIds.add(msgId);
      t.incompleteIds.delete(msgId);
      return t.messagesById.delete(msgId);
    });
  }

  patchMessageTextLocally(scopeKey: string, msgId: number, text: string): void {
    this.mutateThread(scopeKey, (t) => {
      const m = t.messagesById.get(msgId);
      if (!m) return false;
      const updated = { ...m, text, edited: true };
      delete updated.text_truncated;
      t.incompleteIds.delete(msgId);
      t.messagesById.set(msgId, updated);
      return true;
    });
  }

  patchMessageObject(scopeKey: string, updatedMsg: ChatMessage): void {
    this.mutateThread(scopeKey, (t) => this.upsertSingleMessage(t, updatedMsg, 'edit'));
  }

  async reconcileActive(reason: string): Promise<void> {
    if (!this.activeScopeKey) return;
    await this.reconcileThread(this.activeScopeKey, reason);
  }

  /**
   * Single-flight forward + deletion + edit reconciliation for one thread.
   * Concurrent calls for the same thread coalesce into the same active promise.
   */
  async reconcileThread(scopeKey: string, reason: string): Promise<void> {
    const thread = this.threads.get(scopeKey);
    if (!thread) return;

    const inflightKey = `rec:${scopeKey}`;
    const existing = this.inFlightRequests.get(inflightKey);
    if (existing) {
      this.stats.dedupedReconciles += 1;
      return existing;
    }

    const runEpoch = this.activeEpoch;
    thread.reconciling = true;
    this.emitChange();

    const p = (async () => {
      this.stats.reconcileCalls += 1;
      try {
        const allSortedIds = Array.from(thread.messagesById.keys())
          .filter((id) => id > 0)
          .sort((a, b) => a - b);
        // Send bounded sample covering newest 120 messages AND up to 80 older scrollback IDs (max 200)
        const newestSlice = allSortedIds.slice(-120);
        const olderPool = allSortedIds.slice(0, Math.max(0, allSortedIds.length - 120));
        const olderSlice = olderPool.length <= 80 ? olderPool : olderPool.slice(-80);
        const knownIds = [...olderSlice, ...newestSlice];
        const minId = thread.reconciledBoundaryId > 0 ? thread.reconciledBoundaryId : 0;
        const resp = await api.reconcileChat(thread.canonicalPeerId, {
          min_id: minId,
          known_ids: knownIds,
          window_size: 60,
          limit: 100,
          fetch_all: true,
        });

        // Apply to normalized thread bucket even if user switched chats (isolated by scopeKey!)
        this.upsertMessageList(thread, resp.upserts || [], 'http');
        for (const delId of resp.deleted_ids || []) {
          thread.deletedIds.add(delId);
          thread.incompleteIds.delete(delId);
          thread.messagesById.delete(delId);
        }
        this.applySyncMeta(thread, resp.sync_meta);
        if (thread.incompleteIds.size > 0) {
          void this.hydrateIncomplete(scopeKey, 'post_reconcile_incomplete');
        }
        thread.lastSyncedAt = Date.now();
        thread.error = null;
        thread.orderedMessages = rebuildOrderedMessages(thread);

        if (socketService.isConnected && !this.mtprotoDegraded) {
          this.syncHealth = 'live';
          this.pollAttempt = 0;
        } else if (this.mtprotoDegraded || !socketService.isConnected) {
          this.syncHealth = typeof navigator !== 'undefined' && !navigator.onLine ? 'offline' : 'degraded';
        }
        // Only clear UI busy flags if still active in current epoch
        if (this.activeEpoch === runEpoch || this.activeScopeKey === scopeKey) {
          thread.reconciling = false;
        }
        this.emitChange();
      } catch (err: any) {
        thread.reconciling = false;
        if (this.activeEpoch === runEpoch && this.activeScopeKey === scopeKey) {
          thread.error = thread.initialLoaded ? null : err?.message || `Reconcile failed (${reason})`;
        }
        this.syncHealth = navigator.onLine ? 'degraded' : 'offline';
        this.emitChange();
      } finally {
        this.inFlightRequests.delete(inflightKey);
        this.evaluatePollingNeed();
      }
    })();

    this.inFlightRequests.set(inflightKey, p);
    return p;
  }

  private scheduleHydrationRetry(scopeKey: string, explicitDelayMs?: number): void {
    const existing = this.hydrationTimers.get(scopeKey);
    if (existing) clearTimeout(existing);
    const attempt = this.hydrationAttempts.get(scopeKey) || 0;
    const baseDelay = [1000, 2000, 5000, 10000, 30000][Math.min(attempt, 4)];
    const delayMs = explicitDelayMs !== undefined ? Math.max(50, Math.min(explicitDelayMs, 60000)) : baseDelay;
    this.hydrationAttempts.set(scopeKey, Math.min(attempt + 1, 10));
    const epochAtSchedule = this.accountEpoch;
    const timer = setTimeout(() => {
      this.hydrationTimers.delete(scopeKey);
      if (epochAtSchedule !== this.accountEpoch) return;
      void this.hydrateIncomplete(scopeKey, 'backoff_retry');
    }, delayMs);
    this.hydrationTimers.set(scopeKey, timer);
  }

  /**
   * Single-flight bounded exact-ID hydration for legacy truncated journal records.
   * Zero-cost no-op for lossless journal events (`incompleteIds.size === 0`).
   */
  async hydrateIncomplete(scopeKey: string, _reason: string): Promise<void> {
    const thread = this.threads.get(scopeKey);
    if (!thread || thread.incompleteIds.size === 0) return;

    const inflightKey = `hydrate:${scopeKey}`;
    const existing = this.inFlightRequests.get(inflightKey);
    if (existing) return existing;

    if (typeof navigator !== 'undefined' && navigator.onLine === false) {
      return;
    }

    const pendingTimer = this.hydrationTimers.get(scopeKey);
    if (pendingTimer) {
      clearTimeout(pendingTimer);
      this.hydrationTimers.delete(scopeKey);
    }

    const p = (async () => {
      const startAccountEpoch = this.accountEpoch;
      const targetIds = Array.from(thread.incompleteIds)
        .filter((id) => id > 0 && !thread.deletedIds.has(id))
        .sort((a, b) => a - b)
        .slice(0, 50);

      if (targetIds.length === 0) {
        thread.incompleteIds.clear();
        return;
      }

      const startSnap = new Map<number, { rev: number; editMs: number }>();
      for (const id of targetIds) {
        startSnap.set(id, {
          rev: thread.msgRevisions.get(id) || 0,
          editMs: parseEditDateMs(thread.messagesById.get(id)?.edit_date),
        });
      }

      const prevCtrl = this.hydrationControllers.get(scopeKey);
      if (prevCtrl && !prevCtrl.signal.aborted) {
        prevCtrl.abort();
        this.stats.canceledHydrations += 1;
      }
      const controller = new AbortController();
      this.hydrationControllers.set(scopeKey, controller);
      this.stats.hydrationCalls += 1;

      try {
        const resp = await api.hydrateChatMessages(thread.canonicalPeerId, targetIds, {
          accountId: thread.accountId,
          signal: controller.signal,
        });

        if (
          controller.signal.aborted ||
          startAccountEpoch !== this.accountEpoch ||
          this.threads.get(scopeKey) !== thread
        ) {
          this.stats.staleHydrationsRejected += 1;
          return;
        }

        let changed = false;
        for (const delId of resp.deleted_ids || []) {
          thread.deletedIds.add(delId);
          thread.incompleteIds.delete(delId);
          if (thread.messagesById.delete(delId)) {
            changed = true;
          }
        }

        for (const msg of resp.messages || []) {
          if (thread.deletedIds.has(msg.id)) {
            thread.incompleteIds.delete(msg.id);
            this.stats.staleHydrationsRejected += 1;
            continue;
          }
          const prev = thread.messagesById.get(msg.id);
          const snap = startSnap.get(msg.id);
          const curRev = thread.msgRevisions.get(msg.id) || 0;
          const curEditMs = parseEditDateMs(prev?.edit_date);
          const hydratedEditMs = parseEditDateMs(msg.edit_date);
          if (
            prev &&
            !prev.text_truncated &&
            snap &&
            (curRev > snap.rev || (curEditMs > 0 && curEditMs > hydratedEditMs))
          ) {
            thread.incompleteIds.delete(msg.id);
            this.stats.staleHydrationsRejected += 1;
            continue;
          }
          if (this.upsertSingleMessage(thread, { ...msg, text_truncated: false }, 'hydrate')) {
            this.stats.hydratedMessagesApplied += 1;
            changed = true;
          } else {
            thread.incompleteIds.delete(msg.id);
          }
        }

        if (thread.incompleteIds.size === 0) {
          this.hydrationAttempts.delete(scopeKey);
          if (thread.highestObservedId > 0) {
            thread.reconciledBoundaryId = Math.max(thread.reconciledBoundaryId, thread.highestObservedId);
          }
          thread.hasMoreForward = false;
        } else if ((resp.messages?.length || 0) > 0 || (resp.deleted_ids?.length || 0) > 0) {
          // Bounded progress towards remaining incomplete IDs (>50) or unreturned items
          this.scheduleHydrationRetry(scopeKey, 100);
        } else {
          this.scheduleHydrationRetry(scopeKey);
        }

        if (changed || thread.incompleteIds.size === 0) {
          thread.orderedMessages = rebuildOrderedMessages(thread);
          this.emitChange();
        }
      } catch (err: any) {
        if (err?.name === 'AbortError' || controller.signal.aborted || startAccountEpoch !== this.accountEpoch) {
          this.stats.staleHydrationsRejected += 1;
          return;
        }
        const retryAfterSec = typeof err?.retryAfter === 'number' && err.retryAfter > 0 ? err.retryAfter : 0;
        const explicitMs = retryAfterSec > 0 ? retryAfterSec * 1000 : undefined;
        this.scheduleHydrationRetry(scopeKey, explicitMs);
      } finally {
        if (this.hydrationControllers.get(scopeKey) === controller) {
          this.hydrationControllers.delete(scopeKey);
        }
        this.inFlightRequests.delete(inflightKey);
      }
    })();

    this.inFlightRequests.set(inflightKey, p);
    return p;
  }

  private handleIncomingNewMessage(ev: any): void {
    if (!ev?.message) return;
    const msg: ChatMessage = ev.message;
    const scopeKey = this.lookupScopeKey(ev.canonical_peer_id || ev.chat_id, ev.account_id, ev.aliases);
    if (!scopeKey) return;

    const thread = this.threads.get(scopeKey);
    if (!thread) return;

    const prevBoundary = thread.reconciledBoundaryId;
    const prevObserved = thread.highestObservedId;
    const changed = this.upsertSingleMessage(
      thread,
      msg,
      'ws',
      typeof ev.rev === 'number' ? ev.rev : undefined
    );
    if (!changed) return;

    this.stats.wsMessagesApplied += 1;
    // Detect gap if a WS push jumped >1 ID past reconciledBoundaryId or message was truncated in legacy replay
    if (
      thread.incompleteIds.size > 0 ||
      (msg.id > prevObserved && prevBoundary > 0 && msg.id - Math.max(prevObserved, prevBoundary) > 1)
    ) {
      thread.hasMoreForward = true;
    }
    if (typeof ev.rev === 'number') {
      thread.lastRevision = Math.max(thread.lastRevision, ev.rev);
    }
    if (thread.isScrolledUp && !msg.out) {
      thread.unreadNewWhileScrolledUp += 1;
    }
    thread.orderedMessages = rebuildOrderedMessages(thread);
    this.syncHealth = 'live';
    this.pollAttempt = 0;
    this.emitChange();
    if (thread.incompleteIds.size > 0) {
      void this.hydrateIncomplete(scopeKey, 'truncated_new_replay');
    }
  }

  private handleIncomingEditedMessage(ev: any): void {
    if (!ev?.message) return;
    const msg: ChatMessage = ev.message;
    const scopeKey = this.lookupScopeKey(ev.canonical_peer_id || ev.chat_id, ev.account_id, ev.aliases);
    if (!scopeKey) return;
    const thread = this.threads.get(scopeKey);
    if (!thread) return;

    const existing = thread.messagesById.get(msg.id);
    if (existing || thread.initialLoaded) {
      const updated = this.upsertSingleMessage(
        thread,
        { ...msg, edited: true },
        'edit',
        typeof ev.rev === 'number' ? ev.rev : undefined
      );
      if (updated) {
        this.stats.wsEditsApplied += 1;
        if (typeof ev.rev === 'number') {
          thread.lastRevision = Math.max(thread.lastRevision, ev.rev);
        }
        thread.orderedMessages = rebuildOrderedMessages(thread);
        this.emitChange();
        if (thread.incompleteIds.size > 0) {
          void this.hydrateIncomplete(scopeKey, 'truncated_edit_replay');
        }
      }
    }
  }

  private handleIncomingDeletedMessages(ev: any): void {
    const deletedIds: number[] = Array.isArray(ev?.deleted_ids) ? ev.deleted_ids : [];
    const unattrIds: number[] = Array.isArray(ev?.unattributed_ids) ? ev.unattributed_ids : [];
    if (deletedIds.length === 0 && unattrIds.length === 0) return;

    if (deletedIds.length > 0 && ev?.canonical_peer_id !== '__unknown__') {
      const targetCid = String(ev.canonical_peer_id || ev.chat_id || '');
      const acct = normalizeAccount(ev.account_id);
      const scopeKey = this.lookupScopeKey(targetCid, acct, ev.aliases);
      if (scopeKey) {
        // Ensure tombstone bucket exists even if delete-before-new arrived prior to initial thread open
        const thread = this.getThread(scopeKey, acct, targetCid);
        let removed = false;
        for (const id of deletedIds) {
          thread.deletedIds.add(id);
          thread.incompleteIds.delete(id);
          if (thread.messagesById.delete(id)) removed = true;
        }
        if (removed) {
          this.stats.wsDeletesApplied += deletedIds.length;
          thread.orderedMessages = rebuildOrderedMessages(thread);
          this.emitChange();
        }
      }
    }

    if (unattrIds.length > 0) {
      let dirty = false;
      for (const thread of this.threads.values()) {
        for (const id of unattrIds) {
          // Only private/group threads (non-channel) share account-wide msg IDs
          if (!thread.canonicalPeerId.startsWith('-100') && thread.messagesById.has(id)) {
            thread.deletedIds.add(id);
            thread.incompleteIds.delete(id);
            thread.messagesById.delete(id);
            this.stats.wsDeletesApplied += 1;
            thread.orderedMessages = rebuildOrderedMessages(thread);
            dirty = true;
          }
        }
      }
      if (dirty) this.emitChange();
    }
  }

  private handleReadUpdated(ev: any): void {
    const cid = ev?.canonical_peer_id || ev?.chat_id;
    if (!cid) return;
    if (typeof ev?.unread_count === 'number') {
      this.patchDialogListEntry(String(cid), ev.aliases || [], { unread_count: ev.unread_count });
    }
  }

  // Dialog list delta engine

  setDialogs(list: ChatItem[], fetchStartedAt?: number): void {
    const incoming = Array.isArray(list) ? list : [];
    const merged = incoming.map((c) => {
      const { scopeKey } = this.resolveScopeForChat(c);
      const wm =
        this.dialogDeltaWatermarks.get(scopeKey) ||
        this.dialogDeltaWatermarks.get(buildScopeKey(normalizeAccount(c.account_id), String(c.id))) ||
        this.dialogDeltaWatermarks.get(`*::${String(c.canonical_peer_id || c.id)}`);
      if (!wm) return c;
      const snapTs = Number(c.last_message_date || 0);
      const appliedWhileFetching = typeof fetchStartedAt === 'number' && wm.updatedAt >= fetchStartedAt;
      const deltaNewerThanSnap = wm.lastMessageDate > snapTs;
      if (appliedWhileFetching || deltaNewerThanSnap) {
        return {
          ...c,
          ...wm.patch,
          last_message_date: Math.max(snapTs, wm.lastMessageDate),
        };
      }
      return c;
    });
    this.dialogs = sortDialogsInPlace(merged);
    this.dialogsVersion += 1;
    this.emitChange();
  }

  markDialogUnreadZero(chatId: string | number): void {
    const cid = String(chatId);
    const wmKey = buildScopeKey(normalizeAccount(null), cid);
    const prev = this.dialogDeltaWatermarks.get(wmKey);
    this.dialogDeltaWatermarks.set(wmKey, {
      patch: { ...(prev?.patch || {}), unread_count: 0 },
      lastMessageDate: prev?.lastMessageDate || 0,
      rev: prev?.rev || 0,
      updatedAt: Date.now(),
    });
    this.dialogDeltaWatermarks.set(`*::${cid}`, this.dialogDeltaWatermarks.get(wmKey)!);
    this.patchDialogListEntry(cid, [], { unread_count: 0 });
  }

  private patchDialogListEntry(targetCid: string, aliases: string[], patch: Partial<ChatItem>): boolean {
    if (this.dialogs.length === 0) return false;
    const matchSet = new Set([String(targetCid), ...aliases.map(String)]);
    const isSaved = matchSet.has('me');
    const idx = this.dialogs.findIndex((c) => {
      const cid = String(c.canonical_peer_id || c.id);
      if (isSaved && c.type === 'saved_messages') return true;
      return matchSet.has(cid) || matchSet.has(String(c.id));
    });
    if (idx === -1) return false;

    const current = this.dialogs[idx];
    const updated: ChatItem = {
      ...current,
      ...patch,
      type: current.type === 'contact' ? 'user' : current.type,
      is_contact: current.type === 'contact' ? false : current.is_contact,
    };
    const next = [...this.dialogs];
    next[idx] = updated;
    this.dialogs = sortDialogsInPlace(next);
    this.dialogsVersion += 1;
    this.emitChange();
    return true;
  }

  private handleDialogDelta(ev: any): void {
    const delta = ev?.delta;
    if (!delta) return;
    const cid = String(ev.canonical_peer_id || ev.chat_id || delta.canonical_peer_id || delta.id || '');
    if (!cid) return;

    this.stats.dialogDeltasApplied += 1;
    const patch: Partial<ChatItem> = {
      ...(typeof delta.unread_count === 'number' ? { unread_count: delta.unread_count } : {}),
      ...(typeof delta.last_message_date === 'number' ? { last_message_date: delta.last_message_date } : {}),
      ...(delta.last_message !== undefined ? { last_message: delta.last_message } : {}),
    };
    const acct = normalizeAccount(ev.account_id);
    const scopeKey = buildScopeKey(acct, cid);
    const prevWm = this.dialogDeltaWatermarks.get(scopeKey);
    const evRev = typeof ev.rev === 'number' ? ev.rev : 0;
    const evDate = typeof delta.last_message_date === 'number' ? delta.last_message_date : 0;
    if (!prevWm || evRev >= prevWm.rev || evDate >= prevWm.lastMessageDate) {
      const wmEntry = {
        patch: { ...(prevWm?.patch || {}), ...patch },
        lastMessageDate: Math.max(prevWm?.lastMessageDate || 0, evDate),
        rev: Math.max(prevWm?.rev || 0, evRev),
        updatedAt: Date.now(),
      };
      this.dialogDeltaWatermarks.set(scopeKey, wmEntry);
      this.dialogDeltaWatermarks.set(`*::${cid}`, wmEntry);
      for (const a of ev.aliases || []) {
        this.dialogDeltaWatermarks.set(`*::${String(a)}`, wmEntry);
      }
    }
    this.patchDialogListEntry(cid, ev.aliases || [], patch);
  }

  private handleLegacyFullDialogUpdate(ev: any): void {
    if (Array.isArray(ev?.dialogs) && ev.dialogs.length > 0 && ev?.full_sync) {
      this.setDialogs(ev.dialogs);
    } else if (ev?.delta) {
      this.handleDialogDelta(ev);
    }
  }

  private handleSocketConnectionChange(connected: boolean): void {
    if (connected) {
      const wasDisconnected = this.socketDisconnectedSince > 0;
      this.socketDisconnectedSince = 0;
      this.syncHealth = this.mtprotoDegraded ? 'degraded' : 'live';
      if (!this.mtprotoDegraded) {
        this.pollAttempt = 0;
        this.stopFallbackPolling();
      } else {
        this.evaluatePollingNeed();
      }
      if (this.activeScopeKey) {
        const activeThread = this.threads.get(this.activeScopeKey);
        if (wasDisconnected) {
          void this.reconcileActive('socket_reconnected');
        }
        if (activeThread && activeThread.incompleteIds.size > 0) {
          void this.hydrateIncomplete(this.activeScopeKey, 'socket_reconnected');
        }
      }
      this.emitChange();
    } else {
      if (this.socketDisconnectedSince === 0) {
        this.socketDisconnectedSince = Date.now();
      }
      this.syncHealth = typeof navigator !== 'undefined' && !navigator.onLine ? 'offline' : 'degraded';
      this.evaluatePollingNeed();
      this.emitChange();
    }
  }

  /**
   * Adaptive fallback polling ONLY when:
   * 1. An active conversation is mounted, AND
   * 2. Document is visible (not backgrounded), AND
   * 3. Push channel is degraded/disconnected (never runs while healthy live socket is active).
   */
  private evaluatePollingNeed(): void {
    if (typeof document === 'undefined') return;
    const shouldPoll =
      Boolean(this.activeScopeKey) &&
      document.visibilityState === 'visible' &&
      typeof navigator !== 'undefined' &&
      navigator.onLine !== false &&
      (!socketService.isConnected || this.syncHealth === 'degraded');

    if (!shouldPoll) {
      this.stopFallbackPolling();
      return;
    }
    if (this.pollTimer !== null) return;

    const delayMs = ADAPTIVE_BACKOFF_MS[Math.min(this.pollAttempt, ADAPTIVE_BACKOFF_MS.length - 1)];
    const jitter = Math.floor(Math.random() * 500);
    this.pollTimer = setTimeout(async () => {
      this.pollTimer = null;
      if (!this.activeScopeKey || document.visibilityState !== 'visible') return;
      if (socketService.isConnected && !this.mtprotoDegraded && this.syncHealth === 'live') return;

      this.stats.fallbackPollsExecuted += 1;
      this.pollAttempt = Math.min(this.pollAttempt + 1, ADAPTIVE_BACKOFF_MS.length - 1);
      await this.reconcileActive('adaptive_fallback_poll');
    }, delayMs + jitter);
  }

  private stopFallbackPolling(): void {
    if (this.pollTimer !== null) {
      clearTimeout(this.pollTimer);
      this.pollTimer = null;
    }
  }
}

export const chatSyncStore = new ChatSyncStore();

export function useSyncStoreVersion(): number {
  return useSyncExternalStore(chatSyncStore.subscribe, chatSyncStore.getVersion, chatSyncStore.getVersion);
}

export function useThreadSyncState(chat: ChatItem): ThreadSyncState {
  useSyncStoreVersion();
  const { scopeKey, accountId, canonicalPeerId } = chatSyncStore.resolveScopeForChat(chat);
  return chatSyncStore.getThread(scopeKey, accountId, canonicalPeerId);
}

export function useSyncedDialogs(): { dialogs: ChatItem[]; health: SyncHealth } {
  useSyncStoreVersion();
  return {
    dialogs: chatSyncStore.getDialogs(),
    health: chatSyncStore.getSyncHealth(),
  };
}
