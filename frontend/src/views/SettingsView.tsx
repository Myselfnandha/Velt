import React, { useEffect, useState } from 'react';
import { useApp } from '@/context/AppContext';
import {
  api,
  ApiRequestError,
  toContextualError,
  type AppUpdateCheckResponse,
  type AppUpdateInstallResponse,
  type PlaybackDiagnosticsResponse,
} from '@/services/api';
import { ErrorStateBanner, type ContextualErrorInfo } from '@/components/ErrorStateBanner';
import { readStorage, writeStorage } from '@/lib/clipboard';
import { formatBytes } from '@/lib/formatters';
import { Button } from '@/components/ui/button';
import { Badge } from '@/components/ui/badge';
import { Slider } from '@/components/ui/slider';
import { Switch } from '@/components/ui/switch';
import {
  Activity,
  Check,
  CheckCircle2,
  ChevronDown,
  ChevronRight,
  Cpu,
  Download,
  ExternalLink,
  Flame,
  FolderDown,
  HardDrive,
  Moon,
  Package,
  Palette,
  Play,
  RefreshCw,
  RotateCcw,
  Settings,
  ShieldCheck,
  Smartphone,
  Sparkles,
  Sun,
  Trash2,
  Users,
  Wifi,
  Zap,
} from 'lucide-react';
import { SecondaryAuthModal } from '@/components/SecondaryAuthModal';
import type { SecondaryAuthStatus } from '@/types';

type SettingsSectionId =
  | 'playback'
  | 'accounts'
  | 'storage'
  | 'devices'
  | 'appearance'
  | 'system';

const SETTINGS_SECTIONS: Array<{
  id: SettingsSectionId;
  label: string;
  description: string;
  icon: React.ComponentType<{ className?: string }>;
}> = [
  {
    id: 'playback',
    label: 'Playback',
    description: 'Default player, audio & subtitle fallbacks, and advanced buffering',
    icon: Play,
  },
  {
    id: 'accounts',
    label: 'Telegram accounts',
    description: 'Primary session, additional accounts, and multi-account downloads',
    icon: Users,
  },
  {
    id: 'storage',
    label: 'Storage & offline',
    description: 'Cache usage, clearing temporary chunks, and offline library saving',
    icon: HardDrive,
  },
  {
    id: 'devices',
    label: 'Devices & pairing',
    description: 'LAN access status, pairing codes, and paired device management',
    icon: Smartphone,
  },
  {
    id: 'appearance',
    label: 'Appearance',
    description: 'Interface theme previews and visual style',
    icon: Palette,
  },
  {
    id: 'system',
    label: 'System',
    description: 'Playback diagnostics, backend connection test, updates, and reset',
    icon: Cpu,
  },
];

const SUBTITLE_OPTIONS = [
  { value: 'eng,tam,hin,all', label: 'English → Tamil → Hindi → Any (Default)' },
  { value: 'tam,eng', label: 'Tamil → English → Off' },
  { value: 'eng', label: 'English → Off' },
  { value: 'tam', label: 'Tamil → Off' },
  { value: 'hin', label: 'Hindi → Off' },
  { value: 'all', label: 'Auto-select any available track' },
  { value: 'none', label: 'Off (disabled)' },
];

const AUDIO_OPTIONS = [
  { value: 'tam,eng,hin,tel,mal,kan,all', label: "Tamil → English → Regional → File's default (Default)" },
  { value: 'tam,all', label: "Tamil → File's default audio track" },
  { value: 'eng,all', label: "English → File's default audio track" },
  { value: 'hin,all', label: "Hindi → File's default audio track" },
  { value: 'tel,all', label: "Telugu → File's default audio track" },
  { value: 'mal,all', label: "Malayalam → File's default audio track" },
  { value: 'all', label: "File's default audio track" },
];

function parseReleaseNotes(rawNotes?: string | null): {
  changelogUrl: string | null;
  cleanedNotes: string;
} {
  if (!rawNotes) return { changelogUrl: null, cleanedNotes: '' };
  let changelogUrl: string | null = null;
  const remainingLines: string[] = [];
  for (const line of rawNotes.split('\n')) {
    const match = line.match(/^\s*\*\*Full Changelog\*\*:\s*(https?:\/\/\S+)\s*$/i);
    if (match) {
      changelogUrl = match[1];
      continue;
    }
    remainingLines.push(line);
  }
  return {
    changelogUrl,
    cleanedNotes: remainingLines.join('\n').trim(),
  };
}

function formatMs(ms?: number | null): string {
  if (ms === null || ms === undefined || Number.isNaN(ms)) return '—';
  if (ms >= 1000) return `${(ms / 1000).toFixed(2)} s (${Math.round(ms)} ms)`;
  return `${Math.round(ms)} ms`;
}

