export type TabType = 'cinema' | 'dashboard' | 'settings' | 'releases' | 'uploader' | 'sniffer' | 'history';

export interface ForumTopicItem {
  id: number;
  title: string;
  unread_count?: number;
  icon_color?: number | null;
  last_date?: string | number | null;
}

export interface ChatItem {
  id: number | string;
  name: string;
  username?: string | null;
  type: 'saved_messages' | 'channel' | 'supergroup' | 'group' | 'user' | 'bot' | 'contact';
  unread_count?: number;
  pinned?: boolean;
  photo_url?: string | null;
  photo_id?: string | null;
  has_avatar?: boolean;
  is_forum?: boolean;
  last_message_date?: number | null;
  is_contact?: boolean;
  canonical_peer_id?: string | null;
  aliases?: string[] | null;
  account_id?: number | null;
  last_message?: string | null;
}

export interface ChatPollOption {
  id: string;
  text: string;
  voters: number;
  chosen?: boolean;
}

export interface ChatMessageMedia {
  type: 'video' | 'photo' | 'document' | 'voice' | 'audio' | 'sticker' | 'gif' | 'poll' | 'webpage';
  file_name?: string;
  file_size?: number;
  duration?: number | null;
  mime_type?: string;
  stream_url?: string;
  thumb_url?: string;
  media_url?: string;
  download_url?: string;
  is_round?: boolean;
  emoji?: string;
  is_animated?: boolean;
  is_video?: boolean;
  title?: string | null;
  performer?: string | null;
  question?: string;
  options?: ChatPollOption[];
  total_voters?: number;
  closed?: boolean;
  multiple_choice?: boolean;
  quiz?: boolean;
  url?: string;
  site_name?: string;
  description?: string;
}

export interface ChatMessageReaction {
  emoji: string;
  count: number;
  chosen: boolean;
}

export interface ChatMessageButton {
  row: number;
  col: number;
  text: string;
  url?: string | null;
  has_callback?: boolean;
}

export interface ChatReplyPreview {
  id: number;
  sender_name: string;
  text: string;
}

export type ChatMessageEntityType =
  | 'url'
  | 'text_url'
  | 'mention'
  | 'text_mention'
  | 'email'
  | 'hashtag'
  | 'cashtag'
  | 'bot_command'
  | 'phone'
  | 'bold'
  | 'italic'
  | 'underline'
  | 'strike'
  | 'spoiler'
  | 'code'
  | 'pre'
  | 'blockquote';

export interface ChatMessageEntity {
  type: ChatMessageEntityType;
  offset: number;
  length: number;
  url?: string;
  user_id?: number;
  language?: string;
  collapsed?: boolean;
}

export interface ChatMessage {
  id: number;
  date: string | null;
  text: string;
  out: boolean;
  sender_name: string;
  sender_id?: number | string | null;
  media?: ChatMessageMedia | null;
  views?: number | null;
  forwards?: number | null;
  reply_to_msg_id?: number | null;
  reply_preview?: ChatReplyPreview | null;
  forward_from?: string | null;
  edited?: boolean;
  edit_date?: string | null;
  pinned?: boolean;
  grouped_id?: string | null;
  via_bot?: string | null;
  service_text?: string | null;
  entities?: ChatMessageEntity[];
  reactions?: ChatMessageReaction[];
  buttons?: ChatMessageButton[][];
  client_nonce?: string;
  delivery_state?: 'sending' | 'confirmed' | 'failed';
  text_truncated?: boolean;
}

export interface ChatSyncMeta {
  version: number;
  highest_observed_id: number;
  reconciled_boundary_id: number;
  next_cursor: number;
  has_more_forward: boolean;
  unread_count: number;
  read_inbox_max_id: number;
  read_outbox_max_id: number;
  revision: number;
}

export interface ChatReconcileResponse {
  version: number;
  chat_id: string;
  canonical_peer_id: string;
  account_id: string;
  upserts: ChatMessage[];
  deleted_ids: number[];
  has_more_forward: boolean;
  sync_meta: ChatSyncMeta;
}

export interface HydrateMessagesResponse {
  version: number;
  chat_id: string;
  canonical_peer_id: string;
  account_id: string;
  messages: ChatMessage[];
  deleted_ids: number[];
}

