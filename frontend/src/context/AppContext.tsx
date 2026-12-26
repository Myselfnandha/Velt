import React, { createContext, useCallback, useMemo, useContext, useEffect, useRef, useState } from 'react';
import type { AuthStatus, ChatItem, TabType, TelemetryStats, ThemeType, UploadTask, V3UserProfile } from '@/types';
import type { ContextualErrorInfo } from '@/components/ErrorStateBanner';
import { api, ApiRequestError, toContextualError } from '@/services/api';
import { socketService } from '@/services/socket';

export interface ToastMessage {
  id: string;
  type: 'info' | 'success' | 'warning' | 'error';
  title?: string;
  message: string;
  count?: number;
}

export type DashboardSubTab = 'sniffer' | 'uploader' | 'history';

const DASHBOARD_SUB_TABS: readonly DashboardSubTab[] = ['sniffer', 'uploader', 'history'];
const ACTIVE_UPLOAD_STATUSES = new Set([
  'queued',
  'scheduled',
  'preparing',
  'streaming',
  'buffering',
  'splitting',
  'uploading',
  'retrying',
]);

interface AppContextValue {
  activeTab: TabType;
  setActiveTab: (tab: TabType) => void;
  dashboardSubTab: DashboardSubTab;
  setDashboardSubTab: (subTab: DashboardSubTab) => void;
  activeUploadsCount: number;
  failedUploadsCount: number;
  authStatus: AuthStatus | null;
  refreshAuth: () => Promise<void>;
  isAuthModalOpen: boolean;
  setAuthModalOpen: (open: boolean) => void;
  v3User: V3UserProfile | null;
  isLocalNoAuth: boolean;
  refreshV3User: () => Promise<void>;
  isMultiTenantModalOpen: boolean;
  setMultiTenantModalOpen: (open: boolean) => void;
  isAuthLoading: boolean;
  authError: ContextualErrorInfo | null;
  selectedChat: ChatItem;
  setSelectedChat: (chat: ChatItem) => void;
  telemetry?: TelemetryStats | null;
  isSocketConnected: boolean;
  isBackendConnected: boolean;
  setIsBackendConnected: (connected: boolean) => void;
  floodWait: { active: boolean; seconds: number; message?: string } | null;
  theme: ThemeType;
  setTheme: (theme: ThemeType) => void;
  toggleTheme: () => void;
  toasts: ToastMessage[];
  addToast: (toast: Omit<ToastMessage, 'id'>) => void;
  removeToast: (id: string) => void;
  uploadQueue: UploadTask[];
  setUploadQueue: React.Dispatch<React.SetStateAction<UploadTask[]>>;
}

const DEFAULT_CHAT: ChatItem = {
  id: 'me',
  name: 'Saved Messages (Personal Cloud)',
  type: 'saved_messages',
};

const UPLOAD_QUEUE_STORAGE_KEY = 'tg_upload_queue';

const loadPersistedUploadQueue = (): UploadTask[] => {
  try {
    const raw = localStorage.getItem(UPLOAD_QUEUE_STORAGE_KEY);
    if (!raw) return [];
    const parsed = JSON.parse(raw);
    if (!Array.isArray(parsed)) return [];
    return parsed
      .filter((t): t is UploadTask => Boolean(t && typeof t === 'object' && t.id && t.filename))
      .map((t) => {
        const wasLocalTransfer =
          // browser transfers die on reload, so mark them paused instead of stuck spinning
          !t.transferredToServer &&
          ['streaming', 'preparing', 'buffering', 'uploading', 'splitting', 'retrying'].includes(t.status);
        if (wasLocalTransfer) {
          return {
            ...t,
            status: 'paused' as const,
            isTransferring: false,
            speed: 0,
            eta: 0,
            statusReason: t.statusReason || 'Page reloaded before transfer to server completed — re-add file to resume.',
          };
        }
        return {
          ...t,
          isTransferring: false,
          speed: 0,
          eta: 0,
        };
      });
  } catch (err) {
    console.debug('Storage read unavailable for upload queue:', err);
    return [];
  }
};

