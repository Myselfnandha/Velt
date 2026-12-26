import React, { useCallback, useDeferredValue, useEffect, useMemo, useState } from 'react';
import { useApp } from '@/context/AppContext';
import type { CinemaVideo, SnifferFeedItem } from '@/types';
import { api, toContextualError } from '@/services/api';
import { ErrorStateBanner, type ContextualErrorInfo } from '@/components/ErrorStateBanner';
import { socketService } from '@/services/socket';
import { cleanFileName, formatBytes, getFileCategory } from '@/lib/formatters';
import { safeCopyToClipboard, readStorage, writeStorage, readJsonStorage, writeJsonStorage } from '@/lib/clipboard';
import { ChatPickerModal } from '@/components/ChatPickerModal';
import { SeriesWatchlistPanel } from '@/components/SeriesWatchlistPanel';
import { VideoPlayerModal } from '@/components/VideoPlayerModal';
import { Button } from '@/components/ui/button';
import { Input } from '@/components/ui/input';
import { Badge } from '@/components/ui/badge';
import {
  ChevronDown,
  ChevronUp,
  Copy,
  Download,
  MapPin,
  FileArchive,
  FileText,
  FileVideo,
  Music,
  Play,
  Plus,
  Radio,
  RefreshCw,
  Search,
  Trash2,
  X,
} from 'lucide-react';

const SNIFFER_PREFS_KEY = 'tg_sniffer_prefs';
const VALID_SNIFFER_CATEGORIES = ['all', 'video', 'audio', 'document'] as const;

interface SnifferPrefs {
  selectedChannelFilter: string | null;
  categoryFilter: 'all' | 'video' | 'audio' | 'document';
}

function readSnifferPrefs(): SnifferPrefs {
  // guard against stale or tampered localstorage values so the filter doesn't break
  const raw = readJsonStorage<Partial<SnifferPrefs>>(SNIFFER_PREFS_KEY, {});
  return {
    selectedChannelFilter: typeof raw.selectedChannelFilter === 'string' && raw.selectedChannelFilter.length > 0
      ? raw.selectedChannelFilter
      : null,
    categoryFilter: VALID_SNIFFER_CATEGORIES.includes(raw.categoryFilter as any)
      ? (raw.categoryFilter as SnifferPrefs['categoryFilter'])
      : 'all',
  };
}