export interface ChatInfo {
  id: number | string;
  name: string;
  username?: string | null;
  type: string;
  about?: string | null;
  participants_count?: number | null;
  slowmode_seconds?: number | null;
  verified?: boolean;
  scam?: boolean;
  left?: boolean;
  photo_url?: string | null;
  pinned_message?: ChatMessage | null;
  canonical_peer_id?: string | null;
}

export interface ChatMessagesResponse {
  chat_id: string;
  canonical_peer_id?: string;
  account_id?: string;
  aliases?: string[];
  direction?: 'forward' | 'backward';
  count: number;
  messages: ChatMessage[];
  edited_updates?: ChatMessage[];
  sync_meta?: ChatSyncMeta;
}

export interface AuthStatus {
  authenticated: boolean;
  status?: 'authorized' | 'success' | '2fa_required' | 'error';
  message?: string;
  hint?: string | null;
  phone?: string | null;
  first_name?: string | null;
  last_name?: string | null;
  username?: string | null;
  user_id?: number | null;
  user?: any;
  dc_id?: number | null;
  session_string?: string | null;
  error?: string | null;
  relogin_required?: boolean;
}

export interface DeviceAuthStatus {
  auth_required: boolean;
  authenticated: boolean;
  is_loopback: boolean;
  has_token_configured: boolean;
  auto_authenticated?: boolean;
  lan_access_enabled?: boolean;
  has_v3_session?: boolean;
}

export interface TurboLinkedAccount {
  slot: number;
  role?: string;
  id?: number | null;
  first_name?: string | null;
  last_name?: string | null;
  name?: string | null;
  username?: string | null;
  phone?: string | null;
  is_premium?: boolean;
}

export interface SecondaryAuthStatus {
  enabled: boolean;
  authenticated: boolean;
  primary_authenticated?: boolean;
  user?: TurboLinkedAccount | null;
  accounts?: TurboLinkedAccount[];
  max_extra_accounts?: number;
  total_logged_in?: number;
  error?: string | null;
}

export interface QrStartResponse {
  status: 'waiting' | 'scanned' | 'success' | 'authorized' | 'expired' | 'error';
  token?: string;
  url?: string;
  qr_image?: string;
  expires?: number | string;
  expires_at?: number;
  expires_in?: number;
  message?: string;
}

export interface QrStatusResponse {
  status: 'waiting' | 'scanned' | 'success' | 'authorized' | '2fa_required' | 'expired' | 'error' | 'idle' | 'cancelled';
  message?: string;
  hint?: string | null;
  duplicate_account?: boolean;
  expires?: number | string;
  expires_at?: number;
  expires_in?: number;
  user?: any;
}

export interface TelemetryStats {
  cpu_percent?: number;
  ram_percent?: number;
  disk_free_gb?: number;
  disk_total_gb?: number;
  upload_speed_bytes?: number;
  download_speed_bytes?: number;
  active_transfers?: number;
  timestamp?: number;
  latency_ms?: number;
  connections_count?: number;
}

export interface UploadTask {
  id: string;
  file?: File;
  filename: string;
  customFilename?: string;
  fileSize: number;
  chatId: string | number;
  chatName: string;
  caption?: string;
  silent?: boolean;
  sendAs?: 'auto' | 'document' | 'media';
  status:
    | 'queued'
    | 'scheduled'
    | 'preparing'
    | 'buffering'
    | 'streaming'
    | 'uploading'
    | 'splitting'
    | 'paused'
    | 'retrying'
    | 'completed'
    | 'failed'
    | 'cancelled'
    | 'canceled';
  progress: number;
  partProgress?: number;
  uploadedBytes: number;
  speed: number;
  eta: number;
  currentPart: number;
  totalParts: number;
  error?: string | null;
  statusReason?: string | null;
  relativePath?: string;
  previewUrl?: string | null;
  transferredToServer?: boolean;
  isTransferring?: boolean;
  uploadedChunkIndex?: number;
  totalChunks?: number;
  scheduled_at?: number | null;
  category?: 'video' | 'audio' | 'photo' | 'archive' | 'document';
}

