import React, { useCallback, useEffect, useMemo, useRef, useState } from 'react';
import { useApp } from '@/context/AppContext';
import type {
  ChatItem,
  CinemaVideo,
  ContinueWatchingItem,
  DiscoveryBotDialog,
  DiscoveryRuleStatus,
  SeriesTrackerStatus,
  TrackedEpisodeRelease,
  TrackedSeriesRule,
} from '@/types';
import { api } from '@/services/api';
import { socketService } from '@/services/socket';
import { readStorage } from '@/lib/clipboard';
import { formatBytes } from '@/lib/formatters';
import { formatMediaDate } from '@/lib/seriesDraftEngine';
import { ChatPickerModal } from '@/components/ChatPickerModal';
import { VideoPlayerModal } from '@/components/VideoPlayerModal';
import {
  CinemaMediaCard,
  MediaCardGrid,
  MediaCollectionListItem,
  MediaSplitPane,
} from '@/components/media';
import { Button } from '@/components/ui/button';
import { Checkbox } from '@/components/ui/checkbox';
import { Input } from '@/components/ui/input';
import { Badge } from '@/components/ui/badge';
import {
  DropdownMenu,
  DropdownMenuContent,
  DropdownMenuItem,
  DropdownMenuTrigger,
} from '@/components/ui/dropdown-menu';
import {
  AlertCircle,
  Bell,
  Bookmark,
  Bot,
  Calendar,
  Check,
  CheckCheck,
  CheckCircle2,
  ChevronDown,
  ChevronUp,
  Download,
  ExternalLink,
  MoreVertical,
  Pause,
  Pencil,
  Play,
  Plus,
  RefreshCw,
  RotateCcw,
  Search,
  ShieldCheck,
  Trash2,
  Tv,
  Undo2,
  X,
} from 'lucide-react';

interface SeriesWatchlistPanelProps {
  compact?: boolean;
  onPlayVideo?: (video: CinemaVideo) => void;
}

const QUALITY_TARGET_OPTIONS = [
  { value: 0, label: 'Auto Best (4K > 1080p > 720p)' },
  { value: 2160, label: '4K / 2160p Target' },
  { value: 1080, label: '1080p Full HD Target' },
  { value: 720, label: '720p HD Target' },
];

const MIN_QUALITY_OPTIONS = [
  { value: 0, label: 'Any Quality' },
  { value: 720, label: '720p+' },
  { value: 1080, label: '1080p+' },
  { value: 2160, label: '4K Only' },
];

function formatCutoffBadge(season: number, episode: number): string {
  return `S${String(Math.max(0, season)).padStart(2, '0')}E${String(Math.max(0, episode)).padStart(2, '0')}`;
}

function formatNextPreview(seasonStr: string, epStr: string): string {
  const s = Math.max(0, Number(seasonStr) || 0);
  const e = Math.max(0, Number(epStr) || 0);
  if (s === 0 && e === 0) return 'Fetches all episodes from S01E01+';
  const nextS = Math.max(1, s);
  const nextEp = e + 1;
  return `Fetches S${String(nextS).padStart(2, '0')}E${String(nextEp).padStart(2, '0')}+ and S${String(nextS + 1).padStart(2, '0')}+`;
}

function formatTimeAgo(epochSec?: number): string {
  if (!epochSec) return '';
  const diff = Math.max(0, Math.floor(Date.now() / 1000 - epochSec));
  if (diff < 60) return `${diff}s ago`;
  if (diff < 3600) return `${Math.floor(diff / 60)}m ago`;
  return `${Math.floor(diff / 3600)}h ago`;
}

function getSeriesInitials(title: string): string {
  const words = title.trim().split(/\s+/).filter(Boolean);
  if (words.length === 0) return 'TV';
  if (words.length === 1) return words[0].slice(0, 2).toUpperCase();
  return `${words[0][0] || ''}${words[1][0] || ''}`.toUpperCase();
}

function getDetectionThumbUrl(det: TrackedEpisodeRelease): string {
  return `/stream/${encodeURIComponent(String(det.chat_id))}/${det.message_id}/thumb`;
}

function formatSnifferSeasonPill(det: TrackedEpisodeRelease): string | null {
  if (det.season && det.season > 0) {
    return `S${String(det.season).padStart(2, '0')}`;
  }
  return det.episode_label || null;
}

function formatSnifferEpisodePill(det: TrackedEpisodeRelease): string | null {
  if (det.episode_start && det.episode_start > 0) {
    const start = String(det.episode_start).padStart(2, '0');
    if (det.episode_end && det.episode_end > det.episode_start) {
      return `EP${start}-${String(det.episode_end).padStart(2, '0')}`;
    }
    return `EP${start}`;
  }
  if (det.episode_label) {
    const match = det.episode_label.match(/(?:EP|E)(\d+)(?:\s*[-–]\s*(?:EP|E)?(\d+))?/i);
    if (match) {
      const start = String(Number(match[1])).padStart(2, '0');
      if (match[2] && Number(match[2]) > Number(match[1])) {
        return `EP${start}-${String(Number(match[2])).padStart(2, '0')}`;
      }
      return `EP${start}`;
    }
    if (det.season && det.season > 0) {
      return det.episode_label;
    }
  }
  return null;
}

