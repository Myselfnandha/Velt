import { io, Socket } from 'socket.io-client';
import type { MediaIndexProgressEvent, SnifferFeedItem, TelemetryStats, TrackedEpisodeRelease, TrackedSeriesRule } from '@/types';
import { api } from './api';

type Listener<T> = (data: T) => void;

export interface SeriesEpisodeEvent {
  detection: TrackedEpisodeRelease;
  rule: TrackedSeriesRule;
  is_upgrade: boolean;
  title: string;
  message: string;
}

class SocketService {
  private socket: Socket | null = null;
  private currentToken = '';
  private unsubTokenChange: (() => void) | null = null;
  private connectionListeners = new Set<Listener<boolean>>();
  private telemetryListeners = new Set<Listener<TelemetryStats>>();
  private uploadProgressListeners = new Set<Listener<any>>();
  private queueSnapshotListeners = new Set<Listener<any[]>>();
  private snifferFeedListeners = new Set<Listener<SnifferFeedItem>>();
  private cinemaUpdateListeners = new Set<Listener<any>>();
  private dialogUpdateListeners = new Set<Listener<any>>();
  private dialogDeltaListeners = new Set<Listener<any>>();
  private chatMessageNewListeners = new Set<Listener<any>>();
  private chatMessageEditedListeners = new Set<Listener<any>>();
  private chatMessageDeletedListeners = new Set<Listener<any>>();
  private chatReadUpdatedListeners = new Set<Listener<any>>();
  private syncRecoveryListeners = new Set<Listener<any>>();
  private syncRecoveryStartedListeners = new Set<Listener<any>>();
  private syncHealthChangedListeners = new Set<Listener<any>>();
  private syncReconcileRequiredListeners = new Set<Listener<any>>();
  private syncAccountChangedListeners = new Set<Listener<any>>();
  private continueWatchingListeners = new Set<Listener<any>>();
  private floodWaitListeners = new Set<Listener<{ active: boolean; seconds: number; message?: string }>>();
  private networkStatusListeners = new Set<Listener<{ online: boolean; reason?: string; ip?: string }>>();
  private seriesEpisodeListeners = new Set<Listener<SeriesEpisodeEvent>>();
  private seriesStateListeners = new Set<Listener<any>>();
  private mediaIndexProgressListeners = new Set<Listener<MediaIndexProgressEvent>>();

  public isConnected = false;
  public lastAppliedSeq = 0;
  public activeAccountId: string = 'default';
  private hasConnectedOnce = false;
  private isReplaying = false;
  private replayCursor = 0;
  private replayHighLiveSeq = 0;
  private seenEventIds = new Set<string>();