const mergeServerTaskIntoUploadQueue = (
  prevQueue: UploadTask[],
  serverTasks: any[],
  isAuthoritativeList = false
): UploadTask[] => {
  if (!Array.isArray(serverTasks)) return prevQueue;
  const serverIds = new Set(
    serverTasks.map((st: any) => st?.task_id ?? st?.id).filter((id): id is string => Boolean(id))
  );

  const taskMap = new Map<string, UploadTask>();
  prevQueue.forEach((t) => {
    if (isAuthoritativeList && t.transferredToServer && ACTIVE_UPLOAD_STATUSES.has(t.status) && !serverIds.has(t.id)) {
      taskMap.set(t.id, {
        ...t,
        status: 'failed',
        isTransferring: false,
        speed: 0,
        eta: 0,
        error: t.error || 'Upload session expired or server restarted — remove or re-add file.',
      });
    } else {
      taskMap.set(t.id, t);
    }
  });

  if (serverTasks.length === 0) {
    return Array.from(taskMap.values());
  }

  serverTasks.forEach((st: any) => {
    const taskId = st?.task_id ?? st?.id;
    if (!taskId) return;
    const existing = taskMap.get(taskId);
    if (existing) {
      taskMap.set(existing.id, {
        ...existing,
        status: st.status ?? existing.status,
        progress: st.progress !== undefined ? st.progress : existing.progress,
        partProgress: st.part_progress !== undefined ? st.part_progress : existing.partProgress,
        uploadedBytes: st.uploaded_bytes ?? existing.uploadedBytes,
        fileSize: st.total_bytes ?? st.file_size ?? existing.fileSize,
        speed: st.speed ?? existing.speed,
        eta: st.eta ?? existing.eta,
        currentPart: st.current_part ?? existing.currentPart,
        totalParts: st.total_parts ?? existing.totalParts,
        error: st.error !== undefined ? st.error : existing.error,
        statusReason: st.status_reason ?? st.reason ?? existing.statusReason,
        transferredToServer: true,
        isTransferring: false,
      });
    } else {
      const filename = st.filename || st.display_filename || `Upload ${taskId}`;
      taskMap.set(taskId, {
        id: taskId,
        filename,
        customFilename: filename,
        fileSize: st.total_bytes ?? st.file_size ?? 0,
        chatId: st.chat_id ?? 'me',
        chatName: st.chat_name || `Chat ${st.chat_id ?? 'me'}`,
        status: st.status ?? 'queued',
        progress: st.progress ?? 0,
        partProgress: st.part_progress,
        uploadedBytes: st.uploaded_bytes ?? 0,
        speed: st.speed ?? 0,
        eta: st.eta ?? 0,
        currentPart: st.current_part ?? 1,
        totalParts: st.total_parts ?? 1,
        error: st.error ?? null,
        statusReason: st.status_reason ?? st.reason ?? null,
        transferredToServer: true,
        isTransferring: false,
        scheduled_at: st.scheduled_at ?? null,
      });
    }
  });
  return Array.from(taskMap.values());
};

const AppContext = createContext<AppContextValue | undefined>(undefined);

const VALID_URL_TABS = ['cinema', 'releases', 'dashboard', 'sniffer', 'uploader', 'history', 'settings'] as const;