export const SnifferView: React.FC<{ isDocked?: boolean }> = ({ isDocked = false }) => {
  const { addToast } = useApp();
  const initialPrefs = useMemo(() => readSnifferPrefs(), []);
  const [activeChannels, setActiveChannels] = useState<string[]>([]);
  const [feed, setFeed] = useState<SnifferFeedItem[]>([]);
  const [detectedManagers, setDetectedManagers] = useState<Record<string, string>>({});
  const [loading, setLoading] = useState(false);
  const [scanningChats, setScanningChats] = useState(false);
  const [feedError, setFeedError] = useState<string | null>(null);
  const [statusError, setStatusError] = useState<ContextualErrorInfo | null>(null);
  const [confirmClearFeed, setConfirmClearFeed] = useState(false);
  const [isChatPickerOpen, setChatPickerOpen] = useState(false);
  const [manualChannelInput, setManualChannelInput] = useState('');
  const [search, setSearch] = useState('');
  const deferredSearch = useDeferredValue(search);
  const [selectedChannelFilter, setSelectedChannelFilter] = useState<string | null>(
    initialPrefs.selectedChannelFilter,
  );
  const [categoryFilter, setCategoryFilter] = useState<'all' | 'video' | 'audio' | 'document'>(
    initialPrefs.categoryFilter,
  );

  useEffect(() => {
    writeJsonStorage(SNIFFER_PREFS_KEY, {
      selectedChannelFilter,
      categoryFilter,
    } satisfies SnifferPrefs);
  }, [selectedChannelFilter, categoryFilter]);
  const [previewVideo, setPreviewVideo] = useState<CinemaVideo | null>(null);
  const [snifferBarExpanded, setSnifferBarExpanded] = useState(false);

  const isItemCleared = (item: SnifferFeedItem) => {
    // hide items older than the last clear without deleting them server-side
    try {
      const clearedAtStr = readStorage('tg_sniffer_cleared_at', '');
      if (!clearedAtStr) return false;
      const clearedTime = new Date(clearedAtStr).getTime();
      if (!clearedTime || isNaN(clearedTime)) return false;
      const rawTime = (item as any).timestamp ?? (item as any).dispatched_at ?? item.date;
      if (!rawTime) return true;
      const timeMs =
        typeof rawTime === 'number'
          ? rawTime > 1e11
            ? rawTime
            : rawTime * 1000
          : new Date(rawTime).getTime();
      return !isNaN(timeMs) && timeMs <= (clearedTime + 1000);
    } catch {
      return false;
    }
  };

  const loadStatus = useCallback(async () => {
    try {
      const status = await api.getSnifferStatus();
      setActiveChannels(status.active_channels || []);
      setDetectedManagers(status.detected_managers || {});
      setStatusError(null);
    } catch (e) {
      setStatusError(toContextualError(e, 'Sniffer Service Status', 'Failed to load watched channels and downloader managers.'));
    }
  }, []);

  const loadFeed = useCallback(async () => {
    setLoading(true);
    setFeedError(null);
    try {
      const items = await api.getSnifferFeed();
      const filtered = (items || []).filter((item: SnifferFeedItem) => !isItemCleared(item));
      setFeed(filtered);
    } catch (e: any) {
      setFeedError(e?.message || 'Failed to load sniffer media feed.');
    } finally {
      setLoading(false);
    }
  }, []);

  useEffect(() => {
    let active = true;
    const timer = setTimeout(() => {
      if (!active) return;
      void loadStatus();
      void loadFeed();
    }, 0);

    let lastToast = 0;
    const unsubFeed = socketService.onSnifferFeed((item) => {
      if (isItemCleared(item)) {
        return;
      }
      setFeed((prev) => {
        if (prev.some((p) => p.id === item.id || (p.chat_id === item.chat_id && p.message_id === item.message_id))) {
          return prev;
        }
        return [item, ...prev];
      });
      const now = Date.now();
      if (now - lastToast > 4000) {
        lastToast = now;
        addToast({
          type: 'info',
          title: 'New Media Sniffed',
          message: `${item.filename} received from watched channel.`,
        });
      }
    });

    return () => {
      active = false;
      clearTimeout(timer);
      unsubFeed();
    };
  }, [addToast, loadFeed, loadStatus]);

  const handleAddChannel = async (channelIdOrUsername: string) => {
    const clean = channelIdOrUsername.trim();
    if (!clean) return;
    try {
      await api.addWatchedChannel(clean);
      addToast({
        type: 'success',
        title: 'Channel Added',
        message: `Watching '${clean}' and scanning recent media...`,
      });
      setManualChannelInput('');
      loadStatus();
      void handleScanChats(clean);
    } catch (err: any) {
      addToast({ type: 'error', title: 'Error', message: err.message });
    }
  };

  const handleRemoveChannel = async (channel: string) => {
    try {
      await api.removeWatchedChannel(channel);
      addToast({
        type: 'info',
        title: 'Channel Removed',
        message: `Stopped watching '${channel}'.`,
      });
      loadStatus();
      if (selectedChannelFilter === channel) setSelectedChannelFilter(null);
    } catch (err: any) {
      addToast({ type: 'error', title: 'Error', message: err.message });
    }
  };

  const handleScanChats = async (channel?: string) => {
    if (scanningChats) return;
    setScanningChats(true);
    try {
      const res = await api.scanSnifferChats(channel, 25);
      addToast({
        type: res.processed > 0 ? 'success' : 'info',
        title: 'Chat Scan Complete',
        message:
          res.scanned_channels === 0
            ? 'No watched channels configured to scan.'
            : `Scanned ${res.scanned_channels} chat(s), found ${res.processed} media item(s).`,
      });
      await loadFeed();
    } catch (err: any) {
      addToast({ type: 'error', title: 'Scan Failed', message: err.message });
    } finally {
      setScanningChats(false);
    }
  };

  const handleTriggerFdm = async (item: SnifferFeedItem) => {
    const url = item.download_url || `/dl/${item.chat_id}/${item.message_id}/${encodeURIComponent(item.filename)}`;
    try {
      await api.triggerFdmDownload(url);
      addToast({
        type: 'success',
        title: 'Dispatched to FDM',
        message: `Sent "${item.filename}" to Free Download Manager!`,
      });
    } catch {
      const copied = await safeCopyToClipboard(window.location.origin + url);
      addToast({
        type: copied ? 'warning' : 'error',
        title: copied ? 'Trigger Failed' : 'Dispatch Failed',
        message: copied
          ? 'Could not trigger local manager. Copied link instead.'
          : 'Could not trigger local manager or access clipboard.',
      });
    }
  };

  const handleCopyLink = async (item: SnifferFeedItem) => {
    const url =
      item.download_url ||
      `${window.location.origin}/dl/${item.chat_id}/${item.message_id}/${encodeURIComponent(item.filename)}`;
    const ok = await safeCopyToClipboard(url);
    addToast({
      type: ok ? 'success' : 'error',
      title: ok ? 'Link Copied' : 'Copy Failed',
      message: ok ? 'Direct media link copied to clipboard.' : 'Could not access clipboard.',
    });
  };

  const handleClearFeed = async () => {
    setConfirmClearFeed(false);
    try {
      writeStorage('tg_sniffer_cleared_at', new Date().toISOString());
      await api.clearSnifferFeed();
      setFeed([]);
      addToast({ type: 'info', title: 'Feed Cleared', message: 'Cleared active media feed view.' });
    } catch (err) {
      const ctx = toContextualError(err, 'Clearing media sniffer feed');
      addToast({ type: 'error', title: ctx.title, message: ctx.message });
    }
  };

  const filteredFeed = feed.filter((item) => {
    const matchesSearch = item.filename.toLowerCase().includes(deferredSearch.toLowerCase());
    if (!matchesSearch) return false;

    if (selectedChannelFilter && String(item.chat_id) !== selectedChannelFilter && item.chat_title !== selectedChannelFilter) {
      return false;
    }

    if (categoryFilter !== 'all') {
      const cat = getFileCategory(item.filename);
      if (categoryFilter === 'video' && cat !== 'video') return false;
      if (categoryFilter === 'audio' && cat !== 'audio') return false;
      if (categoryFilter === 'document' && cat !== 'document' && cat !== 'archive') return false;
    }

    return true;
  });

  const snifferVideoPlaylist: CinemaVideo[] = useMemo(() => {
    return filteredFeed
      .filter((item) => getFileCategory(item.filename) === 'video')
      .map((item) => ({
        chat_id: item.chat_id,
        message_id: item.message_id,
        filename: item.filename,
        size: item.size || 0,
      }));
  }, [filteredFeed]);

  const currentSnifferIdx = useMemo(() => {
    if (!previewVideo) return -1;
    return snifferVideoPlaylist.findIndex(
      (v) => String(v.chat_id) === String(previewVideo.chat_id) && v.message_id === previewVideo.message_id
    );
  }, [snifferVideoPlaylist, previewVideo]);

  const hasNextSniffer = currentSnifferIdx >= 0 && currentSnifferIdx < snifferVideoPlaylist.length - 1;
  const hasPrevSniffer = currentSnifferIdx > 0;

  const handleSnifferNext = useCallback(() => {
    if (hasNextSniffer && snifferVideoPlaylist[currentSnifferIdx + 1]) {
      setPreviewVideo(snifferVideoPlaylist[currentSnifferIdx + 1]);
    }
  }, [hasNextSniffer, currentSnifferIdx, snifferVideoPlaylist]);

  const handleSnifferPrev = useCallback(() => {
    if (hasPrevSniffer && snifferVideoPlaylist[currentSnifferIdx - 1]) {
      setPreviewVideo(snifferVideoPlaylist[currentSnifferIdx - 1]);
    }
  }, [hasPrevSniffer, currentSnifferIdx, snifferVideoPlaylist]);

  const getCategoryIcon = (filename: string) => {
    const cat = getFileCategory(filename);
    switch (cat) {
      case 'video':
        return <FileVideo className="w-4 h-4 text-sky-600 dark:text-sky-400" />;
      case 'audio':
        return <Music className="w-4 h-4 text-emerald-600 dark:text-emerald-400" />;
      case 'archive':
        return <FileArchive className="w-4 h-4 text-amber-600 dark:text-amber-400" />;
      default:
        return <FileText className="w-4 h-4 text-muted-foreground" />;
    }
  };

  if (isDocked) {
    return (
      <div className="w-full h-full flex flex-col gap-2 p-1 overflow-hidden">
        <div className="flex items-center gap-1.5 shrink-0">
          <div className="relative flex-1 min-w-0">
            <Search className="w-3.5 h-3.5 absolute left-2.5 top-1/2 -translate-y-1/2 text-muted-foreground" />
            <Input
              aria-label="Search sniffed feed"
              placeholder="Search feed..."
              value={search}
              onChange={(e) => setSearch(e.target.value)}
              className="pl-7.5 h-7 text-xs bg-muted/30"
            />
          </div>
          <Button
            variant="ghost"
            size="icon"
            onClick={() => handleScanChats()}
            disabled={scanningChats || activeChannels.length === 0}
            className="h-7 w-7 shrink-0 cursor-pointer"
            title="Scan Watched Chats"
            aria-label="Scan watched chats"
          >
            <Radio className={`w-3.5 h-3.5 text-emerald-600 dark:text-emerald-400 ${scanningChats ? 'animate-pulse' : ''}`} />
          </Button>
          <Button variant="ghost" size="icon" onClick={loadFeed} disabled={loading} className="h-7 w-7 shrink-0 cursor-pointer" title="Refresh Feed" aria-label="Refresh feed">
            <RefreshCw className={`w-3.5 h-3.5 ${loading ? 'animate-spin' : ''}`} />
          </Button>
          {feed.length > 0 && (
            confirmClearFeed ? (
              <div className="flex items-center gap-1 shrink-0">
                <Button size="sm" variant="destructive" onClick={handleClearFeed} className="h-7 px-2 text-[10px] cursor-pointer">
                  Clear
                </Button>
                <Button size="sm" variant="outline" onClick={() => setConfirmClearFeed(false)} className="h-7 px-1.5 text-[10px] cursor-pointer">
                  Cancel
                </Button>
              </div>
            ) : (
              <Button variant="ghost" size="icon" onClick={() => setConfirmClearFeed(true)} className="h-7 w-7 text-muted-foreground hover:text-destructive shrink-0 cursor-pointer" title="Clear Feed" aria-label="Clear feed">
                <Trash2 className="w-3.5 h-3.5" />
              </Button>
            )
          )}
        </div>

        <div className="flex items-center gap-1 overflow-x-auto pb-0.5 scrollbar-none shrink-0">
          <Button
            size="sm"
            variant="outline"
            onClick={() => setChatPickerOpen(true)}
            className="h-6 text-[10px] px-2 gap-1 rounded-full shrink-0 cursor-pointer"
          >
            <Plus className="w-3 h-3 text-emerald-600 dark:text-emerald-400" />
            <span>Watch Channel</span>
          </Button>
          {activeChannels.map((ch) => (
            <span
              key={ch}
              className="inline-flex items-center gap-1 text-[10px] px-2 py-0.5 rounded-full bg-muted/50 border border-border/60 font-mono shrink-0"
            >
              <span className="w-1.5 h-1.5 rounded-full bg-emerald-500" />
              <span>{ch}</span>
              <button
                type="button"
                onClick={() => handleRemoveChannel(ch)}
                aria-label={`Stop watching ${ch}`}
                className="hover:text-destructive text-muted-foreground ml-0.5 cursor-pointer"
              >
                ×
              </button>
            </span>
          ))}
        </div>

        <div className="flex-1 min-h-0 overflow-y-auto space-y-1.5 pr-0.5 scrollbar-thin">
          <SeriesWatchlistPanel compact onPlayVideo={setPreviewVideo} />
          {feedError ? (
            <div className="p-3 rounded-xl border border-destructive/25 bg-destructive/10 text-destructive text-xs flex flex-col gap-2">
              <span>{feedError}</span>
              <Button size="sm" variant="outline" onClick={loadFeed} className="h-7 text-xs self-start cursor-pointer">
                Retry
              </Button>
            </div>
          ) : filteredFeed.length === 0 ? (
            <div className="p-8 text-center text-xs text-muted-foreground">
              {feed.length === 0 ? 'No media sniffed yet. Watching for new uploads.' : 'No items match filter.'}
            </div>
          ) : (
            filteredFeed.map((item) => {
              const isVideo = getFileCategory(item.filename) === 'video';
              const displayName = cleanFileName(item.filename);
              return (
                <div
                  key={item.id}
                  className="p-2.5 rounded-xl border border-border/60 bg-card/85 hover:bg-card hover:border-border transition-colors space-y-2 shadow-2xs"
                >
                  <div className="flex items-start gap-2">
                    <div className="w-7 h-7 rounded-lg bg-emerald-500/10 text-emerald-600 dark:text-emerald-400 flex items-center justify-center shrink-0 mt-0.5">
                      {getCategoryIcon(item.filename)}
                    </div>
                    <div className="min-w-0 flex-1">
                      <div className="text-xs font-semibold text-foreground truncate" title={item.filename}>
                        {displayName}
                      </div>
                      <div className="flex items-center gap-2 text-[10px] text-muted-foreground mt-0.5">
                        <span className="font-mono">{item.size_formatted || (item.size ? formatBytes(item.size) : 'File')}</span>
                        <span className="truncate max-w-[100px]">{item.chat_title || item.chat_id}</span>
                      </div>
                    </div>
                  </div>

                  <div className="flex flex-wrap items-center gap-1.5 pt-1 border-t border-border/30">
                    {isVideo && (
                      <Button
                        size="sm"
                        variant="default"
                        onClick={() =>
                          setPreviewVideo({
                            chat_id: item.chat_id,
                            message_id: item.message_id,
                            filename: item.filename,
                            size: item.size || 0,
                          })
                        }
                        className="flex-1 min-w-[70px] h-6.5 text-[11px] gap-1 cursor-pointer bg-primary hover:bg-primary/90"
                      >
                        <Play className="w-3 h-3 fill-current" />
                        <span>Play</span>
                      </Button>
                    )}
                    <Button
                      size="sm"
                      variant="secondary"
                      onClick={() => handleTriggerFdm(item)}
                      className="flex-1 min-w-[70px] h-6.5 text-[11px] gap-1 cursor-pointer border border-border/60"
                    >
                      <Download className="w-3 h-3 text-sky-600 dark:text-sky-400" />
                      <span>FDM</span>
                    </Button>
                    <Button
                      size="icon"
                      variant="ghost"
                      onClick={() => handleCopyLink(item)}
                      className="h-6.5 w-6.5 shrink-0 cursor-pointer"
                      title="Copy URL"
                      aria-label={`Copy link for ${displayName}`}
                    >
                      <Copy className="w-3 h-3" />
                    </Button>
                    <Button
                      size="icon"
                      variant="ghost"
                      onClick={() =>
                        window.dispatchEvent(
                          new CustomEvent('tg:locate-in-chat', {
                            detail: {
                              chatId: item.chat_id,
                              messageId: item.message_id,
                              chatTitle: item.chat_title,
                            },
                          })
                        )
                      }
                      className="h-6.5 w-6.5 shrink-0 cursor-pointer"
                      title="Locate in Chat"
                      aria-label={`Locate ${displayName} in chat`}
                    >
                      <MapPin className="w-3 h-3" />
                    </Button>
                  </div>
                </div>
              );
            })
          )}
        </div>

        <ChatPickerModal
          open={isChatPickerOpen}
          onOpenChange={setChatPickerOpen}
          onSelect={(chat) => handleAddChannel(chat.username ? `@${chat.username}` : String(chat.id))}
        />
        <VideoPlayerModal
          video={previewVideo}
          open={Boolean(previewVideo)}
          onOpenChange={(open) => !open && setPreviewVideo(null)}
          onNext={hasNextSniffer ? handleSnifferNext : undefined}
          onPrevious={hasPrevSniffer ? handleSnifferPrev : undefined}
          hasNext={hasNextSniffer}
          hasPrevious={hasPrevSniffer}
        />
      </div>
    );
  }

  return (
    <div className="w-full lg:h-full lg:min-h-0 flex flex-col gap-3 px-3 sm:px-4 lg:px-5 py-2.5 lg:overflow-hidden animate-in fade-in duration-300">
      <div className="shrink-0 rounded-xl border border-border/60 bg-card/85 shadow-xs overflow-hidden">
        <button
          type="button"
          onClick={() => setSnifferBarExpanded((v) => !v)}
          aria-expanded={snifferBarExpanded}
          className="w-full flex flex-wrap items-center justify-between gap-2 px-3.5 py-2 text-xs hover:bg-muted/30 transition-colors cursor-pointer"
        >
          <div className="flex items-center gap-2 min-w-0 flex-wrap">
            <span className="w-2 h-2 rounded-full bg-emerald-500 shrink-0 animate-pulse" />
            <span className="font-semibold text-foreground">Sniffer</span>
            <span className="text-muted-foreground">•</span>
            <span className="text-emerald-600 dark:text-emerald-400 font-medium">Listening</span>
            <span className="text-muted-foreground">•</span>
            <span className="font-mono text-muted-foreground">
              {activeChannels.length} {activeChannels.length === 1 ? 'channel' : 'channels'}
            </span>
            {Object.entries(detectedManagers).map(([mgr, path]) => (
              <Badge
                key={mgr}
                variant="secondary"
                className="text-[10px] h-5 px-1.5 uppercase font-mono"
                title={path}
              >
                {mgr}
              </Badge>
            ))}
          </div>
          <span className="text-muted-foreground inline-flex items-center gap-1 shrink-0">
            <span className="text-[11px]">{snifferBarExpanded ? 'Hide' : 'Manage'}</span>
            {snifferBarExpanded ? <ChevronUp className="w-3.5 h-3.5" /> : <ChevronDown className="w-3.5 h-3.5" />}
          </span>
        </button>

        {snifferBarExpanded && (
          <div className="border-t border-border/40 px-3.5 py-3 space-y-3 bg-background/30">
            {statusError && (
              <ErrorStateBanner
                compact
                error={statusError}
                onRetry={() => void loadStatus()}
              />
            )}

            <div className="flex flex-wrap items-center justify-between gap-2">
              <div className="flex items-center gap-2 flex-wrap">
                <Button
                  variant="default"
                  size="sm"
                  onClick={() => setChatPickerOpen(true)}
                  className="h-8 gap-1.5 cursor-pointer text-xs"
                >
                  <Plus className="w-3.5 h-3.5" />
                  <span>Pick Channel</span>
                </Button>
                <Button
                  variant="secondary"
                  size="sm"
                  onClick={() => handleScanChats()}
                  disabled={scanningChats || activeChannels.length === 0}
                  className="h-8 gap-1.5 cursor-pointer text-xs"
                  title="Scan recent messages in watched channels"
                >
                  <Search className={`w-3.5 h-3.5 ${scanningChats ? 'animate-pulse' : ''}`} />
                  <span>{scanningChats ? 'Scanning...' : 'Scan Chats'}</span>
                </Button>
                <Button
                  variant="outline"
                  size="sm"
                  onClick={loadFeed}
                  disabled={loading}
                  className="h-8 text-xs cursor-pointer"
                >
                  <RefreshCw className={`w-3.5 h-3.5 mr-1 ${loading ? 'animate-spin' : ''}`} />
                  Refresh
                </Button>
              </div>

              <div className="flex items-center gap-1.5 w-full sm:w-auto">
                <Input
                  aria-label="Channel username or ID"
                  placeholder="Or type @channel or ID..."
                  value={manualChannelInput}
                  onChange={(e) => setManualChannelInput(e.target.value)}
                  onKeyDown={(e) => {
                    if (e.key === 'Enter') handleAddChannel(manualChannelInput);
                  }}
                  className="h-8 text-xs flex-1 sm:w-48"
                />
                <Button
                  size="sm"
                  variant="secondary"
                  onClick={() => handleAddChannel(manualChannelInput)}
                  className="h-8 text-xs px-2.5 cursor-pointer shrink-0"
                >
                  Add
                </Button>
              </div>
            </div>

            {activeChannels.length === 0 ? (
              <div className="text-xs text-muted-foreground/70 italic py-0.5">
                No channels monitored yet. Click &quot;+ Pick Channel&quot; above to start listening.
              </div>
            ) : (
              <div className="flex flex-wrap gap-2">
                {activeChannels.map((ch) => {
                  const isFiltered = selectedChannelFilter === ch;
                  return (
                    <div
                      key={ch}
                      className={`inline-flex items-center rounded-lg border text-xs font-mono transition-colors ${
                        isFiltered
                          ? 'border-primary bg-primary/10 text-primary font-semibold ring-1 ring-primary/40'
                          : 'border-border bg-background text-foreground hover:border-border/80'
                      }`}
                    >
                      <button
                        type="button"
                        onClick={() => setSelectedChannelFilter(isFiltered ? null : ch)}
                        className="inline-flex items-center gap-1.5 px-2.5 py-1 cursor-pointer"
                        title={isFiltered ? 'Click to clear filter' : 'Click to filter feed'}
                        aria-pressed={isFiltered}
                      >
                        <span className="w-1.5 h-1.5 rounded-full bg-emerald-500" />
                        <span>{ch}</span>
                      </button>
                      <button
                        type="button"
                        onClick={() => handleScanChats(ch)}
                        disabled={scanningChats}
                        className="text-muted-foreground hover:text-primary p-1 transition-colors cursor-pointer disabled:opacity-50"
                        title={`Scan ${ch} now`}
                        aria-label={`Scan ${ch} now`}
                      >
                        <Search className="w-3 h-3" />
                      </button>
                      <button
                        type="button"
                        onClick={() => handleRemoveChannel(ch)}
                        className="text-muted-foreground hover:text-destructive p-1 pr-1.5 rounded-r-lg transition-colors cursor-pointer"
                        title="Stop watching"
                        aria-label={`Stop watching ${ch}`}
                      >
                        <X className="w-3 h-3" />
                      </button>
                    </div>
                  );
                })}
                {selectedChannelFilter && (
                  <button
                    type="button"
                    onClick={() => setSelectedChannelFilter(null)}
                    className="text-xs text-muted-foreground hover:text-foreground underline cursor-pointer self-center"
                  >
                    Clear channel filter
                  </button>
                )}
              </div>
            )}

            <div className="flex flex-wrap items-center justify-between gap-2 pt-2 border-t border-border/60">
              <div className="flex flex-wrap items-center gap-1.5">
                {(['all', 'video', 'audio', 'document'] as const).map((cat) => (
                  <button
                    key={cat}
                    type="button"
                    onClick={() => setCategoryFilter(cat)}
                    aria-pressed={categoryFilter === cat}
                    className={`px-2.5 py-1 rounded-md text-xs capitalize transition-colors cursor-pointer ${
                      categoryFilter === cat
                        ? 'bg-primary text-primary-foreground font-medium'
                        : 'bg-background text-muted-foreground border border-border hover:text-foreground'
                    }`}
                  >
                    {cat}
                  </button>
                ))}
              </div>
              <div className="flex items-center gap-2">
                <Input
                  aria-label="Search sniffer feed"
                  placeholder="Filter detections..."
                  value={search}
                  onChange={(e) => setSearch(e.target.value)}
                  className="h-7 text-xs w-44"
                />
                <span className="text-xs text-muted-foreground tabular-nums">
                  {filteredFeed.length} match{filteredFeed.length === 1 ? '' : 'es'}
                </span>
              </div>
            </div>
            {feedError ? (
              <div className="text-xs text-destructive">{feedError}</div>
            ) : filteredFeed.length > 0 ? (
              <div className="max-h-48 overflow-y-auto divide-y divide-border/50 rounded-md border border-border/60 bg-background/50">
                {filteredFeed.slice(0, 20).map((item, idx) => (
                  <div
                    key={`${item.chat_id}-${item.message_id}-${idx}`}
                    className="flex items-center justify-between gap-2 px-2.5 py-1.5 text-xs"
                  >
                    <span className="truncate font-medium">
                      {item.filename || `Message #${item.message_id}`}
                    </span>
                    <span className="text-muted-foreground shrink-0 font-mono">
                      {item.chat_title || item.chat_id}
                    </span>
                  </div>
                ))}
              </div>
            ) : (
              <div className="text-xs text-muted-foreground italic">
                No matching sniffer detections for the current filter.
              </div>
            )}
          </div>
        )}
      </div>

      <SeriesWatchlistPanel onPlayVideo={setPreviewVideo} />

      <ChatPickerModal
        open={isChatPickerOpen}
        onOpenChange={setChatPickerOpen}
        onSelect={(chat) => handleAddChannel(String(chat.id))}
      />

      <VideoPlayerModal
        video={previewVideo}
        open={Boolean(previewVideo)}
        onOpenChange={(open) => !open && setPreviewVideo(null)}
        onNext={hasNextSniffer ? handleSnifferNext : undefined}
        onPrevious={hasPrevSniffer ? handleSnifferPrev : undefined}
        hasNext={hasNextSniffer}
        hasPrevious={hasPrevSniffer}
      />
    </div>
  );
};