export const SettingsView: React.FC = () => {
  const { authStatus, setAuthModalOpen, refreshAuth, theme, setTheme, addToast } = useApp();
  const [activeSection, setActiveSection] = useState<SettingsSectionId>(() => {
    const saved = readStorage('tg_settings_section', 'playback');
    return SETTINGS_SECTIONS.some((s) => s.id === saved)
      ? (saved as SettingsSectionId)
      : 'playback';
  });
  const [advancedPlaybackOpen, setAdvancedPlaybackOpen] = useState<boolean>(() => {
    return readStorage('tg_settings_advanced_playback', 'false') === 'true';
  });

  useEffect(() => {
    writeStorage('tg_settings_section', activeSection);
  }, [activeSection]);

  useEffect(() => {
    writeStorage('tg_settings_advanced_playback', String(advancedPlaybackOpen));
  }, [advancedPlaybackOpen]);

  const [lanPairCode, setLanPairCode] = useState<string | null>(null);
  const [lanPairLoading, setLanPairLoading] = useState(false);
  const [lanDevices, setLanDevices] = useState<
    Array<{ device_id: string; label: string; ip: string; created_at: number; expires_at: number; revoked: boolean }>
  >([]);

  useEffect(() => {
    api.listLanDevices().then((r) => setLanDevices(r.devices || [])).catch(() => {});
  }, [lanPairCode]);

  const [preferredPlayer, setPreferredPlayer] = useState<'vlc' | 'web'>(() => {
    const val = readStorage('tg_player_pref', 'vlc');
    return val === 'web' ? 'web' : 'vlc';
  });
  const [bufferSizeMb, setBufferSizeMb] = useState<number>(() => {
    return Number(readStorage('tg_buffer_mb', '4') || 4);
  });
  const [networkCachingMs, setNetworkCachingMs] = useState<number>(() => {
    return Number(readStorage('tg_network_caching', '1000') || 1000);
  });
  const [subLanguage, setSubLanguage] = useState<string>(() => {
    return readStorage('tg_sub_lang', 'eng,tam,hin,all');
  });
  const [audioLanguage, setAudioLanguage] = useState<string>(() => {
    return readStorage('tg_audio_lang', 'tam,eng,hin,tel,mal,kan,all');
  });

  const [cacheStatus, setCacheStatus] = useState<{ total_mb?: number; size_mb?: number; file_count?: number } | null>(null);
  const [networkInfo, setNetworkInfo] = useState<{ local_ip?: string; primary_ip?: string; lan_ip?: string; port?: number; latency_ms?: number } | null>(null);
  const [offlineSaver, setOfflineSaver] = useState<boolean>(false);
  const [togglingOffline, setTogglingOffline] = useState<boolean>(false);
  const [togglingTurbo, setTogglingTurbo] = useState<boolean>(false);
  const [secondaryStatus, setSecondaryStatus] = useState<SecondaryAuthStatus | null>(null);
  const [secondaryModalOpen, setSecondaryModalOpen] = useState(false);
  const [secondaryModalMode, setSecondaryModalMode] = useState<'manage' | 'add'>('manage');
  const [clearingCache, setClearingCache] = useState(false);
  const [showClearCacheConfirm, setShowClearCacheConfirm] = useState(false);
  const [showResetSettingsConfirm, setShowResetSettingsConfirm] = useState(false);

  const [pinging, setPinging] = useState(false);
  const [pingDetails, setPingDetails] = useState<{
    ms: number;
    target: string;
    checkedAt: string;
  } | null>(null);

  const [playbackDiag, setPlaybackDiag] = useState<PlaybackDiagnosticsResponse | null>(null);
  const [loadingDiag, setLoadingDiag] = useState(false);

  const [settingsError, setSettingsError] = useState<ContextualErrorInfo | null>(null);
  const [autoCheckUpdates, setAutoCheckUpdates] = useState<boolean>(() => {
    return readStorage('tg_auto_check_updates', 'true') !== 'false';
  });
  const [includeMinorUpdates, setIncludeMinorUpdates] = useState<boolean>(() => {
    return readStorage('tg_update_minor', 'false') === 'true';
  });
  const [includeBetaUpdates, setIncludeBetaUpdates] = useState<boolean>(() => {
    return readStorage('tg_update_beta', 'false') === 'true';
  });
  const [updateInfo, setUpdateInfo] = useState<AppUpdateCheckResponse | null>(null);
  const [checkingUpdate, setCheckingUpdate] = useState(false);
  const [installingUpdate, setInstallingUpdate] = useState(false);
  const [installResult, setInstallResult] = useState<AppUpdateInstallResponse | null>(null);
  const [restartingApp, setRestartingApp] = useState(false);
  const [restartDismissed, setRestartDismissed] = useState(false);
  const [updateError, setUpdateError] = useState<string | null>(null);
  const autoInstallAttemptedRef = React.useRef<string | null>(null);

  const loadCacheStatus = async () => {
    try {
      const res = await api.getMediaCacheStatus();
      setCacheStatus(res);
    } catch (err) {
      if (!(err instanceof ApiRequestError && (err.status === 401 || err.status === 403))) {
        setSettingsError(toContextualError(err, 'Media Cache Status', 'Unable to fetch disk cache status.'));
      }
    }
  };

  const loadNetworkInfo = async () => {
    try {
      const res = await api.getSystemNetwork();
      setNetworkInfo(res);
    } catch (err) {
      if (!(err instanceof ApiRequestError && (err.status === 401 || err.status === 403))) {
        setSettingsError(toContextualError(err, 'Network & LAN Status', 'Unable to fetch backend network status.'));
      }
    }
  };

  const loadOfflineSaver = async () => {
    try {
      const res = await api.getOfflineSaverStatus();
      setOfflineSaver(Boolean(res?.enabled));
    } catch (err) {
      if (!(err instanceof ApiRequestError && (err.status === 401 || err.status === 403))) {
        setSettingsError(toContextualError(err, 'Offline Cinema Setting', 'Unable to query Offline Saver status.'));
      }
    }
  };

  const loadSecondaryAuth = async () => {
    try {
      const res = await api.getSecondaryAuthStatus();
      setSecondaryStatus(res);
    } catch (err) {
      if (!(err instanceof ApiRequestError && (err.status === 401 || err.status === 403))) {
        setSettingsError(toContextualError(err, 'Multi-Account Downloads', 'Unable to query multi-account status.'));
      }
    }
  };

  const loadPlaybackDiagnostics = async () => {
    if (loadingDiag) return;
    setLoadingDiag(true);
    try {
      const res = await api.getPlaybackDiagnostics();
      setPlaybackDiag(res);
    } catch {
      // Non-critical diagnostic panel; keep silent on auth/network errors
    } finally {
      setLoadingDiag(false);
    }
  };

  const handleTurboAuthSuccess = async () => {
    await Promise.all([loadSecondaryAuth(), refreshAuth()]);
  };

  const loadUpdateCheck = async (
    force = false,
    minorOverride?: boolean,
    betaOverride?: boolean,
  ) => {
    if (checkingUpdate) return;
    setCheckingUpdate(true);
    setUpdateError(null);
    if (force) {
      setInstallResult(null);
      setRestartDismissed(false);
    }
    try {
      const res = await api.checkAppUpdate(
        force,
        minorOverride ?? includeMinorUpdates,
        betaOverride ?? includeBetaUpdates,
      );
      setUpdateInfo(res);
      if (res.error) {
        setUpdateError(res.error);
        if (force) {
          addToast({ type: 'error', title: 'Update Check Failed', message: res.error });
        }
      } else if (force) {
        if (res.update_available) {
          addToast({
            type: 'info',
            title: 'Update Available',
            message: `Version ${res.latest_version || 'new'} is available on GitHub.`,
          });
        } else {
          addToast({
            type: 'success',
            title: 'Up to Date',
            message: `Running latest version (${res.current_version}).`,
          });
        }
      }
    } catch (err: any) {
      if (!force && err instanceof ApiRequestError && (err.status === 401 || err.status === 403)) {
        return;
      }
      const msg = err?.message || 'Unable to check for updates.';
      setUpdateError(msg);
      if (force) {
        addToast({ type: 'error', title: 'Update Check Failed', message: msg });
      }
    } finally {
      setCheckingUpdate(false);
    }
  };

  const handleToggleAutoCheckUpdates = (enabled: boolean) => {
    setAutoCheckUpdates(enabled);
    writeStorage('tg_auto_check_updates', enabled ? 'true' : 'false');
    if (enabled && !updateInfo) {
      void loadUpdateCheck(false);
    }
  };

  const handleToggleMinorUpdates = async (enabled: boolean) => {
    setIncludeMinorUpdates(enabled);
    writeStorage('tg_update_minor', enabled ? 'true' : 'false');
    try {
      await api.setUpdatePreferences({ include_minor: enabled });
    } catch {
      // Local preference still forwarded via query params
    }
    void loadUpdateCheck(enabled, enabled, includeBetaUpdates);
  };

  const handleToggleBetaUpdates = async (enabled: boolean) => {
    setIncludeBetaUpdates(enabled);
    writeStorage('tg_update_beta', enabled ? 'true' : 'false');
    try {
      await api.setUpdatePreferences({ include_beta: enabled });
    } catch {
      // Local preference still forwarded via query params
    }
    void loadUpdateCheck(enabled, includeMinorUpdates, enabled);
  };

  const handleInstallUpdate = async () => {
    if (installingUpdate) return;
    setInstallingUpdate(true);
    setUpdateError(null);
    setInstallResult(null);
    setRestartDismissed(false);
    try {
      const res = await api.installAppUpdate();
      setInstallResult(res);
      const isError = res.status === 'dirty_working_tree' || res.status === 'error';
      const needsAction = res.status === 'docker_manual' || res.status === 'downloaded_only' || res.status === 'macos_dmg_opened';
      addToast({
        type: isError ? 'error' : needsAction ? 'info' : 'success',
        title:
          res.status === 'dirty_working_tree'
            ? 'Uncommitted Changes'
            : res.status === 'error'
              ? 'Update Failed'
              : res.restart_required
                ? 'Update Ready to Restart'
                : needsAction
                  ? 'Action Required'
                  : 'Update Started',
        message: res.message,
      });
    } catch (err: any) {
      const msg = err?.message || 'Unable to download and install update.';
      setUpdateError(msg);
      addToast({ type: 'error', title: 'Update Install Failed', message: msg });
    } finally {
      setInstallingUpdate(false);
    }
  };

  const handleRestartNow = async () => {
    if (restartingApp) return;
    setRestartingApp(true);
    setUpdateError(null);
    try {
      const res = await api.restartApp();
      addToast({
        type: 'success',
        title: 'Restarting TPot.G',
        message: res.message || 'The app is restarting to apply the update.',
      });
    } catch (err: any) {
      const msg = err?.message || 'Unable to restart automatically. Please restart TPot.G manually.';
      setUpdateError(msg);
      addToast({ type: 'error', title: 'Restart Failed', message: msg });
      setRestartingApp(false);
    }
  };

  const handleRestartLater = () => {
    setRestartDismissed(true);
    addToast({
      type: 'info',
      title: 'Restart Later',
      message: 'The update is staged. Please restart TPot.G manually when you are ready.',
    });
  };

  const formatInstallMethod = (method?: string | null) => {
    switch ((method || '').toLowerCase()) {
      case 'deb':
        return '.deb';
      case 'appimage':
        return 'AppImage';
      case 'portable':
        return 'Portable';
      case 'windows_installer':
        return 'Windows Installer';
      case 'windows_portable':
        return 'Windows Portable';
      case 'macos_dmg':
        return 'macOS DMG (manual)';
      case 'docker':
        return 'Docker';
      case 'source_git':
        return 'Git Source Checkout';
      case 'unknown':
      case '':
        return 'install method unknown';
      default:
        return method || 'install method unknown';
    }
  };

  useEffect(() => {
    if (
      autoCheckUpdates &&
      updateInfo?.update_available &&
      updateInfo?.can_auto_install &&
      updateInfo.latest_version &&
      !installingUpdate &&
      !installResult &&
      autoInstallAttemptedRef.current !== updateInfo.latest_version
    ) {
      autoInstallAttemptedRef.current = updateInfo.latest_version;
      void handleInstallUpdate();
    }
  }, [autoCheckUpdates, updateInfo, installingUpdate, installResult]);

  useEffect(() => {
    let active = true;
    const timer = setTimeout(() => {
      void loadCacheStatus();
      void loadNetworkInfo();
      void loadOfflineSaver();
      void loadPlaybackDiagnostics();
      if (readStorage('tg_auto_check_updates', 'true') !== 'false') {
        setCheckingUpdate(true);
        api
          .checkAppUpdate(false)
          .then((res) => {
            if (!active) return;
            setUpdateInfo(res);
            if (res.error) setUpdateError(res.error);
          })
          .catch((err: any) => {
            if (!active) return;
            if (!(err instanceof ApiRequestError && (err.status === 401 || err.status === 403))) {
              setUpdateError(err?.message || 'Unable to check for updates.');
            }
          })
          .finally(() => {
            if (active) setCheckingUpdate(false);
          });
      }
    }, 0);
    return () => {
      active = false;
      clearTimeout(timer);
    };
  }, []);

  useEffect(() => {
    const timer = setTimeout(() => {
      void loadSecondaryAuth();
    }, 0);
    return () => clearTimeout(timer);
  }, [authStatus?.authenticated]);

  const handleToggleOfflineSaver = async (enabled: boolean) => {
    if (togglingOffline) return;
    const prev = offlineSaver;
    setTogglingOffline(true);
    setOfflineSaver(enabled);
    try {
      await api.toggleOfflineSaver(enabled);
      addToast({
        type: 'success',
        title: 'Offline Cinema Organizer',
        message: enabled
          ? 'Completed streams will automatically save to ~/Videos/Telegram_Cinema'
          : 'Offline stream saving disabled.',
      });
    } catch (err: any) {
      setOfflineSaver(prev);
      addToast({ type: 'error', title: 'Error', message: err.message });
    } finally {
      setTogglingOffline(false);
    }
  };

  const handleToggleTurbo = async (enabled: boolean) => {
    if (togglingTurbo) return;
    setTogglingTurbo(true);
    try {
      await api.toggleSecondaryTurbo(enabled);
      setSecondaryStatus((prev) => (prev ? { ...prev, enabled } : { enabled, authenticated: false }));
      addToast({
        type: 'success',
        title: enabled ? 'Multi-Account Downloads Enabled' : 'Multi-Account Downloads Disabled',
        message: enabled
          ? 'Media chunk downloads will be distributed across your connected Telegram accounts.'
          : 'Using primary Telegram account only for transfers.',
      });
    } catch (err: any) {
      addToast({ type: 'error', title: 'Error', message: err.message });
    } finally {
      setTogglingTurbo(false);
    }
  };

  const handlePlayerChange = (player: 'vlc' | 'web') => {
    setPreferredPlayer(player);
    writeStorage('tg_player_pref', player);
    window.dispatchEvent(new Event('tg_player_pref_changed'));
    addToast({
      type: 'info',
      title: 'Player Saved',
      message: `Default media player set to ${player === 'web' ? 'Browser Preview' : 'VLC Media'}.`,
    });
  };

  const handleBufferChange = (val: number[]) => {
    const size = val[0] || 4;
    setBufferSizeMb(size);
    writeStorage('tg_buffer_mb', String(size));
  };

  const handleNetworkCachingChange = (val: number[]) => {
    const ms = val[0] || 300;
    setNetworkCachingMs(ms);
    writeStorage('tg_network_caching', String(ms));
  };

  const handleSubLanguageChange = (lang: string) => {
    setSubLanguage(lang);
    writeStorage('tg_sub_lang', lang);
    addToast({ type: 'info', title: 'Preferences', message: 'Subtitle fallback preference saved.' });
  };

  const handleAudioLanguageChange = (lang: string) => {
    setAudioLanguage(lang);
    writeStorage('tg_audio_lang', lang);
    addToast({ type: 'info', title: 'Preferences', message: 'Audio fallback preference saved.' });
  };

  const handleClearCache = async () => {
    setClearingCache(true);
    try {
      await api.clearMediaCache();
      addToast({
        type: 'success',
        title: 'Cache Cleared',
        message: 'Temporary video preview chunks and metadata have been removed.',
      });
      loadCacheStatus();
    } catch (err: any) {
      addToast({ type: 'error', title: 'Error', message: err.message });
    } finally {
      setClearingCache(false);
    }
  };

  const handleResetSettings = () => {
    setShowResetSettingsConfirm(false);
    setPreferredPlayer('vlc');
    writeStorage('tg_player_pref', 'vlc');
    window.dispatchEvent(new Event('tg_player_pref_changed'));
    setBufferSizeMb(4);
    writeStorage('tg_buffer_mb', '4');
    setNetworkCachingMs(1000);
    writeStorage('tg_network_caching', '1000');
    setSubLanguage('eng,tam,hin,all');
    writeStorage('tg_sub_lang', 'eng,tam,hin,all');
    setAudioLanguage('tam,eng,hin,tel,mal,kan,all');
    writeStorage('tg_audio_lang', 'tam,eng,hin,tel,mal,kan,all');
    setAutoCheckUpdates(true);
    writeStorage('tg_auto_check_updates', 'true');
    setTheme('cyber-emerald');
    addToast({
      type: 'success',
      title: 'Preferences Reset',
      message: 'Playback, language, appearance, and update preferences have been restored to defaults.',
    });
  };

  const handleTestConnection = async () => {
    if (pinging) return;
    setPinging(true);
    const start = performance.now();
    try {
      await api.getAuthStatus();
      const elapsed = Math.round(performance.now() - start);
      const checkedAt = new Date().toLocaleTimeString([], { hour: '2-digit', minute: '2-digit', second: '2-digit' });
      const targetHost = `${networkInfo?.primary_ip || networkInfo?.lan_ip || networkInfo?.local_ip || '127.0.0.1'}:${networkInfo?.port || 8088}`;
      setPingDetails({
        ms: elapsed,
        target: `Backend API (${targetHost})`,
        checkedAt,
      });
      addToast({
        type: 'success',
        title: 'Backend Connection Checked',
        message: `Backend API responded in ${elapsed} ms.`,
      });
    } catch (err: any) {
      setPingDetails(null);
      addToast({
        type: 'error',
        title: 'Connection Test Failed',
        message: err?.message || 'Unable to reach backend endpoint.',
      });
    } finally {
      setPinging(false);
    }
  };

  const turboAccounts =
    secondaryStatus?.accounts && secondaryStatus.accounts.length > 0
      ? secondaryStatus.accounts
      : secondaryStatus?.authenticated && secondaryStatus.user
      ? [{ ...secondaryStatus.user, slot: secondaryStatus.user.slot ?? 2 }]
      : [];
  const maxExtra = secondaryStatus?.max_extra_accounts ?? 2;
  const primaryAuthed = Boolean(secondaryStatus?.primary_authenticated ?? authStatus?.authenticated);
  const totalConnectedAccounts = (primaryAuthed ? 1 : 0) + turboAccounts.length;
  const canAddAnother = !primaryAuthed || turboAccounts.length < maxExtra;
  const turboEnabled = secondaryStatus?.enabled ?? true;
  const runtimeAccountsServing =
    playbackDiag && playbackDiag.active_streams > 0
      ? playbackDiag.last_playback?.accounts_serving ?? null
      : null;

  const reclaimableCacheMb = Number((cacheStatus as any)?.total_mb ?? (cacheStatus as any)?.size_mb ?? 0);
  const serverEndpoint = `${networkInfo?.primary_ip || networkInfo?.lan_ip || networkInfo?.local_ip || '127.0.0.1'}:${networkInfo?.port || 8088}`;
  const activeSectionMeta = SETTINGS_SECTIONS.find((s) => s.id === activeSection) || SETTINGS_SECTIONS[0];
  const { changelogUrl, cleanedNotes } = parseReleaseNotes(updateInfo?.release_notes || updateInfo?.body);

  return (
    <div className="w-full max-w-6xl mx-auto px-4 sm:px-6 lg:px-8 py-6 space-y-6 animate-in fade-in duration-300">
      {/* Header */}
      <div className="flex items-center gap-3.5 pb-4 border-b border-border/70">
        <div className="w-10 h-10 rounded-xl bg-primary/15 text-primary flex items-center justify-center shrink-0">
          <Settings className="w-5 h-5" />
        </div>
        <div>
          <h1 className="text-lg font-semibold text-foreground">Application Settings</h1>
          <p className="text-sm text-foreground/75 mt-0.5">
            Configure playback, Telegram accounts, offline storage, LAN devices, appearance, and diagnostics.
          </p>
        </div>
      </div>

      {settingsError && (
        <ErrorStateBanner
          error={settingsError}
          onRetry={() => {
            setSettingsError(null);
            void Promise.all([loadCacheStatus(), loadNetworkInfo(), loadOfflineSaver(), loadSecondaryAuth()]);
          }}
        />
      )}

      {/* Mobile Section Picker */}
      <div className="md:hidden">
        <label htmlFor="settings-section-picker" className="block text-xs font-medium text-foreground/80 mb-1.5">
          Settings section
        </label>
        <select
          id="settings-section-picker"
          value={activeSection}
          onChange={(e) => setActiveSection(e.target.value as SettingsSectionId)}
          className="w-full h-10 rounded-xl border border-input bg-card text-foreground px-3 text-sm font-medium focus:outline-none focus:ring-2 focus:ring-primary/40"
        >
          {SETTINGS_SECTIONS.map((sec) => (
            <option key={sec.id} value={sec.id}>
              {sec.label}
            </option>
          ))}
        </select>
      </div>

      {/* Desktop Left Sidebar + Single Readable Column */}
      <div className="grid grid-cols-1 md:grid-cols-[230px_minmax(0,1fr)] gap-6 items-start">
        <nav aria-label="Settings sections" className="hidden md:flex flex-col gap-1 sticky top-4">
          {SETTINGS_SECTIONS.map((sec) => {
            const Icon = sec.icon;
            const isActive = activeSection === sec.id;
            return (
              <button
                key={sec.id}
                type="button"
                onClick={() => setActiveSection(sec.id)}
                className={`flex items-center gap-3 px-3.5 py-2.5 rounded-xl text-left text-sm font-medium transition-colors cursor-pointer ${
                  isActive
                    ? 'bg-primary/15 text-primary border border-primary/30 shadow-xs'
                    : 'text-foreground/80 hover:text-foreground hover:bg-accent/50 border border-transparent'
                }`}
              >
                <Icon className={`w-4 h-4 shrink-0 ${isActive ? 'text-primary' : 'text-foreground/70'}`} />
                <span className="truncate">{sec.label}</span>
              </button>
            );
          })}
        </nav>

        <main className="max-w-3xl w-full space-y-5">
          <div className="pb-1">
            <h2 className="text-base font-semibold text-foreground">{activeSectionMeta.label}</h2>
            <p className="text-sm text-foreground/75 mt-0.5">{activeSectionMeta.description}</p>
          </div>

          {/* 1. PLAYBACK */}
          {activeSection === 'playback' && (
            <div className="space-y-4">
              <div className="rounded-2xl border border-border/80 bg-card/90 divide-y divide-border/70 shadow-xs">
                {/* Default player */}
                <div className="p-5 flex flex-col sm:flex-row sm:items-center justify-between gap-4">
                  <div className="space-y-1 max-w-md">
                    <div id="default-playback-launcher-label" className="text-sm font-medium text-foreground">
                      Default player
                    </div>
                    <p className="text-xs text-foreground/75 leading-relaxed">
                      Choose whether clicking Play opens desktop VLC Media Player or the built-in Browser Preview.
                    </p>
                  </div>
                  <div
                    role="radiogroup"
                    aria-labelledby="default-playback-launcher-label"
                    className="grid grid-cols-2 gap-2 shrink-0 sm:w-64"
                  >
                    {(
                      [
                        { id: 'vlc', label: 'VLC Media' },
                        { id: 'web', label: 'Browser Preview' },
                      ] as const
                    ).map((p) => (
                      <button
                        key={p.id}
                        type="button"
                        role="radio"
                        aria-checked={preferredPlayer === p.id}
                        onClick={() => handlePlayerChange(p.id)}
                        className={`px-3 py-2 rounded-xl border text-xs font-medium text-center transition-all cursor-pointer ${
                          preferredPlayer === p.id
                            ? 'border-primary bg-primary/15 text-primary font-semibold shadow-xs'
                            : 'border-border bg-accent/20 text-foreground/80 hover:text-foreground'
                        }`}
                      >
                        {p.label}
                      </button>
                    ))}
                  </div>
                </div>

                {/* Audio language */}
                <div className="p-5 flex flex-col sm:flex-row sm:items-center justify-between gap-4">
                  <div className="space-y-1 max-w-md">
                    <label htmlFor="settings-audio-lang" className="text-sm font-medium text-foreground block">
                      Audio language fallback
                    </label>
                    <p className="text-xs text-foreground/75 leading-relaxed">
                      Order in which audio tracks are selected when a video has multiple languages.
                    </p>
                  </div>
                  <div className="sm:w-72 shrink-0">
                    <select
                      id="settings-audio-lang"
                      value={audioLanguage}
                      onChange={(e) => handleAudioLanguageChange(e.target.value)}
                      className="w-full h-9 rounded-lg border border-input bg-background text-foreground px-3 text-xs focus:outline-none focus:ring-1 focus:ring-primary cursor-pointer font-medium"
                    >
                      {AUDIO_OPTIONS.map((opt) => (
                        <option key={opt.value} value={opt.value} className="bg-card text-foreground">
                          {opt.label}
                        </option>
                      ))}
                    </select>
                  </div>
                </div>

                {/* Subtitle preference */}
                <div className="p-5 flex flex-col sm:flex-row sm:items-center justify-between gap-4">
                  <div className="space-y-1 max-w-md">
                    <label htmlFor="settings-sub-lang" className="text-sm font-medium text-foreground block">
                      Subtitle fallback
                    </label>
                    <p className="text-xs text-foreground/75 leading-relaxed">
                      Explicit fallback chain for embedded and sidecar subtitles before turning subtitles off.
                    </p>
                  </div>
                  <div className="sm:w-72 shrink-0">
                    <select
                      id="settings-sub-lang"
                      value={subLanguage}
                      onChange={(e) => handleSubLanguageChange(e.target.value)}
                      className="w-full h-9 rounded-lg border border-input bg-background text-foreground px-3 text-xs focus:outline-none focus:ring-1 focus:ring-primary cursor-pointer font-medium"
                    >
                      {SUBTITLE_OPTIONS.map((opt) => (
                        <option key={opt.value} value={opt.value} className="bg-card text-foreground">
                          {opt.label}
                        </option>
                      ))}
                    </select>
                  </div>
                </div>
              </div>

              {/* Advanced playback */}
              <div className="rounded-2xl border border-border/80 bg-card/90 shadow-xs overflow-hidden">
                <button
                  type="button"
                  onClick={() => setAdvancedPlaybackOpen((v) => !v)}
                  className="w-full px-5 py-4 flex items-center justify-between text-left hover:bg-accent/30 transition-colors cursor-pointer"
                >
                  <div>
                    <div className="text-sm font-medium text-foreground">Advanced playback</div>
                    <p className="text-xs text-foreground/75 mt-0.5">
                      Buffering and seek prefetch tuning for {preferredPlayer === 'vlc' ? 'VLC Media' : 'Browser Preview'}.
                    </p>
                  </div>
                  {advancedPlaybackOpen ? (
                    <ChevronDown className="w-4 h-4 text-foreground/75 shrink-0" />
                  ) : (
                    <ChevronRight className="w-4 h-4 text-foreground/75 shrink-0" />
                  )}
                </button>

                {advancedPlaybackOpen && (
                  <div className="border-t border-border/70 divide-y divide-border/70">
                    {/* Seek prefetch (used by active player's stream pipeline) */}
                    <div className="p-5 flex flex-col sm:flex-row sm:items-center justify-between gap-4">
                      <div className="space-y-1 max-w-md">
                        <div className="text-sm font-medium text-foreground">Seek prefetch buffer</div>
                        <p className="text-xs text-foreground/75 leading-relaxed">
                          Amount of ahead-of-playhead media prefetched for {preferredPlayer === 'vlc' ? 'VLC Media' : 'Browser Preview'} to reduce stalls when seeking.
                        </p>
                      </div>
                      <div className="sm:w-64 shrink-0 space-y-2">
                        <div className="flex items-center justify-between text-xs">
                          <span className="text-foreground/75">Prefetch size</span>
                          <span className="font-mono font-semibold text-foreground">{bufferSizeMb} MB</span>
                        </div>
                        <Slider
                          aria-label="Seek prefetch buffer in megabytes"
                          value={[bufferSizeMb]}
                          min={1}
                          max={16}
                          step={1}
                          onValueChange={handleBufferChange}
                          className="cursor-pointer"
                        />
                      </div>
                    </div>

                    {/* VLC network cache: shown ONLY when VLC is selected */}
                    {preferredPlayer === 'vlc' && (
                      <div className="p-5 flex flex-col sm:flex-row sm:items-center justify-between gap-4">
                        <div className="space-y-1 max-w-md">
                          <div className="text-sm font-medium text-foreground">VLC network cache</div>
                          <p className="text-xs text-foreground/75 leading-relaxed">
                            Sets VLC&apos;s <code className="font-mono text-foreground">--network-caching</code> buffer. Higher values smooth jitter at the cost of slower startup and seek resume.
                          </p>
                        </div>
                        <div className="sm:w-64 shrink-0 space-y-2">
                          <div className="flex items-center justify-between text-xs">
                            <span className="text-foreground/75">VLC cache</span>
                            <span className="font-mono font-semibold text-foreground">{networkCachingMs} ms</span>
                          </div>
                          <Slider
                            aria-label="VLC network caching in milliseconds"
                            value={[networkCachingMs]}
                            min={100}
                            max={2000}
                            step={50}
                            onValueChange={handleNetworkCachingChange}
                            className="cursor-pointer"
                          />
                        </div>
                      </div>
                    )}
                  </div>
                )}
              </div>
            </div>
          )}

          {/* 2. TELEGRAM ACCOUNTS */}
          {activeSection === 'accounts' && (
            <div className="rounded-2xl border border-border/80 bg-card/90 divide-y divide-border/70 shadow-xs">
              {/* Primary account */}
              <div className="p-5 flex flex-col sm:flex-row sm:items-center justify-between gap-4">
                <div className="space-y-1.5 max-w-md">
                  <div className="flex items-center gap-2">
                    <ShieldCheck className="w-4 h-4 text-primary shrink-0" />
                    <span className="text-sm font-medium text-foreground">Primary account</span>
                    <Badge
                      variant="outline"
                      className={
                        authStatus?.authenticated
                          ? 'bg-emerald-500/15 text-emerald-700 dark:text-emerald-400 border-emerald-500/30 text-xs'
                          : 'bg-muted text-foreground/75 text-xs'
                      }
                    >
                      {authStatus?.authenticated ? 'Connected' : 'Disconnected'}
                    </Badge>
                  </div>
                  {authStatus?.authenticated ? (
                    <div className="text-xs text-foreground/80 space-y-0.5">
                      <div className="font-medium text-foreground">
                        {(authStatus.first_name && authStatus.first_name.trim() !== '.' ? authStatus.first_name : null) ||
                          (authStatus.username ? `@${authStatus.username}` : authStatus.phone || 'Telegram User')}
                      </div>
                      <div className="flex flex-wrap items-center gap-2 font-mono text-foreground/75">
                        {authStatus.username && <span>@{authStatus.username}</span>}
                        {authStatus.phone && <span>{authStatus.phone}</span>}
                      </div>
                    </div>
                  ) : (
                    <p className="text-xs text-foreground/75 leading-relaxed">
                      Sign in with your primary Telegram MTProto session to browse channels and stream media.
                    </p>
                  )}
                </div>

                <Button
                  variant={authStatus?.authenticated ? 'outline' : 'default'}
                  size="sm"
                  onClick={() => setAuthModalOpen(true)}
                  className="text-xs cursor-pointer shrink-0"
                >
                  {authStatus?.authenticated ? 'Manage primary session' : 'Connect Telegram MTProto'}
                </Button>
              </div>

              {/* Multi-account downloads & availability */}
              <div className="p-5 flex flex-col sm:flex-row sm:items-center justify-between gap-4">
                <div className="space-y-1 max-w-md">
                  <div className="flex flex-wrap items-center gap-2">
                    <span className="text-sm font-medium text-foreground">Multi-account downloads</span>
                    <Badge
                      variant="outline"
                      className={
                        turboEnabled
                          ? 'bg-amber-500/15 text-amber-700 dark:text-amber-400 border-amber-500/30 text-xs'
                          : 'bg-muted text-foreground/75 text-xs'
                      }
                    >
                      {turboEnabled ? 'Enabled' : 'Paused'}
                    </Badge>
                  </div>
                  <p className="text-xs text-foreground/80 leading-relaxed">
                    {totalConnectedAccounts} {totalConnectedAccounts === 1 ? 'account' : 'accounts'} connected ·{' '}
                    {turboAccounts.length} additional {turboAccounts.length === 1 ? 'account' : 'accounts'}
                  </p>
                  <p className="text-xs text-foreground/75 leading-relaxed">
                    Distributes media chunk downloads across connected MTProto sessions to reduce per-session throttling.
                  </p>
                  {runtimeAccountsServing !== null && runtimeAccountsServing > 1 && (
                    <div className="inline-flex items-center gap-1.5 text-xs font-medium text-emerald-700 dark:text-emerald-400 bg-emerald-500/10 border border-emerald-500/25 rounded-lg px-2.5 py-1 mt-1">
                      <Activity className="w-3.5 h-3.5" />
                      <span>{runtimeAccountsServing} accounts serving this stream</span>
                    </div>
                  )}
                </div>
                <div className="flex items-center gap-3 shrink-0">
                  <span className="text-xs text-foreground/75">
                    {turboAccounts.length} / {maxExtra} extra slots
                  </span>
                  <Switch
                    aria-label="Toggle multi-account downloads"
                    checked={turboEnabled}
                    disabled={togglingTurbo}
                    onCheckedChange={handleToggleTurbo}
                    className="cursor-pointer"
                  />
                </div>
              </div>

              {/* Additional accounts */}
              <div className="p-5 space-y-3.5">
                <div className="flex flex-col sm:flex-row sm:items-center justify-between gap-3">
                  <div>
                    <div className="text-sm font-medium text-foreground">Additional accounts</div>
                    <p className="text-xs text-foreground/75 mt-0.5">
                      Add distinct Telegram accounts for multi-account download pooling. Duplicate logins are blocked.
                    </p>
                  </div>
                  <div className="flex items-center gap-2 shrink-0">
                    {canAddAnother && (
                      <Button
                        variant="default"
                        size="sm"
                        onClick={() => {
                          setSecondaryModalMode('add');
                          setSecondaryModalOpen(true);
                        }}
                        className="text-xs cursor-pointer bg-amber-600 hover:bg-amber-700 text-white border-0"
                      >
                        <Zap className="w-3.5 h-3.5 mr-1.5" />
                        Add account
                      </Button>
                    )}
                    {turboAccounts.length > 0 && (
                      <Button
                        variant="outline"
                        size="sm"
                        onClick={() => {
                          setSecondaryModalMode('manage');
                          setSecondaryModalOpen(true);
                        }}
                        className="text-xs cursor-pointer"
                      >
                        Manage ({turboAccounts.length} additional)
                      </Button>
                    )}
                  </div>
                </div>

                {turboAccounts.length > 0 ? (
                  <div className="space-y-2">
                    {turboAccounts.map((acc, idx) => {
                      const cleanName =
                        (acc.name && acc.name.trim() !== '.' ? acc.name.trim() : null) ||
                        (acc.first_name && acc.first_name.trim() !== '.' ? acc.first_name.trim() : null) ||
                        (acc.username ? `@${acc.username}` : null) ||
                        acc.phone ||
                        `Additional account ${idx + 1}`;
                      const showUsername = Boolean(acc.username && cleanName !== `@${acc.username}`);
                      const showPhone = Boolean(acc.phone && cleanName !== acc.phone);
                      return (
                        <div
                          key={acc.slot}
                          className="p-3 rounded-xl bg-accent/35 border border-border flex items-center justify-between gap-3"
                        >
                          <div className="flex items-center gap-3 min-w-0">
                            <div className="w-9 h-9 rounded-full bg-amber-500/20 flex items-center justify-center font-bold text-amber-600 dark:text-amber-400 text-sm shrink-0">
                              {cleanName.replace(/^@/, '').charAt(0).toUpperCase() || idx + 1}
                            </div>
                            <div className="min-w-0">
                              <div className="flex items-center gap-2 flex-wrap">
                                <span className="text-xs font-semibold text-foreground truncate">{cleanName}</span>
                                <Badge variant="outline" className="text-xs bg-amber-500/10 text-amber-700 dark:text-amber-400 border-amber-500/30">
                                  Additional #{idx + 1}
                                </Badge>
                                {acc.is_premium && (
                                  <Badge variant="outline" className="text-xs bg-primary/10 text-primary border-primary/25">
                                    Premium
                                  </Badge>
                                )}
                              </div>
                              {(showUsername || showPhone) && (
                                <div className="flex items-center gap-2 text-xs text-foreground/75 mt-0.5">
                                  {showUsername && <span>@{acc.username}</span>}
                                  {showPhone && <span className="font-mono">{acc.phone}</span>}
                                </div>
                              )}
                            </div>
                          </div>
                          <span className="text-xs text-emerald-700 dark:text-emerald-400 font-medium shrink-0">
                            Available
                          </span>
                        </div>
                      );
                    })}
                  </div>
                ) : (
                  <div className="text-xs text-foreground/75 bg-accent/25 p-3.5 rounded-xl border border-border/70">
                    No additional Telegram accounts connected. Only your primary account is currently available for streaming and downloads.
                  </div>
                )}
              </div>
            </div>
          )}

          {/* 3. STORAGE & OFFLINE */}
          {activeSection === 'storage' && (
            <div className="rounded-2xl border border-border/80 bg-card/90 divide-y divide-border/70 shadow-xs">
              {/* Cache size & clear cache */}
              <div className="p-5 flex flex-col sm:flex-row sm:items-center justify-between gap-4">
                <div className="space-y-1 max-w-md">
                  <div className="flex items-center gap-2">
                    <span className="text-sm font-medium text-foreground">Temporary stream cache</span>
                    <Badge variant="secondary" className="text-xs font-mono">
                      {reclaimableCacheMb.toFixed(1)} MB
                    </Badge>
                  </div>
                  <p className="text-xs text-foreground/75 leading-relaxed">
                    Reclaimable temporary video preview chunks and metadata{cacheStatus?.file_count !== undefined ? ` (${cacheStatus.file_count} files)` : ''}. Does not delete saved offline videos.
                  </p>
                </div>

                <div className="shrink-0">
                  {!showClearCacheConfirm ? (
                    <Button
                      variant="outline"
                      size="sm"
                      onClick={() => setShowClearCacheConfirm(true)}
                      disabled={clearingCache}
                      className="h-9 text-xs gap-1.5 cursor-pointer text-destructive hover:bg-destructive/10 border-destructive/30"
                    >
                      <Trash2 className="w-3.5 h-3.5 text-destructive" />
                      <span>{clearingCache ? 'Clearing...' : `Clear cache (${reclaimableCacheMb.toFixed(1)} MB)`}</span>
                    </Button>
                  ) : (
                    <div className="flex items-center gap-2">
                      <Button
                        variant="destructive"
                        size="sm"
                        onClick={async () => {
                          setShowClearCacheConfirm(false);
                          await handleClearCache();
                        }}
                        disabled={clearingCache}
                        className="h-8 text-xs cursor-pointer"
                      >
                        Confirm clear ({reclaimableCacheMb.toFixed(1)} MB)
                      </Button>
                      <Button
                        variant="outline"
                        size="sm"
                        onClick={() => setShowClearCacheConfirm(false)}
                        disabled={clearingCache}
                        className="h-8 text-xs cursor-pointer"
                      >
                        Cancel
                      </Button>
                    </div>
                  )}
                </div>
              </div>

              {/* Save completed videos */}
              <div className="p-5 flex flex-col sm:flex-row sm:items-center justify-between gap-4">
                <div className="space-y-1 max-w-md">
                  <div className="flex items-center gap-2">
                    <FolderDown className="w-4 h-4 text-primary" />
                    <span className="text-sm font-medium text-foreground">Save completed videos</span>
                  </div>
                  <p className="text-xs text-foreground/75 leading-relaxed">
                    Automatically saves fully streamed videos and synced subtitles into your local offline library.
                  </p>
                </div>
                <Switch
                  aria-label="Save completed videos"
                  checked={offlineSaver}
                  disabled={togglingOffline}
                  onCheckedChange={handleToggleOfflineSaver}
                  className="cursor-pointer shrink-0"
                />
              </div>

              {/* Destination folder */}
              <div className="p-5 flex flex-col sm:flex-row sm:items-start justify-between gap-4">
                <div className="space-y-1 max-w-md">
                  <div className="text-sm font-medium text-foreground">Destination folder</div>
                  <p className="text-xs text-foreground/75 leading-relaxed">
                    Completed videos are organized automatically into movies, TV seasons, and side-by-side subtitles.
                  </p>
                </div>
                <div className="sm:w-72 shrink-0 p-3 rounded-xl bg-accent/35 border border-border/70 font-mono text-xs text-foreground/85 space-y-1">
                  <div className="font-semibold text-foreground">~/Videos/Telegram_Cinema/</div>
                  <div>• Movies/Title (Year)/Title.mp4</div>
                  <div>• TV_Shows/Title/Season XX/Episode.mp4</div>
                  <div>• Auto-synced .srt tracks side-by-side</div>
                </div>
              </div>
            </div>
          )}

          {/* 4. DEVICES & PAIRING */}
          {activeSection === 'devices' && (
            <div className="rounded-2xl border border-border/80 bg-card/90 divide-y divide-border/70 shadow-xs">
              {/* LAN access status */}
              <div className="p-5 flex flex-col sm:flex-row sm:items-center justify-between gap-4">
                <div className="space-y-1 max-w-md">
                  <div className="text-sm font-medium text-foreground">LAN access status</div>
                  <p className="text-xs text-foreground/75 leading-relaxed">
                    Local server endpoint reachable by phones, tablets, and secondary browsers on your network.
                  </p>
                </div>
                <div className="font-mono text-xs px-3 py-2 rounded-lg bg-accent/40 border border-border text-foreground shrink-0">
                  {serverEndpoint}
                </div>
              </div>

              {/* Generate pairing code */}
              <div className="p-5 space-y-3">
                <div className="flex flex-col sm:flex-row sm:items-center justify-between gap-4">
                  <div className="space-y-1 max-w-md">
                    <div className="text-sm font-medium text-foreground">Generate pairing code</div>
                    <p className="text-xs text-foreground/75 leading-relaxed">
                      Create a one-time 6-digit code to pair another device on your LAN without manually copying tokens.
                    </p>
                  </div>
                  <Button
                    size="sm"
                    variant="outline"
                    disabled={lanPairLoading}
                    onClick={async () => {
                      setLanPairLoading(true);
                      try {
                        const res = await api.createLanPairCode();
                        setLanPairCode(res.code);
                        addToast({
                          type: 'success',
                          title: 'Pairing Code Ready',
                          message: `Code ${res.code} is valid for ${Math.round(res.expires_in / 60)} minutes.`,
                        });
                      } catch (err: any) {
                        addToast({
                          type: 'error',
                          title: 'Pairing Code Unavailable',
                          message: err?.message || 'Pairing codes can only be generated from the local host.',
                        });
                      } finally {
                        setLanPairLoading(false);
                      }
                    }}
                    className="h-9 text-xs cursor-pointer shrink-0"
                  >
                    {lanPairLoading ? 'Generating...' : 'Generate pairing code'}
                  </Button>
                </div>

                {lanPairCode && (
                  <div className="flex flex-wrap items-center gap-3 p-3.5 rounded-xl bg-primary/10 border border-primary/25">
                    <span className="text-xs font-medium text-foreground/85">Active 6-digit code:</span>
                    <code className="font-mono text-lg font-bold tracking-[0.35em] text-primary">{lanPairCode}</code>
                    <span className="text-xs text-foreground/75 ml-auto">Expires in 5 min (one-time use)</span>
                  </div>
                )}
              </div>

              {/* Paired devices */}
              <div className="p-5 space-y-3">
                <div className="text-sm font-medium text-foreground">Paired devices</div>
                {lanDevices.filter((d) => !d.revoked).length > 0 ? (
                  <div className="space-y-2">
                    {lanDevices
                      .filter((d) => !d.revoked)
                      .map((dev) => (
                        <div
                          key={dev.device_id}
                          className="flex items-center justify-between gap-3 text-xs px-3.5 py-2.5 rounded-xl bg-accent/30 border border-border/70"
                        >
                          <div className="min-w-0">
                            <div className="font-medium text-foreground truncate">{dev.label}</div>
                            <div className="text-foreground/75 font-mono text-xs mt-0.5">
                              {dev.ip} · {dev.device_id}
                            </div>
                          </div>
                          <Button
                            size="sm"
                            variant="ghost"
                            className="h-8 text-xs text-destructive hover:text-destructive hover:bg-destructive/10 cursor-pointer shrink-0"
                            onClick={async () => {
                              if (typeof window !== 'undefined') {
                                const confirmed = window.confirm(
                                  `Revoke LAN access for "${dev.label}"? That device will need to pair again.`,
                                );
                                if (!confirmed) return;
                              }
                              try {
                                await api.revokeLanDevice(dev.device_id);
                                setLanDevices((prev) =>
                                  prev.map((d) => (d.device_id === dev.device_id ? { ...d, revoked: true } : d)),
                                );
                                addToast({
                                  type: 'info',
                                  title: 'Access Revoked',
                                  message: `Revoked LAN access for ${dev.label}.`,
                                });
                              } catch (err: unknown) {
                                addToast({
                                  type: 'error',
                                  title: 'Revoke Failed',
                                  message: err instanceof Error ? err.message : 'Unable to revoke LAN device access.',
                                });
                              }
                            }}
                          >
                            Revoke access
                          </Button>
                        </div>
                      ))}
                  </div>
                ) : (
                  <p className="text-xs text-foreground/75">No paired LAN devices are currently active.</p>
                )}
              </div>
            </div>
          )}

          {/* 5. APPEARANCE */}
          {activeSection === 'appearance' && (
            <div className="rounded-2xl border border-border/80 bg-card/90 p-5 space-y-4 shadow-xs">
              <div className="flex items-center justify-between gap-2">
                <div>
                  <div className="text-sm font-medium text-foreground">Interface theme</div>
                  <p className="text-xs text-foreground/75 mt-0.5">
                    Select a visual theme. Changes apply immediately across all views.
                  </p>
                </div>
                <Badge variant="outline" className="text-xs">
                  {theme === 'cyber-emerald'
                    ? 'Midnight Emerald'
                    : theme === 'crimson-neon'
                    ? 'Crimson Neon'
                    : theme === 'dark'
                    ? 'Onyx Dark'
                    : 'Daylight'}
                </Badge>
              </div>

              <div className="grid grid-cols-1 sm:grid-cols-2 gap-3">
                {[
                  {
                    id: 'cyber-emerald' as const,
                    name: 'Midnight Emerald',
                    subtitle: 'Cyber Core Glow',
                    swatchClass: 'bg-emerald-500 shadow-sm shadow-emerald-500/50',
                    activeClass: 'border-emerald-500/60 bg-emerald-500/10 ring-1 ring-emerald-500/40',
                    icon: <Sparkles className="w-4 h-4 text-emerald-400" />,
                  },
                  {
                    id: 'crimson-neon' as const,
                    name: 'Crimson Neon',
                    subtitle: 'Cyber Scarlet Glow',
                    swatchClass: 'bg-rose-500 shadow-sm shadow-rose-500/50',
                    activeClass: 'border-rose-500/60 bg-rose-500/10 ring-1 ring-rose-500/40',
                    icon: <Flame className="w-4 h-4 text-rose-400" />,
                  },
                  {
                    id: 'dark' as const,
                    name: 'Onyx Dark',
                    subtitle: 'Monochrome Slate',
                    swatchClass: 'bg-slate-400',
                    activeClass: 'border-sky-500/60 bg-sky-500/10 ring-1 ring-sky-500/40',
                    icon: <Moon className="w-4 h-4 text-sky-400" />,
                  },
                  {
                    id: 'light' as const,
                    name: 'Daylight',
                    subtitle: 'Clean Crisp Light',
                    swatchClass: 'bg-amber-400',
                    activeClass: 'border-amber-500/60 bg-amber-500/10 ring-1 ring-amber-500/40',
                    icon: <Sun className="w-4 h-4 text-amber-500" />,
                  },
                ].map((opt) => {
                  const selected = theme === opt.id;
                  return (
                    <button
                      key={opt.id}
                      type="button"
                      onClick={() => setTheme(opt.id)}
                      aria-pressed={selected}
                      className={`p-4 rounded-xl border text-left flex flex-col justify-between gap-3 transition-all cursor-pointer ${
                        selected
                          ? `${opt.activeClass} shadow-xs`
                          : 'border-border/80 bg-card/50 hover:bg-accent/40'
                      }`}
                    >
                      <div className="flex items-center justify-between w-full">
                        <div className="flex items-center gap-2">
                          <span className={`w-4 h-4 rounded-full ${opt.swatchClass}`} />
                          {opt.icon}
                        </div>
                        {selected && (
                          <span className="inline-flex items-center justify-center w-5 h-5 rounded-full bg-primary text-primary-foreground">
                            <Check className="w-3.5 h-3.5" />
                          </span>
                        )}
                      </div>
                      <div>
                        <div className="text-sm font-semibold text-foreground">{opt.name}</div>
                        <div className="text-xs text-foreground/75 mt-0.5">{opt.subtitle}</div>
                      </div>
                    </button>
                  );
                })}
              </div>
            </div>
          )}

          {/* 6. SYSTEM */}
          {activeSection === 'system' && (
            <div className="space-y-5">
              {/* Last playback diagnostics */}
              <div className="rounded-2xl border border-border/80 bg-card/90 p-5 space-y-4 shadow-xs">
                <div className="flex flex-wrap items-center justify-between gap-3">
                  <div>
                    <div className="flex items-center gap-2">
                      <Activity className="w-4 h-4 text-primary" />
                      <h3 className="text-sm font-semibold text-foreground">Last playback diagnostics</h3>
                    </div>
                    <p className="text-xs text-foreground/75 mt-0.5">
                      Breaks down where startup and seek delays occurred for the most recent stream.
                    </p>
                  </div>
                  <Button
                    size="sm"
                    variant="outline"
                    disabled={loadingDiag}
                    onClick={() => void loadPlaybackDiagnostics()}
                    className="h-8 text-xs gap-1.5 cursor-pointer"
                  >
                    <RefreshCw className={`w-3.5 h-3.5 ${loadingDiag ? 'animate-spin' : ''}`} />
                    <span>Refresh</span>
                  </Button>
                </div>

                {playbackDiag?.last_playback ? (
                  <div className="space-y-3">
                    <div className="flex flex-wrap items-center gap-2 text-xs text-foreground/80">
                      {playbackDiag.last_playback.filename && (
                        <span className="font-mono font-medium text-foreground truncate max-w-md">
                          {playbackDiag.last_playback.filename}
                        </span>
                      )}
                      {playbackDiag.last_playback.player && (
                        <Badge variant="outline" className="text-xs uppercase">
                          {playbackDiag.last_playback.player}
                        </Badge>
                      )}
                      {runtimeAccountsServing !== null && runtimeAccountsServing > 1 && (
                        <Badge variant="outline" className="text-xs bg-emerald-500/10 text-emerald-700 dark:text-emerald-400 border-emerald-500/30">
                          {runtimeAccountsServing} accounts serving this stream
                        </Badge>
                      )}
                    </div>

                    <div className="rounded-xl border border-border/70 divide-y divide-border/70 bg-accent/20 text-xs">
                      <div className="p-3 flex flex-col sm:flex-row sm:items-center justify-between gap-2">
                        <div>
                          <div className="font-medium text-foreground">Play clicked → first VLC HTTP request</div>
                          <div className="text-foreground/75 mt-0.5">Time before VLC asked the backend for media</div>
                        </div>
                        <div className="font-mono font-semibold text-foreground shrink-0">
                          {formatMs(playbackDiag.last_playback.play_to_first_request_ms)}
                        </div>
                      </div>

                      <div className="p-3 flex flex-col sm:flex-row sm:items-center justify-between gap-2">
                        <div>
                          <div className="font-medium text-foreground">
                            First request → Time to first byte
                          </div>
                          <div className="text-foreground/75 mt-0.5">How long the backend took to start serving</div>
                        </div>
                        <div className="flex items-center gap-2 shrink-0">
                          {playbackDiag.last_playback.first_source && (
                            <Badge variant="secondary" className="text-xs">
                              {playbackDiag.last_playback.first_source === 'cache'
                                ? 'Served from cache'
                                : 'Fetched from Telegram'}
                            </Badge>
                          )}
                          <span className="font-mono font-semibold text-foreground">
                            {formatMs(playbackDiag.last_playback.first_request_to_first_byte_ms)}
                          </span>
                        </div>
                      </div>

                      <div className="p-3 flex flex-col sm:flex-row sm:items-center justify-between gap-2">
                        <div>
                          <div className="font-medium text-foreground">Seek request → first byte of new range</div>
                          <div className="text-foreground/75 mt-0.5">
                            Backend response time at the seeked byte offset
                            {playbackDiag.last_playback.seek_range_start
                              ? ` (${(playbackDiag.last_playback.seek_range_start / (1024 * 1024)).toFixed(1)} MB)`
                              : ''}
                          </div>
                        </div>
                        <div className="flex items-center gap-2 shrink-0">
                          {playbackDiag.last_playback.seek_source && (
                            <Badge variant="secondary" className="text-xs">
                              {playbackDiag.last_playback.seek_source === 'cache'
                                ? 'Served from cache'
                                : 'Fetched from Telegram'}
                            </Badge>
                          )}
                          <span className="font-mono font-semibold text-foreground">
                            {formatMs(playbackDiag.last_playback.seek_to_first_byte_ms)}
                          </span>
                        </div>
                      </div>

                      <div className="p-3 flex flex-col sm:flex-row sm:items-center justify-between gap-2">
                        <div>
                          <div className="font-medium text-foreground">
                            First byte → {playbackDiag.last_playback.player_telemetry_confirmed ? 'Playback resumed' : 'Player telemetry'}
                          </div>
                          <div className="text-foreground/75 mt-0.5">
                            Additional time before player telemetry confirmed playback resumed
                          </div>
                        </div>
                        <div className="font-mono font-semibold text-foreground shrink-0">
                          {playbackDiag.last_playback.player_telemetry_confirmed
                            ? formatMs(playbackDiag.last_playback.first_byte_to_resumed_ms)
                            : 'Unavailable (no player telemetry)'}
                        </div>
                      </div>
                    </div>
                  </div>
                ) : (
                  <div className="p-3.5 rounded-xl bg-accent/25 border border-border/70 text-xs text-foreground/75">
                    No playback recorded in this session yet. Start playing a video to capture startup and seek timings.
                  </div>
                )}
              </div>

              {/* Backend Connection Test */}
              <div className="rounded-2xl border border-border/80 bg-card/90 p-5 flex flex-col sm:flex-row sm:items-center justify-between gap-4 shadow-xs">
                <div className="space-y-1 max-w-md">
                  <div className="flex items-center gap-2">
                    <Wifi className="w-4 h-4 text-primary" />
                    <span className="text-sm font-semibold text-foreground">
                      {pingDetails ? `Latency · ${pingDetails.ms} ms` : pinging ? 'Latency · Testing...' : 'Latency · Untested'}
                    </span>
                  </div>
                  {pingDetails ? (
                    <p className="text-xs text-foreground/80 leading-relaxed">
                      Target: <span className="font-mono text-foreground">{pingDetails.target}</span> · Checked at {pingDetails.checkedAt}
                    </p>
                  ) : (
                    <p className="text-xs text-foreground/75 leading-relaxed">
                      Measures local/LAN backend API responsiveness. Telegram media requests depend separately on MTProto DC latency.
                    </p>
                  )}
                </div>

                <Button
                  variant="outline"
                  size="sm"
                  onClick={handleTestConnection}
                  disabled={pinging}
                  className="h-9 text-xs gap-1.5 cursor-pointer shrink-0"
                >
                  <Wifi className={`w-3.5 h-3.5 ${pinging ? 'animate-pulse' : ''}`} />
                  <span>{pinging ? 'Testing...' : 'Test connection'}</span>
                </Button>
              </div>

              {/* App Updates */}
              <div className="rounded-2xl border border-border/80 bg-card/90 p-5 space-y-4 shadow-xs">
                <div className="flex flex-wrap items-start justify-between gap-3">
                  <div className="space-y-1">
                    <div className="flex flex-wrap items-center gap-2">
                      <Package className="w-4 h-4 text-primary" />
                      <h3 className="text-sm font-semibold text-foreground">App updates</h3>
                      <Badge variant="outline" className="text-xs font-mono">
                        Current: {updateInfo?.current_version ? `v${updateInfo.current_version.replace(/^v/i, '')}` : '—'}
                      </Badge>
                      {updateInfo?.latest_version && (
                        <Badge
                          variant={updateInfo.update_available ? 'default' : 'secondary'}
                          className={
                            updateInfo.update_available
                              ? 'text-xs font-mono bg-primary text-primary-foreground'
                              : 'text-xs font-mono'
                          }
                        >
                          Latest: v{updateInfo.latest_version.replace(/^v/i, '')}
                        </Badge>
                      )}
                      {updateInfo && (
                        <Badge variant="outline" className="text-xs font-mono text-foreground/80">
                          {updateInfo.platform}/{updateInfo.arch} ({formatInstallMethod(updateInfo.install_method)})
                        </Badge>
                      )}
                    </div>
                    <p className="text-xs text-foreground/75">
                      Checks GitHub Releases (<span className="font-mono">Myselfnandha/TPot.G</span>).
                    </p>
                  </div>

                  <div className="flex flex-wrap items-center gap-3">
                    <div className="flex items-center gap-2">
                      <span className="text-xs text-foreground/80">Auto-update</span>
                      <Switch
                        aria-label="Auto-check and install updates"
                        checked={autoCheckUpdates}
                        onCheckedChange={handleToggleAutoCheckUpdates}
                        className="cursor-pointer"
                      />
                    </div>
                    <Button
                      size="sm"
                      variant="outline"
                      disabled={checkingUpdate}
                      onClick={() => void loadUpdateCheck(true)}
                      className="h-8 text-xs gap-1.5 cursor-pointer"
                    >
                      <RefreshCw className={`w-3.5 h-3.5 ${checkingUpdate ? 'animate-spin' : ''}`} />
                      <span>{checkingUpdate ? 'Checking...' : 'Check for updates'}</span>
                    </Button>
                  </div>
                </div>

                <div className="grid grid-cols-1 sm:grid-cols-2 gap-3 pt-1">
                  <div className="flex items-center justify-between gap-3 rounded-xl border border-border/60 bg-background/40 px-3.5 py-2.5">
                    <div className="space-y-0.5">
                      <div className="text-xs font-medium text-foreground">Minor updates</div>
                      <div className="text-[11px] text-foreground/70">
                        Include stable minor &amp; patch releases (default: major only).
                      </div>
                    </div>
                    <Switch
                      aria-label="Include minor updates"
                      checked={includeMinorUpdates}
                      onCheckedChange={(v) => void handleToggleMinorUpdates(v)}
                      className="cursor-pointer"
                    />
                  </div>
                  <div className="flex items-center justify-between gap-3 rounded-xl border border-border/60 bg-background/40 px-3.5 py-2.5">
                    <div className="space-y-0.5">
                      <div className="text-xs font-medium text-foreground">Beta-testing updates</div>
                      <div className="text-[11px] text-foreground/70">
                        Include pre-release and beta builds.
                      </div>
                    </div>
                    <Switch
                      aria-label="Include beta updates"
                      checked={includeBetaUpdates}
                      onCheckedChange={(v) => void handleToggleBetaUpdates(v)}
                      className="cursor-pointer"
                    />
                  </div>
                </div>

                {updateError && (
                  <div className="p-3 rounded-lg bg-destructive/10 border border-destructive/20 text-xs text-destructive">
                    {updateError}
                  </div>
                )}

                {updateInfo && !updateInfo.update_available && !updateError && (
                  <div className="flex items-center gap-2 p-3 rounded-lg bg-emerald-500/10 border border-emerald-500/20 text-xs text-emerald-700 dark:text-emerald-400">
                    <CheckCircle2 className="w-4 h-4 shrink-0" />
                    <span>You are running the latest version ({updateInfo.current_version}).</span>
                  </div>
                )}

                {updateInfo?.update_available && (
                  <div className="p-4 rounded-xl bg-primary/5 border border-primary/20 space-y-3">
                    <div className="flex flex-wrap items-center justify-between gap-2">
                      <div className="text-sm font-semibold text-foreground">
                        New release v{updateInfo.latest_version?.replace(/^v/i, '')} available
                      </div>
                      {(updateInfo.asset?.name || updateInfo.asset_name) && (
                        <div className="text-xs font-mono text-foreground/80">
                          Asset: <span className="text-foreground">{updateInfo.asset?.name || updateInfo.asset_name}</span>{' '}
                          ({formatBytes(updateInfo.asset?.size ?? updateInfo.asset_size ?? 0, 1)})
                        </div>
                      )}
                    </div>

                    {cleanedNotes && (
                      <div className="p-3 rounded-lg bg-background/70 border border-border/60 text-xs text-foreground/80 max-h-36 overflow-y-auto whitespace-pre-wrap leading-relaxed">
                        {cleanedNotes}
                      </div>
                    )}

                    {updateInfo.install_method === 'unknown' && !updateInfo.can_auto_install && (
                      <p className="text-xs text-foreground/80">
                        Install method could not be determined automatically for {updateInfo.platform}/{updateInfo.arch}. Download the appropriate package from the release page.
                      </p>
                    )}

                    {updateInfo.install_method === 'source_git' && (
                      <p className="text-xs text-foreground/80">
                        Updating a Git source checkout runs <span className="font-mono text-foreground">git pull --ff-only</span> and refreshes Python/Node dependencies automatically if lockfiles change.
                      </p>
                    )}

                    {updateInfo.install_method === 'macos_dmg' && (
                      <p className="text-xs text-foreground/80">
                        macOS updates are manual: after opening the downloaded DMG, drag <span className="font-medium text-foreground">TPot.G</span> into your <span className="font-medium text-foreground">Applications</span> folder to replace the current version.
                      </p>
                    )}

                    <div className="flex flex-wrap items-center gap-2">
                      {updateInfo.can_auto_install && (
                        <Button
                          size="sm"
                          disabled={installingUpdate}
                          onClick={() => void handleInstallUpdate()}
                          className="h-8 text-xs gap-1.5 cursor-pointer"
                        >
                          <Download className="w-3.5 h-3.5" />
                          <span>
                            {installingUpdate
                              ? updateInfo.install_method === 'source_git'
                                ? 'Pulling & Updating...'
                                : 'Downloading & Installing...'
                              : updateInfo.install_method === 'source_git'
                                ? 'Pull & Update'
                                : 'Download & Install Update'}
                          </span>
                        </Button>
                      )}
                      {(() => {
                        const assetDownloadUrl =
                          updateInfo.asset?.url ||
                          updateInfo.asset?.browser_download_url ||
                          updateInfo.asset?.download_url ||
                          updateInfo.asset_url;
                        const assetName = updateInfo.asset?.name || updateInfo.asset_name || undefined;
                        if (!assetDownloadUrl) return null;
                        return (
                          <a
                            href={assetDownloadUrl}
                            download={assetName}
                            target="_blank"
                            rel="noopener noreferrer"
                            className="inline-flex items-center gap-1.5 h-8 px-3 rounded-md border border-border bg-background hover:bg-accent text-xs font-medium text-foreground transition-colors"
                          >
                            <Download className="w-3.5 h-3.5" />
                            <span>Direct download</span>
                          </a>
                        );
                      })()}
                      {(updateInfo.release_url || updateInfo.html_url) && (
                        <a
                          href={updateInfo.release_url || updateInfo.html_url || '#'}
                          target="_blank"
                          rel="noopener noreferrer"
                          className="inline-flex items-center gap-1.5 h-8 px-3 rounded-md border border-border bg-background hover:bg-accent text-xs font-medium text-foreground transition-colors"
                        >
                          <span>View release</span>
                          <ExternalLink className="w-3.5 h-3.5" />
                        </a>
                      )}
                      {changelogUrl && (
                        <a
                          href={changelogUrl}
                          target="_blank"
                          rel="noopener noreferrer"
                          className="inline-flex items-center gap-1.5 h-8 px-3 rounded-md border border-border bg-background hover:bg-accent text-xs font-medium text-foreground transition-colors"
                        >
                          <span>View changelog</span>
                          <ExternalLink className="w-3.5 h-3.5" />
                        </a>
                      )}
                    </div>
                  </div>
                )}

                {installResult && (
                  <div
                    className={`p-3 rounded-lg border space-y-1.5 text-xs ${
                      installResult.status === 'dirty_working_tree' || installResult.status === 'error'
                        ? 'bg-destructive/10 border-destructive/25'
                        : 'bg-accent/40 border-border/70'
                    }`}
                  >
                    <div className="font-medium text-foreground">
                      Install status:{' '}
                      <span
                        className={`font-mono ${
                          installResult.status === 'dirty_working_tree' || installResult.status === 'error'
                            ? 'text-destructive'
                            : 'text-primary'
                        }`}
                      >
                        {installResult.status}
                      </span>
                    </div>
                    <p className="text-foreground/80">{installResult.message}</p>
                    {installResult.command && (
                      <pre className="p-2 rounded bg-background/80 border border-border/60 font-mono text-xs text-foreground overflow-x-auto">
                        {installResult.command}
                      </pre>
                    )}
                    {installResult.path && (
                      <div className="text-xs font-mono text-foreground/75">
                        Path: {installResult.path}
                      </div>
                    )}
                    {installResult.restart_required && installResult.status !== 'dirty_working_tree' && !restartDismissed && (
                      <div className="pt-2 mt-2 border-t border-border/60 flex flex-wrap items-center justify-between gap-3">
                        <span className="text-xs font-medium text-foreground">
                          Restart required to finish applying this update.
                        </span>
                        <div className="flex flex-wrap items-center gap-2">
                          <Button
                            size="sm"
                            disabled={restartingApp}
                            onClick={() => void handleRestartNow()}
                            className="h-8 text-xs gap-1.5 cursor-pointer"
                          >
                            <RotateCcw className={`w-3.5 h-3.5 ${restartingApp ? 'animate-spin' : ''}`} />
                            <span>{restartingApp ? 'Restarting...' : 'Restart Now'}</span>
                          </Button>
                          <Button
                            size="sm"
                            variant="outline"
                            disabled={restartingApp}
                            onClick={handleRestartLater}
                            className="h-8 text-xs cursor-pointer"
                          >
                            Restart Later
                          </Button>
                        </div>
                      </div>
                    )}
                    {installResult.restart_required && installResult.status !== 'dirty_working_tree' && restartDismissed && (
                      <div className="pt-2 mt-2 border-t border-border/60 flex flex-wrap items-center justify-between gap-2 text-xs text-foreground/75">
                        <span>Update staged. Restart TPot.G manually when you are ready to finish installing.</span>
                        <Button
                          size="sm"
                          variant="ghost"
                          disabled={restartingApp}
                          onClick={() => void handleRestartNow()}
                          className="h-7 px-2 text-xs cursor-pointer"
                        >
                          Restart Now
                        </Button>
                      </div>
                    )}
                  </div>
                )}
              </div>

              {/* Reset Preferences */}
              <div className="rounded-2xl border border-border/80 bg-card/90 p-5 space-y-4 shadow-xs">
                <div className="flex flex-col sm:flex-row sm:items-center justify-between gap-4">
                  <div className="space-y-1 max-w-md">
                    <div className="flex items-center gap-2">
                      <RotateCcw className="w-4 h-4 text-destructive" />
                      <span className="text-sm font-semibold text-foreground">Reset preferences</span>
                    </div>
                    <p className="text-xs text-foreground/75 leading-relaxed">
                      Restore playback, language, appearance, and update preferences to factory defaults. Your Telegram sessions, paired devices, and downloaded files stay intact.
                    </p>
                  </div>

                  {!showResetSettingsConfirm && (
                    <Button
                      variant="outline"
                      size="sm"
                      onClick={() => setShowResetSettingsConfirm(true)}
                      className="h-9 text-xs gap-1.5 cursor-pointer text-destructive hover:bg-destructive/10 border-destructive/30 shrink-0"
                    >
                      <RotateCcw className="w-3.5 h-3.5 text-destructive" />
                      <span>Reset preferences</span>
                    </Button>
                  )}
                </div>

                {showResetSettingsConfirm && (
                  <div className="p-4 rounded-xl bg-destructive/10 border border-destructive/25 space-y-3">
                    <div className="text-xs font-semibold text-foreground">
                      The following preference groups will be reset to their defaults:
                    </div>
                    <ul className="text-xs text-foreground/85 space-y-1 list-disc list-inside">
                      <li>Playback &amp; buffering (VLC Media, 4 MB prefetch, 1000 ms VLC network cache)</li>
                      <li>Audio &amp; subtitle language fallbacks</li>
                      <li>Appearance &amp; theme (Midnight Emerald)</li>
                      <li>App update auto-check (Enabled)</li>
                    </ul>
                    <div className="flex items-center gap-2 pt-1">
                      <Button
                        variant="destructive"
                        size="sm"
                        onClick={handleResetSettings}
                        className="h-8 text-xs cursor-pointer"
                      >
                        Confirm reset
                      </Button>
                      <Button
                        variant="ghost"
                        size="sm"
                        onClick={() => setShowResetSettingsConfirm(false)}
                        className="h-8 text-xs cursor-pointer"
                      >
                        Cancel
                      </Button>
                    </div>
                  </div>
                )}
              </div>
            </div>
          )}
        </main>
      </div>

      <SecondaryAuthModal
        open={secondaryModalOpen}
        onOpenChange={setSecondaryModalOpen}
        status={secondaryStatus}
        initialMode={secondaryModalMode}
        onSuccess={handleTurboAuthSuccess}
        addToast={addToast}
      />
    </div>
  );
};