export interface SnifferChannel {
  channel: string;
  name?: string;
  handle?: string;
  icon?: string;
}

export interface SnifferFeedItem {
  id: string;
  chat_id: string | number;
  chat_title?: string;
  message_id: number;
  filename: string;
  size?: number;
  size_formatted?: string;
  manager?: string;
  status: string;
  download_url?: string;
  stream_url?: string;
  date?: string;
  mime_type?: string;
}

export interface TrackedSeriesRule {
  id: string;
  user_id: string;
  title: string;
  normalized_title: string;
  aliases: string[];
  last_season: number;
  last_episode: number;
  fetched_season?: number;
  fetched_episode?: number;
  min_quality: number;
  preferred_quality: number;
  quality_wait_secs: number;
  source_channels: string[];
  auto_notify: boolean;
  auto_download: boolean;
  auto_save_me: boolean;
  enabled: boolean;
  last_scanned_at: number;
  created_at: number;
  updated_at: number;
}

export interface TrackedEpisodeRelease {
  id: string;
  rule_id: string;
  user_id: string;
  series_title: string;
  season: number;
  episode_start: number;
  episode_end: number;
  episode_label: string;
  chat_id: string;
  chat_title: string;
  message_id: number;
  filename: string;
  clean_name: string;
  file_size: number;
  resolution: number;
  quality_label: string;
  quality_score: number;
  status: 'detected' | 'upgraded' | 'dispatched' | 'watched' | string;
  upgrade_count: number;
  previous_quality_label?: string | null;
  previous_filename?: string | null;
  saved_to_me: boolean;
  saved_me_message_id?: number | null;
  auto_downloaded: boolean;
  manager_used?: string | null;
  posted_at: number;
  detected_at: number;
  updated_at: number;
  stream_url: string;
  download_url: string;
}

export interface SeriesTrackerStatus {
  running: boolean;
  attached_clients: number;
  scan_interval_secs: number;
  is_scanning: boolean;
  last_sweep_at: number;
  pending_quality_groups: number;
  last_scan_stats?: {
    scanned_chats?: number;
    global_hits?: number;
    matched?: number;
    last_error?: string | null;
  };
}

export interface SeriesTrackerState {
  rules: TrackedSeriesRule[];
  detections: TrackedEpisodeRelease[];
  status: SeriesTrackerStatus;
}

export interface DiscoveryBotDialog {
  id: string;
  username?: string | null;
  title: string;
}

export interface DiscoveryConfig {
  success?: boolean;
  user_id?: string | number;
  bot_ids: string[];
  stale_days: number;
  public_only?: boolean;
  updated_at?: number;
}

export interface DiscoveryLogEntry {
  id?: number | string;
  level?: string;
  message: string;
  created_at?: number;
}

export interface DiscoveryRuleStatus {
  success?: boolean;
  rule_id: string;
  status: string;
  last_discovered_at?: number;
  last_reason?: string | null;
  joined_count: number;
  best_resolution?: number;
  target_quality?: number;
  met_target_quality: boolean;
  joined_chats?: string[];
  last_error?: string | null;
  updated_at?: number;
  logs?: DiscoveryLogEntry[];
}

export interface CinemaVideo {
  chat_id: string | number;
  message_id: number;
  filename: string;
  title?: string;
  size: number;
  file_size?: number;
  duration?: number;
  width?: number;
  height?: number;
  resolution?: string;
  is_series?: boolean;
  series_name?: string;
  season?: number;
  episode?: number;
  has_thumb?: boolean;
  thumb_url?: string;
  stream_url?: string;
  stream_transmux_url?: string;
  is_mkv?: boolean;
  date?: string | number;
  mime_type?: string;
  has_subtitles?: boolean;
  playback_seconds?: number;
  last_chunk_index?: number;
  last_byte_offset?: number;
  chat_title?: string;
  document_id?: string;
  source_count?: number;
  source_chats?: Array<{ chat_id: string | number; chat_title: string; message_id: number }>;
}

export interface LibraryQueryParams {
  scope?: 'all' | 'chat';
  chat_id?: string | number;
  category?: 'all' | 'movies' | 'series';
  q?: string;
  sort?: string;
  limit?: number;
  offset?: number;
}