  init(explicitToken?: string) {
    // keep one shared socket alive across token refreshes and reconnects
    if (!this.unsubTokenChange) {
      this.unsubTokenChange = api.onTokenChange((nextToken) => {
        if (nextToken !== this.currentToken || !this.isConnected) {
          this.reconnectWithToken(nextToken);
        }
      });
    }

    const token = explicitToken !== undefined ? explicitToken.trim() : api.getStoredToken();
    if (this.socket) {
      if (token !== this.currentToken) {
        this.reconnectWithToken(token);
      }
      return;
    }

    this.currentToken = token;

    this.socket = io({
      path: '/socket.io',
      transports: ['websocket', 'polling'],
      reconnectionAttempts: 30,
      reconnectionDelay: 1000,
      reconnectionDelayMax: 5000,
      timeout: 20000,
      auth: { token, apiKey: token },
      query: token ? { token } : {},
      withCredentials: true,
    });

    this.socket.io.on('reconnect_attempt', () => {
      // pull the latest token right before dialing so rotated keys don't bounce
      const latestToken = api.getStoredToken();
      if (this.socket && latestToken !== this.currentToken) {
        this.currentToken = latestToken;
        this.socket.auth = { token: latestToken, apiKey: latestToken };
        this.socket.io.opts.query = latestToken ? { token: latestToken } : {};
      }
    });

    this.socket.on('connect', () => {
      const isReconnect = this.hasConnectedOnce;
      this.hasConnectedOnce = true;
      this.isConnected = true;
      this.connectionListeners.forEach((fn) => fn(true));
      this.socket?.emit('queue_get');
      if (isReconnect && this.lastAppliedSeq > 0) {
        this.emitSyncResume(this.lastAppliedSeq);
      }
    });

    const handleAccountSignal = (nextAccountId?: any, explicitChanged = false, reason = 'account_changed') => {
      const nextStr =
        nextAccountId !== undefined && nextAccountId !== null && String(nextAccountId).trim() !== ''
          ? String(nextAccountId).trim()
          : '';
      const concreteSwap =
        Boolean(nextStr) &&
        nextStr !== 'default' &&
        this.activeAccountId !== 'default' &&
        this.activeAccountId !== nextStr;
      if (concreteSwap || explicitChanged) {
        // wipe seq tracking on account switch so old events can't poison the new feed
        this.lastAppliedSeq = 0;
        this.replayCursor = 0;
        this.replayHighLiveSeq = 0;
        this.isReplaying = false;
        this.seenEventIds.clear();
        this.activeAccountId = reason === 'account_cleared' ? 'default' : nextStr || 'default';
        this.syncAccountChangedListeners.forEach((fn) =>
          fn({ account_id: this.activeAccountId, reason })
        );
        return;
      }
      if (nextStr && nextStr !== 'default') {
        this.activeAccountId = nextStr;
      }
    };

    this.socket.on('sync:hello', (hello: any) => {
      handleAccountSignal(hello?.account_id, false, 'sync_hello');
    });

    this.socket.on('sync:account_changed', (data: any) => {
      handleAccountSignal(data?.account_id, true, String(data?.reason || 'account_changed'));
    });

    this.socket.on('disconnect', () => {
      this.isConnected = false;
      this.isReplaying = false;
      this.connectionListeners.forEach((fn) => fn(false));
    });

    this.socket.on('telemetry:stats', (data: TelemetryStats) => {
      this.telemetryListeners.forEach((fn) => fn(data));
    });

    this.socket.on('upload:progress', (data: any) => {
      this.uploadProgressListeners.forEach((fn) => fn(data));
    });

    this.socket.on('queue:snapshot', (tasks: any[]) => {
      this.queueSnapshotListeners.forEach((fn) => fn(tasks));
    });

    this.socket.on('sniffer:sniffer_feed', (item: SnifferFeedItem) => {
      this.snifferFeedListeners.forEach((fn) => fn(item));
    });

    this.socket.on('sniffer:feed_snapshot', (items: SnifferFeedItem[]) => {
      if (Array.isArray(items)) {
        items.forEach((item) => {
          this.snifferFeedListeners.forEach((fn) => fn(item));
        });
      }
    });

    this.socket.on('cinema:videos_updated', (data: any) => {
      this.cinemaUpdateListeners.forEach((fn) => fn(data));
    });

    this.socket.on('media_index:progress', (data: MediaIndexProgressEvent) => {
      this.mediaIndexProgressListeners.forEach((fn) => fn(data));
    });

    this.socket.on('chats:dialog_updated', (data: any) => {
      this.dialogUpdateListeners.forEach((fn) => fn(data));
    });

    const trackSeq = (data: any, fromReplay = false) => {
      if (data && typeof data.seq === 'number') {
        if (this.isReplaying && !fromReplay) {
          if (data.seq > this.replayHighLiveSeq) {
            this.replayHighLiveSeq = data.seq;
          }
        } else if (data.seq > this.lastAppliedSeq) {
          this.lastAppliedSeq = data.seq;
        }
      }
      if (data && data.account_id) {
        handleAccountSignal(data.account_id, false, 'event_account_swap');
      }
    };

    const dispatchSyncEvent = (name: string, data: any, fromReplay = false) => {
      if (data?.event_id) {
        const eid = String(data.event_id);
        if (this.seenEventIds.has(eid)) {
          trackSeq(data, fromReplay);
          return;
        }
        if (this.seenEventIds.size >= 4096) {
          let removed = 0;
          for (const oldId of this.seenEventIds) {
            this.seenEventIds.delete(oldId);
            removed += 1;
            if (removed >= 512) break;
          }
        }
        this.seenEventIds.add(eid);
      }
      trackSeq(data, fromReplay);
      if (name === 'chat:message_new') {
        this.chatMessageNewListeners.forEach((fn) => fn(data));
      } else if (name === 'chat:message_edited') {
        this.chatMessageEditedListeners.forEach((fn) => fn(data));
      } else if (name === 'chat:message_deleted') {
        this.chatMessageDeletedListeners.forEach((fn) => fn(data));
      } else if (name === 'chat:read_updated') {
        this.chatReadUpdatedListeners.forEach((fn) => fn(data));
      } else if (name === 'chats:dialog_delta') {
        this.dialogDeltaListeners.forEach((fn) => fn(data));
      } else if (name === 'cinema:videos_updated') {
        this.cinemaUpdateListeners.forEach((fn) => fn(data));
      }
    };

    this.socket.on('chat:message_new', (data: any) => dispatchSyncEvent('chat:message_new', data));
    this.socket.on('chat:message_edited', (data: any) => dispatchSyncEvent('chat:message_edited', data));
    this.socket.on('chat:message_deleted', (data: any) => dispatchSyncEvent('chat:message_deleted', data));
    this.socket.on('chat:read_updated', (data: any) => dispatchSyncEvent('chat:read_updated', data));
    this.socket.on('chats:dialog_delta', (data: any) => dispatchSyncEvent('chats:dialog_delta', data));

    this.socket.on('sync:recovery_started', (data: any) => {
      handleAccountSignal(data?.account_id, false, 'recovery_started');
      this.syncRecoveryStartedListeners.forEach((fn) => fn(data));
    });

    this.socket.on('sync:health_changed', (data: any) => {
      handleAccountSignal(data?.account_id, false, 'health_changed');
      this.syncHealthChangedListeners.forEach((fn) => fn(data));
    });

    this.socket.on('sync:recovery_completed', (data: any) => {
      handleAccountSignal(data?.account_id, false, 'recovery_completed');
      this.syncRecoveryListeners.forEach((fn) => fn(data));
    });

    this.socket.on('sync:replay_batch', (batch: any) => {
      handleAccountSignal(batch?.account_id, false, 'replay_batch');
      if (batch?.reconcile_required) {
        this.isReplaying = false;
        this.syncReconcileRequiredListeners.forEach((fn) => fn(batch));
        return;
      }
      const events = Array.isArray(batch?.events) ? batch.events : [];
      for (const ev of events) {
        if (ev?.event_name) {
          dispatchSyncEvent(String(ev.event_name), ev, true);
        }
      }
      const batchNextSeq =
        typeof batch?.next_seq === 'number'
          ? batch.next_seq
          : events.length > 0 && typeof events[events.length - 1]?.seq === 'number'
            ? Number(events[events.length - 1].seq)
            : this.replayCursor;
      this.replayCursor = Math.max(this.replayCursor, batchNextSeq);
      if (this.replayCursor > this.lastAppliedSeq) {
        this.lastAppliedSeq = this.replayCursor;
      }

      if (batch?.has_more && this.replayCursor > 0) {
        this.socket?.emit('sync_resume', {
          since_seq: this.replayCursor,
          account_id: this.activeAccountId,
        });
      } else {
        this.isReplaying = false;
        const settledSeq = Math.max(
          this.lastAppliedSeq,
          this.replayCursor,
          this.replayHighLiveSeq,
          typeof batch?.latest_seq === 'number' ? batch.latest_seq : 0
        );
        this.lastAppliedSeq = settledSeq;
        this.replayHighLiveSeq = 0;
      }
    });

    this.socket.on('media:continue_watching_updated', (data: any) => {
      this.continueWatchingListeners.forEach((fn) => fn(data));
    });

    this.socket.on('floodwait:status', (data: { active: boolean; seconds: number; message?: string }) => {
      this.floodWaitListeners.forEach((fn) => fn(data));
    });

    this.socket.on('network:status', (data: { online: boolean; reason?: string; ip?: string }) => {
      this.networkStatusListeners.forEach((fn) => fn(data));
    });

    this.socket.on('series_tracker:episode_detected', (data: SeriesEpisodeEvent) => {
      this.seriesEpisodeListeners.forEach((fn) => fn(data));
    });

    this.socket.on('series_tracker:episode_upgraded', (data: SeriesEpisodeEvent) => {
      this.seriesEpisodeListeners.forEach((fn) => fn(data));
    });

    this.socket.on('series_tracker:rules_updated', (data: any) => {
      this.seriesStateListeners.forEach((fn) => fn(data));
    });

    this.socket.on('series_tracker:scan_complete', (data: any) => {
      this.seriesStateListeners.forEach((fn) => fn(data));
    });
  }

