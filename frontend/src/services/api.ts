import type { ContextualErrorInfo } from '@/components/ErrorStateBanner';
import type {
  AppSettingsResponse,
  AuthStatus,
  DeviceAuthStatus,
  SecondaryAuthStatus,
  QrStartResponse,
  QrStatusResponse,
  ChatItem,
  ChatMessagesResponse,
  ChatReconcileResponse,
  ForumTopicItem,
  HydrateMessagesResponse,
  CinemaVideo,
  ContinueWatchingItem,
  LibraryQueryParams,
  LibraryResponse,
  LibraryShowsResponse,
  LibraryStatus,
  ReleaseItem,
  ReleaseMediaType,
  ReleasesResponse,
  ReleaseWatchlistCreatePayload,
  ReleaseWindow,
  SnifferFeedItem,
  SystemNetworkInfo,
  TelemetryStats,
  UpdateSettingsResponse,
  UploadHistoryItem,
  WatchlistItem,
} from '@/types';

export class ApiRequestError extends Error {
  status: number;
  method: string;
  endpoint: string;
  detail: string;
  retryAfter?: number;
  timestamp: string;

  constructor(
    message: string,
    opts: { status: number; method: string; endpoint: string; detail?: string; retryAfter?: number }
  ) {
    super(message);
    this.name = 'ApiRequestError';
    this.status = opts.status;
    this.method = opts.method;
    this.endpoint = opts.endpoint;
    this.detail = opts.detail || message;
    this.retryAfter = opts.retryAfter;
    this.timestamp = new Date().toISOString();
  }
}

export function toContextualError(
  err: unknown,
  context: string,
  fallbackMessage = 'Unexpected error while contacting backend.'
): ContextualErrorInfo {
  if (err instanceof ApiRequestError) {
    return {
      title: err.status === 0 ? 'Network Unreachable' : `Request Failed (${err.status})`,
      message: err.detail || err.message || fallbackMessage,
      context,
      status: err.status || undefined,
      endpoint: `${err.method} ${err.endpoint}`,
      timestamp: err.timestamp,
    };
  }
  const anyErr = err as { message?: string; status?: number } | undefined;
  return {
    title: anyErr?.status ? `Request Failed (${anyErr.status})` : 'Operation Failed',
    message: anyErr?.message || fallbackMessage,
    context,
    status: anyErr?.status,
    timestamp: new Date().toISOString(),
  };
}

class ApiService {
  private authErrorListeners = new Set<() => void>();
  private tokenChangeListeners = new Set<(token: string) => void>();
  private accountResetListeners = new Set<(reason: string) => void>();

  constructor() {
    // drop old plaintext tokens left in storage by earlier builds
    this.scrubLegacyInsecureTokens();
  }

  public onAuthRequired(fn: () => void) {
    this.authErrorListeners.add(fn);
    return () => this.authErrorListeners.delete(fn);
  }

  public onTokenChange(fn: (token: string) => void) {
    this.tokenChangeListeners.add(fn);
    return () => this.tokenChangeListeners.delete(fn);
  }

  public onAccountReset(fn: (reason: string) => void) {
    this.accountResetListeners.add(fn);
    return () => this.accountResetListeners.delete(fn);
  }

  private notifyAccountReset(reason: string) {
    this.accountResetListeners.forEach((fn) => fn(reason));
  }

  private scrubLegacyInsecureTokens() {
    try {
      const legacyLocal = localStorage.getItem('tg_api_auth_token');
      if (legacyLocal) {
        if (!sessionStorage.getItem('tg_api_auth_token')) {
          sessionStorage.setItem('tg_api_auth_token', legacyLocal.trim());
        }
        localStorage.removeItem('tg_api_auth_token');
      }
      if (typeof document !== 'undefined' && /(?:^|;\s*)tg_device_token=/.test(document.cookie)) {
        document.cookie = 'tg_device_token=; path=/; max-age=0; SameSite=Lax';
      }
    } catch (err) {
      console.debug('Legacy token scrub unavailable:', err);
    }
  }

  public getStoredToken(): string {
    try {
      const session = sessionStorage.getItem('tg_api_auth_token');
      if (session) return session.trim();
    } catch (err) {
      console.debug('SessionStorage read unavailable:', err);
    }
    return '';
  }

  public setStoredToken(token: string) {
    const clean = token.trim();
    const prev = this.getStoredToken();
    try {
      localStorage.removeItem('tg_api_auth_token');
      if (typeof document !== 'undefined') {
        document.cookie = 'tg_device_token=; path=/; max-age=0; SameSite=Lax';
      }
      if (clean) {
        sessionStorage.setItem('tg_api_auth_token', clean);
      } else {
        sessionStorage.removeItem('tg_api_auth_token');
      }
    } catch (err) {
      console.debug('SessionStorage write unavailable:', err);
    }
    if (clean !== prev) {
      this.tokenChangeListeners.forEach((fn) => fn(clean));
    }
  }

  private async request<T>(endpoint: string, options: RequestInit = {}): Promise<T> {
    const token = this.getStoredToken();
    const authHeaders: Record<string, string> = {};
    if (token) {
      authHeaders['Authorization'] = `Bearer ${token}`;
      authHeaders['X-API-Key'] = token;
    }

    const method = (options.method || 'GET').toUpperCase();
    let res: Response;
    try {
      res = await fetch(endpoint, {
        ...options,
        credentials: 'include',
        headers: {
          'Accept': 'application/json',
          ...authHeaders,
          ...(options.headers || {}),
        },
      });
    } catch (networkErr: any) {
      if (networkErr?.name === 'AbortError') {
        throw networkErr;
      }
      throw new ApiRequestError(
        networkErr?.message || `Network failure connecting to ${endpoint}`,
        { status: 0, method, endpoint, detail: networkErr?.message || 'Unable to reach backend server.' }
      );
    }

    if (res.status === 401 && !endpoint.includes('/api/auth/device/') && !endpoint.startsWith('/api/v3/')) {
      this.authErrorListeners.forEach((fn) => fn());
    }

    if (!res.ok) {
      let errorMsg = `HTTP Error ${res.status}`;
      const rawRetry = res.headers?.get?.('Retry-After');
      let retryAfter = rawRetry ? Number(rawRetry) : undefined;
      if (retryAfter !== undefined && (!Number.isFinite(retryAfter) || retryAfter <= 0)) {
        retryAfter = undefined;
      }
      try {
        const errorData = await res.json();
        if (typeof errorData.retry_after === 'number' && errorData.retry_after > 0) {
          retryAfter = errorData.retry_after;
        }
        if (Array.isArray(errorData.detail)) {
          errorMsg = errorData.detail
            .map((d: any) => {
              const field = d.loc ? d.loc[d.loc.length - 1] : '';
              return field ? `${field}: ${d.msg}` : d.msg;
            })
            .join('; ');
        } else if (typeof errorData.detail === 'string') {
          errorMsg = errorData.detail;
        } else if (errorData.message) {
          errorMsg = errorData.message;
        }
      } catch {
      }
      throw new ApiRequestError(errorMsg, {
        status: res.status,
        method,
        endpoint,
        detail: errorMsg,
        retryAfter,
      });
    }

    return res.json() as Promise<T>;
  }