export interface LibraryResponse {
  api_version?: string;
  videos: CinemaVideo[];
  total?: number;
  scope?: 'all' | 'chat';
}

export interface LibraryShowSummary {
  show_key: string;
  title: string;
  season_count: number;
  episode_count: number;
  total_bytes?: number;
  latest_date?: number | string;
  thumb_url?: string;
  sample_chat_id?: string | number;
  sample_message_id?: number;
  chat_title?: string;
  source_count?: number;
  source_chats?: Array<{ chat_id: string | number; chat_title: string; message_id: number }>;
}

export interface LibraryShowsResponse {
  api_version?: string;
  shows: LibraryShowSummary[];
  total?: number;
}

export interface LibraryStatus {
  status?: string;
  scanning?: boolean;
  paused?: boolean;
  chats_complete?: number;
  chats_scanned?: number;
  chats_done?: number;
  chats_total?: number;
  total_indexed?: number;
  total_videos?: number;
  videos_indexed?: number;
  flood_wait_until?: number | null;
  last_scan_at?: number | string | null;
}

export interface MediaIndexProgressEvent {
  status?: string;
  scanning?: boolean;
  paused?: boolean;
  chats_complete?: number;
  chats_scanned?: number;
  chats_done?: number;
  chats_total?: number;
  total_indexed?: number;
  total_videos?: number;
  videos_indexed?: number;
  chat_id?: string | number;
  chat_title?: string;
  flood_wait_until?: number | null;
}

export interface ContinueWatchingItem {
  chat_id: string | number;
  message_id: number;
  filename: string;
  playback_seconds: number;
  last_position_seconds?: number;
  total_seconds?: number;
  duration_seconds?: number;
  percent?: number;
  progress_percent?: number;
  last_watched?: string | number;
  last_watched_at?: string | number;
  thumb_url?: string;
  thumbnail_url?: string;
  is_series?: number;
  series_title?: string;
  season_num?: number;
  episode_num?: number;
  display_title?: string;
  last_chunk_index?: number;
  last_byte_offset?: number;
}

export interface UploadHistoryItem {
  id: string;
  filename: string;
  file_size: number;
  mime_type?: string | null;
  chat_id: string;
  chat_name?: string | null;
  message_id?: number | null;
  telegram_file_id?: string | null;
  caption?: string | null;
  send_as?: string | null;
  status: 'completed' | 'failed' | 'cancelled' | string;
  error_message?: string | null;
  created_at: string;
  completed_at?: string | null;
  parts_count: number;
}

export interface SystemNetworkInfo {
  local_ip?: string;
  primary_ip?: string;
  lan_ip?: string;
  port?: number;
  latency_ms?: number;
  gateway?: string;
  online?: boolean;
}

export type ThemeType = 'cyber-emerald' | 'crimson-neon' | 'dark' | 'light';

export interface V3UserProfile {
  user_id: string;
  username: string;
  role: string;
  status: string;
  device_id?: string;
  is_admin: boolean;
}

export interface V3RegisterResponse {
  user_id: string;
  username: string;
  role: string;
  session_token: string;
  recovery_codes: string[];
  device_id?: string;
  device_verified: boolean;
}

export interface V3LoginResponse {
  user_id: string;
  username: string;
  role: string;
  session_token: string;
  device_id?: string;
  device_verified: boolean;
  approval_code?: string;
}

export interface V3DeviceInfo {
  id: string;
  display_name: string;
  device_fingerprint?: string;
  verified: boolean;
  is_current: boolean;
  last_seen_at?: string;
  created_at: string;
}

export interface V3TelegramAccount {
  id: string;
  telegram_user_id: number;
  role: 'primary' | 'turbo';
  status: 'linked' | 'active' | 'relink_required' | 'unlinked';
  username?: string;
  first_name?: string;
  phone_number?: string;
  created_at: string;
}

export interface V3LinkAttempt {
  id: string;
  user_id: string;
  role: string;
  state: 'CREATED' | 'QR_PENDING' | 'TELEGRAM_AUTHENTICATING' | '2FA_REQUIRED' | 'IDENTITY_VERIFIED' | 'PERSISTING' | 'LINKED' | 'EXPIRED' | 'CANCELLED' | 'FAILED' | 'RELINK_REQUIRED' | string;
  created_at: number;
  expires_at: number;
  expires_in: number;
  qr_url?: string;
  qr_data_uri?: string;
  error_message?: string;
  telegram_user_id?: number;
  username?: string;
  first_name?: string;
  account_id?: string;
}