  onConnectionChange(fn: Listener<boolean>): () => void {
    this.connectionListeners.add(fn);
    fn(this.isConnected);
    return () => this.connectionListeners.delete(fn);
  }

  onTelemetry(fn: Listener<TelemetryStats>): () => void {
    this.telemetryListeners.add(fn);
    return () => this.telemetryListeners.delete(fn);
  }

  onUploadProgress(fn: Listener<any>): () => void {
    this.uploadProgressListeners.add(fn);
    return () => this.uploadProgressListeners.delete(fn);
  }

  onQueueSnapshot(fn: Listener<any[]>): () => void {
    this.queueSnapshotListeners.add(fn);
    return () => this.queueSnapshotListeners.delete(fn);
  }

  onSnifferFeed(fn: Listener<SnifferFeedItem>): () => void {
    this.snifferFeedListeners.add(fn);
    return () => this.snifferFeedListeners.delete(fn);
  }

  onCinemaUpdate(fn: Listener<any>): () => void {
    this.cinemaUpdateListeners.add(fn);
    return () => this.cinemaUpdateListeners.delete(fn);
  }

  onDialogUpdate(fn: Listener<any>): () => void {
    this.dialogUpdateListeners.add(fn);
    return () => this.dialogUpdateListeners.delete(fn);
  }