  async getDeviceAuthStatus(): Promise<DeviceAuthStatus> {
    return this.request<DeviceAuthStatus>('/api/auth/device/status');
  }

  async deviceLogin(token: string): Promise<{ success: boolean; message: string; token?: string }> {
    const res = await this.request<{ success: boolean; message: string; token?: string }>('/api/auth/device/login', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ token }),
    });
    if (res.success && token) {
      this.setStoredToken(token);
    }
    return res;
  }

  async deviceLogout(): Promise<{ success: boolean; message: string }> {
    this.setStoredToken('');
    return this.request('/api/auth/device/logout', { method: 'POST' });
  }

  async createLanPairCode(): Promise<{ code: string; expires_in: number }> {
    return this.request('/api/auth/lan/pair-code', { method: 'POST' });
  }

  async pairLanDevice(code: string): Promise<{ success: boolean; message: string }> {
    return this.request('/api/auth/lan/pair', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ code: code.trim() }),
    });
  }

  async listLanDevices(): Promise<{
    devices: Array<{ device_id: string; label: string; ip: string; created_at: number; expires_at: number; revoked: boolean }>;
  }> {
    return this.request('/api/auth/lan/devices');
  }

  async revokeLanDevice(deviceId: string): Promise<{ success: boolean; device_id: string }> {
    return this.request(`/api/auth/lan/devices/${encodeURIComponent(deviceId)}/revoke`, {
      method: 'POST',
    });
  }

  async getSettings(): Promise<AppSettingsResponse> {
    return this.request<AppSettingsResponse>('/api/settings');
  }

  async updateSettings(settings: Record<string, string | number | boolean>): Promise<UpdateSettingsResponse> {
    return this.request<UpdateSettingsResponse>('/api/settings', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ settings }),
    });
  }

  async getAuthStatus(): Promise<AuthStatus> {
    return this.request<AuthStatus>('/api/auth/status');
  }

  async sendCode(phone: string): Promise<{ phone_code_hash: string; message?: string }> {
    return this.request('/api/auth/send-code', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ phone }),
    });
  }

  async signIn(phone: string, code: string, phone_code_hash: string): Promise<AuthStatus> {
    return this.request('/api/auth/sign-in', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ phone, code, phone_code_hash }),
    });
  }

  async verify2FA(password: string): Promise<AuthStatus> {
    return this.request('/api/auth/2fa', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ password }),
    });
  }

  async startQrLogin(): Promise<QrStartResponse> {
    return this.request<QrStartResponse>('/api/auth/qr/start', { method: 'POST' });
  }

  async getQrStatus(): Promise<QrStatusResponse> {
    return this.request<QrStatusResponse>('/api/auth/qr/status');
  }

  async cancelQrLogin(): Promise<{ status: string }> {
    return this.request('/api/auth/qr/cancel', { method: 'POST' });
  }

  async logout(): Promise<{ success: boolean }> {
    this.notifyAccountReset('logout');
    return this.request('/api/auth/logout', { method: 'POST' });
  }

  async startSecondaryQrLogin(): Promise<QrStartResponse> {
    return this.request<QrStartResponse>('/api/auth/secondary/qr/start', { method: 'POST' });
  }

  async getSecondaryQrStatus(): Promise<QrStatusResponse> {
    return this.request<QrStatusResponse>('/api/auth/secondary/qr/status');
  }

  async getSecondaryAuthStatus(): Promise<SecondaryAuthStatus> {
    return this.request<SecondaryAuthStatus>('/api/auth/secondary/status');
  }

  async sendSecondaryCode(phone: string): Promise<{ phone_code_hash: string; message?: string }> {
    return this.request('/api/auth/secondary/send-code', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ phone }),
    });
  }

  async signInSecondary(phone: string, code: string, phone_code_hash: string): Promise<any> {
    return this.request('/api/auth/secondary/sign-in', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ phone, code, phone_code_hash }),
    });
  }

  async verifySecondary2FA(password: string): Promise<any> {
    return this.request('/api/auth/secondary/2fa', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ password }),
    });
  }

  async importSecondarySessionString(sessionString: string): Promise<any> {
    return this.request('/api/auth/secondary/session-string', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ session_string: sessionString }),
    });
  }

  async logoutSecondary(): Promise<{ status: string }> {
    return this.request('/api/auth/secondary/logout', { method: 'POST' });
  }

  async toggleSecondaryTurbo(enabled: boolean): Promise<{ enabled: boolean }> {
    return this.request('/api/auth/secondary/toggle', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ enabled }),
    });
  }

  async getTurboAccounts(): Promise<{ accounts: import('@/types').TurboLinkedAccount[]; turbo_accounts: import('@/types').TurboLinkedAccount[]; max_accounts: number }> {
    return this.request('/api/auth/turbo/accounts');
  }

  async startAddTurboQrLogin(): Promise<QrStartResponse & { slot?: number }> {
    return this.request('/api/auth/turbo/accounts/add/qr/start', { method: 'POST' });
  }

  async getAddTurboQrStatus(): Promise<QrStatusResponse & { slot?: number; duplicate_account?: boolean }> {
    return this.request('/api/auth/turbo/accounts/add/qr/status');
  }

  async cancelAddTurboAuth(): Promise<{ status: string }> {
    return this.request('/api/auth/turbo/accounts/add/cancel', { method: 'POST' });
  }

  async sendAddTurboCode(phone: string): Promise<{ slot?: number; phone_code_hash: string; message?: string }> {
    return this.request('/api/auth/turbo/accounts/add/send-code', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ phone }),
    });
  }

  async signInAddTurbo(phone: string, code: string, phone_code_hash: string): Promise<any> {
    return this.request('/api/auth/turbo/accounts/add/sign-in', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ phone, code, phone_code_hash }),
    });
  }

  async verifyAddTurbo2FA(password: string): Promise<any> {
    return this.request('/api/auth/turbo/accounts/add/2fa', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ password }),
    });
  }

  async importAddTurboSessionString(sessionString: string): Promise<any> {
    return this.request('/api/auth/turbo/accounts/add/session-string', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ session_string: sessionString }),
    });
  }

  async logoutTurboSlot(slot: number): Promise<{ status: string; slot: number }> {
    return this.request(`/api/auth/turbo/accounts/${slot}/logout`, { method: 'POST' });
  }

  async getChats(forceRefresh = false): Promise<ChatItem[]> {
    return this.request<ChatItem[]>(`/api/chats${forceRefresh ? '?force_refresh=true' : ''}`);
  }

  async getChatTopics(chatId: string | number): Promise<ForumTopicItem[]> {
    const res = await this.request<ForumTopicItem[] | { topics?: ForumTopicItem[] }>(
      `/api/chats/${encodeURIComponent(chatId)}/topics`
    );
    if (Array.isArray(res)) return res;
    if (res && Array.isArray(res.topics)) return res.topics;
    return [];
  }

  async getChatMessages(
    chatId: string | number,
    limit = 35,
    offsetId = 0,
    search?: string,
    mediaFilter?: string,
    syncOptions?: {
      minId?: number;
      maxId?: number;
      direction?: 'backward' | 'forward';
      fetchAll?: boolean;
      reconcileRecent?: number;
    },
    topicId?: number | null
  ): Promise<ChatMessagesResponse> {
    const params = new URLSearchParams({
      limit: String(limit),
      offset_id: String(offsetId),
    });
    if (search && search.trim()) params.set('search', search.trim());
    if (mediaFilter && mediaFilter.trim()) params.set('media_filter', mediaFilter.trim());
    if (syncOptions?.minId && syncOptions.minId > 0) params.set('min_id', String(syncOptions.minId));
    if (syncOptions?.maxId && syncOptions.maxId > 0) params.set('max_id', String(syncOptions.maxId));
    if (syncOptions?.direction) params.set('direction', syncOptions.direction);
    if (syncOptions?.fetchAll) params.set('fetch_all', 'true');
    if (syncOptions?.reconcileRecent && syncOptions.reconcileRecent > 0) {
      params.set('reconcile_recent', String(syncOptions.reconcileRecent));
    }
    if (typeof topicId === 'number' && topicId > 0) {
      params.set('topic_id', String(topicId));
    }
    return this.request<ChatMessagesResponse>(
      `/api/chats/${encodeURIComponent(chatId)}/messages?${params.toString()}`
    );
  }

  async reconcileChat(
    chatId: string | number,
    payload: {
      min_id?: number;
      max_id?: number;
      known_ids?: number[];
      window_size?: number;
      limit?: number;
      fetch_all?: boolean;
    }
  ): Promise<ChatReconcileResponse> {
    return this.request<ChatReconcileResponse>(
      `/api/chats/${encodeURIComponent(chatId)}/reconcile`,
      {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify(payload),
      }
    );
  }

  async hydrateChatMessages(
    chatId: string | number,
    messageIds: number[],
    options?: { accountId?: string; signal?: AbortSignal }
  ): Promise<HydrateMessagesResponse> {
    const acctQuery =
      options?.accountId && options.accountId !== 'default'
        ? `?account_id=${encodeURIComponent(options.accountId)}`
        : '';
    return this.request<HydrateMessagesResponse>(
      `/api/chats/${encodeURIComponent(chatId)}/messages/hydrate${acctQuery}`,
      {
        method: 'POST',
        signal: options?.signal,
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ message_ids: messageIds }),
      }
    );
  }

  async getSyncReplay(sinceSeq: number, accountId = 'default'): Promise<{
    version: number;
    reconcile_required: boolean;
    reason?: string;
    latest_seq: number;
    has_more?: boolean;
    events: any[];
  }> {
    return this.request(
      `/api/sync/replay?since_seq=${encodeURIComponent(String(sinceSeq))}&account_id=${encodeURIComponent(accountId)}`
    );
  }

  async sendChatMessage(
    chatId: string | number,
    text: string,
    options?: { replyToMsgId?: number; silent?: boolean; clientNonce?: string }
  ): Promise<{
    success: boolean;
    message_id?: number;
    canonical_peer_id?: string;
    account_id?: string;
    client_nonce?: string;
    message?: import('@/types').ChatMessage | null;
  }> {
    const body: Record<string, any> = { text };
    if (options?.replyToMsgId) body.reply_to_msg_id = options.replyToMsgId;
    if (options?.silent) body.silent = true;
    if (options?.clientNonce) body.client_nonce = options.clientNonce;
    return this.request(`/api/chats/${encodeURIComponent(chatId)}/send`, {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify(body),
    });
  }

  sendChatFileWithProgress(
    chatId: string | number,
    file: File,
    options: {
      caption?: string;
      replyToMsgId?: number;
      asDocument?: boolean;
      asVoice?: boolean;
      silent?: boolean;
      onProgress?: (pct: number) => void;
    } = {}
  ): Promise<{ success: boolean; message_id?: number; message?: import('@/types').ChatMessage }> {
    return new Promise((resolve, reject) => {
      const formData = new FormData();
      formData.append('file', file);
      if (options.caption) formData.append('caption', options.caption);
      if (options.replyToMsgId) formData.append('reply_to_msg_id', String(options.replyToMsgId));
      formData.append('as_document', String(Boolean(options.asDocument)));
      formData.append('as_voice', String(Boolean(options.asVoice)));
      formData.append('silent', String(Boolean(options.silent)));

      const xhr = new XMLHttpRequest();
      xhr.open('POST', `/api/chats/${encodeURIComponent(chatId)}/send_file`, true);
      xhr.withCredentials = true;
      const token = this.getStoredToken();
      if (token) {
        xhr.setRequestHeader('Authorization', `Bearer ${token}`);
      }
      xhr.upload.onprogress = (ev) => {
        if (ev.lengthComputable && options.onProgress) {
          options.onProgress(Math.min(99, Math.round((ev.loaded / ev.total) * 100)));
        }
      };
      xhr.onload = () => {
        try {
          const data = JSON.parse(xhr.responseText || '{}');
          if (xhr.status >= 200 && xhr.status < 300) {
            options.onProgress?.(100);
            resolve(data);
          } else {
            reject(new Error(data?.detail || `Upload failed (${xhr.status})`));
          }
        } catch {
          reject(new Error(`Upload failed (${xhr.status})`));
        }
      };
      xhr.onerror = () => reject(new Error('Network error while uploading file to chat.'));
      xhr.send(formData);
    });
  }

  async editChatMessage(chatId: string | number, messageId: number, text: string): Promise<{ success: boolean }> {
    return this.request(`/api/chats/${encodeURIComponent(chatId)}/messages/${messageId}`, {
      method: 'PATCH',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ text }),
    });
  }

  async deleteChatMessage(chatId: string | number, messageId: number, revoke = true): Promise<{ success: boolean }> {
    return this.request(`/api/chats/${encodeURIComponent(chatId)}/messages/${messageId}?revoke=${revoke}`, {
      method: 'DELETE',
    });
  }

  async forwardChatMessage(
    chatId: string | number,
    messageId: number,
    targetChatId: string | number,
    dropAuthor = false
  ): Promise<{ success: boolean }> {
    return this.request(`/api/chats/${encodeURIComponent(chatId)}/messages/${messageId}/forward`, {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ target_chat_id: targetChatId, drop_author: dropAuthor }),
    });
  }

  async reactChatMessage(chatId: string | number, messageId: number, emoji: string | null): Promise<{ success: boolean }> {
    return this.request(`/api/chats/${encodeURIComponent(chatId)}/messages/${messageId}/react`, {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ emoji }),
    });
  }

  async pinChatMessage(chatId: string | number, messageId: number, unpin = false): Promise<{ success: boolean }> {
    return this.request(`/api/chats/${encodeURIComponent(chatId)}/messages/${messageId}/pin`, {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ unpin, notify: false }),
    });
  }

  async clickChatButton(
    chatId: string | number,
    messageId: number,
    row: number,
    col: number
  ): Promise<{ success: boolean; message?: string | null; updated_message?: import('@/types').ChatMessage | null }> {
    return this.request(`/api/chats/${encodeURIComponent(chatId)}/messages/${messageId}/button`, {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ row, col }),
    });
  }

  async voteChatPoll(chatId: string | number, messageId: number, options: string[]): Promise<{ success: boolean; message?: import('@/types').ChatMessage }> {
    return this.request(`/api/chats/${encodeURIComponent(chatId)}/messages/${messageId}/vote`, {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ options }),
    });
  }

  async markChatRead(chatId: string | number, maxId = 0): Promise<{ success: boolean }> {
    return this.request(`/api/chats/${encodeURIComponent(chatId)}/read`, {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ max_id: maxId }),
    });
  }

  async getChatInfo(chatId: string | number): Promise<import('@/types').ChatInfo> {
    return this.request(`/api/chats/${encodeURIComponent(chatId)}/info`);
  }

  async getChatMessageContext(
    chatId: string | number,
    messageId: number,
    limit = 35
  ): Promise<{
    success: boolean;
    chat_id: string;
    canonical_peer_id: string;
    account_id: string;
    target_message_id: number;
    messages: import('@/types').ChatMessage[];
  }> {
    return this.request(
      `/api/chats/${encodeURIComponent(chatId)}/messages/${messageId}/context?limit=${encodeURIComponent(String(limit))}`
    );
  }

  async sendChatTyping(chatId: string | number): Promise<{ success: boolean }> {
    return this.request(`/api/chats/${encodeURIComponent(chatId)}/typing`, { method: 'POST' });
  }

  async resolveChat(query: string, join = false): Promise<{ success: boolean; chat: ChatItem; message_id?: number | null }> {
    return this.request('/api/chats/resolve', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ query, join }),
    });
  }

  async joinChat(chatId: string | number): Promise<{ success: boolean }> {
    return this.request(`/api/chats/${encodeURIComponent(chatId)}/join`, { method: 'POST' });
  }

  async leaveChat(chatId: string | number): Promise<{ success: boolean }> {
    return this.request(`/api/chats/${encodeURIComponent(chatId)}/leave`, { method: 'POST' });
  }

  async uploadFileDirect(formData: FormData): Promise<any> {
    return this.request('/api/upload', {
      method: 'POST',
      body: formData,
    });
  }

  async completeChunkUpload(payload: {
    upload_id: string;
    filename: string;
    total_size: number;
    chat_id: string | number;
    chat_name?: string;
    caption?: string;
    send_as?: string;
    silent?: boolean;
    auto_split?: boolean;
  }): Promise<any> {
    return this.request('/api/upload/chunk/complete', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify(payload),
    });
  }

  async getChunkUploadStatus(
    uploadId: string,
    filename: string,
    chunkSize: number = 10 * 1024 * 1024
  ): Promise<{
    exists: boolean;
    received_bytes: number;
    next_chunk_index: number;
    total_chunks_received: number;
  }> {
    return this.request(
      `/api/upload/chunk/status?upload_id=${encodeURIComponent(uploadId)}&filename=${encodeURIComponent(filename)}&chunk_size=${chunkSize}`
    );
  }

  async updatePlaybackProgress(
    payload: {
      chat_id: string | number;
      message_id: number;
      filename: string;
      position_seconds: number;
      duration_seconds: number;
      file_size?: number;
      thumbnail_url?: string;
      last_chunk_index?: number;
      last_byte_offset?: number;
    },
    keepalive: boolean = false,
    opts?: { signal?: AbortSignal }
  ): Promise<any> {
    return this.request('/api/media/playback_progress', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify(payload),
      keepalive,
      signal: opts?.signal,
    });
  }

  async getTasks(): Promise<any[]> {
    return this.request<any[]>('/api/tasks');
  }

  async pauseTask(taskId: string): Promise<any> {
    return this.request(`/api/tasks/${encodeURIComponent(taskId)}/pause`, { method: 'POST' });
  }

  async resumeTask(taskId: string): Promise<any> {
    return this.request(`/api/tasks/${encodeURIComponent(taskId)}/resume`, { method: 'POST' });
  }

  async retryTask(taskId: string): Promise<any> {
    return this.request(`/api/tasks/${encodeURIComponent(taskId)}/retry`, { method: 'POST' });
  }

  async cancelTask(taskId: string): Promise<any> {
    return this.request(`/api/tasks/${encodeURIComponent(taskId)}/cancel`, { method: 'POST' });
  }

  async deleteTask(taskId: string): Promise<any> {
    return this.request(`/api/tasks/${encodeURIComponent(taskId)}`, { method: 'DELETE' });
  }

  async pauseAllUploads(): Promise<any> {
    return this.request('/api/upload/batch/pause', { method: 'POST' });
  }

  async resumeAllUploads(): Promise<any> {
    return this.request('/api/upload/batch/resume', { method: 'POST' });
  }

  async cancelAllUploads(): Promise<any> {
    return this.request('/api/upload/batch/cancel', { method: 'POST' });
  }

  async clearCompletedUploads(): Promise<any> {
    return this.request('/api/upload/batch/clear', { method: 'POST' });
  }

  async retryFailedUploads(): Promise<any> {
    return this.request('/api/upload/batch/retry_failed', { method: 'POST' });
  }

  async setConcurrency(maxConcurrent: number): Promise<any> {
    return this.request('/api/settings/concurrency', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ max_concurrent: maxConcurrent }),
    });
  }

  async setSpeedLimit(limitMbS: number): Promise<any> {
    return this.request('/api/settings/speed_limit', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ limit_mb_s: limitMbS }),
    });
  }

  async getHistory(): Promise<UploadHistoryItem[]> {
    return this.request<UploadHistoryItem[]>('/api/history');
  }

  async clearHistory(): Promise<{ deleted: number }> {
    return this.request<{ deleted: number }>('/api/history/clear', { method: 'DELETE' });
  }

  async getSnifferStatus(): Promise<{
    active: boolean;
    active_channels: string[];
    detected_managers: Record<string, string>;
  }> {
    return this.request('/api/sniffer/status');
  }

  async getSnifferFeed(): Promise<SnifferFeedItem[]> {
    return this.request<SnifferFeedItem[]>('/api/sniffer/feed');
  }

  async clearSnifferFeed(): Promise<{ success: boolean }> {
    return this.request<{ success: boolean }>('/api/sniffer/feed/clear', { method: 'POST' });
  }

  async addWatchedChannel(channel: string): Promise<{ success: boolean }> {
    return this.request('/api/sniffer/channels/add', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ channel }),
    });
  }

  async removeWatchedChannel(channel: string): Promise<{ success: boolean }> {
    return this.request('/api/sniffer/channels/remove', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ channel }),
    });
  }

  async scanSnifferChats(channel?: string, limit = 25): Promise<{
    success: boolean;
    scanned_channels: number;
    processed: number;
    errors?: string[];
  }> {
    return this.request('/api/sniffer/scan', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ channel: channel || null, limit }),
    });
  }

  async triggerFdmDownload(downloadUrl: string): Promise<any> {
    return this.request('/api/proxy/trigger', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ url: downloadUrl, manager: 'fdm' }),
    });
  }

  async triggerFdm(chatId: string | number, messageId: number, filename?: string): Promise<{ success: boolean; manager?: string; url?: string }> {
    const encName = filename ? `/${encodeURIComponent(filename)}` : '';
    const dlUrl = `/dl/${encodeURIComponent(String(chatId))}/${messageId}${encName}`;
    return this.request('/api/proxy/trigger', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({
        chat_id: chatId,
        message_id: messageId,
        url: dlUrl,
        manager: 'fdm',
      }),
    });
  }

  private normalizeCinemaVideos(rawVideos: any[], useLibraryThumb = false): CinemaVideo[] {
    return (rawVideos || []).map((v) => {
      const sizeVal = Number(v.size ?? v.file_size ?? 0);
      const widthVal = Number(v.width ?? 0);
      const heightVal = Number(v.height ?? 0);
      let resStr = v.resolution;
      if (!resStr && heightVal > 0) {
        if (heightVal >= 2160 || widthVal >= 3840) resStr = '4K';
        else if (heightVal >= 1080 || widthVal >= 1920) resStr = '1080p';
        else if (heightVal >= 720 || widthVal >= 1280) resStr = '720p';
        else if (heightVal >= 480) resStr = '480p';
        else resStr = `${heightVal}p`;
      }
      const thumbUrl =
        useLibraryThumb && v.chat_id !== undefined && v.message_id !== undefined
          ? (v.thumb_url || `/api/library/thumb/${encodeURIComponent(String(v.chat_id))}/${v.message_id}`)
          : v.thumb_url;
      return {
        ...v,
        size: sizeVal,
        file_size: sizeVal,
        resolution: resStr,
        thumb_url: thumbUrl,
      } as CinemaVideo;
    });
  }

  async getCinemaVideos(chatId: string | number, forceRefresh = false): Promise<{ videos: CinemaVideo[] }> {
    const url = `/api/media/videos/${encodeURIComponent(String(chatId))}${forceRefresh ? '?force_refresh=true&limit=250' : '?limit=250'}`;
    const res = await this.request<{ videos: any[] }>(url);
    return { ...res, videos: this.normalizeCinemaVideos(res.videos || []) };
  }

  async getLibrary(params: LibraryQueryParams = {}): Promise<LibraryResponse> {
    const qs = new URLSearchParams();
    if (params.scope) qs.set('scope', params.scope);
    if (params.chat_id !== undefined && params.chat_id !== null && String(params.chat_id) !== '') {
      qs.set('chat_id', String(params.chat_id));
    }
    if (params.category) qs.set('category', params.category);
    if (params.q) qs.set('q', params.q);
    if (params.sort) qs.set('sort', params.sort);
    if (params.limit !== undefined) qs.set('limit', String(params.limit));
    if (params.offset !== undefined) qs.set('offset', String(params.offset));
    const query = qs.toString();
    const res = await this.request<LibraryResponse>(`/api/library${query ? `?${query}` : ''}`);
    return {
      ...res,
      videos: this.normalizeCinemaVideos(res.videos || [], true),
    };
  }

  async getLibraryShows(params: {
    scope?: 'all' | 'chat';
    chat_id?: string | number;
    q?: string;
    sort?: string;
    limit?: number;
    offset?: number;
  } = {}): Promise<LibraryShowsResponse> {
    const qs = new URLSearchParams();
    if (params.scope) qs.set('scope', params.scope);
    if (params.chat_id !== undefined && params.chat_id !== null && String(params.chat_id) !== '') {
      qs.set('chat_id', String(params.chat_id));
    }
    if (params.q) qs.set('q', params.q);
    if (params.sort) qs.set('sort', params.sort);
    if (params.limit !== undefined) qs.set('limit', String(params.limit));
    if (params.offset !== undefined) qs.set('offset', String(params.offset));
    const query = qs.toString();
    return this.request<LibraryShowsResponse>(`/api/library/shows${query ? `?${query}` : ''}`);
  }

  async getLibraryShowEpisodes(
    showKey: string,
    params: { scope?: 'all' | 'chat'; chat_id?: string | number } = {}
  ): Promise<LibraryResponse> {
    const qs = new URLSearchParams();
    if (params.scope) qs.set('scope', params.scope);
    if (params.chat_id !== undefined && params.chat_id !== null && String(params.chat_id) !== '') {
      qs.set('chat_id', String(params.chat_id));
    }
    const query = qs.toString();
    const res = await this.request<LibraryResponse>(
      `/api/library/shows/${encodeURIComponent(showKey)}/episodes${query ? `?${query}` : ''}`
    );
    return {
      ...res,
      videos: this.normalizeCinemaVideos(res.videos || [], true),
    };
  }

  async getLibraryStatus(): Promise<LibraryStatus> {
    return this.request<LibraryStatus>('/api/library/status');
  }

  async triggerLibraryScan(force = false): Promise<{ status?: string; started?: boolean; message?: string }> {
    return this.request(`/api/library/scan?force=${force ? 'true' : 'false'}`, { method: 'POST' });
  }

  async pauseLibrarySync(): Promise<{ api_version?: string; paused: boolean; scanning?: boolean }> {
    return this.request('/api/library/sync/pause', { method: 'POST' });
  }

  async resumeLibrarySync(): Promise<{ api_version?: string; paused: boolean; scanning?: boolean }> {
    return this.request('/api/library/sync/resume', { method: 'POST' });
  }

  async getMobilePlaybackInfo(chatId: string | number, messageId: number, filename?: string): Promise<{
    host?: string;
    lan_ip?: string;
    lan_stream_url?: string;
    lan_qrcode_data_url?: string;
    lan_subtitles_url?: string;
    stream_url?: string;
    filename?: string;
    playback_token_expires_in_seconds?: number;
  }> {
    const q = filename ? `?filename=${encodeURIComponent(filename)}` : '';
    return this.request(`/api/media/mobile_info/${encodeURIComponent(String(chatId))}/${messageId}${q}`);
  }

  async launchVlc(chatId: string | number, messageId: number, filename?: string): Promise<{ success: boolean; pid?: number; message?: string }> {
    const q = filename ? `?filename=${encodeURIComponent(filename)}` : '';
    return this.request(`/api/media/vlc/launch/${encodeURIComponent(String(chatId))}/${messageId}${q}`, { method: 'POST' });
  }

  async launchVlcBatch(items: CinemaVideo[], title?: string): Promise<{ success: boolean; pid?: number; message?: string }> {
    return this.request('/api/media/vlc/launch_batch', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ items, title: title || 'Season Binge' }),
    });
  }

  async prewarmMedia(
    chatId: string | number,
    messageId: number,
    options: { signal?: AbortSignal } = {}
  ): Promise<{ status: string }> {
    return this.request(`/api/media/prewarm/${encodeURIComponent(String(chatId))}/${messageId}`, {
      signal: options.signal,
    });
  }

  async probeMediaStreams(
    chatId: string | number,
    messageId: number,
    options: { signal?: AbortSignal } = {}
  ): Promise<{
    chat_id: string;
    message_id: number;
    audio_tracks: { index: number; stream_index?: number; language?: string; title: string; codec?: string; channels?: number }[];
    subtitle_tracks: { index: number; stream_index?: number; language?: string; title: string; codec?: string; vtt_url: string }[];
  }> {
    return this.request(`/api/media/streams/${encodeURIComponent(String(chatId))}/${messageId}`, {
      signal: options.signal,
    });
  }

  async getContinueWatching(): Promise<ContinueWatchingItem[]> {
    return this.request<ContinueWatchingItem[]>('/api/media/continue_watching');
  }

  async removeContinueWatching(chatId: string | number, messageId: number): Promise<any> {
    return this.request(`/api/media/continue_watching/${encodeURIComponent(String(chatId))}/${messageId}`, {
      method: 'DELETE',
    });
  }

  async clearMediaCache(): Promise<{ success?: boolean; cleared?: boolean }> {
    return this.request('/api/media/cache/clear', { method: 'POST' });
  }

  async getMediaCacheStatus(): Promise<{ file_count?: number; total_bytes?: number; total_mb?: number; max_mb?: number; size_mb?: number }> {
    return this.request('/api/media/cache/status');
  }

  async getOfflineSaverStatus(): Promise<{ enabled: boolean }> {
    return this.request('/api/settings/offline_saver');
  }

  async toggleOfflineSaver(enabled: boolean): Promise<{ enabled: boolean }> {
    return this.request('/api/settings/offline_saver', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ enabled }),
    });
  }

  async getSystemStats(): Promise<TelemetryStats> {
    return this.request<TelemetryStats>('/api/system/stats');
  }

  async getSystemNetwork(): Promise<SystemNetworkInfo> {
    return this.request<SystemNetworkInfo>('/api/system/network');
  }

  async checkAppUpdate(
    force = false,
    includeMinor?: boolean,
  ): Promise<AppUpdateCheckResponse> {
    const params = new URLSearchParams({ force: force ? 'true' : 'false' });
    if (typeof includeMinor === 'boolean') params.set('include_minor', String(includeMinor));
    return this.request<AppUpdateCheckResponse>(`/api/system/update/check?${params.toString()}`);
  }

  async setUpdatePreferences(prefs: {
    include_minor?: boolean;
  }): Promise<{ include_minor: boolean }> {
    return this.request<{ include_minor: boolean }>(
      '/api/system/update/preferences',
      {
        method: 'POST',
        body: JSON.stringify(prefs),
      },
    );
  }

  async installAppUpdate(options?: {
    include_minor?: boolean;
  }): Promise<AppUpdateInstallResponse> {
    return this.request<AppUpdateInstallResponse>('/api/system/update/install', {
      method: 'POST',
      ...(options
        ? {
            headers: { 'Content-Type': 'application/json' },
            body: JSON.stringify(options),
          }
        : {}),
    });
  }

  async restartApp(): Promise<AppUpdateRestartResponse> {
    return this.request<AppUpdateRestartResponse>('/api/system/update/restart', {
      method: 'POST',
    });
  }

  async getPlaybackDiagnostics(): Promise<PlaybackDiagnosticsResponse> {
    return this.request<PlaybackDiagnosticsResponse>('/api/system/playback-diagnostics');
  }

  async v3IssueGrant(
    chatId: string | number,
    messageId: number,
    operation: string = 'stream',
    options: { signal?: AbortSignal } = {}
  ): Promise<import('@/types').V3PlaybackGrant> {
    return this.request<import('@/types').V3PlaybackGrant>('/api/v3/media/grants', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ chat_id: String(chatId), message_id: messageId, operation }),
      signal: options.signal,
    });
  }

  async buildMediaAccessUrl(
    routePrefix: 'dl' | 'stream',
    chatId: string | number,
    messageId: number,
    filename: string,
    hasV3User: boolean,
    operation: 'stream' | 'download' = 'stream'
  ): Promise<string> {
    const cleanFilename = filename || `media_${messageId}.mp4`;
    const basePath = `/${routePrefix}/${encodeURIComponent(String(chatId))}/${messageId}/${encodeURIComponent(cleanFilename)}`;
    const origin = typeof window !== 'undefined' ? window.location.origin : '';
    if (hasV3User) {
      const grant = await this.v3IssueGrant(chatId, messageId, operation);
      return `${origin}${basePath}?grant=${encodeURIComponent(grant.token)}`;
    }
    try {
      const info = await this.getMobilePlaybackInfo(chatId, messageId, cleanFilename);
      const chosen = info.stream_url || info.lan_stream_url;
      if (chosen) {
        if (routePrefix === 'stream') {
          return chosen.replace('/dl/', '/stream/');
        }
        return chosen;
      }
    } catch {
    }
    return `${origin}${basePath}`;
  }

  async getSeriesTrackerState(limit = 80): Promise<import('@/types').SeriesTrackerState> {
    return this.request<import('@/types').SeriesTrackerState>(`/api/series-tracker/state?limit=${limit}`);
  }

  async upsertSeriesRule(payload: {
    title: string;
    aliases?: string[];
    last_season?: number;
    last_episode?: number;
    min_quality?: number;
    preferred_quality?: number;
    quality_wait_secs?: number;
    source_channels?: string[];
    auto_notify?: boolean;
    auto_download?: boolean;
    auto_save_me?: boolean;
    enabled?: boolean;
    scan_now?: boolean;
  }): Promise<{ success: boolean; rule: import('@/types').TrackedSeriesRule; scan?: any }> {
    return this.request('/api/series-tracker/rules', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify(payload),
    });
  }

  async updateSeriesRule(
    ruleId: string,
    patch: Partial<{
      title: string;
      aliases: string[];
      last_season: number;
      last_episode: number;
      min_quality: number;
      preferred_quality: number;
      quality_wait_secs: number;
      source_channels: string[];
      auto_notify: boolean;
      auto_download: boolean;
      auto_save_me: boolean;
      enabled: boolean;
      scan_now: boolean;
    }>
  ): Promise<{ success: boolean; rule: import('@/types').TrackedSeriesRule; scan?: any }> {
    return this.request(`/api/series-tracker/rules/${encodeURIComponent(ruleId)}`, {
      method: 'PATCH',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify(patch),
    });
  }

  async markSeriesRuleWatched(
    ruleId: string
  ): Promise<{ success: boolean; marked_count: number; rule: import('@/types').TrackedSeriesRule }> {
    return this.request(`/api/series-tracker/rules/${encodeURIComponent(ruleId)}/mark-watched`, {
      method: 'POST',
    });
  }

  async deleteSeriesRule(ruleId: string): Promise<{ success: boolean; rule_id: string }> {
    return this.request(`/api/series-tracker/rules/${encodeURIComponent(ruleId)}`, {
      method: 'DELETE',
    });
  }

  async scanSeriesNow(payload?: {
    rule_id?: string;
    limit_per_chat?: number;
  }): Promise<{
    success: boolean;
    scanned_chats: number;
    global_hits?: number;
    matched: number;
    detections: import('@/types').TrackedEpisodeRelease[];
    last_sweep_at: number;
  }> {
    return this.request('/api/series-tracker/scan', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify(payload || {}),
    });
  }

  async triggerSeriesDetectionAction(
    detectionId: string,
    action: 'save_me' | 'download' | 'watched'
  ): Promise<{ success: boolean; detection: import('@/types').TrackedEpisodeRelease }> {
    return this.request(`/api/series-tracker/detections/${encodeURIComponent(detectionId)}/actions/${action}`, {
      method: 'POST',
    });
  }

  async deleteSeriesDetection(detectionId: string): Promise<{ success: boolean; detection_id: string }> {
    return this.request(`/api/series-tracker/detections/${encodeURIComponent(detectionId)}`, {
      method: 'DELETE',
    });
  }

  async clearWatchedSeriesDetections(ruleId?: string): Promise<{ success: boolean; cleared: number }> {
    const q = ruleId ? `?rule_id=${encodeURIComponent(ruleId)}` : '';
    return this.request(`/api/series-tracker/detections/clear-watched${q}`, {
      method: 'POST',
    });
  }

  async getDiscoveryBots(): Promise<{
    success: boolean;
    bots: import('@/types').DiscoveryBotDialog[];
    configured_bot_ids: string[];
  }> {
    return this.request('/api/series-tracker/discovery/bots');
  }

  async getDiscoveryConfig(): Promise<import('@/types').DiscoveryConfig> {
    return this.request('/api/series-tracker/discovery/config');
  }

  async updateDiscoveryConfig(payload: {
    bot_ids?: string[];
    stale_days?: number;
    public_only?: boolean;
  }): Promise<import('@/types').DiscoveryConfig> {
    return this.request('/api/series-tracker/discovery/config', {
      method: 'PUT',
      body: JSON.stringify(payload),
    });
  }

  async runShowDiscovery(payload: {
    rule_id?: string;
    undiscovered_only?: boolean;
  }): Promise<{ success: boolean; results: import('@/types').DiscoveryRuleStatus[] }> {
    return this.request('/api/series-tracker/discovery/run', {
      method: 'POST',
      body: JSON.stringify(payload),
    });
  }

  async getShowDiscoveryStatus(
    ruleId: string,
    limit = 20
  ): Promise<import('@/types').DiscoveryRuleStatus> {
    return this.request(
      `/api/series-tracker/discovery/${encodeURIComponent(ruleId)}?limit=${limit}`
    );
  }

  async getReleases(
    params: {
      window?: ReleaseWindow;
      type?: 'all' | 'movie' | 'series';
      lang?: string;
      region?: string;
      not_on_ott?: boolean;
      page?: number;
    } = {}
  ): Promise<ReleasesResponse> {
    const search = new URLSearchParams();
    search.set('window', params.window ?? 'this_week');
    search.set('type', params.type ?? 'all');
    search.set('lang', params.lang ?? 'all');
    search.set('region', params.region ?? 'IN');
    search.set('not_on_ott', String(Boolean(params.not_on_ott)));
    search.set('page', String(params.page ?? 1));
    return this.request<ReleasesResponse>(`/api/releases?${search.toString()}`);
  }

  async getReleaseDetail(
    mediaType: ReleaseMediaType,
    tmdbId: number,
    region = 'IN'
  ): Promise<ReleaseItem> {
    return this.request<ReleaseItem>(
      `/api/releases/${encodeURIComponent(mediaType)}/${encodeURIComponent(String(tmdbId))}?region=${encodeURIComponent(region)}`
    );
  }

  async getReleaseWatchlist(): Promise<{ items: WatchlistItem[] }> {
    return this.request<{ items: WatchlistItem[] }>('/api/releases/watchlist');
  }

  async addReleaseWatchlist(
    payload: ReleaseWatchlistCreatePayload
  ): Promise<{ item: WatchlistItem }> {
    return this.request<{ item: WatchlistItem }>('/api/releases/watchlist', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify(payload),
    });
  }

  async removeReleaseWatchlist(itemId: number): Promise<{ ok: boolean }> {
    return this.request<{ ok: boolean }>(
      `/api/releases/watchlist/${encodeURIComponent(String(itemId))}`,
      { method: 'DELETE' }
    );
  }

  async refreshReleaseWatchlist(): Promise<{ checked: number; newly_available: WatchlistItem[] }> {
    return this.request<{ checked: number; newly_available: WatchlistItem[] }>(
      '/api/releases/watchlist/refresh',
      { method: 'POST' }
    );
  }
}