export interface V3TurboWorker {
  account_id: string;
  telegram_user_id: number;
  role: string;
  is_eligible: boolean;
  is_cooling_down: boolean;
  cooldown_remaining_s: number;
  ewma_latency_ms: number;
  ewma_throughput_mbs: number;
  active_in_flight: number;
  total_bytes_fetched: number;
}

export interface V3TurboStatus {
  user_id: string;
  mode: 'off' | 'balanced' | 'adaptive' | 'maximum';
  total_workers: number;
  workers: V3TurboWorker[];
}

export interface V3PendingDevice {
  id: string;
  display_name: string;
  device_fingerprint?: string;
  created_at: string;
  challenge_code?: string;
}

export interface V3PlaybackGrant {
  token: string;
  grant_id: string;
  chat_id: string;
  message_id: number;
  operation: string;
  expires_at: number;
  streaming_url: string;
  download_url: string;
}

export type ReleaseWindow =
  | 'today'
  | 'this_week'
  | 'upcoming'
  | 'this_month'
  | 'last_month'
  | 'last_6_months'
  | 'last_year';

export type ReleaseMediaType = 'movie' | 'series';

export interface ReleaseCastMember {
  name: string;
  character?: string | null;
  profile_url?: string | null;
}

export interface ReleaseRatings {
  imdb?: number | null;
  imdb_votes?: number | null;
  rt_critics?: number | null;
  rt_audience?: number | null;
  metacritic?: number | null;
  letterboxd?: number | null;
  trakt?: number | null;
  tmdb?: number | null;
}

export interface OttProvider {
  name: string;
  logo_url?: string | null;
  kind: 'flatrate' | 'free' | 'ads' | 'rent' | 'buy' | string;
}

export interface ReleaseItem {
  tmdb_id: number;
  imdb_id?: string | null;
  media_type: ReleaseMediaType;
  title: string;
  year?: number | null;
  release_date?: string | null;
  digital_release_date?: string | null;
  in_cinemas?: string | null;
  digital_release?: string | null;
  physical_release?: string | null;
  effective_release_date?: string | null;
  runtime_mins?: number | null;
  seasons_count?: number | null;
  episodes_count?: number | null;
  cbfc_cert?: string | null;
  cbfc_descriptors: string[];
  genres: string[];
  original_language?: string | null;
  overview: string;
  poster_url?: string | null;
  backdrop_url?: string | null;
  cast: ReleaseCastMember[];
  ratings: ReleaseRatings;
  ott_providers: OttProvider[];
  is_on_ott: boolean;
  in_watchlist: boolean;
  watchlist_id?: number | null;
}

export interface WatchlistItem {
  id: number;
  media_type: ReleaseMediaType;
  tmdb_id: number;
  imdb_id?: string | null;
  title: string;
  year?: number | null;
  target_region: string;
  status: 'watching_ott' | 'released_ott' | 'found_telegram' | string;
  is_on_ott: boolean;
  poster_url?: string | null;
  ott_providers: OttProvider[];
  auto_notify: boolean;
  last_checked_at?: string | null;
  created_at: string;
}

export interface ReleasesResponse {
  configured: boolean;
  message?: string;
  window: string;
  region: string;
  page: number;
  total_results: number;
  items: ReleaseItem[];
  attribution: {
    tmdb: string;
    justwatch: string;
  };
}

export interface ReleaseWatchlistCreatePayload {
  media_type: ReleaseMediaType;
  tmdb_id: number;
  title: string;
  year?: number | null;
  imdb_id?: string | null;
  target_region?: string;
  auto_notify?: boolean;
}

export interface AppSettingsResponse {
  TG_API_ID?: string;
  TG_API_HASH?: string;
  TG_PHONE?: string;
  TG_BOT_TOKEN?: string;
  [key: string]: string | undefined;
}

export interface UpdateSettingsResponse {
  success: boolean;
  message: string;
  updated?: string[];
}

