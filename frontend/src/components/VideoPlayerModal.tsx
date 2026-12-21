import React, { useRef, useState, useEffect, useCallback, useMemo } from 'react';
import type { CinemaVideo } from '@/types';
import { api } from '@/services/api';
import {
  Dialog,
  DialogContent,
  DialogHeader,
  DialogTitle,
} from '@/components/ui/dialog';
import { Button } from '@/components/ui/button';
import { cleanFileName, formatBytes, formatDuration } from '@/lib/formatters';
import { safeCopyToClipboard, readJsonStorage, writeJsonStorage } from '@/lib/clipboard';
import {
  AlertCircle,
  Check,
  ChevronDown,
  ChevronUp,
  Clapperboard,
  Download,
  Expand,
  ExternalLink,
  Gauge,
  Loader2,
  Maximize2,
  Minimize2,
  Pause,
  PictureInPicture2,
  Play,
  RefreshCw,
  RotateCcw,
  RotateCw,
  Shrink,
  SkipBack,
  SkipForward,
  Subtitles,
  Tv,
  Volume1,
  Volume2,
  VolumeX,
  Volume2 as AudioTrackIcon,
} from 'lucide-react';

type PlaybackState =
  | 'connecting'
  | 'loading'
  | 'playing'
  | 'paused'
  | 'buffering'
  | 'failed';

interface VideoPlayerModalProps {
  video: (CinemaVideo & { playback_seconds?: number }) | null;
  open: boolean;
  onOpenChange: (open: boolean) => void;
  onNext?: () => void;
  onPrevious?: () => void;
  hasNext?: boolean;
  hasPrevious?: boolean;
}

interface AudioTrackInfo {
  index: number;
  title: string;
  language?: string;
}

interface SubtitleTrackInfo {
  index: number;
  title: string;
  language?: string;
  vtt_url: string;
}

const PLAYBACK_RATES = [0.5, 0.75, 1, 1.25, 1.5, 2];
const PLAYER_UX_PREFS_KEY = 'tg_player_ux_prefs';

interface PlayerUxPrefs {
  volume: number;
  isMuted: boolean;
  playbackRate: number;
  fitMode: 'contain' | 'cover';
  subtitlesEnabled: boolean;
  isExpanded: boolean;
}

function readPlayerUxPrefs(): PlayerUxPrefs {
  const raw = readJsonStorage<Partial<PlayerUxPrefs>>(PLAYER_UX_PREFS_KEY, {});
  const volume =
    typeof raw.volume === 'number' && Number.isFinite(raw.volume)
      ? Math.max(0, Math.min(1, raw.volume))
      : 1;
  const isMuted = typeof raw.isMuted === 'boolean' ? raw.isMuted : false;
  const playbackRate =
    typeof raw.playbackRate === 'number' && PLAYBACK_RATES.includes(raw.playbackRate)
      ? raw.playbackRate
      : 1;
  const fitMode = raw.fitMode === 'cover' ? 'cover' : 'contain';
  const subtitlesEnabled = typeof raw.subtitlesEnabled === 'boolean' ? raw.subtitlesEnabled : true;
  const isExpanded = typeof raw.isExpanded === 'boolean' ? raw.isExpanded : true;
  return { volume, isMuted, playbackRate, fitMode, subtitlesEnabled, isExpanded };
}

const appendAuthToken = (url: string, token: string, grantToken?: string): string => {
  if (!url) return url;
  const cleaned = url.replace(/([?&])(grant|token)=[^&]*/g, '$1').replace(/[?&]+$/, '').replace(/\?&/, '?');
  if (grantToken) {
    const sep = cleaned.includes('?') ? '&' : '?';
    return `${cleaned}${sep}grant=${encodeURIComponent(grantToken)}`;
  }
  if (!token || token.length === 64) return cleaned;
  const sep = cleaned.includes('?') ? '&' : '?';
  return `${cleaned}${sep}token=${encodeURIComponent(token)}`;
};

interface VideoPlayerSessionProps {
  video: CinemaVideo & { playback_seconds?: number };
  onOpenChange: (open: boolean) => void;
  onNext?: () => void;
  onPrevious?: () => void;
  hasNext: boolean;
  hasPrevious: boolean;
}