export interface AppUpdateAsset {
  name: string;
  size?: number;
  url?: string;
  download_url?: string;
  browser_download_url?: string;
}

export interface AppUpdateCheckResponse {
  current_version: string;
  latest_version: string | null;
  update_available: boolean;
  platform: string;
  arch: string;
  is_docker?: boolean;
  install_method?: string;
  can_auto_install?: boolean;
  release_url?: string | null;
  html_url?: string | null;
  release_notes?: string | null;
  body?: string | null;
  published_at?: string | null;
  asset?: AppUpdateAsset | null;
  asset_name?: string | null;
  asset_size?: number | null;
  asset_url?: string | null;
  sha256_url?: string | null;
  cached?: boolean;
  checked_at?: number;
  error?: string | null;
}

export interface AppUpdateInstallResponse {
  status: string;
  message: string;
  command?: string | null;
  path?: string | null;
  asset_name?: string | null;
  version?: string | null;
  sha256_verified?: boolean;
  restart_required?: boolean;
  install_method?: string;
}

export interface AppUpdateRestartResponse {
  status: string;
  message: string;
  restarting?: boolean;
}

export interface PlaybackDiagnosticsSummary {
  session_key: string;
  player?: string | null;
  filename?: string | null;
  play_to_first_request_ms?: number | null;
  first_request_to_first_byte_ms?: number | null;
  first_source?: 'cache' | 'telegram' | string | null;
  seek_to_first_byte_ms?: number | null;
  seek_source?: 'cache' | 'telegram' | string | null;
  seek_range_start?: number | null;
  first_byte_to_resumed_ms?: number | null;
  player_telemetry_confirmed?: boolean;
  accounts_serving?: number | null;
  updated_at?: number | null;
}

export interface PlaybackDiagnosticsResponse {
  last_playback: PlaybackDiagnosticsSummary | null;
  active_streams: number;
  incidents: any[];
}

export const api = new ApiService();