function readTabFromUrl(): TabType | null {
  try {
    const params = new URLSearchParams(window.location.search);
    const paramTab = params.get('tab')?.trim().toLowerCase();
    if (paramTab && (VALID_URL_TABS as readonly string[]).includes(paramTab)) {
      return paramTab as TabType;
    }
    const hashTab = window.location.hash.replace(/^#/, '').trim().toLowerCase();
    if (hashTab && (VALID_URL_TABS as readonly string[]).includes(hashTab)) {
      return hashTab as TabType;
    }
  } catch {
  }
  return null;
}

export const AppProvider: React.FC<{ children: React.ReactNode }> = ({ children }) => {
  const [activeTab, setActiveTabState] = useState<TabType>(() => {
    const urlTab = readTabFromUrl();
    if (urlTab) {
      return urlTab === 'sniffer' || urlTab === 'uploader' || urlTab === 'history' ? 'dashboard' : urlTab;
    }
    try {
      const defaultSet = localStorage.getItem('tg_default_cinema_migrated');
      if (!defaultSet) {
        localStorage.setItem('tg_default_cinema_migrated', 'true');
        localStorage.setItem('tg_active_tab', 'cinema');
        return 'cinema';
      }
      const saved = localStorage.getItem('tg_active_tab') as TabType;
      if (saved && ['dashboard', 'uploader', 'sniffer', 'history'].includes(saved)) {
        return 'dashboard';
      }
      if (saved === 'cinema' || saved === 'releases' || saved === 'settings') {
        return saved;
      }
    } catch (err) {
      console.debug('Storage read unavailable for active tab:', err);
    }
    return 'cinema';
  });

  const [dashboardSubTab, setDashboardSubTabState] = useState<DashboardSubTab>(() => {
    const urlTab = readTabFromUrl();
    if (urlTab === 'sniffer' || urlTab === 'uploader' || urlTab === 'history') {
      return urlTab;
    }
    try {
      const savedSub = localStorage.getItem('tg_dashboard_sub_tab') as DashboardSubTab;
      if (savedSub && DASHBOARD_SUB_TABS.includes(savedSub)) {
        return savedSub;
      }
      const savedTab = localStorage.getItem('tg_active_tab') as TabType;
      if (savedTab === 'sniffer' || savedTab === 'uploader' || savedTab === 'history') {
        return savedTab;
      }
    } catch (err) {
      console.debug('Storage read unavailable for dashboard sub-tab:', err);
    }
    return 'sniffer';
  });

  useEffect(() => {
    const urlTab = readTabFromUrl();
    if (urlTab) {
      try {
        const nextUrl = new URL(window.location.href);
        nextUrl.searchParams.delete('tab');
        if (nextUrl.hash && (VALID_URL_TABS as readonly string[]).includes(nextUrl.hash.replace(/^#/, '').toLowerCase())) {
          nextUrl.hash = '';
        }
        window.history.replaceState({}, '', nextUrl.toString());
      } catch {
      }
    }
  }, []);

  const setActiveTab = useCallback((tab: TabType) => {
    const isSubTab = tab === 'sniffer' || tab === 'uploader' || tab === 'history';
    const nextMainTab: TabType = isSubTab ? 'dashboard' : tab;
    setActiveTabState(nextMainTab);
    if (isSubTab) {
      setDashboardSubTabState(tab);
    }
    try {
      localStorage.setItem('tg_active_tab', nextMainTab);
      if (isSubTab) {
        localStorage.setItem('tg_dashboard_sub_tab', tab);
      }
    } catch (err) {
      console.debug('Storage write unavailable for active tab:', err);
    }
  }, []);

  const setDashboardSubTab = useCallback((subTab: DashboardSubTab) => {
    setDashboardSubTabState(subTab);
    setActiveTabState('dashboard');
    try {
      localStorage.setItem('tg_dashboard_sub_tab', subTab);
      localStorage.setItem('tg_active_tab', 'dashboard');
    } catch (err) {
      console.debug('Storage write unavailable for dashboard sub-tab:', err);
    }
  }, []);

  const [authStatus, setAuthStatus] = useState<AuthStatus | null>(null);
  const [isAuthModalOpen, setAuthModalOpen] = useState(false);
  const [selectedChat, setSelectedChatState] = useState<ChatItem>(() => {
    try {
      const saved = localStorage.getItem('tg_selected_chat');
      if (saved) {
        const parsed = JSON.parse(saved);
        if (parsed && typeof parsed === 'object' && parsed.id) {
          return parsed;
        }
      }
    } catch (err) {
      console.debug('Storage read unavailable for selected chat:', err);
    }
    return DEFAULT_CHAT;
  });
  const [isSocketConnected, setIsSocketConnected] = useState(false);
  const [floodWait, setFloodWait] = useState<{ active: boolean; seconds: number; message?: string } | null>(null);
  const [toasts, setToasts] = useState<ToastMessage[]>([]);
  const [uploadQueue, setUploadQueue] = useState<UploadTask[]>(loadPersistedUploadQueue);
  const [theme, setThemeState] = useState<ThemeType>(() => {
    try {
      const saved = localStorage.getItem('tg_theme');
      if (saved === 'light' || saved === 'dark' || saved === 'cyber-emerald' || saved === 'crimson-neon') {
        return saved as ThemeType;
      }
    } catch (err) {
      console.debug('Storage read unavailable for theme:', err);
    }
    return 'cyber-emerald';
  });

  const toastHistoryRef = useRef<Map<string, { time: number; id: string; count: number; baseMessage: string; timer: ReturnType<typeof setTimeout> }>>(new Map());

  const setTheme = useCallback((nextTheme: ThemeType) => {
    setThemeState(nextTheme);
    try {
      localStorage.setItem('tg_theme', nextTheme);
    } catch (err) {
      console.debug('Storage write unavailable for theme:', err);
    }
  }, []);

  const removeToast = useCallback((id: string) => {
    setToasts((prev) => prev.filter((t) => t.id !== id));
    for (const [k, entry] of toastHistoryRef.current.entries()) {
      if (entry.id === id) {
        clearTimeout(entry.timer);
        toastHistoryRef.current.delete(k);
        break;
      }
    }
  }, []);

  const addToast = useCallback((toast: Omit<ToastMessage, 'id'>) => {
    const now = Date.now();
    const key = `${toast.type}:${toast.title || ''}:${toast.message}`;
    const existing = toastHistoryRef.current.get(key);

    if (existing && now - existing.time < 2500) {
      existing.count += 1;
      existing.time = now;
      clearTimeout(existing.timer);
      existing.timer = setTimeout(() => {
        removeToast(existing.id);
      }, 4500);
      setToasts((prev) =>
        prev.map((t) =>
          t.id === existing.id
            ? {
                ...t,
                count: existing.count,
                message: `${existing.baseMessage} (${existing.count}x)`,
              }
            : t
        )
      );
      return;
    }

    if (toastHistoryRef.current.size > 40) {
      for (const [k, v] of toastHistoryRef.current.entries()) {
        if (now - v.time > 10000) {
          clearTimeout(v.timer);
          toastHistoryRef.current.delete(k);
        }
      }
    }

    const id = Math.random().toString(36).substring(2, 9);
    const timer = setTimeout(() => {
      removeToast(id);
    }, 4500);
    toastHistoryRef.current.set(key, {
      time: now,
      id,
      count: 1,
      baseMessage: toast.message,
      timer,
    });

    setToasts((prev) => {
      const trimmed = prev.length >= 2 ? prev.slice(prev.length - 1) : prev;
      return [...trimmed, { ...toast, id, count: 1 }];
    });
  }, [removeToast]);

  useEffect(() => {
    const toastHistory = toastHistoryRef.current;
    return () => {
      for (const entry of toastHistory.values()) {
        clearTimeout(entry.timer);
      }
      toastHistory.clear();
    };
  }, []);

  const setSelectedChat = useCallback((chat: ChatItem) => {
    setSelectedChatState(chat);
    try {
      localStorage.setItem('tg_selected_chat', JSON.stringify(chat));
    } catch (err) {
      console.debug('Storage write unavailable for selected chat:', err);
    }
  }, []);

  const toggleTheme = useCallback(() => {
    setThemeState((prev) => {
      const nextTheme: ThemeType =
        prev === 'cyber-emerald'
          ? 'crimson-neon'
          : prev === 'crimson-neon'
          ? 'dark'
          : prev === 'dark'
          ? 'light'
          : 'cyber-emerald';
      try {
        localStorage.setItem('tg_theme', nextTheme);
      } catch (err) {
        console.debug('Storage write unavailable for theme:', err);
      }
      return nextTheme;
    });
  }, []);

  const prevThemeRef = useRef<ThemeType>(theme);

  useEffect(() => {
    const root = document.documentElement;
    const isSwitching = prevThemeRef.current !== theme;
    prevThemeRef.current = theme;
    let rafId = 0;

    if (isSwitching) {
      root.classList.add('theme-switching');
    }

    root.classList.remove('cyber-emerald', 'crimson-neon');
    if (theme === 'cyber-emerald') {
      root.classList.add('dark', 'cyber-emerald');
    } else if (theme === 'crimson-neon') {
      root.classList.add('dark', 'crimson-neon');
    } else if (theme === 'dark') {
      root.classList.add('dark');
    } else {
      root.classList.remove('dark');
    }

    if (isSwitching) {
      void root.offsetHeight;
      rafId = window.requestAnimationFrame(() => {
        root.classList.remove('theme-switching');
      });
    }

    return () => {
      if (rafId) {
        window.cancelAnimationFrame(rafId);
        root.classList.remove('theme-switching');
      }
    };
  }, [theme]);

  const [v3User, setV3User] = useState<V3UserProfile | null>(null);
  const [isLocalNoAuth, setIsLocalNoAuth] = useState(false);
  const [isMultiTenantModalOpen, setMultiTenantModalOpen] = useState(false);
  const [isAuthLoading, setIsAuthLoading] = useState(true);
  const [authError, setAuthError] = useState<ContextualErrorInfo | null>(null);
  const wasUnauthedRef = useRef(false);
  const [isBackendConnected, setIsBackendConnected] = useState<boolean>(true);

  const refreshAuth = useCallback(async () => {
    try {
      const status = await api.getAuthStatus();
      setAuthStatus(status);
      if (status?.authenticated && wasUnauthedRef.current) {
        wasUnauthedRef.current = false;
        socketService.refreshConnection();
      } else if (!status?.authenticated) {
        wasUnauthedRef.current = true;
      }
    } catch (e) {
      console.debug('Auth check failed:', e);
      wasUnauthedRef.current = true;
      setAuthStatus({ authenticated: false });
    }
  }, []);

  const refreshV3User = useCallback(async () => {
    setAuthError(null);
    try {
      const devStatus = await api.getDeviceAuthStatus();
      setV3User(null);
      if (devStatus.authenticated) {
        setIsLocalNoAuth(true);
        if (wasUnauthedRef.current) {
          wasUnauthedRef.current = false;
          socketService.refreshConnection();
        }
        await refreshAuth();
      } else {
        wasUnauthedRef.current = true;
        setIsLocalNoAuth(false);
        setAuthStatus({ authenticated: false });
      }
    } catch (outerErr) {
      setV3User(null);
      setIsLocalNoAuth(false);
      setAuthStatus({ authenticated: false });
      const isExpectedAuthMiss = outerErr instanceof ApiRequestError && (outerErr.status === 401 || outerErr.status === 403);
      if (!isExpectedAuthMiss) {
        setAuthError(
          toContextualError(
            outerErr,
            'Session Boot Check',
            'Unable to reach TPot.G backend during initialization.'
          )
        );
      }
    } finally {
      setIsAuthLoading(false);
    }
  }, [refreshAuth]);

  const addToastRef = useRef(addToast);
  const refreshV3UserRef = useRef(refreshV3User);
  const pendingProgressRef = useRef<Map<string, any>>(new Map());
  const progressFlushTimerRef = useRef<number | null>(null);
  const latestUploadQueueRef = useRef<UploadTask[]>(uploadQueue);
  const storageFlushTimerRef = useRef<number | null>(null);

  useEffect(() => {
    latestUploadQueueRef.current = uploadQueue;
  }, [uploadQueue]);

  useEffect(() => {
    addToastRef.current = addToast;
  }, [addToast]);
  useEffect(() => {
    refreshV3UserRef.current = refreshV3User;
  }, [refreshV3User]);

  useEffect(() => {
    const pendingProgress = pendingProgressRef.current;
    socketService.init();

    const unsubConn = socketService.onConnectionChange(setIsSocketConnected);
    const unsubFloodWait = socketService.onFloodWait((fw) => {
      setFloodWait(fw.active ? fw : null);
    });

    const unsubQueue = socketService.onQueueSnapshot((tasks) => {
      if (Array.isArray(tasks) && tasks.length > 0) {
        setUploadQueue((prevQueue) => mergeServerTaskIntoUploadQueue(prevQueue, tasks));
      }
    });

    const flushPendingProgress = () => {
      if (progressFlushTimerRef.current !== null) {
        window.clearTimeout(progressFlushTimerRef.current);
        progressFlushTimerRef.current = null;
      }
      if (pendingProgressRef.current.size === 0) return;
      const updates = new Map(pendingProgressRef.current);
      pendingProgress.clear();

      setUploadQueue((prevQueue) => {
        let changed = false;
        const nextQueue = prevQueue.map((t) => {
          const data = updates.get(t.id);
          if (!data) return t;
          changed = true;
          return {
            ...t,
            progress: data.progress ?? t.progress,
            partProgress: data.part_progress !== undefined ? data.part_progress : t.partProgress,
            uploadedBytes: data.uploaded_bytes ?? t.uploadedBytes,
            fileSize: data.total_bytes ?? data.file_size ?? t.fileSize,
            speed: data.speed ?? t.speed,
            eta: data.eta ?? t.eta,
            currentPart: data.current_part ?? t.currentPart,
            totalParts: data.total_parts ?? t.totalParts,
            status: data.status ?? t.status ?? 'uploading',
            error: data.error !== undefined ? data.error : t.error,
            statusReason: data.status_reason ?? data.reason ?? (data.status === 'completed' ? null : t.statusReason),
            transferredToServer: true,
          };
        });
        return changed ? nextQueue : prevQueue;
      });
    };

    const unsubProgress = socketService.onUploadProgress((data) => {
      const taskId = data?.task_id ?? data?.id;
      if (!data || !taskId) return;
      pendingProgressRef.current.set(taskId, data);

      const isTerminal =
        data.status === 'completed' ||
        data.status === 'failed' ||
        data.status === 'canceled' ||
        data.status === 'paused';

      if (isTerminal) {
        flushPendingProgress();
      } else if (progressFlushTimerRef.current === null) {
        progressFlushTimerRef.current = window.setTimeout(flushPendingProgress, 150);
      }
    });

    const unsubSeries = socketService.onSeriesEpisode((ev) => {
      addToastRef.current({
        type: ev.is_upgrade ? 'info' : 'success',
        title: ev.title || (ev.is_upgrade ? 'Episode Quality Upgraded' : 'New Episode Detected'),
        message: ev.message || `${ev.rule?.title || 'Show'} ${ev.detection?.episode_label || ''} ready`,
      });
    });

    let consecutiveProbeFailures = 0;
    const probeBackend = async () => {
      try {
        await api.getAuthStatus();
        consecutiveProbeFailures = 0;
        setIsBackendConnected(true);
      } catch {
        consecutiveProbeFailures += 1;
        if (consecutiveProbeFailures >= 3) {
          setIsBackendConnected(false);
        }
      }
    };

    void probeBackend();
    const probeTimer = window.setInterval(probeBackend, 5000);

    const initTimer = setTimeout(() => {
      void refreshV3UserRef.current();
    }, 0);

    return () => {
      clearTimeout(initTimer);
      if (progressFlushTimerRef.current !== null) {
        window.clearTimeout(progressFlushTimerRef.current);
        progressFlushTimerRef.current = null;
      }
      if (probeTimer) {
        window.clearInterval(probeTimer);
      }
      pendingProgress.clear();
      unsubConn();
      unsubFloodWait();
      unsubQueue();
      unsubProgress();
      unsubSeries();
    };
  }, []);

  const persistUploadQueueNow = useCallback((queue: UploadTask[]) => {
    try {
      const serializable = queue.map(({ file: _file, previewUrl: _previewUrl, isTransferring: _isTransferring, ...rest }) => rest);
      localStorage.setItem(UPLOAD_QUEUE_STORAGE_KEY, JSON.stringify(serializable));
    } catch (err) {
      console.debug('Storage write unavailable for upload queue:', err);
    }
  }, []);

  useEffect(() => {
    if (storageFlushTimerRef.current !== null) {
      return;
    }
    storageFlushTimerRef.current = window.setTimeout(() => {
      storageFlushTimerRef.current = null;
      persistUploadQueueNow(latestUploadQueueRef.current);
    }, 1000);
  }, [uploadQueue, persistUploadQueueNow]);

  useEffect(() => {
    const flushOnExit = () => {
      if (storageFlushTimerRef.current !== null) {
        window.clearTimeout(storageFlushTimerRef.current);
        storageFlushTimerRef.current = null;
      }
      persistUploadQueueNow(latestUploadQueueRef.current);
    };
    window.addEventListener('beforeunload', flushOnExit);
    window.addEventListener('pagehide', flushOnExit);
    return () => {
      window.removeEventListener('beforeunload', flushOnExit);
      window.removeEventListener('pagehide', flushOnExit);
      flushOnExit();
    };
  }, [persistUploadQueueNow]);

  useEffect(() => {
    if (!authStatus?.authenticated && !isLocalNoAuth) return;
    let cancelled = false;
    void api
      .getTasks()
      .then((serverTasks) => {
        if (!cancelled && Array.isArray(serverTasks)) {
          setUploadQueue((prev) => mergeServerTaskIntoUploadQueue(prev, serverTasks, true));
        }
      })
      .catch((err) => {
        console.debug('Queue reconciliation skipped:', err);
      });
    return () => {
      cancelled = true;
    };
  }, [authStatus?.authenticated, isLocalNoAuth, isSocketConnected]);

  const hasActiveServerUploads = useMemo(
    () => uploadQueue.some((t) => Boolean(t.transferredToServer) && ACTIVE_UPLOAD_STATUSES.has(t.status)),
    [uploadQueue]
  );

  useEffect(() => {
    if ((!authStatus?.authenticated && !isLocalNoAuth) || !hasActiveServerUploads) return;
    const timer = setInterval(() => {
      void api
        .getTasks()
        .then((serverTasks) => {
          if (Array.isArray(serverTasks)) {
            setUploadQueue((prev) => mergeServerTaskIntoUploadQueue(prev, serverTasks, true));
          }
        })
        .catch(() => {});
    }, 2500);
    return () => clearInterval(timer);
  }, [authStatus?.authenticated, isLocalNoAuth, hasActiveServerUploads]);

  const { activeUploadsCount, failedUploadsCount } = useMemo(() => {
    let active = 0;
    let failed = 0;
    for (const task of uploadQueue) {
      if (ACTIVE_UPLOAD_STATUSES.has(task.status)) {
        active += 1;
      } else if (task.status === 'failed') {
        failed += 1;
      }
    }
    return { activeUploadsCount: active, failedUploadsCount: failed };
  }, [uploadQueue]);

  const contextValue = useMemo<AppContextValue>(
    () => ({
      activeTab,
      setActiveTab,
      dashboardSubTab,
      setDashboardSubTab,
      activeUploadsCount,
      failedUploadsCount,
      authStatus,
      refreshAuth,
      isAuthModalOpen,
      setAuthModalOpen,
      v3User,
      isLocalNoAuth,
      refreshV3User,
      isMultiTenantModalOpen,
      setMultiTenantModalOpen,
      isAuthLoading,
      authError,
      telemetry: null,
      isSocketConnected,
      isBackendConnected,
      setIsBackendConnected,
      floodWait,
      theme,
      setTheme,
      toggleTheme,
      toasts,
      addToast,
      removeToast,
      uploadQueue,
      setUploadQueue,
      selectedChat,
      setSelectedChat,
    }),
    [
      activeTab,
      setActiveTab,
      dashboardSubTab,
      setDashboardSubTab,
      activeUploadsCount,
      failedUploadsCount,
      authStatus,
      refreshAuth,
      isAuthModalOpen,
      v3User,
      isLocalNoAuth,
      refreshV3User,
      isMultiTenantModalOpen,
      isAuthLoading,
      authError,
      selectedChat,
      setSelectedChat,
      isSocketConnected,
      isBackendConnected,
      setIsBackendConnected,
      floodWait,
      theme,
      setTheme,
      toggleTheme,
      toasts,
      addToast,
      removeToast,
      uploadQueue,
    ]
  );

  return (
    <AppContext.Provider value={contextValue}>
      {children}
    </AppContext.Provider>
  );
};

// oxlint-disable-next-line react/only-export-components
export const useApp = () => {
  const context = useContext(AppContext);
  if (!context) {
    throw new Error('useApp must be used within an AppProvider');
  }
  return context;
};