export const SeriesWatchlistPanel: React.FC<SeriesWatchlistPanelProps> = ({
  compact = false,
  onPlayVideo,
}) => {
  const { addToast } = useApp();
  const [rules, setRules] = useState<TrackedSeriesRule[]>([]);
  const [detections, setDetections] = useState<TrackedEpisodeRelease[]>([]);
  const [status, setStatus] = useState<SeriesTrackerStatus | null>(null);
  const [loading, setLoading] = useState(false);
  const [loadError, setLoadError] = useState<string | null>(null);
  const [scanning, setScanning] = useState(false);
  const [showAddForm, setShowAddForm] = useState(false);
  const [editingRuleId, setEditingRuleId] = useState<string | null>(null);
  const [showCompactRules, setShowCompactRules] = useState(false);
  const [showAllCompactDetections, setShowAllCompactDetections] = useState(false);
  const [showWatchedHistory, setShowWatchedHistory] = useState(false);
  const [selectedRuleFilter, setSelectedRuleFilter] = useState<string | null>(null);
  const [selectedShowId, setSelectedShowId] = useState<string | null>(null);
  const [activeSeasons, setActiveSeasons] = useState<Record<string, number>>({});
  const [isChannelPickerOpen, setChannelPickerOpen] = useState(false);
  const [previewVideo, setPreviewVideo] = useState<CinemaVideo | null>(null);
  const [busyActionId, setBusyActionId] = useState<string | null>(null);
  const [confirmDeleteRuleId, setConfirmDeleteRuleId] = useState<string | null>(null);
  const [continueWatching, setContinueWatching] = useState<ContinueWatchingItem[]>([]);
  const [defaultPlayerPref, setDefaultPlayerPref] = useState<'vlc' | 'web'>(() =>
    readStorage('tg_player_pref', 'vlc') === 'web' ? 'web' : 'vlc'
  );
  const [autoWatchedBanner, setAutoWatchedBanner] = useState<{
    detectionId: string;
    seriesTitle: string;
    episodeLabel: string;
  } | null>(null);
  const [recentlyAutoWatched, setRecentlyAutoWatched] = useState<
    Record<string, { label: string; timestamp: number }>
  >({});
  const [lastScanNotice, setLastScanNotice] = useState<{
    scannedChats?: number;
    globalHits?: number;
    matched?: number;
    timestamp: number;
    reason?: string | null;
    cooldownRemaining?: number;
    error?: string | null;
  } | null>(null);

  const [showDiscoveryConfig, setShowDiscoveryConfig] = useState(false);
  const [discoveryBots, setDiscoveryBots] = useState<DiscoveryBotDialog[]>([]);
  const [selectedBotIds, setSelectedBotIds] = useState<string[]>([]);
  const [staleDays, setStaleDays] = useState<number>(5);
  const [publicOnly, setPublicOnly] = useState<boolean>(false);
  const [discoveryLoadingBots, setDiscoveryLoadingBots] = useState(false);
  const [discoverySaving, setDiscoverySaving] = useState(false);
  const [discoveryStatuses, setDiscoveryStatuses] = useState<Record<string, DiscoveryRuleStatus>>({});
  const [discoveringRuleId, setDiscoveringRuleId] = useState<string | null>(null);
  const [showDiscoveryLogs, setShowDiscoveryLogs] = useState(false);

  const mountedRef = useRef(true);
  const refreshTimerRef = useRef<ReturnType<typeof setTimeout> | null>(null);

  const [title, setTitle] = useState('');
  const [aliasesInput, setAliasesInput] = useState('');
  const [lastSeason, setLastSeason] = useState('1');
  const [lastEpisode, setLastEpisode] = useState('0');
  const [preferredQuality, setPreferredQuality] = useState(0);
  const [minQuality, setMinQuality] = useState(0);
  const [qualityWaitSecs, setQualityWaitSecs] = useState(25);
  const [sourceChannels, setSourceChannels] = useState<string[]>([]);
  const [autoNotify, setAutoNotify] = useState(true);
  const [autoSaveMe, setAutoSaveMe] = useState(true);
  const [autoDownload, setAutoDownload] = useState(false);

  const resetForm = useCallback(() => {
    setEditingRuleId(null);
    setTitle('');
    setAliasesInput('');
    setLastSeason('1');
    setLastEpisode('0');
    setPreferredQuality(0);
    setMinQuality(0);
    setQualityWaitSecs(25);
    setSourceChannels([]);
    setAutoNotify(true);
    setAutoSaveMe(true);
    setAutoDownload(false);
  }, []);

  const startEditRule = useCallback((rule: TrackedSeriesRule) => {
    setEditingRuleId(rule.id);
    setTitle(rule.title);
    setAliasesInput((rule.aliases || []).join(', '));
    setLastSeason(String(rule.last_season ?? 0));
    setLastEpisode(String(rule.last_episode ?? 0));
    setPreferredQuality(rule.preferred_quality || 0);
    setMinQuality(rule.min_quality || 0);
    setQualityWaitSecs(rule.quality_wait_secs ?? 25);
    setSourceChannels(rule.source_channels || []);
    setAutoNotify(Boolean(rule.auto_notify));
    setAutoSaveMe(Boolean(rule.auto_save_me));
    setAutoDownload(Boolean(rule.auto_download));
    setShowAddForm(true);
  }, []);

  const loadState = useCallback(async () => {
    setLoading(true);
    setLoadError(null);
    try {
      const [state, cwItems] = await Promise.all([
        api.getSeriesTrackerState(120),
        api.getContinueWatching().catch(() => [] as ContinueWatchingItem[]),
      ]);
      if (!mountedRef.current) return;
      setRules(state.rules || []);
      setDetections(state.detections || []);
      setStatus(state.status || null);
      setContinueWatching(Array.isArray(cwItems) ? cwItems : []);
    } catch (e: any) {
      if (!mountedRef.current) return;
      setLoadError(e?.message || 'Failed to load series tracker state.');
    } finally {
      if (mountedRef.current) setLoading(false);
    }
  }, []);

  const loadDiscoveryConfig = useCallback(async (fetchBots = true) => {
    setDiscoveryLoadingBots(fetchBots);
    try {
      const cfg = await api.getDiscoveryConfig();
      if (mountedRef.current) {
        setSelectedBotIds(Array.isArray(cfg.bot_ids) ? cfg.bot_ids.map(String) : []);
        setStaleDays(Math.min(7, Math.max(5, Number(cfg.stale_days) || 5)));
        setPublicOnly(Boolean(cfg.public_only));
      }
      if (fetchBots) {
        const botRes = await api.getDiscoveryBots();
        if (mountedRef.current) {
          setDiscoveryBots(Array.isArray(botRes.bots) ? botRes.bots : []);
          if (Array.isArray(botRes.configured_bot_ids) && botRes.configured_bot_ids.length > 0) {
            setSelectedBotIds(botRes.configured_bot_ids.map(String));
          }
        }
      }
    } catch (err: any) {
      if (mountedRef.current && fetchBots) {
        addToast({ type: 'error', title: 'Discovery Config Error', message: err?.message || 'Failed to load search bots.' });
      }
    } finally {
      if (mountedRef.current) setDiscoveryLoadingBots(false);
    }
  }, [addToast]);

  const loadDiscoveryStatus = useCallback(async (ruleId: string) => {
    try {
      const res = await api.getShowDiscoveryStatus(ruleId, 15);
      if (mountedRef.current) {
        setDiscoveryStatuses((prev) => ({ ...prev, [ruleId]: res }));
      }
    } catch {
    }
  }, []);

  const handleToggleDiscoveryBot = useCallback((botId: string) => {
    setSelectedBotIds((prev) =>
      prev.includes(botId) ? prev.filter((id) => id !== botId) : [...prev, botId]
    );
  }, []);

  const handleSaveDiscoveryConfig = useCallback(async () => {
    setDiscoverySaving(true);
    try {
      const clampedDays = Math.min(7, Math.max(5, Number(staleDays) || 5));
      const res = await api.updateDiscoveryConfig({
        bot_ids: selectedBotIds,
        stale_days: clampedDays,
        public_only: publicOnly,
      });
      if (mountedRef.current) {
        setSelectedBotIds(Array.isArray(res.bot_ids) ? res.bot_ids.map(String) : selectedBotIds);
        setStaleDays(Math.min(7, Math.max(5, Number(res.stale_days) || clampedDays)));
        setPublicOnly(Boolean(res.public_only));
      }
      addToast({
        type: 'success',
        title: 'Search Bots Saved',
        message: `${selectedBotIds.length} bot(s) selected • Re-discover after ${clampedDays}d${publicOnly ? ' • Public only' : ''}.`,
      });
    } catch (err: any) {
      addToast({ type: 'error', title: 'Save Failed', message: err?.message || 'Could not save discovery config.' });
    } finally {
      if (mountedRef.current) setDiscoverySaving(false);
    }
  }, [selectedBotIds, staleDays, publicOnly, addToast]);

  const handleRunDiscovery = useCallback(async (ruleId: string, showTitle: string) => {
    if (discoveringRuleId) return;
    setDiscoveringRuleId(ruleId);
    setDiscoveryStatuses((prev) => ({
      ...prev,
      [ruleId]: {
        ...(prev[ruleId] || { rule_id: ruleId, joined_count: 0, met_target_quality: false }),
        status: 'running',
      },
    }));
    try {
      const res = await api.runShowDiscovery({ rule_id: ruleId });
      const first = res.results?.[0];
      await loadDiscoveryStatus(ruleId);
      addToast({
        type: first?.last_error ? 'warning' : 'success',
        title: `Discovery: ${showTitle}`,
        message: first?.last_error
          ? first.last_error
          : `Status: ${first?.status || 'completed'} • Joined ${first?.joined_count ?? 0}/3 chat(s)${first?.met_target_quality ? ' • Target quality met' : ''}.`,
      });
    } catch (err: any) {
      addToast({ type: 'error', title: 'Discovery Failed', message: err?.message || 'Could not run bot discovery.' });
      await loadDiscoveryStatus(ruleId);
    } finally {
      if (mountedRef.current) setDiscoveringRuleId(null);
    }
  }, [discoveringRuleId, loadDiscoveryStatus, addToast]);

  const watchProgressMap = useMemo(() => {
    const map = new Map<string, ContinueWatchingItem>();
    continueWatching.forEach((item) => {
      const rawCid = String(item.chat_id).trim();
      const normCid = rawCid.replace(/^-100/, '').replace(/^-/, '');
      map.set(`${rawCid}_${item.message_id}`, item);
      if (normCid !== rawCid) {
        map.set(`${normCid}_${item.message_id}`, item);
        map.set(`-100${normCid}_${item.message_id}`, item);
      }
    });
    return map;
  }, [continueWatching]);

  const getWatchProgress = useCallback(
    (chatId: string | number, messageId: number): ContinueWatchingItem | undefined => {
      const rawCid = String(chatId).trim();
      const normCid = rawCid.replace(/^-100/, '').replace(/^-/, '');
      return (
        watchProgressMap.get(`${rawCid}_${messageId}`) ||
        watchProgressMap.get(`${normCid}_${messageId}`) ||
        watchProgressMap.get(`-100${normCid}_${messageId}`)
      );
    },
    [watchProgressMap]
  );

  useEffect(() => {
    const syncPlayerPref = () => {
      setDefaultPlayerPref(readStorage('tg_player_pref', 'vlc') === 'web' ? 'web' : 'vlc');
    };
    window.addEventListener('tg_player_pref_changed', syncPlayerPref);
    window.addEventListener('storage', syncPlayerPref);
    window.addEventListener('focus', syncPlayerPref);
    return () => {
      window.removeEventListener('tg_player_pref_changed', syncPlayerPref);
      window.removeEventListener('storage', syncPlayerPref);
      window.removeEventListener('focus', syncPlayerPref);
    };
  }, []);

  const scheduleLoadState = useCallback(() => {
    if (refreshTimerRef.current) {
      clearTimeout(refreshTimerRef.current);
    }
    refreshTimerRef.current = setTimeout(() => {
      refreshTimerRef.current = null;
      if (mountedRef.current) {
        void loadState();
      }
    }, 180);
  }, [loadState]);

  useEffect(() => {
    mountedRef.current = true;
    const timer = setTimeout(() => {
      if (mountedRef.current) {
        void loadState();
      }
    }, 0);
    const unsubEp = socketService.onSeriesEpisode(() => {
      scheduleLoadState();
    });
    const unsubUpd = socketService.onSeriesTrackerUpdate((payload: any) => {
      if (payload && payload.reason === 'playback_completed') {
        const detectionId = String(payload.detection_id || payload.id || '');
        const seriesTitle = String(payload.series_title || payload.title || 'Tracked Episode');
        const episodeLabel = String(payload.episode_label || '');
        if (detectionId) {
          setAutoWatchedBanner({ detectionId, seriesTitle, episodeLabel });
          setRecentlyAutoWatched((prev) => ({
            ...prev,
            [detectionId]: {
              label: `${seriesTitle}${episodeLabel ? ` ${episodeLabel}` : ''}`,
              timestamp: Date.now(),
            },
          }));
        }
        addToast({
          type: 'success',
          title: 'Auto-Marked Watched',
          message: `${seriesTitle}${episodeLabel ? ` ${episodeLabel}` : ''} reached ≥90% playback.`,
        });
      }
      scheduleLoadState();
    });
    return () => {
      clearTimeout(timer);
      mountedRef.current = false;
      if (refreshTimerRef.current) {
        clearTimeout(refreshTimerRef.current);
        refreshTimerRef.current = null;
      }
      unsubEp();
      unsubUpd();
    };
  }, [loadState, scheduleLoadState, addToast]);

  const handleSaveRule = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!title.trim()) {
      addToast({ type: 'warning', title: 'Missing Title', message: 'Enter a series name such as "Heart Beat".' });
      return;
    }

    setScanning(true);
    try {
      const aliases = aliasesInput
        .split(',')
        .map((a) => a.trim())
        .filter(Boolean);
      const seasonNum = Math.max(0, Number(lastSeason) || 0);
      const epNum = Math.max(0, Number(lastEpisode) || 0);

      let savedRule: TrackedSeriesRule;
      let foundCount = 0;

      if (editingRuleId) {
        const res = await api.updateSeriesRule(editingRuleId, {
          title: title.trim(),
          aliases,
          last_season: seasonNum,
          last_episode: epNum,
          min_quality: minQuality,
          preferred_quality: preferredQuality,
          quality_wait_secs: qualityWaitSecs,
          source_channels: sourceChannels,
          auto_notify: autoNotify,
          auto_save_me: autoSaveMe,
          auto_download: autoDownload,
          scan_now: true,
        });
        savedRule = res.rule;
        foundCount = res.scan?.matched || 0;
      } else {
        const res = await api.upsertSeriesRule({
          title: title.trim(),
          aliases,
          last_season: seasonNum,
          last_episode: epNum,
          min_quality: minQuality,
          preferred_quality: preferredQuality,
          quality_wait_secs: qualityWaitSecs,
          source_channels: sourceChannels,
          auto_notify: autoNotify,
          auto_save_me: autoSaveMe,
          auto_download: autoDownload,
          enabled: true,
          scan_now: true,
        });
        savedRule = res.rule;
        foundCount = res.scan?.matched || 0;
      }

      addToast({
        type: 'success',
        title: `${editingRuleId ? 'Updated' : 'Tracking'} "${savedRule.title}"`,
        message:
          foundCount > 0
            ? `Found ${foundCount} matching episode(s) after ${formatCutoffBadge(savedRule.last_season, savedRule.last_episode)}.`
            : `Watching Telegram for episodes after ${formatCutoffBadge(savedRule.last_season, savedRule.last_episode)}.`,
      });
      resetForm();
      setShowAddForm(false);
      await loadState();
    } catch (err: any) {
      addToast({ type: 'error', title: 'Failed to Save Show', message: err.message });
    } finally {
      setScanning(false);
    }
  };

  const handleScanNow = async (ruleId?: string) => {
    setScanning(true);
    try {
      const res: any = await api.scanSeriesNow(ruleId ? { rule_id: ruleId } : {});
      const nowSec = Math.floor(Date.now() / 1000);
      setLastScanNotice({
        scannedChats: typeof res.scanned_chats === 'number' ? res.scanned_chats : undefined,
        globalHits: typeof res.global_hits === 'number' ? res.global_hits : undefined,
        matched: typeof res.matched === 'number' ? res.matched : undefined,
        timestamp: nowSec,
        reason: res.reason || null,
        cooldownRemaining: res.cooldown_remaining,
        error: res.last_error || null,
      });
      if (res.reason === 'flood_wait_cooldown') {
        addToast({
          type: 'warning',
          title: 'Telegram Rate Limit Cooldown',
          message: `Paused for ${res.cooldown_remaining || 30}s to respect Telegram FloodWait. Try again shortly.`,
        });
      } else if (res.reason === 'no_enabled_rules') {
        addToast({
          type: 'info',
          title: 'No Active Rules',
          message: 'Enable at least one series watch rule before scanning.',
        });
      } else if (res.reason === 'no_client') {
        addToast({
          type: 'warning',
          title: 'Telegram Not Connected',
          message: 'Connect your Telegram account in Settings first.',
        });
      } else {
        addToast({
          type: res.matched > 0 ? 'success' : 'info',
          title: 'Series Scan Complete',
          message:
            res.matched > 0
              ? `Fetched ${res.matched} episode(s) across ${res.scanned_chats} chat(s)${res.global_hits ? ` + ${res.global_hits} search hit(s)` : ''}.`
              : `Scanned ${res.scanned_chats} chat(s)${res.global_hits ? ` + ${res.global_hits} search hit(s)` : ''}. No newer episodes matched yet.`,
        });
      }
      await loadState();
    } catch (err: any) {
      addToast({ type: 'error', title: 'Scan Failed', message: err.message });
      setLastScanNotice({
        timestamp: Math.floor(Date.now() / 1000),
        error: err?.message || 'Scan failed',
      });
    } finally {
      setScanning(false);
    }
  };

  const handleToggleRuleField = async (
    rule: TrackedSeriesRule,
    field: 'enabled' | 'auto_notify' | 'auto_save_me' | 'auto_download'
  ) => {
    const key = `rule_${rule.id}_${field}`;
    if (busyActionId) return;
    setBusyActionId(key);
    try {
      const nextVal = !rule[field];
      await api.updateSeriesRule(rule.id, {
        [field]: nextVal,
        scan_now: field === 'enabled' && nextVal,
      });
      await loadState();
    } catch (err: any) {
      addToast({ type: 'error', title: 'Update Failed', message: err.message });
    } finally {
      if (mountedRef.current) setBusyActionId(null);
    }
  };

  const handleDeleteRule = async (rule: TrackedSeriesRule) => {
    const key = `delete_${rule.id}`;
    if (busyActionId) return;
    setConfirmDeleteRuleId(null);
    setBusyActionId(key);
    try {
      await api.deleteSeriesRule(rule.id);
      if (editingRuleId === rule.id) {
        resetForm();
        setShowAddForm(false);
      }
      if (selectedRuleFilter === rule.id) {
        setSelectedRuleFilter(null);
      }
      addToast({ type: 'info', title: 'Stopped Tracking', message: `Removed "${rule.title}" from watchlist.` });
      await loadState();
    } catch (err: any) {
      addToast({ type: 'error', title: 'Delete Failed', message: err.message });
    } finally {
      if (mountedRef.current) setBusyActionId(null);
    }
  };

  const handleDetectionAction = async (det: TrackedEpisodeRelease, action: 'save_me' | 'download' | 'watched') => {
    setBusyActionId(`${det.id}_${action}`);
    try {
      await api.triggerSeriesDetectionAction(det.id, action);
      const messages = {
        save_me: `Saved ${det.series_title} ${det.episode_label} to Saved Messages.`,
        download: `Sent ${det.quality_label} release to download manager.`,
        watched: `Marked ${det.episode_label} watched and advanced cutoff.`,
      };
      addToast({ type: 'success', title: 'Action Complete', message: messages[action] });
      await loadState();
    } catch (err: any) {
      addToast({ type: 'error', title: 'Action Failed', message: err.message });
    } finally {
      setBusyActionId(null);
    }
  };

  const dismissRecentlyAutoWatched = useCallback((detectionId: string) => {
    setRecentlyAutoWatched((prev) => {
      if (!(detectionId in prev)) return prev;
      const next = { ...prev };
      delete next[detectionId];
      return next;
    });
    setAutoWatchedBanner((prev) => (prev?.detectionId === detectionId ? null : prev));
  }, []);

  const handleUndoAutoWatched = async (detectionId: string) => {
    setBusyActionId(`${detectionId}_unwatch`);
    try {
      await api.triggerSeriesDetectionAction(detectionId, 'unwatch' as 'watched');
      dismissRecentlyAutoWatched(detectionId);
      addToast({
        type: 'info',
        title: 'Restored Episode',
        message: 'Marked episode as unwatched again.',
      });
      await loadState();
    } catch (err: any) {
      addToast({ type: 'error', title: 'Undo Failed', message: err.message });
    } finally {
      if (mountedRef.current) setBusyActionId(null);
    }
  };

  const handleDismissDetection = async (det: TrackedEpisodeRelease) => {
    setBusyActionId(`${det.id}_dismiss`);
    try {
      await api.deleteSeriesDetection(det.id);
      await loadState();
    } catch (err: any) {
      addToast({ type: 'error', title: 'Dismiss Failed', message: err.message });
    } finally {
      setBusyActionId(null);
    }
  };

  const handleMarkRuleWatched = async (ruleId: string, titleLabel: string) => {
    setBusyActionId(`mark_all_${ruleId}`);
    try {
      const res = await api.markSeriesRuleWatched(ruleId);
      addToast({
        type: 'success',
        title: `Updated "${titleLabel}"`,
        message: `Marked ${res.marked_count} episode(s) watched and advanced target cutoff.`,
      });
      await loadState();
    } catch (err: any) {
      addToast({ type: 'error', title: 'Update Failed', message: err.message });
    } finally {
      setBusyActionId(null);
    }
  };

  const handleClearWatched = async (ruleIdOverride?: string) => {
    setBusyActionId('clear_watched');
    try {
      const targetRuleId = ruleIdOverride !== undefined ? ruleIdOverride : selectedRuleFilter || undefined;
      const res = await api.clearWatchedSeriesDetections(targetRuleId);
      addToast({ type: 'info', title: 'Cleared Watched', message: `Removed ${res.cleared} watched entry(s).` });
      await loadState();
    } catch (err: any) {
      addToast({ type: 'error', title: 'Clear Failed', message: err.message });
    } finally {
      setBusyActionId(null);
    }
  };

  const handleLaunchVlc = async (det: TrackedEpisodeRelease) => {
    try {
      await api.launchVlc(det.chat_id, det.message_id, det.filename);
      addToast({ type: 'success', title: 'Opening in VLC', message: `${det.series_title} ${det.episode_label} (${det.quality_label})` });
    } catch (err: any) {
      addToast({ type: 'error', title: 'VLC Error', message: err.message });
    }
  };

  const handlePlay = (det: TrackedEpisodeRelease, forceBrowser: boolean = false) => {
    const playerPref = readStorage('tg_player_pref', 'vlc');
    if (playerPref === 'vlc' && !forceBrowser) {
      void handleLaunchVlc(det);
      return;
    }
    const prog = getWatchProgress(det.chat_id, det.message_id);
    const resumeSec = prog ? (prog.playback_seconds || prog.last_position_seconds || 0) : 0;
    const videoObj: CinemaVideo = {
      chat_id: det.chat_id,
      message_id: det.message_id,
      filename: det.filename,
      size: det.file_size || 0,
      playback_seconds: resumeSec,
      last_chunk_index: prog?.last_chunk_index,
      last_byte_offset: prog?.last_byte_offset,
    };
    if (onPlayVideo) {
      onPlayVideo(videoObj);
    } else {
      setPreviewVideo(videoObj);
    }
  };

  const activeDetections = useMemo(
    () =>
      detections
        .filter((d) => d.status !== 'watched')
        .sort((a, b) => a.season - b.season || a.episode_start - b.episode_start || b.updated_at - a.updated_at),
    [detections]
  );

  const showGroups = useMemo(() => {
    const ruleById = new Map(rules.map((r) => [r.id, r]));
    const grouped = new Map<string, TrackedEpisodeRelease[]>();

    for (const rule of rules) {
      grouped.set(rule.id, []);
    }

    for (const det of detections) {
      const key = det.rule_id || det.series_title || 'unknown';
      const arr = grouped.get(key);
      if (arr) {
        arr.push(det);
      } else {
        grouped.set(key, [det]);
      }
    }

    const groups = Array.from(grouped.entries()).map(([key, allDets]) => {
      const rule = ruleById.get(key) || null;
      const showTitle = rule?.title || allDets[0]?.series_title || 'Unknown Series';
      const activeCount = allDets.filter((d) => d.status !== 'watched').length;
      const watchedCount = allDets.length - activeCount;

      const visibleDets = allDets
        .filter((d) => showWatchedHistory || d.status !== 'watched' || Boolean(recentlyAutoWatched[d.id]))
        .sort((a, b) => {
          const aWatched = a.status === 'watched' && !recentlyAutoWatched[a.id] ? 1 : 0;
          const bWatched = b.status === 'watched' && !recentlyAutoWatched[b.id] ? 1 : 0;
          if (aWatched !== bWatched) return aWatched - bWatched;
          if (aWatched === 0) {
            return a.season - b.season || a.episode_start - b.episode_start || b.updated_at - a.updated_at;
          }
          return b.updated_at - a.updated_at;
        });

      const seasonMap = new Map<number, TrackedEpisodeRelease[]>();
      for (const det of visibleDets) {
        const sNum = det.season || 1;
        const arr = seasonMap.get(sNum);
        if (arr) {
          arr.push(det);
        } else {
          seasonMap.set(sNum, [det]);
        }
      }

      const seasons = Array.from(seasonMap.entries())
        .sort(([a], [b]) => a - b)
        .map(([seasonNumber, episodes]) => ({
          seasonNumber,
          seasonLabel: seasonNumber === 0 ? 'Specials' : `Season ${seasonNumber}`,
          episodes,
          totalBytes: episodes.reduce((sum, ep) => sum + (ep.file_size || 0), 0),
        }));

      const totalBytes = visibleDets.reduce((sum, d) => sum + (d.file_size || 0), 0);
      const latestTimestamp = allDets.reduce(
        (maxTs, d) => Math.max(maxTs, d.posted_at || d.detected_at || d.updated_at || 0),
        0
      );
      const leadDetection =
        allDets.find((d) => d.status !== 'watched') ||
        [...allDets].sort((a, b) => (b.updated_at || 0) - (a.updated_at || 0))[0] ||
        null;

      return {
        id: rule?.id || key,
        title: showTitle,
        rule,
        allCount: allDets.length,
        activeCount,
        watchedCount,
        visibleCount: visibleDets.length,
        seasons,
        totalBytes,
        latestTimestamp,
        latestDateFormatted: latestTimestamp ? formatMediaDate(latestTimestamp) : '',
        leadDetection,
      };
    });

    return groups.sort((a, b) => {
      if ((a.activeCount > 0) !== (b.activeCount > 0)) {
        return a.activeCount > 0 ? -1 : 1;
      }
      if (b.latestTimestamp !== a.latestTimestamp) {
        return b.latestTimestamp - a.latestTimestamp;
      }
      const aEnabled = a.rule?.enabled ?? true;
      const bEnabled = b.rule?.enabled ?? true;
      if (aEnabled !== bEnabled) {
        return aEnabled ? -1 : 1;
      }
      return a.title.localeCompare(b.title);
    });
  }, [detections, rules, showWatchedHistory, recentlyAutoWatched]);

  const activeShow = useMemo(() => {
    if (showGroups.length === 0) return null;
    const targetId = selectedRuleFilter || selectedShowId;
    return (targetId ? showGroups.find((g) => g.id === targetId) : null) || showGroups[0];
  }, [showGroups, selectedRuleFilter, selectedShowId]);

  useEffect(() => {
    if (activeShow?.rule?.id) {
      void loadDiscoveryStatus(activeShow.rule.id);
    }
  }, [activeShow?.rule?.id, loadDiscoveryStatus]);

  const isBannerVisibleInActiveGrid = useMemo(() => {
    if (!autoWatchedBanner || !activeShow) return false;
    const currentSeasonNum = activeSeasons[activeShow.id] ?? activeShow.seasons[0]?.seasonNumber ?? 1;
    const currentSeason =
      activeShow.seasons.find((s) => s.seasonNumber === currentSeasonNum) || activeShow.seasons[0] || null;
    return Boolean(currentSeason?.episodes.some((d) => d.id === autoWatchedBanner.detectionId));
  }, [autoWatchedBanner, activeShow, activeSeasons]);

  const handlePickChat = (chat: ChatItem) => {
    const ch = chat.username ? `@${chat.username}` : String(chat.id);
    setSourceChannels((prev) => (prev.includes(ch) ? prev : [...prev, ch]));
  };

  if (compact) {
    const compactVisible = showAllCompactDetections ? activeDetections : activeDetections.slice(0, 4);
    return (
      <div className="p-2.5 rounded-xl border border-primary/25 bg-card/70 space-y-2 shrink-0">
        <div className="flex items-center justify-between gap-2">
          <button
            type="button"
            onClick={() => rules.length > 0 && setShowCompactRules((v) => !v)}
            aria-expanded={showCompactRules}
            className={`flex items-center gap-1.5 min-w-0 text-left ${rules.length > 0 ? 'cursor-pointer hover:text-primary' : ''}`}
          >
            <Tv className="w-3.5 h-3.5 text-primary shrink-0" />
            <span className="text-xs font-semibold truncate">Auto Watch Series ({rules.length})</span>
            {rules.length > 0 && (
              showCompactRules ? <ChevronUp className="w-3 h-3 text-muted-foreground shrink-0" /> : <ChevronDown className="w-3 h-3 text-muted-foreground shrink-0" />
            )}
            {activeDetections.length > 0 && (
              <Badge variant="default" className="text-[9px] h-4 px-1.5 shrink-0">
                {activeDetections.length} New
              </Badge>
            )}
          </button>
          <div className="flex items-center gap-1 shrink-0">
            <Button
              size="icon"
              variant="ghost"
              onClick={() => handleScanNow()}
              disabled={scanning || rules.length === 0}
              className="h-6 w-6 cursor-pointer"
              title="Scan Telegram now"
              aria-label="Scan tracked series now"
            >
              <RefreshCw className={`w-3 h-3 ${scanning ? 'animate-spin' : ''}`} />
            </Button>
            <Button
              size="icon"
              variant="ghost"
              onClick={() => {
                if (showAddForm) {
                  resetForm();
                  setShowAddForm(false);
                } else {
                  resetForm();
                  setShowAddForm(true);
                }
              }}
              className="h-6 w-6 cursor-pointer"
              title={showAddForm ? 'Close track series form' : 'Track upcoming series'}
              aria-label={showAddForm ? 'Close track series form' : 'Track upcoming series'}
            >
              {showAddForm ? <X className="w-3 h-3 text-primary" /> : <Plus className="w-3 h-3 text-primary" />}
            </Button>
          </div>
        </div>

      {showDiscoveryConfig && (
        <div className="shrink-0 p-3 rounded-xl border border-primary/25 bg-background/70 space-y-2.5">
          <div className="flex flex-wrap items-center justify-between gap-2">
            <div className="flex items-center gap-2">
              <Bot className="w-4 h-4 text-primary shrink-0" />
              <span className="text-xs font-semibold text-foreground">Search Bots &amp; Auto-Join Discovery</span>
            </div>
            <div className="flex items-center gap-1.5">
              <Button
                type="button"
                size="sm"
                variant="ghost"
                disabled={discoveryLoadingBots}
                onClick={() => void loadDiscoveryConfig(true)}
                className="h-7 px-2 text-[11px] gap-1 cursor-pointer"
              >
                <RefreshCw className={`w-3 h-3 ${discoveryLoadingBots ? 'animate-spin' : ''}`} />
                <span>Refresh Bots</span>
              </Button>
              <Button
                type="button"
                size="sm"
                variant="default"
                disabled={discoverySaving}
                onClick={() => void handleSaveDiscoveryConfig()}
                className="h-7 px-2.5 text-[11px] gap-1 cursor-pointer"
              >
                <Check className="w-3 h-3" />
                <span>{discoverySaving ? 'Saving...' : 'Save'}</span>
              </Button>
            </div>
          </div>

          <div className="space-y-1.5">
            <p className="text-[11px] text-muted-foreground">
              Select Telegram search bots to query when tracking a new show or clicking Discover.
            </p>
            {discoveryLoadingBots ? (
              <div className="text-[11px] text-muted-foreground py-1">Loading bot dialogs...</div>
            ) : discoveryBots.length === 0 ? (
              <div className="text-[11px] text-muted-foreground py-1">
                No bot dialogs detected. Start a chat with a search bot in Telegram, then click Refresh Bots.
              </div>
            ) : (
              <div className="flex flex-wrap gap-1.5 max-h-28 overflow-y-auto pr-1">
                {discoveryBots.map((bot) => {
                  const botId = String(bot.id);
                  const checked = selectedBotIds.includes(botId);
                  return (
                    <label
                      key={botId}
                      className={`inline-flex items-center gap-1.5 text-[11px] px-2.5 py-1 rounded-lg border cursor-pointer transition-colors ${
                        checked
                          ? 'border-primary/50 bg-primary/10 text-primary font-medium'
                          : 'border-border/60 bg-card/60 text-muted-foreground hover:text-foreground'
                      }`}
                    >
                      <Checkbox
                        checked={checked}
                        onCheckedChange={() => handleToggleDiscoveryBot(botId)}
                        className="h-3.5 w-3.5"
                      />
                      <span className="truncate max-w-[180px]">{bot.title || bot.username || botId}</span>
                      {bot.username && (
                        <span className="text-[10px] opacity-70">@{bot.username}</span>
                      )}
                    </label>
                  );
                })}
              </div>
            )}
          </div>

          <div className="flex flex-wrap items-center justify-between gap-3 pt-2 border-t border-border/30">
            <label className="inline-flex items-center gap-2 text-[11px] text-foreground cursor-pointer">
              <Checkbox
                checked={publicOnly}
                onCheckedChange={(v) => setPublicOnly(Boolean(v))}
                className="h-3.5 w-3.5"
              />
              <ShieldCheck className="w-3.5 h-3.5 text-emerald-600 dark:text-emerald-400 shrink-0" />
              <span>Public chats only (skip private t.me/+ join&rarr;leave)</span>
            </label>
            <label className="inline-flex items-center gap-1.5 text-[11px] text-muted-foreground">
              <span>Stale re-discovery:</span>
              <select
                value={staleDays}
                onChange={(e) => setStaleDays(Math.min(7, Math.max(5, Number(e.target.value) || 5)))}
                className="h-7 rounded-md border border-border/60 bg-background px-2 text-[11px] text-foreground"
                aria-label="Stale re-discovery threshold in days"
              >
                <option value={5}>5 days (default)</option>
                <option value={6}>6 days</option>
                <option value={7}>7 days</option>
              </select>
            </label>
          </div>
        </div>
      )}

      {(lastScanNotice || status?.last_sweep_at || status?.last_scan_stats?.last_error) && (() => {
        const stats = lastScanNotice
          ? {
              scannedChats: lastScanNotice.scannedChats ?? status?.last_scan_stats?.scanned_chats,
              globalHits: lastScanNotice.globalHits ?? status?.last_scan_stats?.global_hits,
              matched: lastScanNotice.matched ?? status?.last_scan_stats?.matched,
              timestamp: lastScanNotice.timestamp,
              reason: lastScanNotice.reason,
              cooldownRemaining: lastScanNotice.cooldownRemaining,
              error: lastScanNotice.error ?? status?.last_scan_stats?.last_error,
            }
          : {
              scannedChats: status?.last_scan_stats?.scanned_chats,
              globalHits: status?.last_scan_stats?.global_hits,
              matched: status?.last_scan_stats?.matched,
              timestamp: status?.last_sweep_at || 0,
              reason: null as string | null,
              cooldownRemaining: undefined as number | undefined,
              error: status?.last_scan_stats?.last_error || null,
            };

        const isWarning = stats.reason === 'flood_wait_cooldown' || Boolean(stats.error);
        const relTime = stats.timestamp ? formatTimeAgo(stats.timestamp) : '';

        return (
          <div
            className={`shrink-0 px-3 py-1.5 rounded-lg border text-[11px] flex flex-wrap items-center justify-between gap-2 font-mono ${
              isWarning
                ? 'bg-amber-500/10 border-amber-500/30 text-amber-800 dark:text-amber-300'
                : 'bg-muted/35 border-border/50 text-muted-foreground'
            }`}
          >
            <div className="flex flex-wrap items-center gap-x-2 gap-y-0.5 min-w-0">
              <span className="font-semibold text-foreground/90">Last Scan:</span>
              {stats.reason === 'flood_wait_cooldown' ? (
                <span>Cooldown ({stats.cooldownRemaining || 30}s FloodWait)</span>
              ) : stats.error ? (
                <span className="truncate">{stats.error}</span>
              ) : (
                <>
                  {typeof stats.scannedChats === 'number' && <span>{stats.scannedChats} chats</span>}
                  {typeof stats.globalHits === 'number' && stats.globalHits > 0 && (
                    <span>• {stats.globalHits} search hits</span>
                  )}
                  {typeof stats.matched === 'number' && (
                    <span className={stats.matched > 0 ? 'text-emerald-700 dark:text-emerald-400 font-semibold' : ''}>
                      • {stats.matched} matched
                    </span>
                  )}
                </>
              )}
            </div>
            {relTime && <span className="shrink-0 opacity-80">{relTime}</span>}
          </div>
        );
      })()}

      {autoWatchedBanner && !isBannerVisibleInActiveGrid && (
        <div className="shrink-0 px-3 py-2 rounded-xl border border-emerald-500/35 bg-emerald-500/10 text-emerald-900 dark:text-emerald-200 text-xs flex items-center justify-between gap-2">
          <div className="flex items-center gap-2 min-w-0">
            <CheckCircle2 className="w-4 h-4 text-emerald-600 dark:text-emerald-400 shrink-0" />
            <span className="truncate">
              Marked <span className="font-semibold">{autoWatchedBanner.seriesTitle}</span>
              {autoWatchedBanner.episodeLabel ? ` ${autoWatchedBanner.episodeLabel}` : ''} watched (≥90% playback).
            </span>
          </div>
          <div className="flex items-center gap-1.5 shrink-0">
            <Button
              size="sm"
              variant="outline"
              disabled={busyActionId !== null}
              onClick={() => void handleUndoAutoWatched(autoWatchedBanner.detectionId)}
              className="h-6 px-2 text-[11px] gap-1 border-emerald-500/40 hover:bg-emerald-500/20 cursor-pointer"
            >
              <Undo2 className="w-3 h-3" />
              <span>Undo</span>
            </Button>
            <button
              type="button"
              onClick={() => setAutoWatchedBanner(null)}
              aria-label="Dismiss auto-watched notice"
              className="p-1 text-emerald-700/70 dark:text-emerald-300/70 hover:text-foreground cursor-pointer"
            >
              <X className="w-3.5 h-3.5" />
            </button>
          </div>
        </div>
      )}

      {loadError && (
          <div className="p-2 rounded-lg bg-destructive/10 border border-destructive/20 text-destructive text-[11px] flex items-center justify-between gap-2">
            <span className="truncate">{loadError}</span>
            <Button size="sm" variant="outline" onClick={loadState} className="h-6 px-2 text-[10px] shrink-0 cursor-pointer">
              Retry
            </Button>
          </div>
        )}

        {showAddForm && (
          <form onSubmit={handleSaveRule} className="space-y-1.5 pt-1 border-t border-border/40">
            <Input
              aria-label="Series title"
              placeholder="Show title (e.g. Heart Beat)"
              value={title}
              onChange={(e) => setTitle(e.target.value)}
              className="h-7 text-xs"
            />
            <div className="grid grid-cols-2 gap-1.5">
              <Input
                aria-label="Latest seen season"
                type="number"
                min={0}
                placeholder="Season"
                value={lastSeason}
                onChange={(e) => setLastSeason(e.target.value)}
                className="h-7 text-xs"
              />
              <Input
                aria-label="Latest seen episode"
                type="number"
                min={0}
                placeholder="After Ep"
                value={lastEpisode}
                onChange={(e) => setLastEpisode(e.target.value)}
                className="h-7 text-xs"
              />
            </div>
            <div className="grid grid-cols-2 gap-1.5">
              <select
                aria-label="Minimum quality"
                value={minQuality}
                onChange={(e) => setMinQuality(Number(e.target.value))}
                className="h-7 rounded-md border border-input bg-background text-foreground px-1.5 text-[11px] cursor-pointer"
              >
                {MIN_QUALITY_OPTIONS.map((opt) => (
                  <option key={opt.value} value={opt.value}>{opt.label}</option>
                ))}
              </select>
              <label className="inline-flex items-center gap-1.5 text-[11px] px-1 cursor-pointer">
                <Checkbox checked={autoDownload} onCheckedChange={(v) => setAutoDownload(Boolean(v))} />
                <span>Auto FDM</span>
              </label>
            </div>
            <div className="text-[10px] text-primary/90 font-mono px-0.5">
              {formatNextPreview(lastSeason, lastEpisode)}
            </div>
            <Button type="submit" size="sm" disabled={scanning} className="w-full h-7 text-[11px] cursor-pointer">
              {scanning ? 'Saving & Scanning...' : editingRuleId ? 'Update & Scan Now' : 'Track & Scan Now'}
            </Button>
          </form>
        )}

        {showCompactRules && rules.length > 0 && (
          <div className="space-y-1 pt-1 border-t border-border/40 max-h-44 overflow-y-auto scrollbar-thin">
            {rules.map((rule) => (
              <div key={rule.id} className="flex items-center justify-between gap-1.5 px-2 py-1 rounded-md bg-muted/40 text-[11px]">
                <div className="min-w-0 flex-1 flex items-center gap-1.5">
                  <span className={`font-medium truncate ${rule.enabled ? 'text-foreground' : 'text-muted-foreground line-through'}`}>
                    {rule.title}
                  </span>
                  <span className="text-[9px] font-mono text-primary shrink-0">
                    &gt;{formatCutoffBadge(rule.last_season, rule.last_episode)}
                  </span>
                </div>
                <div className="flex items-center gap-0.5 shrink-0">
                  <button
                    type="button"
                    disabled={busyActionId !== null}
                    onClick={() => startEditRule(rule)}
                    aria-label={`Edit ${rule.title}`}
                    title="Edit target episode & settings"
                    className="p-1 text-muted-foreground hover:text-primary cursor-pointer disabled:opacity-50"
                  >
                    <Pencil className="w-3 h-3" />
                  </button>
                  <button
                    type="button"
                    disabled={busyActionId !== null}
                    onClick={() => handleToggleRuleField(rule, 'enabled')}
                    aria-label={rule.enabled ? `Pause ${rule.title}` : `Resume ${rule.title}`}
                    className="p-1 text-muted-foreground hover:text-foreground cursor-pointer disabled:opacity-50"
                  >
                    {rule.enabled ? <Pause className="w-3 h-3 text-amber-600 dark:text-amber-400" /> : <Play className="w-3 h-3 text-emerald-600 dark:text-emerald-400" />}
                  </button>
                  {confirmDeleteRuleId === rule.id ? (
                    <button
                      type="button"
                      disabled={busyActionId !== null}
                      onClick={() => handleDeleteRule(rule)}
                      className="px-1.5 py-0.5 rounded bg-destructive text-destructive-foreground text-[9px] font-semibold cursor-pointer"
                    >
                      Del
                    </button>
                  ) : (
                    <button
                      type="button"
                      disabled={busyActionId !== null}
                      onClick={() => setConfirmDeleteRuleId(rule.id)}
                      aria-label={`Remove ${rule.title}`}
                      className="p-1 text-muted-foreground hover:text-destructive cursor-pointer disabled:opacity-50"
                    >
                      <Trash2 className="w-3 h-3" />
                    </button>
                  )}
                </div>
              </div>
            ))}
          </div>
        )}

        {compactVisible.map((det) => (
          <div key={det.id} className="p-2 rounded-lg border border-border/50 bg-background/60 space-y-1.5">
            <div className="flex items-center justify-between gap-1">
              <span className="text-[11px] font-semibold truncate">
                {det.series_title} {det.episode_label}
              </span>
              <Badge variant="outline" className="text-[9px] h-4 px-1 shrink-0 border-primary/30 text-primary">
                {det.quality_label}
              </Badge>
            </div>
            <div className="flex flex-wrap items-center gap-1">
              <Button size="sm" variant="default" onClick={() => handlePlay(det)} className="h-6 text-[10px] flex-1 min-w-[46px] cursor-pointer">
                Play
              </Button>
              <Button size="sm" variant="secondary" onClick={() => handleLaunchVlc(det)} className="h-6 text-[10px] px-2 cursor-pointer">
                VLC
              </Button>
              <Button
                size="sm"
                variant="secondary"
                disabled={busyActionId === `${det.id}_download`}
                onClick={() => handleDetectionAction(det, 'download')}
                className="h-6 text-[10px] px-1.5 cursor-pointer"
                title="Send to FDM"
                aria-label={`Send ${det.series_title} ${det.episode_label} to FDM`}
              >
                <Download className="w-2.5 h-2.5" />
              </Button>
              {!det.saved_to_me && (
                <Button
                  size="sm"
                  variant="outline"
                  disabled={busyActionId === `${det.id}_save_me`}
                  onClick={() => handleDetectionAction(det, 'save_me')}
                  className="h-6 text-[10px] px-1.5 cursor-pointer"
                  title="Forward to Saved Messages"
                  aria-label={`Save ${det.series_title} ${det.episode_label} to Saved Messages`}
                >
                  Me
                </Button>
              )}
              <Button
                size="sm"
                variant="outline"
                disabled={busyActionId === `${det.id}_watched`}
                onClick={() => handleDetectionAction(det, 'watched')}
                className="h-6 text-[10px] px-1.5 text-emerald-700 dark:text-emerald-400 cursor-pointer"
                title="Mark watched"
                aria-label={`Mark ${det.series_title} ${det.episode_label} watched`}
              >
                <Check className="w-2.5 h-2.5" />
              </Button>
            </div>
          </div>
        ))}
        {activeDetections.length > 4 && (
          <button
            type="button"
            onClick={() => setShowAllCompactDetections((v) => !v)}
            className="w-full text-center text-[10px] text-primary hover:underline py-0.5 cursor-pointer"
          >
            {showAllCompactDetections ? 'Show fewer' : `Show all ${activeDetections.length} episodes`}
          </button>
        )}
      </div>
    );
  }

  return (
    <div className="p-4 sm:p-5 rounded-2xl border border-border/60 bg-card/65 backdrop-blur-md shadow-sm flex flex-col gap-3 lg:flex-1 lg:min-h-0 lg:overflow-hidden">
      <div className="shrink-0 flex flex-col sm:flex-row items-start sm:items-center justify-between gap-3">
        <div className="flex items-center gap-3 min-w-0">
          <div className="w-10 h-10 rounded-xl bg-primary/10 text-primary flex items-center justify-center shrink-0">
            <Tv className="w-5 h-5" />
          </div>
          <div className="min-w-0">
            <div className="flex items-center gap-2 flex-wrap">
              <h2 className="text-sm font-semibold text-foreground">Auto Watch Series &amp; Best-Quality Picker</h2>
              <Badge
                variant="outline"
                className={`text-[10px] ${
                  status?.running
                    ? 'bg-emerald-500/15 text-emerald-700 dark:text-emerald-400 border-emerald-500/30'
                    : 'bg-muted/50 text-muted-foreground'
                }`}
              >
                {status?.running ? `Live + ${Math.round((status.scan_interval_secs || 300) / 60)}m Auto Scan` : 'Ready'}
              </Badge>
              {status?.last_sweep_at ? (
                <span className="text-[10px] text-muted-foreground font-mono">
                  Last scan {formatTimeAgo(status.last_sweep_at)}
                  {status.last_scan_stats?.scanned_chats ? ` • ${status.last_scan_stats.scanned_chats} chats` : ''}
                </span>
              ) : null}
            </div>
            <p className="text-xs text-muted-foreground mt-0.5">
              Watches live messages, recent &amp; archived chats, and Telegram global search for episodes strictly after your target cutoff.
            </p>
          </div>
        </div>

        <div className="flex items-center gap-2 shrink-0 flex-wrap">
          <Button
            variant={showDiscoveryConfig ? 'secondary' : 'outline'}
            size="sm"
            onClick={() => {
              const next = !showDiscoveryConfig;
              setShowDiscoveryConfig(next);
              if (next) void loadDiscoveryConfig(true);
            }}
            className="h-9 text-xs gap-1.5 cursor-pointer"
          >
            <Bot className="w-3.5 h-3.5" />
            <span>Search Bots</span>
            {selectedBotIds.length > 0 && (
              <Badge variant="secondary" className="text-[9px] h-4 px-1 ml-0.5">
                {selectedBotIds.length}
              </Badge>
            )}
          </Button>
          <Button
            variant="outline"
            size="sm"
            onClick={() => handleScanNow()}
            disabled={scanning || rules.length === 0}
            className="h-9 text-xs gap-1.5 cursor-pointer"
          >
            <RefreshCw className={`w-3.5 h-3.5 ${scanning ? 'animate-spin' : ''}`} />
            <span>{scanning ? 'Scanning...' : 'Scan Now'}</span>
          </Button>
          <Button
            variant="default"
            size="sm"
            onClick={() => {
              if (showAddForm) {
                resetForm();
                setShowAddForm(false);
              } else {
                resetForm();
                setShowAddForm(true);
              }
            }}
            className="h-9 text-xs gap-1.5 cursor-pointer"
          >
            {showAddForm ? <X className="w-3.5 h-3.5" /> : <Plus className="w-3.5 h-3.5" />}
            <span>{showAddForm ? 'Close Form' : 'Track Show'}</span>
          </Button>
        </div>
      </div>

      {showDiscoveryConfig && (
        <div className="shrink-0 p-3 rounded-xl border border-primary/25 bg-background/70 space-y-2.5">
          <div className="flex flex-wrap items-center justify-between gap-2">
            <div className="flex items-center gap-2">
              <Bot className="w-4 h-4 text-primary shrink-0" />
              <span className="text-xs font-semibold text-foreground">Search Bots &amp; Auto-Join Discovery</span>
            </div>
            <div className="flex items-center gap-1.5">
              <Button
                type="button"
                size="sm"
                variant="ghost"
                disabled={discoveryLoadingBots}
                onClick={() => void loadDiscoveryConfig(true)}
                className="h-7 px-2 text-[11px] gap-1 cursor-pointer"
              >
                <RefreshCw className={`w-3 h-3 ${discoveryLoadingBots ? 'animate-spin' : ''}`} />
                <span>Refresh Bots</span>
              </Button>
              <Button
                type="button"
                size="sm"
                variant="default"
                disabled={discoverySaving}
                onClick={() => void handleSaveDiscoveryConfig()}
                className="h-7 px-2.5 text-[11px] gap-1 cursor-pointer"
              >
                <Check className="w-3 h-3" />
                <span>{discoverySaving ? 'Saving...' : 'Save'}</span>
              </Button>
            </div>
          </div>

          <div className="space-y-1.5">
            <p className="text-[11px] text-muted-foreground">
              Select Telegram search bots to query when tracking a new show or clicking Discover.
            </p>
            {discoveryLoadingBots ? (
              <div className="text-[11px] text-muted-foreground py-1">Loading bot dialogs...</div>
            ) : discoveryBots.length === 0 ? (
              <div className="text-[11px] text-muted-foreground py-1">
                No bot dialogs detected. Start a chat with a search bot in Telegram, then click Refresh Bots.
              </div>
            ) : (
              <div className="flex flex-wrap gap-1.5 max-h-28 overflow-y-auto pr-1">
                {discoveryBots.map((bot) => {
                  const botId = String(bot.id);
                  const checked = selectedBotIds.includes(botId);
                  return (
                    <label
                      key={botId}
                      className={`inline-flex items-center gap-1.5 text-[11px] px-2.5 py-1 rounded-lg border cursor-pointer transition-colors ${
                        checked
                          ? 'border-primary/50 bg-primary/10 text-primary font-medium'
                          : 'border-border/60 bg-card/60 text-muted-foreground hover:text-foreground'
                      }`}
                    >
                      <Checkbox
                        checked={checked}
                        onCheckedChange={() => handleToggleDiscoveryBot(botId)}
                        className="h-3.5 w-3.5"
                      />
                      <span className="truncate max-w-[180px]">{bot.title || bot.username || botId}</span>
                      {bot.username && (
                        <span className="text-[10px] opacity-70">@{bot.username}</span>
                      )}
                    </label>
                  );
                })}
              </div>
            )}
          </div>

          <div className="flex flex-wrap items-center justify-between gap-3 pt-2 border-t border-border/30">
            <label className="inline-flex items-center gap-2 text-[11px] text-foreground cursor-pointer">
              <Checkbox
                checked={publicOnly}
                onCheckedChange={(v) => setPublicOnly(Boolean(v))}
                className="h-3.5 w-3.5"
              />
              <ShieldCheck className="w-3.5 h-3.5 text-emerald-600 dark:text-emerald-400 shrink-0" />
              <span>Public chats only (skip private t.me/+ join&rarr;leave)</span>
            </label>
            <label className="inline-flex items-center gap-1.5 text-[11px] text-muted-foreground">
              <span>Stale re-discovery:</span>
              <select
                value={staleDays}
                onChange={(e) => setStaleDays(Math.min(7, Math.max(5, Number(e.target.value) || 5)))}
                className="h-7 rounded-md border border-border/60 bg-background px-2 text-[11px] text-foreground"
                aria-label="Stale re-discovery threshold in days"
              >
                <option value={5}>5 days (default)</option>
                <option value={6}>6 days</option>
                <option value={7}>7 days</option>
              </select>
            </label>
          </div>
        </div>
      )}

      {(lastScanNotice || status?.last_sweep_at || status?.last_scan_stats?.last_error) && (() => {
        const stats = lastScanNotice
          ? {
              scannedChats: lastScanNotice.scannedChats ?? status?.last_scan_stats?.scanned_chats,
              globalHits: lastScanNotice.globalHits ?? status?.last_scan_stats?.global_hits,
              matched: lastScanNotice.matched ?? status?.last_scan_stats?.matched,
              timestamp: lastScanNotice.timestamp,
              reason: lastScanNotice.reason,
              cooldownRemaining: lastScanNotice.cooldownRemaining,
              error: lastScanNotice.error ?? status?.last_scan_stats?.last_error,
            }
          : {
              scannedChats: status?.last_scan_stats?.scanned_chats,
              globalHits: status?.last_scan_stats?.global_hits,
              matched: status?.last_scan_stats?.matched,
              timestamp: status?.last_sweep_at || 0,
              reason: null as string | null,
              cooldownRemaining: undefined as number | undefined,
              error: status?.last_scan_stats?.last_error || null,
            };

        const isWarning = stats.reason === 'flood_wait_cooldown' || Boolean(stats.error);
        const relTime = stats.timestamp ? formatTimeAgo(stats.timestamp) : '';

        return (
          <div
            className={`shrink-0 px-3 py-1.5 rounded-lg border text-[11px] flex flex-wrap items-center justify-between gap-2 font-mono ${
              isWarning
                ? 'bg-amber-500/10 border-amber-500/30 text-amber-800 dark:text-amber-300'
                : 'bg-muted/35 border-border/50 text-muted-foreground'
            }`}
          >
            <div className="flex flex-wrap items-center gap-x-2 gap-y-0.5 min-w-0">
              <span className="font-semibold text-foreground/90">Last Scan:</span>
              {stats.reason === 'flood_wait_cooldown' ? (
                <span>Cooldown ({stats.cooldownRemaining || 30}s FloodWait)</span>
              ) : stats.error ? (
                <span className="truncate">{stats.error}</span>
              ) : (
                <>
                  {typeof stats.scannedChats === 'number' && <span>{stats.scannedChats} chats</span>}
                  {typeof stats.globalHits === 'number' && stats.globalHits > 0 && (
                    <span>• {stats.globalHits} search hits</span>
                  )}
                  {typeof stats.matched === 'number' && (
                    <span className={stats.matched > 0 ? 'text-emerald-700 dark:text-emerald-400 font-semibold' : ''}>
                      • {stats.matched} matched
                    </span>
                  )}
                </>
              )}
            </div>
            {relTime && <span className="shrink-0 opacity-80">{relTime}</span>}
          </div>
        );
      })()}

      {autoWatchedBanner && !isBannerVisibleInActiveGrid && (
        <div className="shrink-0 px-3 py-2 rounded-xl border border-emerald-500/35 bg-emerald-500/10 text-emerald-900 dark:text-emerald-200 text-xs flex items-center justify-between gap-2">
          <div className="flex items-center gap-2 min-w-0">
            <CheckCircle2 className="w-4 h-4 text-emerald-600 dark:text-emerald-400 shrink-0" />
            <span className="truncate">
              Marked <span className="font-semibold">{autoWatchedBanner.seriesTitle}</span>
              {autoWatchedBanner.episodeLabel ? ` ${autoWatchedBanner.episodeLabel}` : ''} watched (≥90% playback).
            </span>
          </div>
          <div className="flex items-center gap-1.5 shrink-0">
            <Button
              size="sm"
              variant="outline"
              disabled={busyActionId !== null}
              onClick={() => void handleUndoAutoWatched(autoWatchedBanner.detectionId)}
              className="h-6 px-2 text-[11px] gap-1 border-emerald-500/40 hover:bg-emerald-500/20 cursor-pointer"
            >
              <Undo2 className="w-3 h-3" />
              <span>Undo</span>
            </Button>
            <button
              type="button"
              onClick={() => setAutoWatchedBanner(null)}
              aria-label="Dismiss auto-watched notice"
              className="p-1 text-emerald-700/70 dark:text-emerald-300/70 hover:text-foreground cursor-pointer"
            >
              <X className="w-3.5 h-3.5" />
            </button>
          </div>
        </div>
      )}

      {loadError && (
        <div className="shrink-0 p-3 rounded-xl bg-destructive/10 border border-destructive/20 text-destructive text-xs flex items-center justify-between gap-2">
          <span className="flex items-center gap-2 min-w-0">
            <AlertCircle className="w-4 h-4 shrink-0" />
            <span className="truncate">{loadError}</span>
          </span>
          <Button size="sm" variant="outline" onClick={loadState} className="h-7 px-2.5 text-xs shrink-0 cursor-pointer">
            Retry
          </Button>
        </div>
      )}

      {showAddForm && (
        <form onSubmit={handleSaveRule} className="shrink-0 p-4 rounded-xl border border-primary/30 bg-background/70 space-y-3 lg:max-h-[45%] lg:overflow-y-auto scrollbar-thin">
          <div className="flex items-center justify-between gap-2">
            <span className="text-xs font-semibold text-foreground">
              {editingRuleId ? `Edit Watch Rule: ${title}` : 'Add New Series Watch Rule'}
            </span>
            <span className="text-[11px] font-mono text-primary">
              {formatNextPreview(lastSeason, lastEpisode)}
            </span>
          </div>

          <div className="grid grid-cols-1 md:grid-cols-4 gap-3">
            <div className="md:col-span-2 space-y-1">
              <label htmlFor="sw-title" className="text-[11px] font-medium text-muted-foreground">Series / Show Title</label>
              <Input
                id="sw-title"
                placeholder="e.g. Heart Beat"
                value={title}
                onChange={(e) => setTitle(e.target.value)}
                className="h-8 text-xs"
              />
            </div>
            <div className="space-y-1">
              <label htmlFor="sw-season" className="text-[11px] font-medium text-muted-foreground">Target Season</label>
              <Input
                id="sw-season"
                type="number"
                min={0}
                max={99}
                value={lastSeason}
                onChange={(e) => setLastSeason(e.target.value)}
                className="h-8 text-xs"
              />
            </div>
            <div className="space-y-1">
              <label htmlFor="sw-episode" className="text-[11px] font-medium text-muted-foreground">After Episode (Cutoff)</label>
              <Input
                id="sw-episode"
                type="number"
                min={0}
                max={9999}
                value={lastEpisode}
                onChange={(e) => setLastEpisode(e.target.value)}
                className="h-8 text-xs"
              />
            </div>
          </div>

          <div className="grid grid-cols-1 md:grid-cols-3 gap-3">
            <div className="space-y-1">
              <label htmlFor="sw-pref-q" className="text-[11px] font-medium text-muted-foreground">Quality Picker Mode</label>
              <select
                id="sw-pref-q"
                value={preferredQuality}
                onChange={(e) => setPreferredQuality(Number(e.target.value))}
                className="w-full h-8 rounded-md border border-input bg-background text-foreground px-2.5 text-xs focus:outline-none focus:ring-1 focus:ring-primary cursor-pointer"
              >
                {QUALITY_TARGET_OPTIONS.map((opt) => (
                  <option key={opt.value} value={opt.value} className="bg-card text-foreground">
                    {opt.label}
                  </option>
                ))}
              </select>
            </div>
            <div className="space-y-1">
              <label htmlFor="sw-min-q" className="text-[11px] font-medium text-muted-foreground">Minimum Resolution</label>
              <select
                id="sw-min-q"
                value={minQuality}
                onChange={(e) => setMinQuality(Number(e.target.value))}
                className="w-full h-8 rounded-md border border-input bg-background text-foreground px-2.5 text-xs focus:outline-none focus:ring-1 focus:ring-primary cursor-pointer"
              >
                {MIN_QUALITY_OPTIONS.map((opt) => (
                  <option key={opt.value} value={opt.value} className="bg-card text-foreground">
                    {opt.label}
                  </option>
                ))}
              </select>
            </div>
            <div className="space-y-1">
              <label htmlFor="sw-aliases" className="text-[11px] font-medium text-muted-foreground">Aliases (optional, comma separated)</label>
              <Input
                id="sw-aliases"
                placeholder="e.g. HeartBeat Tamil, HB S03"
                value={aliasesInput}
                onChange={(e) => setAliasesInput(e.target.value)}
                className="h-8 text-xs"
              />
            </div>
          </div>

          <div className="flex flex-wrap items-center justify-between gap-3 pt-1">
            <div className="flex flex-wrap items-center gap-3 text-xs">
              <label htmlFor="sw-auto-notify" className="inline-flex items-center gap-1.5 cursor-pointer">
                <Checkbox id="sw-auto-notify" checked={autoNotify} onCheckedChange={(v) => setAutoNotify(Boolean(v))} />
                <span>UI &amp; Desktop Notify</span>
              </label>
              <label htmlFor="sw-auto-save" className="inline-flex items-center gap-1.5 cursor-pointer">
                <Checkbox id="sw-auto-save" checked={autoSaveMe} onCheckedChange={(v) => setAutoSaveMe(Boolean(v))} />
                <span>Auto-Save to Saved Messages</span>
              </label>
              <label htmlFor="sw-auto-dl" className="inline-flex items-center gap-1.5 cursor-pointer">
                <Checkbox id="sw-auto-dl" checked={autoDownload} onCheckedChange={(v) => setAutoDownload(Boolean(v))} />
                <span>Auto-Download (FDM)</span>
              </label>
              <div className="inline-flex items-center gap-1.5">
                <label htmlFor="sw-wait-win" className="text-muted-foreground">Wait Window:</label>
                <select
                  id="sw-wait-win"
                  value={qualityWaitSecs}
                  onChange={(e) => setQualityWaitSecs(Number(e.target.value))}
                  className="h-7 rounded border border-input bg-background text-foreground px-1.5 text-[11px] focus:outline-none focus:ring-1 focus:ring-primary cursor-pointer"
                >
                  <option value={0} className="bg-card text-foreground">Instant</option>
                  <option value={25} className="bg-card text-foreground">25s Batch Best</option>
                  <option value={60} className="bg-card text-foreground">60s Batch Best</option>
                </select>
              </div>
            </div>

            <div className="flex items-center gap-2">
              <Button
                type="button"
                variant="outline"
                size="sm"
                onClick={() => setChannelPickerOpen(true)}
                className="h-8 text-xs gap-1 cursor-pointer"
              >
                <Plus className="w-3 h-3" />
                <span>{sourceChannels.length ? `${sourceChannels.length} Chat(s)` : 'Scope Chats (All)'}</span>
              </Button>
              <Button type="submit" size="sm" disabled={scanning} className="h-8 text-xs px-4 cursor-pointer">
                {scanning ? 'Saving & Scanning...' : editingRuleId ? 'Save & Scan Now' : 'Start Watching'}
              </Button>
            </div>
          </div>

          {sourceChannels.length > 0 && (
            <div className="flex flex-wrap gap-1.5">
              {sourceChannels.map((ch) => (
                <span key={ch} className="inline-flex items-center gap-1 text-[11px] px-2 py-0.5 rounded-md bg-muted border border-border font-mono">
                  {ch}
                  <button
                    type="button"
                    onClick={() => setSourceChannels((prev) => prev.filter((x) => x !== ch))}
                    aria-label={`Remove ${ch} from watched channels`}
                    title={`Remove ${ch}`}
                    className="text-muted-foreground hover:text-destructive cursor-pointer"
                  >
                    <X className="w-3 h-3" />
                  </button>
                </span>
              ))}
            </div>
          )}
        </form>
      )}

      {showGroups.length === 0 ? (
        <div className="p-4 rounded-xl border border-dashed border-border/70 bg-background/40 text-xs text-muted-foreground flex items-center justify-between gap-3">
          <span>No shows tracked yet. Click &quot;Track Show&quot; or &quot;Track Next&quot; from Cinema Web Series to watch upcoming episodes automatically.</span>
        </div>
      ) : (
        <div className="pt-2 border-t border-border/40 flex flex-col lg:flex-1 lg:min-h-0 lg:overflow-hidden">
          <MediaSplitPane
            fillHeight
            leftWidthClassName="lg:w-60 xl:w-72 2xl:w-80"
            leftListClassName="pb-2"
            rightClassName="pb-6"
            resetScrollKey={activeShow?.id ?? null}
            leftHeader={
              <>
                <span className="text-xs font-semibold text-foreground">Tracked Shows ({showGroups.length})</span>
                <div className="flex items-center gap-1.5 shrink-0">
                  {activeDetections.length > 0 && (
                    <Badge variant="secondary" className="text-[9px] h-4 px-1.5 font-mono">
                      {activeDetections.length} New
                    </Badge>
                  )}
                  {loading && <span className="text-[10px] text-muted-foreground">Refreshing...</span>}
                </div>
              </>
            }
            leftItems={showGroups.map((show) => {
              const isSelected = activeShow?.id === show.id;
              const seasonCount = show.seasons.length || (show.rule?.last_season ? Math.max(1, show.rule.last_season) : 1);
              const epCount = show.activeCount > 0 ? show.activeCount : show.allCount;
              const isEnabled = show.rule?.enabled ?? true;
              return (
                <MediaCollectionListItem
                  key={show.id}
                  selected={isSelected}
                  onClick={() => {
                    setSelectedShowId(show.id);
                    setSelectedRuleFilter(show.rule?.id ?? null);
                  }}
                  title={show.title}
                  titleAttr={show.title}
                  thumbUrl={show.leadDetection ? getDetectionThumbUrl(show.leadDetection) : undefined}
                  fallback={
                    <span className="text-[11px] font-bold tracking-tight text-primary/80 select-none">
                      {getSeriesInitials(show.title)}
                    </span>
                  }
                  metaParts={[
                    `${seasonCount}S`,
                    `${epCount}${epCount === 1 ? 'EP' : 'EPs'}`,
                  ]}
                  accentDate={show.latestDateFormatted || null}
                  statusIndicator={
                    show.rule ? (
                      <span
                        title={isEnabled ? 'Watching' : 'Paused'}
                        aria-label={isEnabled ? 'Watching' : 'Paused'}
                        className={`w-2 h-2 rounded-full shrink-0 ${
                          isEnabled ? 'bg-emerald-500' : 'bg-amber-500/75'
                        }`}
                      />
                    ) : undefined
                  }
                  className={!isEnabled ? 'opacity-70' : undefined}
                />
              );
            })}
            rightContent={
              activeShow ? (() => {
                const currentSeasonNum = activeSeasons[activeShow.id] ?? activeShow.seasons[0]?.seasonNumber ?? 1;
                const currentSeason =
                  activeShow.seasons.find((s) => s.seasonNumber === currentSeasonNum) || activeShow.seasons[0] || null;
                const activeRule = activeShow.rule;
                const fetchedS = activeRule ? (activeRule.fetched_season ?? activeRule.last_season) : 0;
                const fetchedE = activeRule ? (activeRule.fetched_episode ?? activeRule.last_episode) : 0;
                const hasAdvancedCursor = Boolean(
                  activeRule &&
                    (fetchedS > activeRule.last_season ||
                      (fetchedS === activeRule.last_season && fetchedE > activeRule.last_episode))
                );

                return (
                  <div className="space-y-4">
                    <div className="pb-3 border-b border-border/40 space-y-2.5">
                      <div className="flex flex-col sm:flex-row items-start sm:items-center justify-between gap-3">
                        <div className="flex items-center gap-3 min-w-0">
                          <div className="relative w-12 h-12 rounded-xl overflow-hidden bg-zinc-950 border border-border/60 shrink-0 flex items-center justify-center">
                            <span className="text-sm font-bold tracking-tight text-primary/80 select-none z-0">
                              {getSeriesInitials(activeShow.title)}
                            </span>
                            {activeShow.leadDetection && (
                              <img
                                src={getDetectionThumbUrl(activeShow.leadDetection)}
                                alt=""
                                aria-hidden="true"
                                className="absolute inset-0 z-[1] w-full h-full object-cover"
                                onError={(e) => {
                                  (e.currentTarget as HTMLElement).style.display = 'none';
                                }}
                              />
                            )}
                          </div>
                          <div className="min-w-0">
                            <div className="flex items-center gap-2 flex-wrap">
                              <h3 className="text-sm sm:text-base font-bold text-foreground truncate">
                                {activeShow.title}
                              </h3>
                              {activeRule && (
                                <Badge
                                  variant="outline"
                                  className={`text-[9px] h-4 px-1.5 font-medium ${
                                    activeRule.enabled
                                      ? 'border-emerald-500/35 text-emerald-700 dark:text-emerald-400 bg-emerald-500/10'
                                      : 'border-amber-500/35 text-amber-700 dark:text-amber-400 bg-amber-500/10'
                                  }`}
                                >
                                  {activeRule.enabled ? 'Active' : 'Paused'}
                                </Badge>
                              )}
                            </div>
                            <div className="flex items-center gap-2 text-xs text-muted-foreground mt-0.5 flex-wrap font-mono">
                              <Badge variant="outline" className="text-[10px] h-4.5 px-1.5 border-primary/30 text-primary font-semibold">
                                {activeShow.seasons.length || 1} {(activeShow.seasons.length || 1) === 1 ? 'Season' : 'Seasons'}
                              </Badge>
                              <span>{activeShow.visibleCount} {activeShow.visibleCount === 1 ? 'Episode' : 'Episodes'}</span>
                              {activeShow.totalBytes > 0 && (
                                <>
                                  <span>•</span>
                                  <span>{formatBytes(activeShow.totalBytes)}</span>
                                </>
                              )}
                              {activeShow.latestDateFormatted && (
                                <span className="flex items-center gap-1 text-primary">
                                  <Calendar className="w-3 h-3" />
                                  Latest: {activeShow.latestDateFormatted}
                                </span>
                              )}
                              {activeRule && (
                                <Badge variant="secondary" className="text-[10px] h-4.5 px-1.5 font-mono">
                                  &gt; {formatCutoffBadge(activeRule.last_season, activeRule.last_episode)}
                                </Badge>
                              )}
                              {hasAdvancedCursor && (
                                <Badge variant="outline" className="text-[9px] font-mono px-1.5 h-4.5 border-emerald-500/35 text-emerald-700 dark:text-emerald-400">
                                  Found {formatCutoffBadge(fetchedS, fetchedE)}
                                </Badge>
                              )}
                            </div>
                            {activeRule && (
                              <div className="text-[11px] text-muted-foreground mt-0.5 flex items-center gap-1.5 flex-wrap">
                                <span>{activeRule.preferred_quality ? `${activeRule.preferred_quality}p target` : 'Auto Best'}</span>
                                {activeRule.min_quality > 0 && <span>• Min {activeRule.min_quality}p</span>}
                                <span>• {activeRule.source_channels.length ? `${activeRule.source_channels.length} chat(s)` : 'All chats + search'}</span>
                              </div>
                            )}
                          </div>
                        </div>

                        <div className="flex items-center gap-1.5 flex-wrap shrink-0">
                          {activeRule && (
                            <Button
                              size="sm"
                              variant="outline"
                              disabled={discoveringRuleId === activeRule.id}
                              onClick={() => void handleRunDiscovery(activeRule.id, activeShow.title)}
                              className="h-8 px-2.5 text-xs gap-1.5 font-medium cursor-pointer"
                              title="Query configured search bots and auto-join matching chats"
                            >
                              <Search className={`w-3.5 h-3.5 ${discoveringRuleId === activeRule.id ? 'animate-pulse' : ''}`} />
                              <span>{discoveringRuleId === activeRule.id ? 'Discovering...' : 'Discover'}</span>
                            </Button>
                          )}
                          <Button
                            size="sm"
                            variant="default"
                            disabled={scanning}
                            onClick={() => handleScanNow(activeRule?.id)}
                            className="h-8 px-3 text-xs gap-1.5 font-medium cursor-pointer"
                            title="Check Telegram now for newer episodes"
                          >
                            <RefreshCw className={`w-3.5 h-3.5 ${scanning ? 'animate-spin' : ''}`} />
                            <span>Check Now</span>
                          </Button>
                          {activeRule && (
                            <>
                              <Button
                                size="icon"
                                variant="outline"
                                onClick={() => handleToggleRuleField(activeRule, 'enabled')}
                                disabled={busyActionId !== null}
                                className="h-8 w-8 cursor-pointer"
                                title={activeRule.enabled ? 'Pause watcher' : 'Resume watcher'}
                                aria-label={activeRule.enabled ? `Pause ${activeRule.title}` : `Resume ${activeRule.title}`}
                              >
                                {activeRule.enabled ? (
                                  <Pause className="w-3.5 h-3.5 text-amber-600 dark:text-amber-400" />
                                ) : (
                                  <Play className="w-3.5 h-3.5 text-emerald-600 dark:text-emerald-400" />
                                )}
                              </Button>
                              <Button
                                size="icon"
                                variant="outline"
                                onClick={() => startEditRule(activeRule)}
                                disabled={busyActionId !== null}
                                className="h-8 w-8 cursor-pointer"
                                title="Edit target episode, quality, or channels"
                                aria-label={`Edit ${activeRule.title}`}
                              >
                                <Pencil className="w-3.5 h-3.5" />
                              </Button>
                              {confirmDeleteRuleId === activeRule.id ? (
                                <div className="flex items-center gap-1">
                                  <Button
                                    size="sm"
                                    variant="destructive"
                                    disabled={busyActionId === `delete_${activeRule.id}`}
                                    onClick={() => handleDeleteRule(activeRule)}
                                    className="h-8 px-2.5 text-[11px] cursor-pointer"
                                  >
                                    Remove
                                  </Button>
                                  <Button
                                    size="sm"
                                    variant="outline"
                                    disabled={busyActionId === `delete_${activeRule.id}`}
                                    onClick={() => setConfirmDeleteRuleId(null)}
                                    className="h-8 px-2 text-[11px] cursor-pointer"
                                  >
                                    Cancel
                                  </Button>
                                </div>
                              ) : (
                                <Button
                                  size="icon"
                                  variant="outline"
                                  disabled={busyActionId !== null}
                                  onClick={() => setConfirmDeleteRuleId(activeRule.id)}
                                  className="h-8 w-8 text-muted-foreground hover:text-destructive cursor-pointer"
                                  title="Stop tracking"
                                  aria-label={`Stop tracking ${activeRule.title}`}
                                >
                                  <Trash2 className="w-3.5 h-3.5" />
                                </Button>
                              )}
                            </>
                          )}
                        </div>
                      </div>

                      {(activeRule || activeShow.watchedCount > 0) && (
                        <div className="flex flex-wrap items-center justify-between gap-2 pt-2 border-t border-border/30">
                          {activeRule ? (
                            <div className="flex flex-wrap items-center gap-1.5">
                              <button
                                type="button"
                                disabled={busyActionId !== null}
                                onClick={() => handleToggleRuleField(activeRule, 'auto_notify')}
                                aria-pressed={activeRule.auto_notify}
                                className={`text-[10px] px-2 py-1 rounded-md border inline-flex items-center gap-1 cursor-pointer disabled:opacity-60 ${
                                  activeRule.auto_notify
                                    ? 'border-primary/40 bg-primary/10 text-primary'
                                    : 'border-border/50 text-muted-foreground hover:text-foreground'
                                }`}
                              >
                                <Bell className="w-2.5 h-2.5" /> Notify
                              </button>
                              <button
                                type="button"
                                disabled={busyActionId !== null}
                                onClick={() => handleToggleRuleField(activeRule, 'auto_save_me')}
                                aria-pressed={activeRule.auto_save_me}
                                className={`text-[10px] px-2 py-1 rounded-md border inline-flex items-center gap-1 cursor-pointer disabled:opacity-60 ${
                                  activeRule.auto_save_me
                                    ? 'border-emerald-500/40 bg-emerald-500/15 text-emerald-700 dark:text-emerald-400'
                                    : 'border-border/50 text-muted-foreground hover:text-foreground'
                                }`}
                              >
                                <Bookmark className="w-2.5 h-2.5" /> Save to Me
                              </button>
                              <button
                                type="button"
                                disabled={busyActionId !== null}
                                onClick={() => handleToggleRuleField(activeRule, 'auto_download')}
                                aria-pressed={activeRule.auto_download}
                                className={`text-[10px] px-2 py-1 rounded-md border inline-flex items-center gap-1 cursor-pointer disabled:opacity-60 ${
                                  activeRule.auto_download
                                    ? 'border-sky-500/40 bg-sky-500/15 text-sky-700 dark:text-sky-400'
                                    : 'border-border/50 text-muted-foreground hover:text-foreground'
                                }`}
                              >
                                <Download className="w-2.5 h-2.5" /> Auto FDM
                              </button>
                            </div>
                          ) : (
                            <div />
                          )}

                          <div className="flex flex-wrap items-center gap-1.5">
                            {activeRule && activeShow.activeCount > 0 && (
                              <Button
                                size="sm"
                                variant="secondary"
                                disabled={busyActionId !== null}
                                onClick={() => handleMarkRuleWatched(activeRule.id, activeShow.title)}
                                className="h-7 px-2.5 text-[11px] gap-1 cursor-pointer text-emerald-700 dark:text-emerald-400"
                                title="Mark all active episodes watched and advance cutoff"
                              >
                                <CheckCheck className="w-3 h-3" />
                                <span>Mark All Watched</span>
                              </Button>
                            )}
                            {activeShow.watchedCount > 0 && (
                              <>
                                <Button
                                  size="sm"
                                  variant="outline"
                                  onClick={() => setShowWatchedHistory((v) => !v)}
                                  className="h-7 px-2.5 text-[11px] cursor-pointer"
                                >
                                  {showWatchedHistory ? 'Hide Watched' : `Watched (${activeShow.watchedCount})`}
                                </Button>
                                <Button
                                  size="sm"
                                  variant="ghost"
                                  disabled={busyActionId !== null}
                                  onClick={() => handleClearWatched(activeRule?.id)}
                                  className="h-7 px-2 text-[11px] text-muted-foreground hover:text-foreground cursor-pointer"
                                >
                                  Clear Watched
                                </Button>
                              </>
                            )}
                          </div>
                        </div>
                      )}
                      {activeRule && (() => {
                        const dStatus = discoveryStatuses[activeRule.id];
                        if (!dStatus || (dStatus.status === 'idle' && !dStatus.last_discovered_at && !(dStatus.logs && dStatus.logs.length))) {
                          return null;
                        }
                        const statusLabel = dStatus.status || 'idle';
                        const isRunning = statusLabel === 'running';
                        const logs = dStatus.logs || [];
                        return (
                          <div className="pt-2 border-t border-border/30 space-y-1.5">
                            <div className="flex flex-wrap items-center justify-between gap-2 text-[11px]">
                              <div className="flex flex-wrap items-center gap-1.5">
                                <Bot className="w-3 h-3 text-primary shrink-0" />
                                <Badge
                                  variant="outline"
                                  className={`text-[9px] h-4 px-1.5 capitalize ${
                                    isRunning
                                      ? 'border-sky-500/40 bg-sky-500/10 text-sky-700 dark:text-sky-400'
                                      : dStatus.last_error
                                      ? 'border-destructive/40 bg-destructive/10 text-destructive'
                                      : statusLabel === 'completed'
                                      ? 'border-emerald-500/35 bg-emerald-500/10 text-emerald-700 dark:text-emerald-400'
                                      : 'border-border/60 text-muted-foreground'
                                  }`}
                                >
                                  {statusLabel}
                                </Badge>
                                <span className="font-mono text-muted-foreground">
                                  Joined {dStatus.joined_count ?? 0}/3
                                </span>
                                {dStatus.met_target_quality && (
                                  <Badge variant="outline" className="text-[9px] h-4 px-1.5 border-emerald-500/35 text-emerald-700 dark:text-emerald-400 bg-emerald-500/10">
                                    Target quality met
                                  </Badge>
                                )}
                                {dStatus.last_discovered_at ? (
                                  <span className="text-muted-foreground font-mono">
                                    • {formatTimeAgo(dStatus.last_discovered_at)}
                                  </span>
                                ) : null}
                                {dStatus.last_error && (
                                  <span className="text-destructive truncate max-w-[260px]" title={dStatus.last_error}>
                                    • {dStatus.last_error}
                                  </span>
                                )}
                              </div>
                              {logs.length > 0 && (
                                <button
                                  type="button"
                                  onClick={() => setShowDiscoveryLogs((v) => !v)}
                                  className="text-[10px] text-primary hover:underline cursor-pointer shrink-0"
                                >
                                  {showDiscoveryLogs ? 'Hide log' : `Log (${logs.length})`}
                                </button>
                              )}
                            </div>
                            {showDiscoveryLogs && logs.length > 0 && (
                              <div className="max-h-24 overflow-y-auto rounded-lg border border-border/40 bg-background/60 p-2 space-y-1 text-[10px] font-mono text-muted-foreground">
                                {logs.slice(0, 8).map((entry, idx) => (
                                  <div key={entry.id ?? idx} className="flex items-start gap-2">
                                    {entry.created_at ? (
                                      <span className="shrink-0 opacity-60">{formatTimeAgo(entry.created_at)}</span>
                                    ) : null}
                                    <span className="break-words">{entry.message}</span>
                                  </div>
                                ))}
                              </div>
                            )}
                          </div>
                        );
                      })()}
                    </div>

                    {activeShow.seasons.length > 0 && (
                      <div className="flex items-center gap-1.5 overflow-x-auto pb-1 scrollbar-none">
                        {activeShow.seasons.map((season) => {
                          const isActive = season.seasonNumber === currentSeason?.seasonNumber;
                          return (
                            <button
                              type="button"
                              key={season.seasonNumber}
                              onClick={() => setActiveSeasons((prev) => ({ ...prev, [activeShow.id]: season.seasonNumber }))}
                              className={`text-xs px-3 py-1.5 rounded-lg transition-all cursor-pointer flex items-center gap-1.5 font-medium shrink-0 ${
                                isActive
                                  ? 'bg-primary text-primary-foreground font-semibold shadow-xs'
                                  : 'bg-muted/40 text-muted-foreground hover:bg-muted hover:text-foreground'
                              }`}
                            >
                              <span>{season.seasonLabel}</span>
                              <span
                                className={`text-[10px] font-mono px-1 py-0.2 rounded shrink-0 ${
                                  isActive ? 'bg-primary-foreground/15 text-primary-foreground' : 'bg-muted text-muted-foreground'
                                }`}
                              >
                                {season.episodes.length} {season.episodes.length === 1 ? 'EP' : 'EPs'}
                              </span>
                              <span className="text-[10px] opacity-75 font-mono">
                                {formatBytes(season.totalBytes)}
                              </span>
                            </button>
                          );
                        })}
                      </div>
                    )}

                    {currentSeason ? (
                      <MediaCardGrid className="cinema-cross-date-grid pt-1">
                        {currentSeason.episodes.map((det) => {
                          const dateFormatted = formatMediaDate(det.posted_at || det.detected_at || det.updated_at);
                          const statusLabel =
                            det.status === 'watched'
                              ? 'Watched'
                              : det.auto_downloaded
                              ? 'FDM Sent'
                              : det.saved_to_me
                              ? 'Saved'
                              : det.status === 'upgraded'
                              ? 'Upgraded'
                              : 'New';

                          const seasonPill = formatSnifferSeasonPill(det);
                          const episodePill = formatSnifferEpisodePill(det);
                          const titleAttr = dateFormatted ? `${det.filename} • ${dateFormatted}` : det.filename;
                          const cardProg = getWatchProgress(det.chat_id, det.message_id);
                          const cardPct = cardProg
                            ? (cardProg.percent !== undefined
                                ? cardProg.percent
                                : (cardProg.progress_percent !== undefined ? Math.round(cardProg.progress_percent) : 0))
                            : 0;
                          const cardProgressTitle = cardPct > 0
                            ? `Watched: ${cardPct}%${cardProg?.last_chunk_index ? ` • Chunk #${cardProg.last_chunk_index}` : ''}`
                            : undefined;

                          const isAutoWatched = Boolean(recentlyAutoWatched[det.id]);

                          return (
                            <CinemaMediaCard
                              key={det.id}
                              density="dense"
                              tone={
                                isAutoWatched
                                  ? 'default'
                                  : det.status === 'watched'
                                  ? 'muted'
                                  : det.status === 'upgraded'
                                  ? 'upgraded'
                                  : 'default'
                              }
                              className={
                                isAutoWatched
                                  ? 'border-emerald-500/70 ring-1 ring-emerald-500/40'
                                  : undefined
                              }
                              thumbUrl={getDetectionThumbUrl(det)}
                              thumbAriaLabel={
                                defaultPlayerPref === 'vlc'
                                  ? `Play ${det.series_title} ${det.episode_label} in VLC`
                                  : `Preview ${det.series_title} ${det.episode_label}`
                              }
                              onThumbClick={() => handlePlay(det)}
                              progressPercent={isAutoWatched ? 100 : cardPct}
                              progressTitle={isAutoWatched ? 'Watched ≥90% (auto-marked)' : cardProgressTitle}
                              hoverOverlay={
                                isAutoWatched ? (
                                  <div
                                    className="absolute inset-0 z-30 bg-emerald-950/60 backdrop-blur-[2px] flex flex-col items-center justify-center gap-2 p-2"
                                    onClick={(e) => e.stopPropagation()}
                                  >
                                    <div className="flex items-center gap-1.5 px-2.5 py-1 rounded-full bg-emerald-600/90 text-white text-[11px] font-semibold shadow-[0_0_16px_rgba(16,185,129,0.55)]">
                                      <CheckCircle2 className="w-3.5 h-3.5 shrink-0" />
                                      <span>Watched · ≥90%</span>
                                    </div>
                                    <div className="flex items-center gap-1.5">
                                      <Button
                                        type="button"
                                        size="sm"
                                        variant="secondary"
                                        disabled={busyActionId !== null}
                                        onClick={(e) => {
                                          e.stopPropagation();
                                          void handleUndoAutoWatched(det.id);
                                        }}
                                        className="h-6 px-2 text-[10px] font-semibold gap-1 bg-white/95 text-zinc-900 hover:bg-white cursor-pointer shadow-xs"
                                        title="Undo auto-mark watched"
                                        aria-label={`Undo watched for ${det.series_title} ${det.episode_label}`}
                                      >
                                        <RotateCcw className="w-3 h-3" />
                                        <span>Undo</span>
                                      </Button>
                                      <Button
                                        type="button"
                                        size="icon"
                                        variant="secondary"
                                        onClick={(e) => {
                                          e.stopPropagation();
                                          dismissRecentlyAutoWatched(det.id);
                                        }}
                                        className="h-6 w-6 bg-black/60 text-white hover:bg-black/80 border border-white/20 cursor-pointer"
                                        title="Move to Watched history"
                                        aria-label={`Dismiss watched overlay for ${det.series_title} ${det.episode_label}`}
                                      >
                                        <X className="w-3 h-3" />
                                      </Button>
                                    </div>
                                  </div>
                                ) : undefined
                              }
                              topLeftBadges={
                                <>
                                  {det.quality_label && (
                                    <span
                                      className="bg-emerald-600 text-white text-[10px] font-extrabold uppercase tracking-wider px-1.5 py-0.5 rounded shadow-xs"
                                      title={
                                        det.previous_quality_label
                                          ? `Upgraded from ${det.previous_quality_label}`
                                          : det.quality_label
                                      }
                                    >
                                      {det.quality_label}
                                      {det.previous_quality_label ? ' ↑' : ''}
                                    </span>
                                  )}
                                  {seasonPill && (
                                    <span className="bg-primary text-primary-foreground text-[10px] font-mono font-bold uppercase px-1.5 py-0.5 rounded shadow-xs">
                                      {seasonPill}
                                    </span>
                                  )}
                                </>
                              }
                              topRightBadges={
                                episodePill ? (
                                  <span className="shrink-0 bg-primary text-primary-foreground text-[10px] font-mono font-bold uppercase px-1.5 py-0.5 rounded shadow-xs">
                                    {episodePill}
                                  </span>
                                ) : undefined
                              }
                              bottomLeftBadge={
                                <span className="font-mono text-[10px] text-zinc-300 font-medium bg-black/75 px-1.5 py-0.5 rounded border border-white/10">
                                  {formatBytes(det.file_size)}
                                </span>
                              }
                              bottomRightBadge={
                                <span
                                  className={`text-[10px] px-1.5 py-0.5 rounded-md font-mono font-medium border ${
                                    isAutoWatched
                                      ? 'bg-emerald-600 text-white border-emerald-400/50'
                                      : 'bg-black/80 text-white border-white/10'
                                  }`}
                                >
                                  {statusLabel}
                                </span>
                              }
                              title={det.clean_name || det.filename}
                              titleAttr={titleAttr}
                              onTitleClick={() => handlePlay(det)}
                              actions={
                                <>
                                  {defaultPlayerPref === 'vlc' ? (
                                    <Button
                                      size="sm"
                                      variant="secondary"
                                      onClick={() => handlePlay(det, true)}
                                      aria-label={`Open ${det.series_title} ${det.episode_label} in Browser Preview`}
                                      title="Open in Browser Preview"
                                      className="flex-1 min-w-0 h-7 px-2 text-[11px] font-medium gap-1 cursor-pointer text-primary hover:bg-primary/10"
                                    >
                                      <Play className="w-3 h-3 shrink-0" />
                                      <span className="truncate">Preview</span>
                                    </Button>
                                  ) : (
                                    <Button
                                      size="sm"
                                      variant="secondary"
                                      onClick={() => void handleLaunchVlc(det)}
                                      aria-label={`Play ${det.series_title} ${det.episode_label} in desktop VLC`}
                                      title="Play in Desktop VLC"
                                      className="flex-1 min-w-0 h-7 px-2 text-[11px] font-medium gap-1 cursor-pointer text-orange-700 dark:text-orange-400 hover:bg-orange-500/10"
                                    >
                                      <Play className="w-3 h-3 shrink-0" />
                                      <span className="truncate">VLC</span>
                                    </Button>
                                  )}
                                  <Button
                                    size="sm"
                                    variant="secondary"
                                    disabled={busyActionId === `${det.id}_download`}
                                    onClick={() => handleDetectionAction(det, 'download')}
                                    aria-label={`Send ${det.series_title} ${det.episode_label} to FDM Downloader`}
                                    title="Send to FDM Downloader"
                                    className="flex-1 min-w-0 h-7 px-2 text-[11px] font-medium gap-1 cursor-pointer text-emerald-700 dark:text-emerald-400 hover:bg-emerald-500/10"
                                  >
                                    <ExternalLink className="w-3 h-3 shrink-0" />
                                    <span className="truncate">FDM</span>
                                  </Button>
                                  <Button
                                    size="sm"
                                    variant="secondary"
                                    asChild
                                    title="Direct File Download"
                                    className="flex-1 min-w-0 h-7 px-2 text-[11px] font-medium gap-1 cursor-pointer text-sky-700 dark:text-sky-400 hover:bg-sky-500/10"
                                  >
                                    <a
                                      href={det.download_url}
                                      download={det.filename}
                                      aria-label={`Download ${det.series_title} ${det.episode_label}`}
                                    >
                                      <Download className="w-3 h-3 shrink-0" />
                                      <span className="truncate">DL</span>
                                    </a>
                                  </Button>
                                  {det.status !== 'watched' && (
                                    <Button
                                      size="icon"
                                      variant="secondary"
                                      disabled={busyActionId === `${det.id}_watched`}
                                      onClick={() => handleDetectionAction(det, 'watched')}
                                      className="h-7 w-7 text-emerald-700 dark:text-emerald-400 hover:bg-emerald-500/10 cursor-pointer shrink-0"
                                      title="Mark watched & advance episode cutoff"
                                      aria-label={`Mark ${det.series_title} ${det.episode_label} watched`}
                                    >
                                      <Check className="w-3.5 h-3.5" />
                                    </Button>
                                  )}
                                  <DropdownMenu>
                                    <DropdownMenuTrigger asChild>
                                      <Button
                                        size="icon"
                                        variant="ghost"
                                        aria-label={`More options for ${det.series_title} ${det.episode_label}`}
                                        className="h-7 w-7 shrink-0 text-muted-foreground hover:text-foreground hover:bg-muted/60 cursor-pointer"
                                      >
                                        <MoreVertical className="w-3.5 h-3.5" />
                                      </Button>
                                    </DropdownMenuTrigger>
                                    <DropdownMenuContent align="end" className="w-48 bg-card border-border shadow-md">
                                      {defaultPlayerPref === 'vlc' ? (
                                        <DropdownMenuItem
                                          onClick={() => void handleLaunchVlc(det)}
                                          className="cursor-pointer gap-2 py-2 text-xs"
                                        >
                                          <Play className="w-3.5 h-3.5 text-orange-600 dark:text-orange-400 shrink-0" />
                                          <span>Play in VLC</span>
                                        </DropdownMenuItem>
                                      ) : (
                                        <DropdownMenuItem
                                          onClick={() => handlePlay(det, true)}
                                          className="cursor-pointer gap-2 py-2 text-xs"
                                        >
                                          <Play className="w-3.5 h-3.5 text-primary shrink-0" />
                                          <span>Preview in Browser</span>
                                        </DropdownMenuItem>
                                      )}
                                      {!det.saved_to_me && (
                                        <DropdownMenuItem
                                          disabled={busyActionId === `${det.id}_save_me`}
                                          onClick={() => handleDetectionAction(det, 'save_me')}
                                          className="cursor-pointer gap-2 py-2 text-xs"
                                        >
                                          <Bookmark className="w-3.5 h-3.5 text-primary shrink-0" />
                                          <span>Save to Saved Messages</span>
                                        </DropdownMenuItem>
                                      )}
                                      <DropdownMenuItem
                                        disabled={busyActionId !== null}
                                        onClick={() => handleDismissDetection(det)}
                                        className="cursor-pointer gap-2 py-2 text-xs text-destructive focus:text-destructive"
                                      >
                                        <Trash2 className="w-3.5 h-3.5 shrink-0" />
                                        <span>Dismiss</span>
                                      </DropdownMenuItem>
                                    </DropdownMenuContent>
                                  </DropdownMenu>
                                </>
                              }
                            />
                          );
                        })}
                      </MediaCardGrid>
                    ) : activeShow.allCount === 0 ? (
                      <div className="p-8 text-center rounded-xl border border-dashed border-border/70 bg-background/40 space-y-2.5">
                        <div className="w-10 h-10 rounded-full bg-primary/10 text-primary flex items-center justify-center mx-auto">
                          <Tv className="w-5 h-5" />
                        </div>
                        <p className="text-xs font-medium text-foreground">
                          No upcoming episodes fetched yet for {activeShow.title}
                        </p>
                        <p className="text-[11px] text-muted-foreground max-w-md mx-auto">
                          {activeRule
                            ? `Watching Telegram for episodes strictly after ${formatCutoffBadge(activeRule.last_season, activeRule.last_episode)}.`
                            : 'No episodes currently detected for this show.'}
                        </p>
                        <Button
                          size="sm"
                          variant="outline"
                          disabled={scanning}
                          onClick={() => handleScanNow(activeRule?.id)}
                          className="h-7 text-xs gap-1.5 cursor-pointer"
                        >
                          <RefreshCw className={`w-3 h-3 ${scanning ? 'animate-spin' : ''}`} />
                          <span>Check Now</span>
                        </Button>
                      </div>
                    ) : (
                      <div className="p-8 text-center rounded-xl border border-emerald-500/30 bg-emerald-500/5 space-y-2.5">
                        <div className="w-10 h-10 rounded-full bg-emerald-500/15 text-emerald-700 dark:text-emerald-400 flex items-center justify-center mx-auto">
                          <CheckCircle2 className="w-5 h-5" />
                        </div>
                        <p className="text-xs font-semibold text-foreground">
                          All caught up on {activeShow.title}
                        </p>
                        <p className="text-[11px] text-muted-foreground max-w-md mx-auto font-mono">
                          {activeShow.watchedCount} watched episode{activeShow.watchedCount === 1 ? '' : 's'}
                          {activeRule ? ` • Cutoff ${formatCutoffBadge(activeRule.last_season, activeRule.last_episode)}` : ''}
                        </p>
                        <div className="flex flex-wrap items-center justify-center gap-2 pt-0.5">
                          {activeShow.watchedCount > 0 && (
                            <Button
                              size="sm"
                              variant="outline"
                              onClick={() => setShowWatchedHistory(true)}
                              className="h-7 px-3 text-xs cursor-pointer"
                            >
                              Show Watched ({activeShow.watchedCount})
                            </Button>
                          )}
                          {activeRule?.enabled && (
                            <Button
                              size="sm"
                              variant="secondary"
                              disabled={busyActionId !== null}
                              onClick={() => handleToggleRuleField(activeRule, 'enabled')}
                              className="h-7 px-3 text-xs gap-1.5 cursor-pointer text-amber-700 dark:text-amber-400 hover:bg-amber-500/10"
                            >
                              <Pause className="w-3 h-3" />
                              <span>Pause Rule</span>
                            </Button>
                          )}
                        </div>
                      </div>
                    )}
                  </div>
                );
              })() : null
            }
          />
        </div>
      )}

      <ChatPickerModal
        open={isChannelPickerOpen}
        onOpenChange={setChannelPickerOpen}
        onSelect={handlePickChat}
      />

      {!onPlayVideo && (
        <VideoPlayerModal
          video={previewVideo}
          open={Boolean(previewVideo)}
          onOpenChange={(open) => !open && setPreviewVideo(null)}
        />
      )}
    </div>
  );
};