const VideoPlayerSession: React.FC<VideoPlayerSessionProps> = ({
  video,
  onOpenChange,
  onNext,
  onPrevious,
  hasNext,
  hasPrevious,
}) => {
  const containerRef = useRef<HTMLDivElement>(null);
  const videoRef = useRef<HTMLVideoElement>(null);
  const timelineRef = useRef<HTMLDivElement>(null);
  const isDraggingTimeline = useRef(false);

  const isMkvContainer = Boolean(video.is_mkv) || /\.(mkv|avi|ts|flv|wmv|vob)$/i.test(video.filename);
  const resumeTargetSec = video.playback_seconds || (video as any)?.last_position_seconds || 0;
  const isMobile = typeof navigator !== 'undefined' && /Android|iPhone|iPad|iPod/i.test(navigator.userAgent);
  const isRemote =
    typeof window !== 'undefined' &&
    window.location.hostname !== 'localhost' &&
    window.location.hostname !== '127.0.0.1';
  const fdmCopiesLinkOnly = isMobile || isRemote;

  const initialUxPrefs = useMemo(() => readPlayerUxPrefs(), []);

  // Explicit Playback & Frame State
  const [playbackState, setPlaybackState] = useState<PlaybackState>('connecting');
  const [hasRenderedFrame, setHasRenderedFrame] = useState<boolean>(false);
  const [isExpanded, setIsExpanded] = useState<boolean>(initialUxPrefs.isExpanded);
  const [showDetails, setShowDetails] = useState<boolean>(false);
  const [showRestartConfirm, setShowRestartConfirm] = useState<boolean>(false);
  const [downloadStatus, setDownloadStatus] = useState<'idle' | 'started'>('idle');

  const [volume, setVolume] = useState<number>(initialUxPrefs.volume);
  const [isMuted, setIsMuted] = useState<boolean>(initialUxPrefs.isMuted);
  const prevVolumeRef = useRef<number>(initialUxPrefs.volume > 0 ? initialUxPrefs.volume : 1);
  const [playbackRate, setPlaybackRate] = useState<number>(initialUxPrefs.playbackRate);
  const [isFullscreen, setIsFullscreen] = useState<boolean>(false);
  const [fsIdleHidden, setFsIdleHidden] = useState<boolean>(false);
  const fsHideTimerRef = useRef<ReturnType<typeof setTimeout> | null>(null);
  const [fitMode, setFitMode] = useState<'contain' | 'cover'>(initialUxPrefs.fitMode);
  const [isFitMenuOpen, setIsFitMenuOpen] = useState<boolean>(false);
  const fitMenuRef = useRef<HTMLDivElement>(null);
  const [forceTransmux, setForceTransmux] = useState<boolean>(false);

  const useTransmux = isMkvContainer || forceTransmux;
  const [transmuxSeekSec, setTransmuxSeekSec] = useState<number>(() =>
    isMkvContainer && resumeTargetSec > 5 ? Math.floor(resumeTargetSec) : 0
  );
  const [recoveryNonce, setRecoveryNonce] = useState<number>(0);
  const [audioTrackIdx, setAudioTrackIdx] = useState<number>(0);
  const [subTrackIdx, setSubTrackIdx] = useState<number>(0);
  const [audioTracks, setAudioTracks] = useState<AudioTrackInfo[]>([]);
  const [subtitleTracks, setSubtitleTracks] = useState<SubtitleTrackInfo[]>([]);

  // Time, Seeking & Buffer Tracking
  const [currentTimeSec, setCurrentTimeSec] = useState<number>(
    isMkvContainer && resumeTargetSec > 5 ? Math.floor(resumeTargetSec) : 0
  );
  const [seekingToSec, setSeekingToSec] = useState<number | null>(null);
  const [bufferedPercent, setBufferedPercent] = useState<number>(0);
  const [bufferSecondsAhead, setBufferSecondsAhead] = useState<number | null>(null);
  const [hoverTime, setHoverTime] = useState<number | null>(null);
  const [hoverPct, setHoverPct] = useState<number | null>(null);
  const [measuredDuration, setMeasuredDuration] = useState<number>(0);

  // Diagnostics metrics
  const streamStartTimeRef = useRef<number>(0);
  const [ttfbMs, setTtfbMs] = useState<number | null>(null);
  const [firstFrameMs, setFirstFrameMs] = useState<number | null>(null);
  const [diagnosticDetail, setDiagnosticDetail] = useState<string | null>(null);

  // Subtitles & UI feedback
  const [subtitlesEnabled, setSubtitlesEnabled] = useState<boolean>(initialUxPrefs.subtitlesEnabled);

  useEffect(() => {
    writeJsonStorage(PLAYER_UX_PREFS_KEY, {
      volume,
      isMuted,
      playbackRate,
      fitMode,
      subtitlesEnabled,
      isExpanded,
    } satisfies PlayerUxPrefs);
  }, [volume, isMuted, playbackRate, fitMode, subtitlesEnabled, isExpanded]);
  const [isTrackMenuOpen, setIsTrackMenuOpen] = useState<boolean>(false);
  const [trackMenuAlign, setTrackMenuAlign] = useState<'left' | 'right'>('right');
  const trackMenuRef = useRef<HTMLDivElement>(null);
  const [osdMessage, setOsdMessage] = useState<string | null>(null);
  const osdTimerRef = useRef<ReturnType<typeof setTimeout> | null>(null);
  const bufferingTimerRef = useRef<ReturnType<typeof setTimeout> | null>(null);
  const stallRecoveryTimerRef = useRef<ReturnType<typeof setTimeout> | null>(null);
  const connectWatchdogRef = useRef<ReturnType<typeof setTimeout> | null>(null);
  const seekDebounceRef = useRef<ReturnType<typeof setTimeout> | null>(null);
  const dragCleanupRef = useRef<(() => void) | null>(null);
  const pendingSeekTargetRef = useRef<number | null>(null);
  const seekRequestIdRef = useRef<number>(0);
  const headProbeAbortRef = useRef<AbortController | null>(null);
  const hasRenderedFrameRef = useRef<boolean>(false);
  const playbackStateRef = useRef<PlaybackState>('connecting');
  const streamUrlRef = useRef<string>('');
  const lastRecoveryAtRef = useRef<number>(0);

  const [playbackError, setPlaybackError] = useState<string | null>(null);
  const [authError, setAuthError] = useState<boolean>(false);
  const [isRefreshingGrant, setIsRefreshingGrant] = useState<boolean>(false);
  const [isTriggeringFdm, setIsTriggeringFdm] = useState<boolean>(false);
  const [isLaunchingVlc, setIsLaunchingVlc] = useState<boolean>(false);

  const initialSeekDone = useRef(isMkvContainer && resumeTargetSec > 5);
  const lastReportedTime = useRef(0);
  const recoveryAttemptsRef = useRef(0);
  const pendingRecoverySeekRef = useRef<number | null>(null);

  const duration =
    video.duration && video.duration > 0
      ? video.duration
      : measuredDuration > 0
      ? measuredDuration + (useTransmux ? transmuxSeekSec : 0)
      : 0;

  const storedToken = api.getStoredToken();
  const isV3Session = storedToken.length === 64;
  const targetGrantKey = `${video.chat_id}:${video.message_id}`;
  const [grantState, setGrantState] = useState<{ key: string; token: string } | null>(null);

  useEffect(() => {
    if (!isV3Session) {
      return;
    }
    let cancelled = false;
    const controller = new AbortController();
    api
      .v3IssueGrant(video.chat_id, video.message_id, 'all', { signal: controller.signal })
      .then((res) => {
        if (!cancelled) {
          const tok = res?.token || '';
          setGrantState({ key: targetGrantKey, token: tok });
          if (!tok) {
            setAuthError(true);
            setPlaybackState('failed');
            setPlaybackError('Playback grant could not be issued (401/403). Please refresh grant or re-authenticate.');
            setDiagnosticDetail('Auth grant request returned empty token.');
          }
        }
      })
      .catch((err) => {
        if (!cancelled && err?.name !== 'AbortError') {
          setGrantState({ key: targetGrantKey, token: '' });
          setAuthError(true);
          setPlaybackState('failed');
          setPlaybackError('Playback grant expired or unauthorized (401/403). Please refresh grant or re-authenticate.');
          setDiagnosticDetail('Auth grant request failed (401/403).');
        }
      });
    return () => {
      cancelled = true;
      controller.abort();
    };
  }, [video.chat_id, video.message_id, isV3Session, targetGrantKey]);

  const grantToken = isV3Session && grantState?.key === targetGrantKey ? grantState.token : '';
  const grantReady = !isV3Session || grantState?.key === targetGrantKey;

  const resolveExternalAuthUrl = useCallback(
    async (rawUrl: string): Promise<string> => {
      if (grantToken || !isV3Session) {
        return appendAuthToken(rawUrl, storedToken, grantToken);
      }
      const issued = await api
        .v3IssueGrant(video.chat_id, video.message_id, 'download')
        .catch(() => null);
      const resolvedGrant = issued?.token || '';
      if (resolvedGrant) setGrantState({ key: targetGrantKey, token: resolvedGrant });
      return appendAuthToken(rawUrl, storedToken, resolvedGrant);
    },
    [grantToken, isV3Session, storedToken, targetGrantKey, video.chat_id, video.message_id]
  );

  const streamUrl = useMemo(() => {
    if (!grantReady) return '';
    const encodedChat = encodeURIComponent(String(video.chat_id));
    if (useTransmux) {
      const base =
        video.stream_transmux_url ||
        `/stream/${encodedChat}/${video.message_id}/${encodeURIComponent(video.filename.replace(/\.[^/.]+$/, '.mp4'))}`;
      const params = new URLSearchParams();
      if (audioTrackIdx > 0) params.set('audio', String(audioTrackIdx));
      if (transmuxSeekSec > 0) params.set('ss', String(transmuxSeekSec));
      if (recoveryNonce > 0) params.set('_r', String(recoveryNonce));
      const qs = params.toString();
      const withParams = qs ? `${base}${base.includes('?') ? '&' : '?'}${qs}` : base;
      return appendAuthToken(withParams, storedToken, grantToken);
    }
    const directBase = `/dl/${encodedChat}/${video.message_id}/${encodeURIComponent(video.filename)}`;
    const withRecovery = recoveryNonce > 0 ? `${directBase}?_r=${recoveryNonce}` : directBase;
    return appendAuthToken(withRecovery, storedToken, grantToken);
  }, [video.chat_id, video.message_id, video.filename, video.stream_transmux_url, useTransmux, audioTrackIdx, transmuxSeekSec, recoveryNonce, storedToken, grantReady, grantToken]);

  const subtitleUrl = useMemo(() => {
    if (!grantReady) return '';
    const activeSub = subtitleTracks.find((s) => s.index === subTrackIdx);
    const base =
      activeSub?.vtt_url ||
      `/api/media/subtitles/${encodeURIComponent(String(video.chat_id))}/${video.message_id}/${subTrackIdx}.vtt`;
    return appendAuthToken(base, storedToken, grantToken);
  }, [video.chat_id, video.message_id, subTrackIdx, subtitleTracks, storedToken, grantReady, grantToken]);

  const displayName = cleanFileName(video.filename);

  const showOsd = useCallback((msg: string) => {
    setOsdMessage(msg);
    if (osdTimerRef.current) clearTimeout(osdTimerRef.current);
    osdTimerRef.current = setTimeout(() => setOsdMessage(null), 1500);
  }, []);

  useEffect(() => {
    hasRenderedFrameRef.current = hasRenderedFrame;
  }, [hasRenderedFrame]);

  useEffect(() => {
    playbackStateRef.current = playbackState;
  }, [playbackState]);

  useEffect(() => {
    streamUrlRef.current = streamUrl;
  }, [streamUrl]);

  const clearBufferingTimers = useCallback(() => {
    if (bufferingTimerRef.current) {
      clearTimeout(bufferingTimerRef.current);
      bufferingTimerRef.current = null;
    }
    if (stallRecoveryTimerRef.current) {
      clearTimeout(stallRecoveryTimerRef.current);
      stallRecoveryTimerRef.current = null;
    }
    if (connectWatchdogRef.current) {
      clearTimeout(connectWatchdogRef.current);
      connectWatchdogRef.current = null;
    }
  }, []);

  // Reset stream timing & register first-frame callback whenever streamUrl changes
  useEffect(() => {
    headProbeAbortRef.current?.abort();
    headProbeAbortRef.current = null;
    clearBufferingTimers();

    const v = videoRef.current;
    if (!streamUrl) {
      if (v && v.hasAttribute('src')) {
        try {
          v.pause();
          v.removeAttribute('src');
          v.load();
        } catch {
          // Ignore cleanup errors when clearing empty src
        }
      }
      return;
    }

    streamStartTimeRef.current = performance.now();
    hasRenderedFrameRef.current = false;
    setHasRenderedFrame(false);
    setFirstFrameMs(null);
    setTtfbMs(null);
    setPlaybackState('connecting');
    setDiagnosticDetail(null);

    if (!v) return;

    connectWatchdogRef.current = setTimeout(() => {
      connectWatchdogRef.current = null;
      const cur = videoRef.current;
      if (!cur || cur.readyState > 0 || playbackStateRef.current !== 'connecting') return;
      if (recoveryAttemptsRef.current < 3) {
        recoveryAttemptsRef.current += 1;
        lastRecoveryAtRef.current = performance.now();
        showOsd(`Connection timed out, retrying (${recoveryAttemptsRef.current}/3)…`);
        setRecoveryNonce((n) => n + 1);
      } else {
        setPlaybackState('failed');
        setPlaybackError('Timed out connecting to stream. Retry or open in VLC.');
        setDiagnosticDetail(`Connection timeout after 3 attempts (${resumeStateRef.current.useTransmux ? 'Live Transmux' : 'Direct Range'})`);
      }
    }, 25000);

    const markFirstFrame = () => {
      hasRenderedFrameRef.current = true;
      setHasRenderedFrame(true);
      setFirstFrameMs((prev) => prev ?? Math.round(performance.now() - streamStartTimeRef.current));
      setPlaybackState(v.paused ? 'paused' : 'playing');
      setSeekingToSec(null);
    };

    const anyVideo = v as HTMLVideoElement & {
      requestVideoFrameCallback?: (cb: () => void) => number;
      cancelVideoFrameCallback?: (handle: number) => void;
    };

    if (typeof anyVideo.requestVideoFrameCallback === 'function') {
      const cbId = anyVideo.requestVideoFrameCallback(markFirstFrame);
      return () => {
        anyVideo.cancelVideoFrameCallback?.(cbId);
        if (connectWatchdogRef.current) {
          clearTimeout(connectWatchdogRef.current);
          connectWatchdogRef.current = null;
        }
      };
    }
    return () => {
      if (connectWatchdogRef.current) {
        clearTimeout(connectWatchdogRef.current);
        connectWatchdogRef.current = null;
      }
    };
  }, [streamUrl, clearBufferingTimers, showOsd]);

  useEffect(() => {
    let cancelled = false;
    const controller = new AbortController();
    api
      .prewarmMedia(video.chat_id, video.message_id, { signal: controller.signal })
      .catch(() => {})
      .finally(() => {
        if (cancelled || controller.signal.aborted) return;
        api
          .probeMediaStreams(video.chat_id, video.message_id, { signal: controller.signal })
          .then((res) => {
            if (cancelled || controller.signal.aborted) return;
            if (Array.isArray(res.audio_tracks)) setAudioTracks(res.audio_tracks);
            if (Array.isArray(res.subtitle_tracks)) setSubtitleTracks(res.subtitle_tracks);
          })
          .catch(() => {});
      });

    return () => {
      cancelled = true;
      controller.abort();
    };
  }, [video.chat_id, video.message_id]);

  useEffect(() => {
    const handleFsChange = () => {
      setIsFullscreen(Boolean(document.fullscreenElement));
    };
    document.addEventListener('fullscreenchange', handleFsChange);
    return () => {
      document.removeEventListener('fullscreenchange', handleFsChange);
      if (osdTimerRef.current) clearTimeout(osdTimerRef.current);
      if (seekDebounceRef.current) clearTimeout(seekDebounceRef.current);
      if (fsHideTimerRef.current) clearTimeout(fsHideTimerRef.current);
      clearBufferingTimers();
      dragCleanupRef.current?.();
    };
  }, [clearBufferingTimers]);

  const syncProgress = useCallback(
    (seconds: number, keepalive: boolean = false) => {
      if (seconds <= 0) return;
      const dur = duration > 0 ? duration : 0;
      const fileSize = video.size || video.file_size || 0;
      const ratio = dur > 0 ? seconds / dur : 0;
      const approxBytes = Math.floor(ratio * fileSize);
      const chunkIdx = Math.floor(approxBytes / (512 * 1024));

      api
        .updatePlaybackProgress(
          {
            chat_id: video.chat_id,
            message_id: video.message_id,
            filename: video.filename,
            position_seconds: seconds,
            duration_seconds: dur,
            file_size: fileSize,
            thumbnail_url: video.thumb_url,
            last_chunk_index: chunkIdx,
            last_byte_offset: approxBytes,
          },
          keepalive
        )
        .catch(() => {});
    },
    [video, duration]
  );

  const syncProgressRef = useRef(syncProgress);
  const resumeStateRef = useRef({ transmuxSeekSec, useTransmux });
  useEffect(() => {
    syncProgressRef.current = syncProgress;
    resumeStateRef.current = { transmuxSeekSec, useTransmux };
  }, [syncProgress, transmuxSeekSec, useTransmux]);

  const attemptResume = useCallback(() => {
    if (initialSeekDone.current || !videoRef.current || resumeTargetSec <= 5) return;
    if (useTransmux) {
      initialSeekDone.current = true;
      const targetSec = Math.floor(resumeTargetSec);
      setTransmuxSeekSec(targetSec);
      setCurrentTimeSec(targetSec);
      showOsd(`Resumed at ${formatDuration(resumeTargetSec)}`);
      return;
    }
    try {
      videoRef.current.currentTime = resumeTargetSec;
      initialSeekDone.current = true;
      showOsd(`Resumed at ${formatDuration(resumeTargetSec)}`);
    } catch (e) {
      console.debug('Resume seek deferred:', e);
    }
  }, [resumeTargetSec, useTransmux, showOsd]);

  const measureTtfbFromPerformance = useCallback(() => {
    if (!streamUrl || typeof performance === 'undefined' || typeof performance.getEntriesByName !== 'function') {
      return;
    }
    try {
      const absUrl = new URL(streamUrl, window.location.origin).href;
      const entries = performance.getEntriesByName(absUrl) as PerformanceResourceTiming[];
      const latest = entries[entries.length - 1];
      if (latest && latest.responseStart > 0 && latest.requestStart > 0 && latest.responseStart >= latest.requestStart) {
        setTtfbMs(Math.round(latest.responseStart - latest.requestStart));
      }
    } catch {
      // Ignore URL/performance timing unavailability
    }
  }, [streamUrl]);

  const handleLoadedMetadata = () => {
    setPlaybackError(null);
    setAuthError(false);
    clearBufferingTimers();
    measureTtfbFromPerformance();
    if (!hasRenderedFrame) {
      setPlaybackState('loading');
    }
    if (videoRef.current) {
      videoRef.current.volume = volume;
      videoRef.current.muted = isMuted;
      videoRef.current.playbackRate = playbackRate;
      const d = videoRef.current.duration;
      if (isFinite(d) && d > 0) {
        setMeasuredDuration(d);
      }
      if (pendingRecoverySeekRef.current !== null) {
        const recPos = pendingRecoverySeekRef.current;
        pendingRecoverySeekRef.current = null;
        if (!useTransmux) {
          try {
            videoRef.current.currentTime = recPos;
          } catch (seekErr) {
            console.debug('Recovery seek deferred:', seekErr);
          }
          return;
        }
      }
    }
    attemptResume();
  };

  const handleDurationChange = () => {
    const d = videoRef.current?.duration;
    if (d && isFinite(d) && d > 0) {
      setMeasuredDuration(d);
    }
  };

  const handleCanPlay = () => {
    clearBufferingTimers();
    if (!initialSeekDone.current && resumeTargetSec > 5) {
      attemptResume();
    }
    const v = videoRef.current;
    if (v && v.paused && !playbackError && playbackState !== 'paused') {
      v.play().catch((err) => {
        if (err?.name === 'AbortError') return;
        if (err?.name === 'NotAllowedError' && !v.muted) {
          v.muted = true;
          setIsMuted(true);
          v.play().catch(() => {
            setPlaybackState('paused');
            showOsd('Click to play');
          });
          showOsd('Auto-playing muted (click to unmute)');
        } else {
          setPlaybackState('paused');
          showOsd('Click to play');
        }
      });
    }
  };

  const updateBufferStatus = () => {
    const v = videoRef.current;
    if (!v) return;
    const dur = duration > 0 ? duration : 1;
    const offset = useTransmux ? transmuxSeekSec : 0;
    if (v.buffered.length > 0) {
      let activeEnd = v.buffered.end(v.buffered.length - 1);
      for (let i = 0; i < v.buffered.length; i++) {
        if (v.currentTime >= v.buffered.start(i) && v.currentTime <= v.buffered.end(i) + 0.5) {
          activeEnd = v.buffered.end(i);
          break;
        }
      }
      setBufferedPercent(Math.min(100, Math.round(((offset + activeEnd) / dur) * 100)));
      const ahead = Math.max(0, Math.round(activeEnd - v.currentTime));
      setBufferSecondsAhead(ahead);
    } else {
      setBufferSecondsAhead(null);
    }
  };

  const handlePlaying = () => {
    clearBufferingTimers();
    const v = videoRef.current;
    if (!v) return;
    if (!hasRenderedFrameRef.current && v.readyState >= 2) {
      hasRenderedFrameRef.current = true;
      setHasRenderedFrame(true);
      setFirstFrameMs((prev) => prev ?? Math.round(performance.now() - streamStartTimeRef.current));
    }
    if (hasRenderedFrameRef.current || v.readyState >= 2) {
      setPlaybackState('playing');
      setSeekingToSec(null);
    }
  };

  const handleTimeUpdate = () => {
    const v = videoRef.current;
    if (!v) return;
    clearBufferingTimers();
    if (recoveryAttemptsRef.current > 0 && performance.now() - lastRecoveryAtRef.current > 15000) {
      recoveryAttemptsRef.current = 0;
    }
    const offset = useTransmux ? transmuxSeekSec : 0;
    const current = Math.floor(offset + v.currentTime);

    if (!hasRenderedFrameRef.current && v.readyState >= 2) {
      hasRenderedFrameRef.current = true;
      setHasRenderedFrame(true);
      setFirstFrameMs((prev) => prev ?? Math.round(performance.now() - streamStartTimeRef.current));
      setPlaybackState(v.paused ? 'paused' : 'playing');
    }

    // Keep displayed time at the requested seek position until the stream confirms the new range
    if (seekingToSec !== null) {
      if (Math.abs(current - seekingToSec) <= 2 && !v.seeking) {
        setSeekingToSec(null);
        setCurrentTimeSec(current);
      }
    } else {
      setCurrentTimeSec(current);
    }

    if (resumeTargetSec > 10 && !initialSeekDone.current && current < 10) {
      return;
    }

    if (Math.abs(current - lastReportedTime.current) >= 5 && current > 0) {
      lastReportedTime.current = current;
      syncProgress(current);
    }

    updateBufferStatus();
  };

  const handleSeeked = () => {
    const v = videoRef.current;
    if (!v) return;
    const offset = useTransmux ? transmuxSeekSec : 0;
    const actual = Math.floor(offset + v.currentTime);
    if (seekingToSec === null || Math.abs(actual - seekingToSec) <= 3) {
      setSeekingToSec(null);
      setCurrentTimeSec(actual);
    }
    updateBufferStatus();
  };

  const handleWaitingOrStalled = () => {
    const v = videoRef.current;
    if (!v || playbackStateRef.current === 'paused' || playbackStateRef.current === 'failed') return;

    if (!bufferingTimerRef.current) {
      bufferingTimerRef.current = setTimeout(() => {
        if (hasRenderedFrameRef.current && playbackStateRef.current !== 'paused' && playbackStateRef.current !== 'failed') {
          setPlaybackState('buffering');
        }
      }, 500);
    }

    if (!stallRecoveryTimerRef.current) {
      const attempt = recoveryAttemptsRef.current;
      const { transmuxSeekSec: activeSeekSec, useTransmux: activeTransmux } = resumeStateRef.current;
      if (attempt >= 3) {
        const stalledPos = Math.floor((activeTransmux ? activeSeekSec : 0) + (v.currentTime || 0));
        setPlaybackState('failed');
        setPlaybackError('Stream stalled after 3 recovery attempts. Retry or open in VLC.');
        setDiagnosticDetail(`Stalled at ${formatDuration(stalledPos)} (${activeTransmux ? 'Live Transmux' : 'Direct Range'})`);
        return;
      }
      const backoffMs = 5000 * Math.pow(2, attempt);
      stallRecoveryTimerRef.current = setTimeout(() => {
        stallRecoveryTimerRef.current = null;
        const cur = videoRef.current;
        if (!cur || playbackStateRef.current === 'paused' || playbackStateRef.current === 'failed') return;
        const { transmuxSeekSec: seekOffset, useTransmux: isTransmux } = resumeStateRef.current;
        recoveryAttemptsRef.current += 1;
        lastRecoveryAtRef.current = performance.now();
        const pos = Math.floor((isTransmux ? seekOffset : 0) + cur.currentTime);
        showOsd(`Recovering stream (${recoveryAttemptsRef.current}/3)...`);
        if (isTransmux) {
          setTransmuxSeekSec(pos);
          setRecoveryNonce((n) => n + 1);
        } else {
          pendingRecoverySeekRef.current = pos;
          setRecoveryNonce((n) => n + 1);
        }
      }, backoffMs);
    }
  };

  const handleNextClick = useCallback(() => {
    if (currentTimeSec > 5) {
      syncProgress(Math.floor(currentTimeSec));
    }
    if (onNext) onNext();
  }, [currentTimeSec, syncProgress, onNext]);

  const handlePrevClick = useCallback(() => {
    if (currentTimeSec > 5) {
      syncProgress(Math.floor(currentTimeSec));
    }
    if (onPrevious) onPrevious();
  }, [currentTimeSec, syncProgress, onPrevious]);

  const endedRef = useRef(false);
  const vlcTimerRef = useRef<ReturnType<typeof setTimeout> | null>(null);

  const handleEnded = () => {
    endedRef.current = true;
    clearBufferingTimers();
    api.removeContinueWatching(video.chat_id, video.message_id).catch(() => {});
    if (onNext && hasNext) {
      showOsd('Playing next video...');
      onNext();
    } else {
      setPlaybackState('paused');
      showOsd('Completed playback');
    }
  };

  const handleSeek = useCallback(
    (targetSec: number, immediate: boolean = false) => {
      const total = duration > 0 ? duration : 999999;
      const bounded = Math.max(0, Math.min(total, targetSec));
      seekRequestIdRef.current += 1;
      const reqId = seekRequestIdRef.current;
      pendingSeekTargetRef.current = bounded;
      setCurrentTimeSec(bounded);
      setSeekingToSec(Math.floor(bounded));

      if (seekDebounceRef.current) clearTimeout(seekDebounceRef.current);
      const applySeek = () => {
        if (reqId !== seekRequestIdRef.current) return;
        const target = pendingSeekTargetRef.current !== null ? pendingSeekTargetRef.current : bounded;
        pendingSeekTargetRef.current = null;
        const v = videoRef.current;
        if (!v) return;

        if (useTransmux) {
          const relTarget = target - transmuxSeekSec;
          let isWithinBuffered = false;
          if (relTarget >= 0) {
            for (let i = 0; i < v.buffered.length; i++) {
              if (relTarget >= v.buffered.start(i) && relTarget <= v.buffered.end(i)) {
                isWithinBuffered = true;
                break;
              }
            }
          }
          if (isWithinBuffered) {
            v.currentTime = relTarget;
            v.play().catch(() => {});
          } else {
            const nextStart = Math.max(0, Math.floor(target));
            if (nextStart === transmuxSeekSec) {
              if (v.readyState >= 1) {
                v.currentTime = 0;
                v.play().catch(() => {});
                setSeekingToSec(null);
              } else {
                setRecoveryNonce((n) => n + 1);
              }
            } else {
              setTransmuxSeekSec(nextStart);
              setCurrentTimeSec(nextStart);
            }
          }
          return;
        }

        v.currentTime = target;
        v.play().catch(() => {});
      };

      if (immediate) {
        applySeek();
      } else {
        seekDebounceRef.current = setTimeout(applySeek, 180);
      }
    },
    [duration, useTransmux, transmuxSeekSec]
  );

  const handleSeekDelta = useCallback(
    (deltaSec: number) => {
      const offset = useTransmux ? transmuxSeekSec : 0;
      const currentBase =
        pendingSeekTargetRef.current !== null
          ? pendingSeekTargetRef.current
          : offset + (videoRef.current?.currentTime ?? currentTimeSec - offset);
      handleSeek(currentBase + deltaSec, false);
    },
    [currentTimeSec, handleSeek, transmuxSeekSec, useTransmux]
  );

  const executeRestart = useCallback(() => {
    setShowRestartConfirm(false);
    handleSeek(0, true);
    api
      .updatePlaybackProgress({
        chat_id: video.chat_id,
        message_id: video.message_id,
        filename: video.filename,
        position_seconds: 0,
        duration_seconds: duration,
      })
      .catch(() => {});
    showOsd('Restarted from beginning');
  }, [duration, handleSeek, showOsd, video.chat_id, video.filename, video.message_id]);

  const togglePlayPause = useCallback(() => {
    const v = videoRef.current;
    if (!v) return;
    if (v.paused) {
      v.play().catch(() => {});
      if (hasRenderedFrame) setPlaybackState('playing');
      showOsd('Play');
    } else {
      v.pause();
      setPlaybackState('paused');
      showOsd('Pause');
    }
  }, [hasRenderedFrame, showOsd]);

  const handleVolumeChange = useCallback(
    (newVol: number) => {
      const bounded = Math.max(0, Math.min(1, Math.round(newVol * 100) / 100));
      setVolume(bounded);
      if (videoRef.current) {
        videoRef.current.volume = bounded;
        videoRef.current.muted = bounded === 0;
      }
      setIsMuted(bounded === 0);
      showOsd(`Volume ${Math.round(bounded * 100)}%`);
    },
    [showOsd]
  );

  const toggleMute = useCallback(() => {
    if (!videoRef.current) return;
    if (isMuted || volume === 0) {
      const next = prevVolumeRef.current > 0 ? prevVolumeRef.current : 1;
      videoRef.current.muted = false;
      videoRef.current.volume = next;
      setVolume(next);
      setIsMuted(false);
      showOsd(`Unmuted (${Math.round(next * 100)}%)`);
    } else {
      prevVolumeRef.current = volume;
      videoRef.current.muted = true;
      setIsMuted(true);
      showOsd('Muted');
    }
  }, [isMuted, volume, showOsd]);

  const handleRateChange = useCallback(
    (nextRate: number) => {
      const clamped = Math.max(0.5, Math.min(2, nextRate));
      setPlaybackRate(clamped);
      if (videoRef.current) {
        videoRef.current.playbackRate = clamped;
      }
      showOsd(`Speed ${clamped}x`);
    },
    [showOsd]
  );

  const cyclePlaybackRate = useCallback(() => {
    const idx = PLAYBACK_RATES.indexOf(playbackRate);
    const next = PLAYBACK_RATES[(idx + 1) % PLAYBACK_RATES.length];
    handleRateChange(next);
  }, [playbackRate, handleRateChange]);

  const toggleFullscreen = useCallback(() => {
    const container = containerRef.current;
    if (!container) return;
    if (!document.fullscreenElement) {
      container.requestFullscreen().catch(() => {
        setIsFullscreen(false);
      });
      setIsFullscreen(true);
    } else {
      document.exitFullscreen().catch(() => {});
      setIsFullscreen(false);
    }
  }, []);

  const togglePip = async () => {
    const v = videoRef.current;
    if (!v || !document.pictureInPictureEnabled) return;
    try {
      if (document.pictureInPictureElement) {
        await document.exitPictureInPicture();
        showOsd('Exited PiP');
      } else {
        await v.requestPictureInPicture();
        showOsd('Picture-in-Picture');
      }
    } catch (pipErr) {
      console.debug('Picture-in-Picture unavailable:', pipErr);
      showOsd('Picture-in-Picture unavailable');
    }
  };

  const selectFitMode = useCallback(
    (next: 'contain' | 'cover') => {
      setFitMode(next);
      setIsFitMenuOpen(false);
      showOsd(next === 'cover' ? 'Fit: Cover (Fill)' : 'Fit: Contain (Original)');
    },
    [showOsd]
  );

  const toggleFitMode = useCallback(() => {
    setFitMode((prev) => {
      const next = prev === 'contain' ? 'cover' : 'contain';
      showOsd(next === 'cover' ? 'Fit: Cover (Fill)' : 'Fit: Contain (Original)');
      return next;
    });
  }, [showOsd]);

  const handleToggleSubtitles = useCallback(() => {
    const next = !subtitlesEnabled;
    const v = videoRef.current;
    if (v && v.textTracks[0]) {
      v.textTracks[0].mode = next ? 'showing' : 'hidden';
    }
    setSubtitlesEnabled(next);
    showOsd(next ? 'Subtitles ON' : 'Subtitles OFF');
  }, [subtitlesEnabled, showOsd]);

  const handleSelectAudioTrack = (track: AudioTrackInfo, idx: number) => {
    const targetIdx = typeof track.index === 'number' ? track.index : idx;
    if (targetIdx === audioTrackIdx) {
      setIsTrackMenuOpen(false);
      return;
    }
    const resumeAt = Math.floor(currentTimeSec);
    setForceTransmux(true);
    setAudioTrackIdx(targetIdx);
    setTransmuxSeekSec(resumeAt);
    showOsd(`Audio: ${track.title || track.language?.toUpperCase() || `Track ${idx + 1}`}`);
    setIsTrackMenuOpen(false);
  };

  const handleSelectSubtitleTrack = (track: SubtitleTrackInfo | null, idx?: number) => {
    const v = videoRef.current;
    if (!track) {
      if (v && v.textTracks[0]) {
        v.textTracks[0].mode = 'hidden';
      }
      setSubtitlesEnabled(false);
      showOsd('Subtitles OFF');
      setIsTrackMenuOpen(false);
      return;
    }
    const targetIdx = typeof track.index === 'number' ? track.index : (idx ?? 0);
    setSubTrackIdx(targetIdx);
    setSubtitlesEnabled(true);
    if (v && v.textTracks[0]) {
      v.textTracks[0].mode = 'showing';
    }
    showOsd(`Subtitles: ${track.title || track.language?.toUpperCase() || `Track ${(idx ?? 0) + 1}`}`);
    setIsTrackMenuOpen(false);
  };

  useEffect(() => {
    const v = videoRef.current;
    if (v && v.textTracks[0]) {
      v.textTracks[0].mode = subtitlesEnabled ? 'showing' : 'hidden';
    }
  }, [subtitlesEnabled, subtitleUrl]);

  useEffect(() => {
    if (!isTrackMenuOpen && !isFitMenuOpen) return;
    const handleOutsideClick = (event: MouseEvent) => {
      if (isTrackMenuOpen && trackMenuRef.current && !trackMenuRef.current.contains(event.target as Node)) {
        setIsTrackMenuOpen(false);
      }
      if (isFitMenuOpen && fitMenuRef.current && !fitMenuRef.current.contains(event.target as Node)) {
        setIsFitMenuOpen(false);
      }
    };
    const handleEsc = (event: KeyboardEvent) => {
      if (event.key === 'Escape') {
        setIsTrackMenuOpen(false);
        setIsFitMenuOpen(false);
      }
    };
    document.addEventListener('mousedown', handleOutsideClick);
    document.addEventListener('keydown', handleEsc);
    return () => {
      document.removeEventListener('mousedown', handleOutsideClick);
      document.removeEventListener('keydown', handleEsc);
    };
  }, [isTrackMenuOpen, isFitMenuOpen]);

  // Timeline Scrubbing Handlers
  const calculateTimelineTime = (clientX: number) => {
    if (!timelineRef.current || duration <= 0) return 0;
    const rect = timelineRef.current.getBoundingClientRect();
    const pos = Math.max(0, Math.min(1, (clientX - rect.left) / rect.width));
    return Math.round(pos * duration);
  };

  const handleTimelineMouseMove = (e: React.MouseEvent<HTMLDivElement>) => {
    if (!timelineRef.current || duration <= 0) return;
    const rect = timelineRef.current.getBoundingClientRect();
    const pos = Math.max(0, Math.min(1, (e.clientX - rect.left) / rect.width));
    setHoverPct(pos * 100);
    setHoverTime(Math.round(pos * duration));
  };

  const handleTimelineMouseDown = (e: React.MouseEvent<HTMLDivElement>) => {
    isDraggingTimeline.current = true;
    const initialTarget = calculateTimelineTime(e.clientX);
    setCurrentTimeSec(initialTarget);
    setSeekingToSec(initialTarget);

    const onMouseMove = (moveEvent: MouseEvent) => {
      if (isDraggingTimeline.current && timelineRef.current && duration > 0) {
        const rect = timelineRef.current.getBoundingClientRect();
        const pos = Math.max(0, Math.min(1, (moveEvent.clientX - rect.left) / rect.width));
        const t = Math.round(pos * duration);
        setHoverPct(pos * 100);
        setHoverTime(t);
        setCurrentTimeSec(t);
        handleSeek(t, false);
      }
    };

    const cleanupDrag = () => {
      window.removeEventListener('mousemove', onMouseMove);
      window.removeEventListener('mouseup', onMouseUp);
      if (dragCleanupRef.current === cleanupDrag) {
        dragCleanupRef.current = null;
      }
    };

    const onMouseUp = (upEvent: MouseEvent) => {
      if (isDraggingTimeline.current) {
        isDraggingTimeline.current = false;
        const finalTarget = calculateTimelineTime(upEvent.clientX);
        handleSeek(finalTarget, true);
      }
      cleanupDrag();
    };

    dragCleanupRef.current?.();
    dragCleanupRef.current = cleanupDrag;
    window.addEventListener('mousemove', onMouseMove);
    window.addEventListener('mouseup', onMouseUp);
  };

  const handleTimelineMouseLeave = () => {
    if (!isDraggingTimeline.current) {
      setHoverTime(null);
      setHoverPct(null);
    }
  };

  const handleTouchStart = (e: React.TouchEvent<HTMLDivElement>) => {
    if (e.touches[0]) {
      const target = calculateTimelineTime(e.touches[0].clientX);
      handleSeek(target);
    }
  };

  const handleTimelineKeyDown = (e: React.KeyboardEvent<HTMLDivElement>) => {
    if (duration <= 0) return;
    let targetTime: number | null = null;
    switch (e.key) {
      case 'Home':
        e.preventDefault();
        e.stopPropagation();
        targetTime = 0;
        break;
      case 'End':
        e.preventDefault();
        e.stopPropagation();
        targetTime = duration;
        break;
      case 'PageUp':
        e.preventDefault();
        e.stopPropagation();
        targetTime = Math.min(duration, currentTimeSec + 60);
        break;
      case 'PageDown':
        e.preventDefault();
        e.stopPropagation();
        targetTime = Math.max(0, currentTimeSec - 60);
        break;
      case 'ArrowRight':
      case 'ArrowUp':
        e.preventDefault();
        e.stopPropagation();
        targetTime = Math.min(duration, currentTimeSec + (e.shiftKey ? 15 : 5));
        break;
      case 'ArrowLeft':
      case 'ArrowDown':
        e.preventDefault();
        e.stopPropagation();
        targetTime = Math.max(0, currentTimeSec - (e.shiftKey ? 15 : 5));
        break;
    }
    if (targetTime !== null) {
      handleSeek(targetTime, true);
    }
  };

  const clearFsHideTimer = useCallback(() => {
    if (fsHideTimerRef.current) {
      clearTimeout(fsHideTimerRef.current);
      fsHideTimerRef.current = null;
    }
  }, []);

  const isActuallyPlaying = hasRenderedFrame && playbackState === 'playing';
  const keepFsControlsVisible =
    !isActuallyPlaying ||
    Boolean(playbackError) ||
    seekingToSec !== null ||
    isTrackMenuOpen ||
    isFitMenuOpen ||
    showDetails ||
    showRestartConfirm;

  const fsControlsVisible = !isFullscreen || keepFsControlsVisible || !fsIdleHidden;

  const revealFsControls = useCallback(() => {
    setFsIdleHidden(false);
    clearFsHideTimer();
    if (isFullscreen && !keepFsControlsVisible) {
      fsHideTimerRef.current = setTimeout(() => {
        setFsIdleHidden(true);
      }, 3000);
    }
  }, [isFullscreen, keepFsControlsVisible, clearFsHideTimer]);

  useEffect(() => {
    clearFsHideTimer();
    if (!isFullscreen || keepFsControlsVisible) {
      return;
    }
    fsHideTimerRef.current = setTimeout(() => {
      setFsIdleHidden(true);
    }, 3000);
    return () => {
      clearFsHideTimer();
    };
  }, [isFullscreen, keepFsControlsVisible, clearFsHideTimer]);

  // Keyboard navigation shortcuts
  useEffect(() => {
    const handleKeyDown = (e: KeyboardEvent) => {
      const targetEl = e.target as HTMLElement | null;
      if (['INPUT', 'TEXTAREA', 'SELECT'].includes(targetEl?.tagName || '') || targetEl?.isContentEditable) return;
      if (isFullscreen) {
        revealFsControls();
      }
      const v = videoRef.current;
      if (!v) return;

      if (e.code === 'Space' || e.key.toLowerCase() === 'k') {
        e.preventDefault();
        togglePlayPause();
      } else if (e.key === 'Home') {
        e.preventDefault();
        handleSeek(0);
      } else if (e.key === 'End') {
        e.preventDefault();
        if (duration > 0) handleSeek(duration);
      } else if (e.key === 'PageUp') {
        e.preventDefault();
        handleSeekDelta(60);
      } else if (e.key === 'PageDown') {
        e.preventDefault();
        handleSeekDelta(-60);
      } else if (e.key === 'ArrowLeft' || e.key.toLowerCase() === 'j') {
        e.preventDefault();
        handleSeekDelta(e.shiftKey ? -30 : -10);
      } else if (e.key === 'ArrowRight' || e.key.toLowerCase() === 'l') {
        e.preventDefault();
        handleSeekDelta(e.shiftKey ? 30 : 10);
      } else if (e.key === 'ArrowUp') {
        e.preventDefault();
        handleVolumeChange(volume + 0.05);
      } else if (e.key === 'ArrowDown') {
        e.preventDefault();
        handleVolumeChange(volume - 0.05);
      } else if (e.key === '[') {
        e.preventDefault();
        handleRateChange(playbackRate - 0.25);
      } else if (e.key === ']') {
        e.preventDefault();
        handleRateChange(playbackRate + 0.25);
      } else if (e.key.toLowerCase() === 'm') {
        e.preventDefault();
        toggleMute();
      } else if (e.key.toLowerCase() === 'f') {
        e.preventDefault();
        toggleFullscreen();
      } else if (e.key.toLowerCase() === 'c') {
        e.preventDefault();
        handleToggleSubtitles();
      } else if (e.key.toLowerCase() === 'z') {
        e.preventDefault();
        toggleFitMode();
      } else if (e.shiftKey && e.key.toLowerCase() === 'n') {
        if (onNext && hasNext) {
          e.preventDefault();
          handleNextClick();
        }
      } else if (e.shiftKey && e.key.toLowerCase() === 'p') {
        if (onPrevious && hasPrevious) {
          e.preventDefault();
          handlePrevClick();
        }
      }
    };

    window.addEventListener('keydown', handleKeyDown);
    return () => window.removeEventListener('keydown', handleKeyDown);
  }, [
    duration,
    volume,
    playbackRate,
    onNext,
    onPrevious,
    hasNext,
    hasPrevious,
    togglePlayPause,
    handleSeek,
    handleSeekDelta,
    handleVolumeChange,
    handleRateChange,
    toggleMute,
    toggleFullscreen,
    handleToggleSubtitles,
    toggleFitMode,
    handleNextClick,
    handlePrevClick,
    isFullscreen,
    revealFsControls,
  ]);

  const handleLaunchInVlc = async () => {
    setIsLaunchingVlc(true);
    if (seekDebounceRef.current) clearTimeout(seekDebounceRef.current);
    try {
      const currentSec = Math.floor(
        (useTransmux ? transmuxSeekSec : 0) + (videoRef.current?.currentTime || 0)
      );
      syncProgress(currentSec || currentTimeSec);
      if (videoRef.current) {
        try {
          videoRef.current.pause();
        } catch (pauseErr) {
          console.debug('Video pause on external launch notice:', pauseErr);
        }
      }

      const rawDlUrl = `${window.location.origin}/dl/${encodeURIComponent(String(video.chat_id))}/${video.message_id}/${encodeURIComponent(video.filename)}`;

      if (fdmCopiesLinkOnly) {
        const fullHttpUrl = await resolveExternalAuthUrl(rawDlUrl);
        window.location.href = `vlc://${fullHttpUrl}`;
        showOsd('Opening in VLC App...');
        if (vlcTimerRef.current) clearTimeout(vlcTimerRef.current);
        vlcTimerRef.current = setTimeout(() => onOpenChange(false), 1200);
        return;
      }

      await api.launchVlc(video.chat_id, video.message_id, video.filename);
      showOsd('Opened in VLC');
      onOpenChange(false);
    } catch (err: any) {
      showOsd(err?.message || 'Failed to launch VLC');
    } finally {
      setIsLaunchingVlc(false);
    }
  };

  const handleTriggerFdm = async () => {
    setIsTriggeringFdm(true);
    const rawDlUrl = `${window.location.origin}/dl/${encodeURIComponent(String(video.chat_id))}/${video.message_id}/${encodeURIComponent(video.filename)}`;
    try {
      const fullUrl = await resolveExternalAuthUrl(rawDlUrl);

      if (fdmCopiesLinkOnly) {
        await safeCopyToClipboard(fullUrl);
        showOsd('Copied FDM download link');
        return;
      }

      const res = await api.triggerFdm(video.chat_id, video.message_id, video.filename);
      if (res && res.success) {
        showOsd('Sent to Free Download Manager');
      } else {
        await safeCopyToClipboard(fullUrl);
        showOsd('FDM unavailable — link copied');
      }
    } catch {
      const fallbackUrl = appendAuthToken(rawDlUrl, storedToken, grantToken);
      await safeCopyToClipboard(fallbackUrl);
      showOsd('Copied FDM download link');
    } finally {
      setIsTriggeringFdm(false);
    }
  };

  useEffect(() => {
    const v = videoRef.current;
    const flushProgress = () => {
      if (endedRef.current) return;
      const target = videoRef.current || v;
      if (!target) return;
      const { transmuxSeekSec: seekOffset, useTransmux: isTransmux } = resumeStateRef.current;
      const watched = Math.floor((isTransmux ? seekOffset : 0) + (target.currentTime || 0));
      if (watched > 0) {
        syncProgressRef.current(watched, true);
      }
    };

    window.addEventListener('pagehide', flushProgress);
    window.addEventListener('beforeunload', flushProgress);

    return () => {
      window.removeEventListener('pagehide', flushProgress);
      window.removeEventListener('beforeunload', flushProgress);
      if (vlcTimerRef.current) clearTimeout(vlcTimerRef.current);
      headProbeAbortRef.current?.abort();
      headProbeAbortRef.current = null;
      if (connectWatchdogRef.current) {
        clearTimeout(connectWatchdogRef.current);
        connectWatchdogRef.current = null;
      }
      flushProgress();
      if (v) {
        try {
          v.pause();
          v.removeAttribute('src');
          v.load();
        } catch (cleanupErr) {
          console.debug('Video element cleanup notice:', cleanupErr);
        }
      }
    };
  }, []);

  const progressPercent = duration > 0 ? Math.min(100, Math.max(0, (currentTimeSec / duration) * 100)) : 0;
  const downloadHref = appendAuthToken(
    `/dl/${encodeURIComponent(String(video.chat_id))}/${video.message_id}/${encodeURIComponent(video.filename)}`,
    storedToken,
    grantToken
  );

  const activeSubTrack = subtitleTracks.find(
    (s, i) => (typeof s.index === 'number' ? s.index : i) === subTrackIdx
  );
  const subtitleLabel = !subtitlesEnabled
    ? 'Subtitles · Off'
    : `Subtitles · ${
        activeSubTrack?.language?.toUpperCase() ||
        activeSubTrack?.title ||
        'English'
      }`;

  const showConnectingOverlay = playbackState === 'connecting' && !playbackError;
  const showLoadingOverlay = playbackState === 'loading' && !hasRenderedFrame && !playbackError;
  const showBufferingOverlay =
    (playbackState === 'buffering' || (seekingToSec !== null && hasRenderedFrame)) && !playbackError;

  const bufferStatusText =
    bufferSecondsAhead !== null && bufferSecondsAhead > 0
      ? `Buffered: ${bufferSecondsAhead}s (${bufferedPercent}%)`
      : !useTransmux
      ? 'On-demand stream'
      : hasRenderedFrame
      ? 'Live stream'
      : 'Measuring…';

  return (
    <DialogContent
      onEscapeKeyDown={(e) => {
        if (document.fullscreenElement || isFullscreen) {
          e.preventDefault();
          if (document.fullscreenElement) {
            document.exitFullscreen().catch(() => {});
          }
          setIsFullscreen(false);
        }
      }}
      className={`${
        isExpanded ? 'w-[98vw] sm:max-w-[95vw] h-[94vh]' : 'w-[96vw] sm:max-w-4xl max-h-[95vh]'
      } flex flex-col bg-zinc-950/98 border-border/60 text-white [&>button]:text-zinc-300 [&>button:hover]:text-white p-0 overflow-hidden shadow-2xl transition-all duration-150`}
    >
      <div
        ref={containerRef}
        onMouseMove={isFullscreen ? revealFsControls : undefined}
        onMouseDown={isFullscreen ? revealFsControls : undefined}
        onClick={isFullscreen ? revealFsControls : undefined}
        onTouchStart={isFullscreen ? revealFsControls : undefined}
        className={
          isFullscreen
            ? `relative w-screen h-screen bg-black text-white overflow-hidden select-none flex flex-col ${
                !fsControlsVisible ? 'cursor-none' : ''
              }`
            : 'relative flex flex-col flex-1 min-h-0 w-full overflow-hidden'
        }
      >
        <style>{`
          .cinema-video-player::cue {
            font-size: 17px;
            background: rgba(0, 0, 0, 0.85);
            color: #ffffff;
            border-radius: 4px;
            padding: 3px 10px;
            text-shadow: 0 1px 3px rgba(0,0,0,0.9);
          }
        `}</style>

        {/* Header: Title, Expand player, Play in VLC, Close */}
        <DialogHeader
          className={
            isFullscreen
              ? `absolute top-0 inset-x-0 z-30 px-5 pt-4 pb-10 bg-gradient-to-b from-black/85 via-black/45 to-transparent border-b-0 flex flex-row items-center justify-between gap-2 transition-all duration-300 ${
                  fsControlsVisible
                    ? 'opacity-100 translate-y-0 pointer-events-auto'
                    : 'opacity-0 -translate-y-2 pointer-events-none'
                }`
              : 'px-3.5 py-2.5 pr-11 border-b border-white/10 flex flex-row items-center justify-between gap-2 shrink-0'
          }
        >
        <div className="flex items-center gap-2 min-w-0">
          <Clapperboard className="w-4 h-4 text-primary shrink-0" />
          <DialogTitle className="text-sm font-semibold text-white truncate" title={video.filename}>
            {displayName}
          </DialogTitle>
        </div>

        <div className="flex items-center gap-1.5 shrink-0">
          <Button
            variant="ghost"
            size="sm"
            onClick={() => setIsExpanded((v) => !v)}
            className="h-7 px-2.5 text-xs gap-1.5 text-zinc-300 hover:text-white hover:bg-white/10 cursor-pointer hidden sm:inline-flex"
            title={isExpanded ? 'Restore compact player size' : 'Expand player'}
          >
            {isExpanded ? <Shrink className="w-3.5 h-3.5" /> : <Expand className="w-3.5 h-3.5" />}
            <span>{isExpanded ? 'Compact' : 'Expand player'}</span>
          </Button>

          <Button
            variant="outline"
            size="sm"
            onClick={handleLaunchInVlc}
            disabled={isLaunchingVlc}
            className="h-7 px-2.5 text-xs gap-1.5 border-white/20 bg-white/5 hover:bg-white/10 text-white cursor-pointer shrink-0"
            title="Switch playback to desktop VLC Media Player"
          >
            <Tv className="w-3.5 h-3.5 text-amber-400" />
            <span>{isLaunchingVlc ? 'Launching…' : 'Play in VLC'}</span>
          </Button>
        </div>
      </DialogHeader>

      {/* Video Canvas */}
      <div
        className={
          isFullscreen
            ? 'relative w-screen h-screen bg-black flex items-center justify-center overflow-hidden group select-none'
            : `relative flex-1 min-h-0 ${
                isExpanded ? 'h-full' : 'aspect-video max-h-[68vh]'
              } w-full bg-black flex items-center justify-center overflow-hidden group select-none`
        }
      >
        {osdMessage && (
          <div
            className={`absolute ${
              isFullscreen ? 'top-16' : 'top-4'
            } left-1/2 -translate-x-1/2 z-40 px-3.5 py-1 rounded-full bg-black/85 text-white text-xs font-mono font-medium border border-white/20 shadow-xl backdrop-blur-md animate-in fade-in zoom-in-95 pointer-events-none`}
          >
            {osdMessage}
          </div>
        )}

        {/* Explicit Connecting / Loading / Buffering / Seeking Overlays */}
        {(showConnectingOverlay || showLoadingOverlay || showBufferingOverlay) && (
          <div className="absolute inset-0 flex items-center justify-center pointer-events-none z-20 bg-black/45">
            <div className="px-4 py-2.5 rounded-xl bg-zinc-950/90 border border-white/15 text-white text-xs font-medium flex items-center gap-2.5 shadow-xl backdrop-blur-md">
              <Loader2 className="w-4 h-4 text-primary animate-spin shrink-0" />
              <span>
                {seekingToSec !== null
                  ? `Seeking to ${formatDuration(seekingToSec)}…`
                  : showConnectingOverlay
                  ? 'Connecting to Telegram…'
                  : showLoadingOverlay
                  ? 'Preparing video…'
                  : `Buffering at ${formatDuration(currentTimeSec)}…`}
              </span>
            </div>
          </div>
        )}

        {playbackState === 'failed' && playbackError && (
          <div className="absolute inset-0 bg-black/92 flex flex-col items-center justify-center p-6 text-center space-y-3 z-30 animate-in fade-in">
            <div className="w-12 h-12 rounded-2xl bg-amber-500/20 text-amber-400 flex items-center justify-center">
              <AlertCircle className="w-6 h-6" />
            </div>
            <div className="space-y-1 max-w-md">
              <h3 className="text-sm font-semibold text-white">
                {authError ? 'Authorization / Grant Expired' : 'Playback Failed'}
              </h3>
              <p className="text-xs text-zinc-300">{playbackError}</p>
              {diagnosticDetail && (
                <p className="text-[11px] font-mono text-zinc-400 pt-1">{diagnosticDetail}</p>
              )}
            </div>
            <div className="flex flex-wrap items-center justify-center gap-2">
              {authError ? (
                <Button
                  disabled={isRefreshingGrant}
                  onClick={async () => {
                    setIsRefreshingGrant(true);
                    try {
                      const res = await api.v3IssueGrant(video.chat_id, video.message_id, 'all');
                      if (res?.token) {
                        setGrantState({ key: targetGrantKey, token: res.token });
                        setAuthError(false);
                        setPlaybackError(null);
                        setPlaybackState('connecting');
                        recoveryAttemptsRef.current = 0;
                        const resumePos = Math.floor(currentTimeSec);
                        if (useTransmux) {
                          pendingRecoverySeekRef.current = null;
                          if (resumePos > 0) setTransmuxSeekSec(resumePos);
                        } else {
                          pendingRecoverySeekRef.current = resumePos;
                        }
                        setRecoveryNonce((n) => n + 1);
                      } else {
                        setPlaybackError('Could not refresh grant (401/403). Please sign in again.');
                      }
                    } catch {
                      setPlaybackError('Could not refresh grant (401/403). Please sign in again.');
                    } finally {
                      setIsRefreshingGrant(false);
                    }
                  }}
                  className="bg-primary text-primary-foreground gap-1.5 text-xs h-8 cursor-pointer"
                >
                  <RefreshCw className={`w-3.5 h-3.5 ${isRefreshingGrant ? 'animate-spin' : ''}`} />
                  <span>{isRefreshingGrant ? 'Refreshing…' : 'Refresh Grant & Retry'}</span>
                </Button>
              ) : (
                <Button
                  onClick={() => {
                    setPlaybackError(null);
                    setPlaybackState('connecting');
                    recoveryAttemptsRef.current = 0;
                    setRecoveryNonce((n) => n + 1);
                  }}
                  className="bg-primary text-primary-foreground gap-1.5 text-xs h-8 cursor-pointer"
                >
                  <RefreshCw className="w-3.5 h-3.5" />
                  <span>Retry</span>
                </Button>
              )}
              <Button
                variant="outline"
                onClick={handleLaunchInVlc}
                className="border-white/20 bg-white/5 hover:bg-white/10 hover:text-white text-white gap-1.5 text-xs h-8 cursor-pointer"
              >
                <Tv className="w-3.5 h-3.5 text-amber-400" />
                <span>Play in VLC</span>
              </Button>
              <Button
                variant="ghost"
                onClick={() => onOpenChange(false)}
                className="text-zinc-300 hover:text-white hover:bg-white/10 text-xs h-8 cursor-pointer"
              >
                Close
              </Button>
            </div>
          </div>
        )}

        <video
          key={`${video.chat_id}_${video.message_id}`}
          ref={videoRef}
          src={streamUrl || undefined}
          autoPlay
          playsInline
          onClick={togglePlayPause}
          className={`w-full h-full ${fitMode === 'cover' ? 'object-cover' : 'object-contain'} cinema-video-player ${
            isFullscreen && !fsControlsVisible ? 'cursor-none' : 'cursor-pointer'
          }`}
          preload="auto"
          onLoadedMetadata={handleLoadedMetadata}
          onDurationChange={handleDurationChange}
          onCanPlay={handleCanPlay}
          onPlaying={handlePlaying}
          onWaiting={handleWaitingOrStalled}
          onStalled={handleWaitingOrStalled}
          onTimeUpdate={handleTimeUpdate}
          onSeeked={handleSeeked}
          onProgress={updateBufferStatus}
          onPlay={() => {
            if (hasRenderedFrameRef.current) setPlaybackState('playing');
          }}
          onPause={() => {
            if (!playbackError && (hasRenderedFrameRef.current || (videoRef.current?.readyState ?? 0) >= 2)) {
              setPlaybackState('paused');
            }
            syncProgress(Math.floor(currentTimeSec));
          }}
          onEnded={handleEnded}
          onError={async () => {
            clearBufferingTimers();
            const activeUrl = streamUrlRef.current;
            const errCode = videoRef.current?.error?.code;
            if (!activeUrl || errCode === MediaError.MEDIA_ERR_ABORTED) {
              return;
            }
            headProbeAbortRef.current?.abort();
            const probeController = new AbortController();
            headProbeAbortRef.current = probeController;
            const probeTimeout = setTimeout(() => probeController.abort(), 8000);
            let probeStatus: number | null = null;
            try {
              const probeRes = await fetch(activeUrl, {
                method: 'HEAD',
                credentials: 'include',
                signal: probeController.signal,
              });
              probeStatus = probeRes.status;
            } catch {
              // Ignore network/abort errors on HEAD probe
            } finally {
              clearTimeout(probeTimeout);
            }
            if (probeController.signal.aborted || activeUrl !== streamUrlRef.current) {
              return;
            }
            if (probeStatus === 401 || probeStatus === 403) {
              setAuthError(true);
              setPlaybackState('failed');
              setPlaybackError(`Playback grant expired or unauthorized (HTTP ${probeStatus}).`);
              setDiagnosticDetail(`HEAD probe returned HTTP ${probeStatus}`);
              return;
            }
            if (probeStatus !== null && probeStatus >= 400) {
              setPlaybackState('failed');
              setPlaybackError(`Stream unavailable (HTTP ${probeStatus}). Retry or open in VLC.`);
              setDiagnosticDetail(`HEAD probe returned HTTP ${probeStatus} (${useTransmux ? 'Live Transmux' : 'Direct'})`);
              return;
            }
            const isDecodeOrFormatError =
              errCode === MediaError.MEDIA_ERR_DECODE ||
              errCode === MediaError.MEDIA_ERR_SRC_NOT_SUPPORTED ||
              (probeStatus !== null && probeStatus >= 200 && probeStatus < 300);
            if (!useTransmux && isDecodeOrFormatError) {
              const resumePos = Math.floor(
                currentTimeSec > 5
                  ? currentTimeSec
                  : resumeTargetSec > 5 && !initialSeekDone.current
                  ? resumeTargetSec
                  : 0
              );
              initialSeekDone.current = true;
              if (resumePos > 0) setTransmuxSeekSec(resumePos);
              setForceTransmux(true);
              setPlaybackState('connecting');
              showOsd('Switching to Live Transmux…');
            } else {
              setPlaybackState('failed');
              setPlaybackError('The browser could not decode this media stream. Retry or open in VLC.');
              setDiagnosticDetail(`HTMLMediaElement error code: ${errCode ?? 'unknown'} (${useTransmux ? 'Live Transmux' : 'Direct'})`);
            }
          }}
        >
          {subtitleUrl && (
            <track
              key={subtitleUrl}
              label={subtitleTracks.find((s) => s.index === subTrackIdx)?.title || 'Default Subtitles'}
              kind="subtitles"
              srcLang={subtitleTracks.find((s) => s.index === subTrackIdx)?.language || 'en'}
              src={subtitleUrl}
              default={subtitlesEnabled}
            />
          )}
          Your browser does not support HTML5 video streaming.
        </video>
      </div>

      {/* Bottom HUD: Timeline, Restart Confirm, Controls Toolbar, Status & Playback Details */}
      <div
        className={
          isFullscreen
            ? `absolute bottom-0 inset-x-0 z-30 pt-14 pb-2 bg-gradient-to-t from-black/95 via-black/75 to-transparent transition-all duration-300 flex flex-col ${
                fsControlsVisible
                  ? 'opacity-100 translate-y-0 pointer-events-auto'
                  : 'opacity-0 translate-y-2 pointer-events-none'
              }`
            : 'shrink-0 flex flex-col'
        }
      >
      {/* Interactive Scrubbing Timeline Bar */}
      <div
        className={
          isFullscreen
            ? 'px-5 pt-2 pb-1.5 select-none shrink-0'
            : 'bg-zinc-950 px-4 pt-3 pb-1.5 border-t border-white/10 select-none shrink-0'
        }
      >
        <div
          ref={timelineRef}
          role="slider"
          tabIndex={0}
          aria-label="Video scrubber timeline"
          aria-orientation="horizontal"
          aria-valuemin={0}
          aria-valuemax={duration > 0 ? duration : 0}
          aria-valuenow={currentTimeSec}
          aria-valuetext={`${formatDuration(currentTimeSec)} of ${formatDuration(duration)}`}
          onKeyDown={handleTimelineKeyDown}
          onMouseDown={handleTimelineMouseDown}
          onMouseMove={handleTimelineMouseMove}
          onMouseLeave={handleTimelineMouseLeave}
          onTouchStart={handleTouchStart}
          className="group/timeline relative w-full h-3.5 flex items-center cursor-pointer focus:outline-none focus-visible:ring-2 focus-visible:ring-primary focus-visible:ring-offset-1 rounded-sm"
        >
          {hoverTime !== null && hoverPct !== null && (
            <div
              style={{ left: `${Math.min(94, Math.max(6, hoverPct))}%` }}
              className="absolute -top-7 -translate-x-1/2 px-2 py-0.5 rounded bg-zinc-900 border border-white/20 text-white text-[11px] font-mono shadow-lg pointer-events-none z-30 whitespace-nowrap"
            >
              {formatDuration(hoverTime)}
            </div>
          )}

          <div className="w-full h-1.5 group-hover/timeline:h-2 rounded-full bg-zinc-800 transition-all overflow-hidden relative">
            {/* Buffered region (separate from played) */}
            <div
              className="absolute top-0 bottom-0 left-0 bg-emerald-400/35 transition-all duration-300"
              style={{ width: `${bufferedPercent}%` }}
              title={`Buffered: ${bufferedPercent}%`}
            />
            {/* Played / Requested region */}
            <div
              className={`absolute top-0 bottom-0 left-0 h-full transition-all duration-75 ${
                seekingToSec !== null ? 'bg-amber-400' : 'bg-primary'
              }`}
              style={{ width: `${progressPercent}%` }}
            />
          </div>

          <div
            className="absolute top-1/2 -translate-y-1/2 w-3.5 h-3.5 rounded-full bg-white shadow-md ring-2 ring-primary transition-transform opacity-0 group-hover/timeline:opacity-100 group-focus-visible/timeline:opacity-100 group-hover/timeline:scale-110 pointer-events-none"
            style={{ left: `calc(${progressPercent}% - 7px)` }}
          />
        </div>
      </div>

      {/* Restart confirmation banner (only when losing a meaningful resume position > 60s) */}
      {showRestartConfirm && (
        <div
          className={
            isFullscreen
              ? 'mx-5 mb-2 px-4 py-2 rounded-xl bg-zinc-900/90 backdrop-blur-md border border-white/15 flex flex-wrap items-center justify-between gap-2 text-xs shrink-0'
              : 'px-4 py-2 bg-zinc-900 border-t border-white/10 flex flex-wrap items-center justify-between gap-2 text-xs shrink-0'
          }
        >
          <span className="text-zinc-200">
            Restart from 0:00? Your current position ({formatDuration(currentTimeSec)}) will be replaced.
          </span>
          <div className="flex items-center gap-2">
            <Button
              size="sm"
              variant="destructive"
              onClick={executeRestart}
              className="h-7 text-xs cursor-pointer"
            >
              Confirm restart
            </Button>
            <Button
              size="sm"
              variant="ghost"
              onClick={() => setShowRestartConfirm(false)}
              className="h-7 text-xs text-zinc-300 hover:text-white cursor-pointer"
            >
              Cancel
            </Button>
          </div>
        </div>
      )}

      {/* Transport Controls Toolbar */}
      <div
        className={
          isFullscreen
            ? 'px-5 py-2 flex flex-wrap items-center justify-between gap-2 text-xs select-none shrink-0'
            : 'px-3 sm:px-4 py-2 bg-zinc-950/95 flex flex-wrap items-center justify-between gap-2 text-xs border-t border-white/5 select-none shrink-0'
        }
      >
        <div className="flex flex-wrap items-center gap-1.5 min-w-0">
          {onPrevious && (
            <button
              type="button"
              onClick={handlePrevClick}
              disabled={!hasPrevious}
              aria-label="Previous video (Shift+P)"
              className="w-8 h-8 rounded-lg bg-zinc-900 border border-white/10 hover:bg-zinc-800 disabled:opacity-40 disabled:cursor-not-allowed text-zinc-300 hover:text-white flex items-center justify-center transition-all active:scale-95 cursor-pointer"
              title="Previous video (Shift+P)"
            >
              <SkipBack className="w-3.5 h-3.5" />
            </button>
          )}

          <button
            type="button"
            onClick={togglePlayPause}
            aria-label={isActuallyPlaying ? 'Pause video (Space or K)' : 'Play video (Space or K)'}
            className="w-8 h-8 rounded-lg bg-primary text-primary-foreground hover:opacity-90 flex items-center justify-center transition-all active:scale-95 cursor-pointer shadow-md"
            title={isActuallyPlaying ? 'Pause (Space or K)' : 'Play (Space or K)'}
          >
            {isActuallyPlaying ? <Pause className="w-4 h-4 fill-current" /> : <Play className="w-4 h-4 fill-current ml-0.5" />}
          </button>

          {onNext && (
            <button
              type="button"
              onClick={handleNextClick}
              disabled={!hasNext}
              aria-label="Next video (Shift+N)"
              className="w-8 h-8 rounded-lg bg-zinc-900 border border-white/10 hover:bg-zinc-800 disabled:opacity-40 disabled:cursor-not-allowed text-zinc-300 hover:text-white flex items-center justify-center transition-all active:scale-95 cursor-pointer"
              title="Next video (Shift+N)"
            >
              <SkipForward className="w-3.5 h-3.5" />
            </button>
          )}

          <button
            type="button"
            onClick={() => handleSeekDelta(-10)}
            aria-label="Skip back 10 seconds (Left Arrow or J)"
            className="px-2 h-8 rounded-lg bg-zinc-900 border border-white/10 hover:bg-zinc-800 text-zinc-200 hover:text-white flex items-center justify-center gap-1 transition-all active:scale-95 cursor-pointer font-mono text-[11px]"
            title="Skip back 10s (Left Arrow or J)"
          >
            <RotateCcw className="w-3.5 h-3.5" />
            <span>10s</span>
          </button>

          <button
            type="button"
            onClick={() => handleSeekDelta(10)}
            aria-label="Skip forward 10 seconds (Right Arrow or L)"
            className="px-2 h-8 rounded-lg bg-zinc-900 border border-white/10 hover:bg-zinc-800 text-zinc-200 hover:text-white flex items-center justify-center gap-1 transition-all active:scale-95 cursor-pointer font-mono text-[11px]"
            title="Skip forward 10s (Right Arrow or L)"
          >
            <span>10s</span>
            <RotateCw className="w-3.5 h-3.5" />
          </button>

          {currentTimeSec > 10 && (
            <button
              type="button"
              onClick={() => {
                if (currentTimeSec > 60) {
                  setShowRestartConfirm(true);
                } else {
                  executeRestart();
                }
              }}
              aria-label="Restart from beginning"
              className="px-2.5 h-8 rounded-lg bg-zinc-900 border border-white/10 hover:bg-zinc-800 text-zinc-200 hover:text-white flex items-center justify-center gap-1 transition-all active:scale-95 cursor-pointer text-[11px] font-medium"
              title="Restart video from 0:00"
            >
              <span>Restart</span>
            </button>
          )}

          <div className="flex items-center gap-1 pl-2 border-l border-white/10">
            <button
              type="button"
              onClick={toggleMute}
              aria-label={isMuted ? 'Unmute (M)' : 'Mute (M)'}
              className="w-7 h-7 rounded hover:bg-zinc-800 text-zinc-300 hover:text-white flex items-center justify-center transition-colors cursor-pointer"
              title={isMuted ? 'Unmute (M)' : 'Mute (M)'}
            >
              {isMuted || volume === 0 ? (
                <VolumeX className="w-4 h-4 text-red-400" />
              ) : volume < 0.5 ? (
                <Volume1 className="w-4 h-4" />
              ) : (
                <Volume2 className="w-4 h-4" />
              )}
            </button>
            <input
              type="range"
              min="0"
              max="1"
              step="0.05"
              value={isMuted ? 0 : volume}
              onChange={(e) => handleVolumeChange(Number(e.target.value))}
              aria-label="Volume Slider"
              className="w-16 h-1.5 bg-zinc-800 rounded-lg appearance-none cursor-pointer accent-primary"
              title={`Volume: ${isMuted ? 0 : Math.round(volume * 100)}%`}
            />
          </div>

          <div className="pl-2 font-mono text-xs text-zinc-300 select-none flex items-center gap-1.5">
            <span className={seekingToSec !== null ? 'text-amber-400 font-semibold' : 'text-white font-medium'}>
              {formatDuration(currentTimeSec)}
            </span>
            <span className="text-zinc-500">/</span>
            <span className="text-zinc-400">{formatDuration(duration)}</span>
            {seekingToSec !== null && (
              <span className="text-[11px] text-amber-400 ml-1">Seeking…</span>
            )}
          </div>
        </div>

        {/* Right: Speed, Subtitles, Fit menu, PiP, Fullscreen, Download, FDM */}
        <div className="flex items-center gap-1.5 flex-wrap">
          <button
            type="button"
            onClick={cyclePlaybackRate}
            aria-label={`Playback speed ${playbackRate}x`}
            className="h-8 px-2.5 rounded-lg bg-zinc-900 border border-white/10 hover:bg-zinc-800 text-zinc-200 font-mono text-[11px] font-bold flex items-center gap-1 cursor-pointer"
            title="Cycle playback speed ([ or ])"
          >
            <Gauge className="w-3 h-3 text-sky-400" />
            <span>{playbackRate}x</span>
          </button>

          {/* Subtitles & Audio Menu */}
          <div className="relative" ref={trackMenuRef}>
            <button
              type="button"
              onClick={() => {
                setIsTrackMenuOpen((prev) => {
                  const next = !prev;
                  if (next && trackMenuRef.current) {
                    const rect = trackMenuRef.current.getBoundingClientRect();
                    setTrackMenuAlign(rect.left < 240 ? 'left' : 'right');
                  }
                  return next;
                });
              }}
              aria-label="Audio and Subtitle Tracks"
              aria-expanded={isTrackMenuOpen}
              aria-haspopup="menu"
              className={`h-8 px-2.5 rounded-lg text-[11px] font-medium transition-colors cursor-pointer flex items-center gap-1.5 ${
                isTrackMenuOpen || subtitlesEnabled
                  ? 'bg-primary text-primary-foreground shadow-sm'
                  : 'bg-zinc-900 border border-white/10 text-zinc-200 hover:text-white'
              }`}
              title="Select audio and subtitle tracks (C to toggle subtitles)"
            >
              {audioTracks.length > 1 && <AudioTrackIcon className="w-3 h-3" />}
              <Subtitles className="w-3.5 h-3.5" />
              <span>{subtitleLabel}</span>
              <ChevronDown className={`w-3 h-3 transition-transform ${isTrackMenuOpen ? 'rotate-180' : ''}`} />
            </button>

            {isTrackMenuOpen && (
              <div
                role="menu"
                aria-label="Audio and subtitle track selector"
                className={`absolute bottom-full ${
                  trackMenuAlign === 'left' ? 'left-0' : 'right-0'
                } mb-2 w-[min(17rem,calc(100vw-2rem))] rounded-xl border border-white/15 bg-zinc-950/95 backdrop-blur-md shadow-2xl p-2 z-50 text-left`}
              >
                <div className="px-2 py-1 text-[10px] font-semibold uppercase tracking-wider text-zinc-400">
                  Audio Track
                </div>
                <div className="space-y-0.5 mb-2 max-h-36 overflow-y-auto">
                  {audioTracks.length > 0 ? (
                    audioTracks.map((track, idx) => {
                      const trackIndex = typeof track.index === 'number' ? track.index : idx;
                      const isActive = trackIndex === audioTrackIdx;
                      return (
                        <button
                          key={`audio-${trackIndex}`}
                          type="button"
                          role="menuitemradio"
                          aria-checked={isActive}
                          onClick={() => handleSelectAudioTrack(track, idx)}
                          className={`w-full flex items-center justify-between gap-2 px-2 py-1.5 rounded-lg text-xs transition-colors cursor-pointer ${
                            isActive
                              ? 'bg-primary/20 text-white font-medium'
                              : 'text-zinc-300 hover:bg-white/10 hover:text-white'
                          }`}
                        >
                          <span className="truncate flex items-center gap-1.5">
                            <AudioTrackIcon className="w-3 h-3 text-emerald-400 shrink-0" />
                            <span className="truncate">{track.title || `Audio Track ${idx + 1}`}</span>
                            {track.language && (
                              <span className="text-[10px] font-mono uppercase text-zinc-400">
                                ({track.language})
                              </span>
                            )}
                          </span>
                          {isActive && <Check className="w-3.5 h-3.5 text-primary shrink-0" />}
                        </button>
                      );
                    })
                  ) : (
                    <div className="w-full flex items-center justify-between gap-2 px-2 py-1.5 rounded-lg text-xs bg-primary/15 text-zinc-200">
                      <span className="flex items-center gap-1.5">
                        <AudioTrackIcon className="w-3 h-3 text-emerald-400 shrink-0" />
                        <span>Default Audio</span>
                      </span>
                      <Check className="w-3.5 h-3.5 text-primary shrink-0" />
                    </div>
                  )}
                </div>

                <div className="border-t border-white/10 my-1.5" />

                <div className="px-2 py-1 text-[10px] font-semibold uppercase tracking-wider text-zinc-400">
                  Subtitles
                </div>
                <div className="space-y-0.5 max-h-40 overflow-y-auto">
                  <button
                    type="button"
                    role="menuitemradio"
                    aria-checked={!subtitlesEnabled}
                    onClick={() => handleSelectSubtitleTrack(null)}
                    className={`w-full flex items-center justify-between gap-2 px-2 py-1.5 rounded-lg text-xs transition-colors cursor-pointer ${
                      !subtitlesEnabled
                        ? 'bg-primary/20 text-white font-medium'
                        : 'text-zinc-300 hover:bg-white/10 hover:text-white'
                    }`}
                  >
                    <span>Off</span>
                    {!subtitlesEnabled && <Check className="w-3.5 h-3.5 text-primary shrink-0" />}
                  </button>

                  {subtitleTracks.length > 0 ? (
                    subtitleTracks.map((track, idx) => {
                      const trackIndex = typeof track.index === 'number' ? track.index : idx;
                      const isActive = subtitlesEnabled && trackIndex === subTrackIdx;
                      return (
                        <button
                          key={`sub-${trackIndex}`}
                          type="button"
                          role="menuitemradio"
                          aria-checked={isActive}
                          onClick={() => handleSelectSubtitleTrack(track, idx)}
                          className={`w-full flex items-center justify-between gap-2 px-2 py-1.5 rounded-lg text-xs transition-colors cursor-pointer ${
                            isActive
                              ? 'bg-primary/20 text-white font-medium'
                              : 'text-zinc-300 hover:bg-white/10 hover:text-white'
                          }`}
                        >
                          <span className="truncate flex items-center gap-1.5">
                            <span className="truncate">{track.title || `Subtitle ${idx + 1}`}</span>
                            {track.language && (
                              <span className="text-[10px] font-mono uppercase text-zinc-400">
                                ({track.language})
                              </span>
                            )}
                          </span>
                          {isActive && <Check className="w-3.5 h-3.5 text-primary shrink-0" />}
                        </button>
                      );
                    })
                  ) : (
                    <button
                      type="button"
                      role="menuitemradio"
                      aria-checked={subtitlesEnabled}
                      onClick={() =>
                        handleSelectSubtitleTrack({ index: 0, title: 'English', language: 'en', vtt_url: '' }, 0)
                      }
                      className={`w-full flex items-center justify-between gap-2 px-2 py-1.5 rounded-lg text-xs transition-colors cursor-pointer ${
                        subtitlesEnabled
                          ? 'bg-primary/20 text-white font-medium'
                          : 'text-zinc-300 hover:bg-white/10 hover:text-white'
                      }`}
                    >
                      <span>English (Default)</span>
                      {subtitlesEnabled && <Check className="w-3.5 h-3.5 text-primary shrink-0" />}
                    </button>
                  )}
                </div>
              </div>
            )}
          </div>

          {/* Fit Mode Menu */}
          <div className="relative" ref={fitMenuRef}>
            <button
              type="button"
              onClick={() => setIsFitMenuOpen((prev) => !prev)}
              aria-label={`Video fit mode: ${fitMode === 'contain' ? 'Contain' : 'Cover'}`}
              aria-expanded={isFitMenuOpen}
              aria-haspopup="menu"
              className="h-8 px-2.5 rounded-lg text-[11px] font-medium bg-zinc-900 border border-white/10 text-zinc-200 hover:text-white hover:bg-zinc-800 transition-colors cursor-pointer flex items-center gap-1"
              title="Change video scaling mode (Z)"
            >
              <span>{fitMode === 'cover' ? 'Fit · Cover' : 'Fit · Contain'}</span>
              <ChevronDown className={`w-3 h-3 transition-transform ${isFitMenuOpen ? 'rotate-180' : ''}`} />
            </button>

            {isFitMenuOpen && (
              <div
                role="menu"
                aria-label="Video fit mode"
                className="absolute bottom-full right-0 mb-2 w-44 rounded-xl border border-white/15 bg-zinc-950/95 backdrop-blur-md shadow-2xl p-1.5 z-50 text-left"
              >
                <button
                  type="button"
                  role="menuitemradio"
                  aria-checked={fitMode === 'contain'}
                  onClick={() => selectFitMode('contain')}
                  className={`w-full flex items-center justify-between px-2.5 py-1.5 rounded-lg text-xs cursor-pointer ${
                    fitMode === 'contain' ? 'bg-primary/20 text-white font-medium' : 'text-zinc-300 hover:bg-white/10'
                  }`}
                >
                  <span>Contain (Original)</span>
                  {fitMode === 'contain' && <Check className="w-3.5 h-3.5 text-primary" />}
                </button>
                <button
                  type="button"
                  role="menuitemradio"
                  aria-checked={fitMode === 'cover'}
                  onClick={() => selectFitMode('cover')}
                  className={`w-full flex items-center justify-between px-2.5 py-1.5 rounded-lg text-xs cursor-pointer ${
                    fitMode === 'cover' ? 'bg-primary/20 text-white font-medium' : 'text-zinc-300 hover:bg-white/10'
                  }`}
                >
                  <span>Cover (Fill)</span>
                  {fitMode === 'cover' && <Check className="w-3.5 h-3.5 text-primary" />}
                </button>
              </div>
            )}
          </div>

          {typeof document !== 'undefined' && document.pictureInPictureEnabled && (
            <button
              type="button"
              onClick={togglePip}
              aria-label="Picture-in-Picture"
              className="w-8 h-8 rounded-lg bg-zinc-900 border border-white/10 hover:bg-zinc-800 text-zinc-300 hover:text-white flex items-center justify-center transition-colors cursor-pointer"
              title="Picture-in-Picture"
            >
              <PictureInPicture2 className="w-3.5 h-3.5" />
            </button>
          )}

          <button
            type="button"
            onClick={toggleFullscreen}
            aria-label="Toggle Fullscreen (F)"
            className="w-8 h-8 rounded-lg bg-zinc-900 border border-white/10 hover:bg-zinc-800 text-zinc-300 hover:text-white flex items-center justify-center transition-colors cursor-pointer"
            title="Fullscreen (F, Escape to exit)"
          >
            {isFullscreen ? <Minimize2 className="w-4 h-4" /> : <Maximize2 className="w-4 h-4" />}
          </button>

          <a
            href={downloadHref}
            download={video.filename}
            onClick={() => {
              setDownloadStatus('started');
              showOsd('Download started in browser');
            }}
            aria-label={`Download ${displayName}`}
            className="h-8 flex items-center gap-1.5 px-2.5 rounded-lg bg-zinc-900 border border-white/10 hover:bg-zinc-800 text-zinc-200 hover:text-white transition-colors cursor-pointer text-xs"
            title="Save video file to your browser downloads folder"
          >
            <Download className="w-3.5 h-3.5" />
            <span className="hidden sm:inline">{downloadStatus === 'started' ? 'Downloading…' : 'Download'}</span>
          </a>

          <button
            type="button"
            onClick={handleTriggerFdm}
            disabled={isTriggeringFdm}
            aria-label={fdmCopiesLinkOnly ? 'Copy FDM download link' : 'Send to Free Download Manager'}
            className="h-8 flex items-center gap-1.5 px-2.5 rounded-lg bg-emerald-500/15 border border-emerald-500/30 hover:bg-emerald-500/25 text-emerald-400 hover:text-emerald-300 transition-colors cursor-pointer text-xs font-semibold disabled:opacity-50"
            title={
              fdmCopiesLinkOnly
                ? 'Copies an authenticated download link for Free Download Manager'
                : 'Sends this video directly to Free Download Manager on your desktop (or copies the link if unavailable)'
            }
          >
            <ExternalLink className="w-3.5 h-3.5" />
            <span>{fdmCopiesLinkOnly ? 'Copy FDM link' : 'Send to FDM'}</span>
          </button>
        </div>
      </div>

      {/* Compact Status & Collapsible Playback Details */}
      <div
        className={
          isFullscreen
            ? 'px-1 text-[11px] font-mono text-zinc-300 shrink-0'
            : 'bg-zinc-950/90 border-t border-white/10 text-[11px] font-mono text-zinc-300 shrink-0'
        }
      >
        <div className="px-4 py-1.5 flex flex-wrap items-center justify-between gap-2">
          <div className="flex items-center gap-2">
            <span
              className={`w-2 h-2 rounded-full ${
                playbackState === 'failed'
                  ? 'bg-red-500'
                  : playbackState === 'playing'
                  ? 'bg-emerald-400'
                  : playbackState === 'paused'
                  ? 'bg-zinc-400'
                  : 'bg-amber-400 animate-pulse'
              }`}
            />
            <span className="font-semibold text-white capitalize">{playbackState}</span>
            <span className="text-zinc-600">•</span>
            <span className="text-zinc-300">{bufferStatusText}</span>
          </div>

          <button
            type="button"
            onClick={() => setShowDetails((v) => !v)}
            className="inline-flex items-center gap-1 text-zinc-300 hover:text-white cursor-pointer"
          >
            <span>Playback details</span>
            {showDetails ? <ChevronDown className="w-3.5 h-3.5" /> : <ChevronUp className="w-3.5 h-3.5" />}
          </button>
        </div>

        {showDetails && (
          <div
            className={
              isFullscreen
                ? 'mx-4 mb-1 px-4 py-2.5 rounded-xl border border-white/15 bg-black/75 backdrop-blur-md grid grid-cols-2 sm:grid-cols-3 gap-x-4 gap-y-1.5 text-xs'
                : 'px-4 py-2.5 border-t border-white/10 bg-black/40 grid grid-cols-2 sm:grid-cols-3 gap-x-4 gap-y-1.5 text-xs'
            }
          >
            <div>
              <span className="text-zinc-400">Stream: </span>
              <span className="text-zinc-100">{useTransmux ? 'Live Transmux' : 'Direct MTProto Range'}</span>
            </div>
            <div>
              <span className="text-zinc-400">Format: </span>
              <span className="text-zinc-100">{useTransmux ? 'H.264 / AAC' : video.mime_type || 'Unknown'}</span>
            </div>
            <div>
              <span className="text-zinc-400">Resolution: </span>
              <span className="text-zinc-100">{video.resolution || 'Unknown'}</span>
            </div>
            <div>
              <span className="text-zinc-400">File size: </span>
              <span className="text-zinc-100">{formatBytes(video.size || video.file_size || 0)}</span>
            </div>
            <div>
              <span className="text-zinc-400">Time to first byte: </span>
              <span className="text-zinc-100">{ttfbMs !== null ? `${ttfbMs} ms` : 'Unknown'}</span>
            </div>
            <div>
              <span className="text-zinc-400">Playback started: </span>
              <span className="text-zinc-100">
                {hasRenderedFrame && firstFrameMs !== null ? `${firstFrameMs} ms (frame rendered)` : 'Pending'}
              </span>
            </div>
          </div>
        )}
      </div>
      </div>
      </div>
    </DialogContent>
  );
};

export const VideoPlayerModal: React.FC<VideoPlayerModalProps> = ({
  video,
  open,
  onOpenChange,
  onNext,
  onPrevious,
  hasNext = false,
  hasPrevious = false,
}) => {
  const triggerElementRef = useRef<HTMLElement | null>(null);

  useEffect(() => {
    let focusTimer: ReturnType<typeof setTimeout> | null = null;
    if (open) {
      triggerElementRef.current = (document.activeElement as HTMLElement) || null;
    } else if (triggerElementRef.current && typeof triggerElementRef.current.focus === 'function') {
      const el = triggerElementRef.current;
      focusTimer = setTimeout(() => {
        el?.focus();
      }, 50);
    }
    return () => {
      if (focusTimer) clearTimeout(focusTimer);
    };
  }, [open]);

  if (!video) return null;

  return (
    <Dialog open={open} onOpenChange={onOpenChange}>
      {open && (
        <VideoPlayerSession
          key={`${video.chat_id}_${video.message_id}`}
          video={video}
          onOpenChange={onOpenChange}
          onNext={onNext}
          onPrevious={onPrevious}
          hasNext={hasNext}
          hasPrevious={hasPrevious}
        />
      )}
    </Dialog>
  );
};