  onDialogDelta(fn: Listener<any>): () => void {
    this.dialogDeltaListeners.add(fn);
    return () => this.dialogDeltaListeners.delete(fn);
  }

  onChatMessageNew(fn: Listener<any>): () => void {
    this.chatMessageNewListeners.add(fn);
    return () => this.chatMessageNewListeners.delete(fn);
  }

  onChatMessageEdited(fn: Listener<any>): () => void {
    this.chatMessageEditedListeners.add(fn);
    return () => this.chatMessageEditedListeners.delete(fn);
  }

  onChatMessageDeleted(fn: Listener<any>): () => void {
    this.chatMessageDeletedListeners.add(fn);
    return () => this.chatMessageDeletedListeners.delete(fn);
  }

  onChatReadUpdated(fn: Listener<any>): () => void {
    this.chatReadUpdatedListeners.add(fn);
    return () => this.chatReadUpdatedListeners.delete(fn);
  }

  onSyncRecovery(fn: Listener<any>): () => void {
    this.syncRecoveryListeners.add(fn);
    return () => this.syncRecoveryListeners.delete(fn);
  }

  onSyncRecoveryStarted(fn: Listener<any>): () => void {
    this.syncRecoveryStartedListeners.add(fn);
    return () => this.syncRecoveryStartedListeners.delete(fn);
  }

  onSyncHealthChanged(fn: Listener<any>): () => void {
    this.syncHealthChangedListeners.add(fn);
    return () => this.syncHealthChangedListeners.delete(fn);
  }

  onSyncReconcileRequired(fn: Listener<any>): () => void {
    this.syncReconcileRequiredListeners.add(fn);
    return () => this.syncReconcileRequiredListeners.delete(fn);
  }

  onSyncAccountChanged(fn: Listener<any>): () => void {
    this.syncAccountChangedListeners.add(fn);
    return () => this.syncAccountChangedListeners.delete(fn);
  }

  emitSyncResume(sinceSeq?: number) {
    if (!this.socket || !this.isConnected) return;
    const cursor = sinceSeq ?? this.lastAppliedSeq;
    this.isReplaying = true;
    this.replayCursor = cursor;
    this.replayHighLiveSeq = Math.max(this.replayHighLiveSeq, cursor);
    this.socket.emit('sync_resume', {
      since_seq: cursor,
      account_id: this.activeAccountId,
    });
  }

  onContinueWatchingUpdate(fn: Listener<any>): () => void {
    this.continueWatchingListeners.add(fn);
    return () => this.continueWatchingListeners.delete(fn);
  }

  onFloodWait(fn: Listener<{ active: boolean; seconds: number; message?: string }>): () => void {
    this.floodWaitListeners.add(fn);
    return () => this.floodWaitListeners.delete(fn);
  }

  onNetworkStatus(fn: Listener<{ online: boolean; reason?: string; ip?: string }>): () => void {
    this.networkStatusListeners.add(fn);
    return () => this.networkStatusListeners.delete(fn);
  }

  onSeriesEpisode(fn: Listener<SeriesEpisodeEvent>): () => void {
    this.seriesEpisodeListeners.add(fn);
    return () => this.seriesEpisodeListeners.delete(fn);
  }

  onSeriesTrackerUpdate(fn: Listener<any>): () => void {
    this.seriesStateListeners.add(fn);
    return () => this.seriesStateListeners.delete(fn);
  }

  onMediaIndexProgress(fn: Listener<MediaIndexProgressEvent>): () => void {
    this.mediaIndexProgressListeners.add(fn);
    return () => this.mediaIndexProgressListeners.delete(fn);
  }

  requestQueueSnapshot() {
    this.socket?.emit('queue_get');
  }

  refreshConnection() {
    this.reconnectWithToken(api.getStoredToken());
  }

  reconnectWithToken(token?: string) {
    if (this.socket) {
      try {
        this.socket.disconnect();
      } catch (err) {
        console.debug('Socket disconnect notice:', err);
      }
      this.socket = null;
      this.isConnected = false;
    }
    this.init(token);
  }
}

export const socketService = new SocketService();
