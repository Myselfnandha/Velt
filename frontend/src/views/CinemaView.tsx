import React, { useEffect, useLayoutEffect, useState, useMemo, useRef, useCallback, useDeferredValue } from 'react';
import { useApp } from '@/context/AppContext';
import type { CinemaVideo, ContinueWatchingItem, LibraryShowSummary, LibraryStatus, TrackedSeriesRule } from '@/types';
import { api, toContextualError } from '@/services/api';
import { socketService } from '@/services/socket';
import { cleanFileName, formatBytes, formatDuration, parseMediaInfo } from '@/lib/formatters';
import { safeCopyToClipboard, readStorage, writeStorage, readJsonStorage, writeJsonStorage } from '@/lib/clipboard';
import { scrollRightSideToTop } from '@/lib/scrollUtils';
import { useMediaQuery } from '@/lib/useMediaQuery';
import { ChatPickerModal } from '@/components/ChatPickerModal';
import { DockedChannelPicker } from '@/components/DockedChannelPicker';
import { DockedContinueWatching } from '@/components/DockedContinueWatching';
import { VideoPlayerModal } from '@/components/VideoPlayerModal';
import { MobileQrModal } from '@/components/MobileQrModal';
import { Button } from '@/components/ui/button';
import { Checkbox } from '@/components/ui/checkbox';
import { Input } from '@/components/ui/input';
import { Badge } from '@/components/ui/badge';
import { InlineSelect } from '@/components/ui/inline-select';
import { Skeleton } from '@/components/ui/skeleton';
import {
  Dialog,
  DialogContent,
  DialogFooter,
  DialogHeader,
  DialogTitle,
} from '@/components/ui/dialog';
import {
  DropdownMenu,
  DropdownMenuContent,
  DropdownMenuItem,
  DropdownMenuSeparator,
  DropdownMenuTrigger,
} from '@/components/ui/dropdown-menu';
import {
  AlertCircle,
  ArrowDownUp,
  Bell,
  Calendar,
  Check,
  CheckSquare,
  ChevronDown,
  ChevronUp,
  Clapperboard,
  Copy,
  Download,
  ExternalLink,
  Film,
  Globe,
  Grid3x3,
  Hash,
  Layers,
  LayoutGrid,
  List,
  Loader2,
  MoreVertical,
  PanelLeftClose,
  PanelLeftOpen,
  PanelRightClose,
  PanelRightOpen,
  Pause,
  Play,
  PlayCircle,
  QrCode,
  RefreshCw,
  Search,
  SlidersHorizontal,
  Tv,
  X,
} from 'lucide-react';
import {
  cleanSeriesTitle,
  draftWebSeriesBySeason,
  formatMediaDate,
  isSeriesVideo,
  normalizeDateToSeconds,
  pickBestEpisodesPerNumber,
  type WebSeriesDraft,
  type WebSeriesSeason,
  type SeriesSortOption,
  type EpisodeSortOption,
} from '@/lib/seriesDraftEngine';
import {
  draftMoviesByFranchiseAndYear,
  type MovieCollectionDraft,
  type MovieSortOption,
} from '@/lib/movieDraftEngine';

/**
 * Differentiates videos by calendar date for timeline break lines in an infinite feed.
 */
function getDateGroupInfo(dateVal?: number | string): { key: string; label: string; subLabel?: string } {
  const sec = normalizeDateToSeconds(dateVal);
  if (!sec || sec <= 0) {
    return { key: 'undated', label: 'Archive / Undated', subLabel: 'Older uploads' };
  }

  const date = new Date(sec * 1000);
  const now = new Date();

  const isSameDay = (d1: Date, d2: Date) =>
    d1.getFullYear() === d2.getFullYear() &&
    d1.getMonth() === d2.getMonth() &&
    d1.getDate() === d2.getDate();

  const yesterday = new Date();
  yesterday.setDate(now.getDate() - 1);

  const dayKey = `${date.getFullYear()}-${String(date.getMonth() + 1).padStart(2, '0')}-${String(date.getDate()).padStart(2, '0')}`;

  if (isSameDay(date, now)) {
    return {
      key: dayKey,
      label: 'Today',
      subLabel: date.toLocaleDateString('en-US', { month: 'short', day: 'numeric', year: 'numeric' }),
    };
  }
  if (isSameDay(date, yesterday)) {
    return {
      key: dayKey,
      label: 'Yesterday',
      subLabel: date.toLocaleDateString('en-US', { month: 'short', day: 'numeric', year: 'numeric' }),
    };
  }

  const label = date.toLocaleDateString('en-US', {
    weekday: 'short',
    month: 'short',
    day: 'numeric',
    year: date.getFullYear() !== now.getFullYear() ? 'numeric' : undefined,
  });

  return {
    key: dayKey,
    label,
    subLabel: date.getFullYear() !== now.getFullYear() ? `${date.getFullYear()}` : undefined,
  };
}

const CINEMA_PANEL_CHROME_X = 14; // border-x (2px) + p-1.5 (12px)

const CINEMA_GRID_LAYOUT_SPEC = {
  fit: { minCardWidth: 185, gap: 10 },
  dense: { minCardWidth: 215, gap: 10 },
  large: { minCardWidth: 265, gap: 12 },
  files: { minCardWidth: 215, gap: 10 },
} as const;

const CINEMA_CARD_DENSITY_STYLES = {
  fit: {
    body: 'p-1.5 sm:p-2 gap-1',
    title: 'text-xs',
    actionRow: 'gap-1 pt-1',
    actionBtn: 'h-6.5 text-[11px] px-1 flex-1 min-w-0 gap-1 font-medium transition-colors cursor-pointer',
    actionIcon: 'w-3 h-3 shrink-0',
    moreBtn: 'h-6.5 w-6 shrink-0 p-0',
  },
  dense: {
    body: 'p-2 gap-1.5',
    title: 'text-[13px]',
    actionRow: 'gap-1.5 pt-1.5',
    actionBtn: 'h-7 sm:h-7.5 text-xs px-1.5 sm:px-2 flex-1 min-w-0 gap-1 font-medium transition-colors cursor-pointer',
    actionIcon: 'w-3.5 h-3.5 shrink-0',
    moreBtn: 'h-7 sm:h-7.5 w-7 shrink-0 p-0',
  },
  large: {
    body: 'p-2.5 sm:p-3 gap-1.5',
    title: 'text-sm sm:text-[13px]',
    actionRow: 'gap-1.5 pt-1.5',
    actionBtn: 'h-7 sm:h-7.5 text-xs px-2 flex-1 min-w-0 gap-1 font-medium transition-colors cursor-pointer',
    actionIcon: 'w-3.5 h-3.5 shrink-0',
    moreBtn: 'h-7 sm:h-7.5 w-7 sm:w-7.5 shrink-0 p-0',
  },
} as const;

interface CinemaGridMetrics {
  cols: number;
  cardWidth: number;
  gap: number;
  safeWidth: number;
}

function computeCinemaGridCols(
  containerWidth: number,
  mode: 'large' | 'dense' | 'fit' | 'files',
): { cols: number; safeWidth: number; gap: number } {
  const spec = CINEMA_GRID_LAYOUT_SPEC[mode] || CINEMA_GRID_LAYOUT_SPEC.dense;
  const { minCardWidth, gap } = spec;
  const fallbackWidth = typeof window !== 'undefined' ? Math.max(300, window.innerWidth - 340) : 960;
  const safeWidth = containerWidth > 0 ? containerWidth : fallbackWidth;
  const cols = Math.max(1, Math.floor((safeWidth + gap) / (minCardWidth + CINEMA_PANEL_CHROME_X + gap)));
  return { cols, safeWidth, gap };
}

function computeCinemaGridMetrics(
  containerWidth: number,
  mode: 'large' | 'dense' | 'fit' | 'files',
  cols: number,
  maxChunksInRow: number,
): CinemaGridMetrics {
  const { safeWidth, gap } = computeCinemaGridCols(containerWidth, mode);
  const effectiveChunks = Math.max(1, Math.min(cols, maxChunksInRow));
  const totalRowFixedPx =
    effectiveChunks * CINEMA_PANEL_CHROME_X +
    Math.max(0, cols - 1) * gap;

  const cardWidth =
    cols === 1
      ? Math.max(160, Math.floor(safeWidth - CINEMA_PANEL_CHROME_X))
      : Math.floor((safeWidth - totalRowFixedPx) / cols);

  return { cols, cardWidth, gap, safeWidth };
}

interface CinemaDateChunk<T> {
  group: T;
  videos: CinemaVideo[];
  sliceKey: string;
  isContinuation: boolean;
  totalCount: number;
}

interface CinemaDateRow<T> {
  chunks: CinemaDateChunk<T>[];
}

/**
 * Splits and packs date containers continuously across rows in chronological order:
 * - A container continues right after the previous container on the same row.
 * - If a container needs more slots than remain on the current row, it fills the remaining slots
 *   and continues on the next row cleanly (no vertical orphan holes when remaining >= 2).
 * - Only when a single grid slot remains (`remaining === 1`) and the next slice needs > 1 card,
 *   that 1-slot tail is skipped and the container starts/continues on the next row;
 *   if the next container needs exact 1 grid, it fits right into that 1 remaining slot.
 */
function packDateGroupsIntoRows<T extends { key: string; videos: CinemaVideo[] }>(
  groups: T[],
  cols: number,
): CinemaDateRow<T>[] {
  if (cols <= 1) {
    return groups.map((group) => ({
      chunks: [{
        group,
        videos: group.videos,
        sliceKey: group.key,
        isContinuation: false,
        totalCount: group.videos.length,
      }],
    }));
  }

  const rows: CinemaDateRow<T>[] = [];
  let currentChunks: CinemaDateChunk<T>[] = [];
  let remaining = cols;

  const flushRow = () => {
    if (currentChunks.length > 0) {
      rows.push({ chunks: currentChunks });
      currentChunks = [];
      remaining = cols;
    }
  };

  for (const group of groups) {
    const total = group.videos.length;
    if (total <= 0) continue;

    let offset = 0;
    let isFirstSlice = true;

    while (offset < total) {
      const needed = total - offset;

      // Skip a trailing 1-grid gap when more than 1 grid is needed
      if (remaining === 1 && needed > 1) {
        flushRow();
      }

      const take = Math.min(needed, remaining);
      currentChunks.push({
        group,
        videos: group.videos.slice(offset, offset + take),
        sliceKey: isFirstSlice ? group.key : `${group.key}-cont-${offset}`,
        isContinuation: !isFirstSlice,
        totalCount: total,
      });

      offset += take;
      remaining -= take;
      isFirstSlice = false;

      if (remaining === 0) {
        flushRow();
      }
    }
  }

  flushRow();

  // Merge consecutive solo rows belonging to the same date group into one unified multi-row container
  // so long dates (e.g., 30 items Today) render one container header instead of repeating per row.
  const mergedRows: CinemaDateRow<T>[] = [];
  for (const row of rows) {
    const prevRow = mergedRows[mergedRows.length - 1];
    if (
      row.chunks.length === 1 &&
      prevRow &&
      prevRow.chunks.length === 1 &&
      prevRow.chunks[0].group.key === row.chunks[0].group.key
    ) {
      const target = prevRow.chunks[0];
      target.videos = [...target.videos, ...row.chunks[0].videos];
      continue;
    }
    mergedRows.push(row);
  }

  return mergedRows;
}

interface CinemaDateGroup {
  key: string;
  label: string;
  subLabel?: string;
  videos: CinemaVideo[];
  totalSize: number;
}

function filterAndSortCinemaVideos(
  videos: CinemaVideo[],
  deferredSearch: string,
  filter: 'all' | 'movies' | 'series',
  sortBy: 'newest' | 'oldest' | 'size' | 'title',
  selectedChatName?: string,
): CinemaVideo[] {
  const q = deferredSearch.toLowerCase();
  return videos
    .filter((v) => {
      if (!v.filename.toLowerCase().includes(q)) return false;
      const isSeries = isSeriesVideo(v, selectedChatName);
      if (filter === 'series') return isSeries;
      if (filter === 'movies') return !isSeries;
      return true;
    })
    .sort((a, b) => {
      const timeA = normalizeDateToSeconds(a.date) || a.message_id;
      const timeB = normalizeDateToSeconds(b.date) || b.message_id;
      if (sortBy === 'newest') return timeB - timeA;
      if (sortBy === 'oldest') return timeA - timeB;
      if (sortBy === 'size') return (b.size || b.file_size || 0) - (a.size || a.file_size || 0);
      if (sortBy === 'title') return a.filename.localeCompare(b.filename);
      return 0;
    });
}

function groupCinemaVideosByDate(filteredVideos: CinemaVideo[]): CinemaDateGroup[] {
  const groups: CinemaDateGroup[] = [];
  const map = new Map<string, CinemaDateGroup>();

  for (const video of filteredVideos) {
    const info = getDateGroupInfo(video.date);
    let g = map.get(info.key);
    if (!g) {
      g = {
        key: info.key,
        label: info.label,
        subLabel: info.subLabel,
        videos: [],
        totalSize: 0,
      };
      map.set(info.key, g);
      groups.push(g);
    }
    g.videos.push(video);
    g.totalSize += video.size || video.file_size || 0;
  }

  return groups;
}

function resolveCinemaActivePlaylist(
  previewVideo: CinemaVideo | null,
  activeSelectedShow: WebSeriesDraft | null,
  webSeriesDrafts: WebSeriesDraft[],
  activeSelectedMovieCollection: MovieCollectionDraft | null,
  activeMovieCollections: MovieCollectionDraft[],
  filteredVideos: CinemaVideo[],
  videos: CinemaVideo[],
  continueWatching: ContinueWatchingItem[],
): CinemaVideo[] {
  if (!previewVideo) return [];
  const matchesPreview = (v: { chat_id: string | number; message_id: number }) =>
    String(v.chat_id) === String(previewVideo.chat_id) && v.message_id === previewVideo.message_id;

  if (activeSelectedShow) {
    const allShowEps = activeSelectedShow.seasons.flatMap((s) => s.episodes);
    if (allShowEps.some((e) => matchesPreview(e.video))) {
      return pickBestEpisodesPerNumber(allShowEps, previewVideo).map((e) => e.video);
    }
  }
  for (const draft of webSeriesDrafts) {
    const allDraftEps = draft.seasons.flatMap((s) => s.episodes);
    if (allDraftEps.some((e) => matchesPreview(e.video))) {
      return pickBestEpisodesPerNumber(allDraftEps, previewVideo).map((e) => e.video);
    }
  }
  if (activeSelectedMovieCollection && activeSelectedMovieCollection.movies.some((m) => matchesPreview(m.video))) {
    return activeSelectedMovieCollection.movies.map((m) => m.video);
  }
  for (const collection of activeMovieCollections) {
    if (collection.movies.some((m) => matchesPreview(m.video))) {
      return collection.movies.map((m) => m.video);
    }
  }
  if (filteredVideos.some(matchesPreview)) return filteredVideos;
  if (videos.some(matchesPreview)) return videos;
  if (continueWatching.some(matchesPreview)) {
    return continueWatching.map((cw) => ({
      chat_id: cw.chat_id,
      message_id: cw.message_id,
      filename: cw.filename,
      size: (cw as any).size || (cw as any).file_size || 0,
      playback_seconds: cw.playback_seconds || cw.last_position_seconds,
      duration: cw.duration_seconds,
    }));
  }
  return filteredVideos;
}

function getCinemaThumbUrl(video: CinemaVideo, scope: 'all' | 'chat'): string {
  if (video.thumb_url) return video.thumb_url;
  const encodedChat = encodeURIComponent(String(video.chat_id));
  if (scope === 'all') {
    return `/api/library/thumb/${encodedChat}/${video.message_id}`;
  }
  return `/stream/${encodedChat}/${video.message_id}/thumb`;
}

function renderAllChatsBadges(
  item: { chat_title?: string; source_count?: number },
  scope: 'all' | 'chat',
): React.ReactNode {
  if (scope !== 'all') return null;
  const hasChat = Boolean(item.chat_title);
  const hasMultipleSources = typeof item.source_count === 'number' && item.source_count > 1;
  if (!hasChat && !hasMultipleSources) return null;
  return (
    <div className="flex items-center gap-1 flex-wrap mt-1">
      {hasChat && (
        <span
          className="inline-flex items-center gap-1 px-1.5 py-0.5 rounded bg-muted/70 border border-border/60 text-[10px] text-muted-foreground max-w-[140px] truncate"
          title={item.chat_title}
        >
          <Hash className="w-2.5 h-2.5 text-primary shrink-0" />
          <span className="truncate">{item.chat_title}</span>
        </span>
      )}
      {hasMultipleSources && (
        <span
          className="inline-flex items-center gap-0.5 px-1.5 py-0.5 rounded bg-sky-500/15 border border-sky-500/30 text-[10px] font-semibold text-sky-600 dark:text-sky-400 shrink-0"
          title={`Available in ${item.source_count} chats`}
        >
          <Layers className="w-2.5 h-2.5 shrink-0" />
          <span>{item.source_count} sources</span>
        </span>
      )}
    </div>
  );
}

const CINEMA_STATE_STORAGE_KEY = 'tg_cinema_state';
const CINEMA_SCROLL_STORAGE_KEY = 'tg_cinema_scroll_state';

const VALID_CINEMA_FILTERS = ['all', 'movies', 'series'] as const;
const VALID_CINEMA_SORTS = ['newest', 'oldest', 'size', 'title'] as const;
const VALID_SERIES_SORTS: readonly SeriesSortOption[] = ['date-desc', 'date-asc', 'title-asc', 'episodes-desc'];
const VALID_EPISODE_SORTS: readonly EpisodeSortOption[] = ['date-desc', 'date-asc', 'episode-asc', 'episode-desc'];
const VALID_MOVIE_SORTS: readonly MovieSortOption[] = [
  'upload-year-desc',
  'upload-year-asc',
  'date-desc',
  'date-asc',
  'year-desc',
  'year-asc',
  'title-asc',
  'size-desc',
];

interface CinemaPersistedState {
  filter: 'all' | 'movies' | 'series';
  sortBy: 'newest' | 'oldest' | 'size' | 'title';
  seriesSortMode: SeriesSortOption;
  episodeSortMode: EpisodeSortOption;
  seriesViewStyle: 'split' | 'grouped';
  movieSortMode: MovieSortOption;
  movieCollectionType: 'franchise' | 'year';
}

interface CinemaScrollState {
  key: string;
  scrollTop: number;
  visibleCount: number;
}

function readCinemaPersistedState(): CinemaPersistedState {
  const raw = readJsonStorage<Partial<CinemaPersistedState>>(CINEMA_STATE_STORAGE_KEY, {});
  return {
    filter: VALID_CINEMA_FILTERS.includes(raw.filter as any) ? (raw.filter as CinemaPersistedState['filter']) : 'all',
    sortBy: VALID_CINEMA_SORTS.includes(raw.sortBy as any) ? (raw.sortBy as CinemaPersistedState['sortBy']) : 'newest',
    seriesSortMode: VALID_SERIES_SORTS.includes(raw.seriesSortMode as any)
      ? (raw.seriesSortMode as SeriesSortOption)
      : 'date-desc',
    episodeSortMode: VALID_EPISODE_SORTS.includes(raw.episodeSortMode as any)
      ? (raw.episodeSortMode as EpisodeSortOption)
      : 'episode-asc',
    seriesViewStyle: raw.seriesViewStyle === 'grouped' ? 'grouped' : 'split',
    movieSortMode: VALID_MOVIE_SORTS.includes(raw.movieSortMode as any)
      ? (raw.movieSortMode as MovieSortOption)
      : 'upload-year-desc',
    movieCollectionType: raw.movieCollectionType === 'franchise' ? 'franchise' : 'year',
  };
}

function readCinemaScrollState(): CinemaScrollState | null {
  const raw = readJsonStorage<Partial<CinemaScrollState> | null>(CINEMA_SCROLL_STORAGE_KEY, null, 'session');
  if (
    !raw ||
    typeof raw.key !== 'string' ||
    typeof raw.scrollTop !== 'number' ||
    !Number.isFinite(raw.scrollTop) ||
    raw.scrollTop <= 0
  ) {
    return null;
  }
  const visibleCount =
    typeof raw.visibleCount === 'number' && Number.isFinite(raw.visibleCount) && raw.visibleCount >= 60
      ? Math.floor(raw.visibleCount)
      : 60;
  return { key: raw.key, scrollTop: raw.scrollTop, visibleCount };
}

export const CinemaView: React.FC = () => {
  const { selectedChat, setSelectedChat, addToast, v3User } = useApp();
  const initialCinemaState = useMemo(() => readCinemaPersistedState(), []);
  const [videos, setVideos] = useState<CinemaVideo[]>([]);
  const [continueWatching, setContinueWatching] = useState<ContinueWatchingItem[]>([]);
  const [loading, setLoading] = useState(false);
  const [loadError, setLoadError] = useState<string | null>(null);
  const [search, setSearch] = useState('');
  const deferredSearch = useDeferredValue(search);
  const [filter, setFilter] = useState<'all' | 'movies' | 'series'>(initialCinemaState.filter);
  const [libraryMode, setLibraryMode] = useState<'old' | 'new'>(() => {
    const saved = readStorage('tg_cinema_library_mode', 'old');
    return saved === 'new' ? 'new' : 'old';
  });
  const [scope, setScope] = useState<'all' | 'chat'>(() => {
    const saved = readStorage('tg_cinema_scope', '');
    if (saved === 'all' || saved === 'chat') return saved;
    return 'all';
  });
  const isAllVideosTab = filter === 'all';
  const isExperimentalCategory = libraryMode === 'new' && (filter === 'movies' || filter === 'series');
  const effectiveScope: 'all' | 'chat' = isExperimentalCategory ? scope : 'chat';
  const [libraryStatus, setLibraryStatus] = useState<LibraryStatus | null>(null);
  const [triggeringScan, setTriggeringScan] = useState(false);
  const [syncToggling, setSyncToggling] = useState(false);
  const [syncError, setSyncError] = useState<string | null>(null);
  const lastSyncToastRef = useRef<{ key: string; at: number }>({ key: '', at: 0 });
  const [libraryShows, setLibraryShows] = useState<LibraryShowSummary[]>([]);
  const [selectedLibraryShowKey, setSelectedLibraryShowKey] = useState<string | null>(null);
  const [loadingShowEpisodes, setLoadingShowEpisodes] = useState(false);
  const [sortBy, setSortBy] = useState<'newest' | 'oldest' | 'size' | 'title'>(initialCinemaState.sortBy);
  const [viewMode, setViewMode] = useState<'large' | 'dense' | 'fit' | 'files'>(() => {
    const saved = readStorage('cinema_view_mode', 'dense');
    if (saved === 'files') return 'files';
    if (saved === 'large') return 'large';
    if (saved === 'fit') return 'fit';
    return 'dense';
  });
  const [isContinueWatchingOpen, setContinueWatchingOpen] = useState<boolean>(() => {
    const saved = readStorage('cinema_resume_dock_open', 'true');
    return saved !== 'false';
  });
  const [isChannelDockOpen, setChannelDockOpen] = useState<boolean>(() => {
    const saved = readStorage('cinema_channel_dock_open', 'true');
    return saved !== 'false';
  });

  const isDesktopLayout = useMediaQuery('(min-width: 1024px)');
  const isMobileDrawerActive = !isDesktopLayout && (isChannelDockOpen || isContinueWatchingOpen);

  useEffect(() => {
    if (!isDesktopLayout && isChannelDockOpen && isContinueWatchingOpen) {
      const timer = setTimeout(() => {
        setContinueWatchingOpen(false);
      }, 0);
      return () => clearTimeout(timer);
    }
  }, [isDesktopLayout, isChannelDockOpen, isContinueWatchingOpen]);

  const handleCloseChannelDock = useCallback(() => {
    setChannelDockOpen(false);
    writeStorage('cinema_channel_dock_open', 'false');
  }, []);

  const handleToggleChannelDock = useCallback(() => {
    setChannelDockOpen((prev) => {
      const next = !prev;
      if (next && !isDesktopLayout) {
        setContinueWatchingOpen(false);
      }
      writeStorage('cinema_channel_dock_open', String(next));
      return next;
    });
  }, [isDesktopLayout]);

  useEffect(() => {
    const onKeyDown = (e: KeyboardEvent) => {
      if ((e.ctrlKey || e.metaKey) && !e.shiftKey && !e.altKey && e.key.toLowerCase() === 'b') {
        const target = e.target as HTMLElement | null;
        if (
          target &&
          (target.tagName === 'INPUT' || target.tagName === 'TEXTAREA' || target.isContentEditable)
        ) {
          return;
        }
        e.preventDefault();
        handleToggleChannelDock();
      }
    };
    window.addEventListener('keydown', onKeyDown);
    return () => window.removeEventListener('keydown', onKeyDown);
  }, [handleToggleChannelDock]);

  const handleCloseContinueWatching = useCallback(() => {
    setContinueWatchingOpen(false);
    writeStorage('cinema_resume_dock_open', 'false');
  }, []);

  const handleToggleContinueWatching = useCallback(() => {
    setContinueWatchingOpen((prev) => {
      const next = !prev;
      if (next && !isDesktopLayout) {
        setChannelDockOpen(false);
      }
      writeStorage('cinema_resume_dock_open', String(next));
      return next;
    });
  }, [isDesktopLayout]);

  const [isChatPickerOpen, setChatPickerOpen] = useState(false);
  const [previewVideo, setPreviewVideo] = useState<CinemaVideo | null>(null);
  const [qrModalVideo, setQrModalVideo] = useState<CinemaVideo | null>(null);
  const [selectedIds, setSelectedIds] = useState<Set<number>>(new Set());
  const [isSelectionMode, setIsSelectionMode] = useState(false);
  const [launchingVlcId, setLaunchingVlcId] = useState<string | null>(null);
  const scrollRafRef = useRef<number | null>(null);
  const scrollSaveTimerRef = useRef<ReturnType<typeof setTimeout> | null>(null);
  const latestScrollMetaRef = useRef({
    key: '',
    visibleCount: 60,
    filteredLength: 0,
    isBottomAnchored: false,
  });
  const prevChatIdRef = useRef(selectedChat.id);
  const shouldAnchorBottomRef = useRef(false);
  const vlcTimerRef = useRef<ReturnType<typeof setTimeout> | null>(null);
  const loadSeqRef = useRef(0);
  const mountedRef = useRef(true);

  useEffect(() => {
    mountedRef.current = true;
    const scrollEl = catalogScrollRef.current;
    return () => {
      mountedRef.current = false;
      if (scrollRafRef.current !== null) {
        cancelAnimationFrame(scrollRafRef.current);
        scrollRafRef.current = null;
      }
      if (scrollSaveTimerRef.current) {
        clearTimeout(scrollSaveTimerRef.current);
        scrollSaveTimerRef.current = null;
        if (scrollEl && scrollEl.scrollTop > 0) {
          const { key, visibleCount: vc } = latestScrollMetaRef.current;
          if (key) {
            writeJsonStorage(
              CINEMA_SCROLL_STORAGE_KEY,
              { key, scrollTop: scrollEl.scrollTop, visibleCount: vc } satisfies CinemaScrollState,
              'session',
            );
          }
        }
      }
      if (vlcTimerRef.current) {
        clearTimeout(vlcTimerRef.current);
        vlcTimerRef.current = null;
      }
    };
  }, []);

  // Web Series Draft States
  const [seriesSortMode, setSeriesSortMode] = useState<SeriesSortOption>(initialCinemaState.seriesSortMode);
  const [episodeSortMode, setEpisodeSortMode] = useState<EpisodeSortOption>(initialCinemaState.episodeSortMode);
  const [activeSeasons, setActiveSeasons] = useState<Record<string, number>>({});
  const [expandedSeries, setExpandedSeries] = useState<Record<string, boolean>>({});
  const [seriesViewStyle, setSeriesViewStyle] = useState<'split' | 'grouped'>(initialCinemaState.seriesViewStyle);
  const [selectedShowId, setSelectedShowId] = useState<string>('');

  // Upcoming Series Watcher Modal State
  const [trackedRules, setTrackedRules] = useState<TrackedSeriesRule[]>([]);
  const [trackModalOpen, setTrackModalOpen] = useState(false);
  const [trackSaving, setTrackSaving] = useState(false);
  const [trackTitle, setTrackTitle] = useState('');
  const [trackAliases, setTrackAliases] = useState<string[]>([]);
  const [trackSeason, setTrackSeason] = useState(1);
  const [trackEpisode, setTrackEpisode] = useState(0);
  const [trackPrefQuality, setTrackPrefQuality] = useState(0);
  const [trackAutoNotify, setTrackAutoNotify] = useState(true);
  const [trackAutoSaveMe, setTrackAutoSaveMe] = useState(true);
  const [trackAutoDownload, setTrackAutoDownload] = useState(false);
  const [trackCurrentChatOnly, setTrackCurrentChatOnly] = useState(false);

  const loadTrackedRules = useCallback(async () => {
    try {
      const state = await api.getSeriesTrackerState(20);
      setTrackedRules(state.rules || []);
    } catch (err) {
      const ctx = toContextualError(err, 'Loading tracked series rules');
      if (ctx.status !== 401) {
        console.warn('Series tracker rules load notice:', ctx);
      }
    }
  }, []);

  useEffect(() => {
    const initTimer = setTimeout(() => {
      void loadTrackedRules();
    }, 0);
    const unsub = socketService.onSeriesTrackerUpdate(() => {
      void loadTrackedRules();
    });
    return () => {
      clearTimeout(initTimer);
      unsub();
    };
  }, [loadTrackedRules]);

  const normalizeShowMatchKey = useCallback((name: string) => {
    return (cleanSeriesTitle(name) || name).toLowerCase().replace(/[^a-z0-9]+/g, '');
  }, []);

  const isShowTracked = useCallback(
    (showTitle: string) => {
      const targetKey = normalizeShowMatchKey(showTitle);
      return trackedRules.some(
        (r) =>
          r.enabled &&
          (r.normalized_title === targetKey ||
            r.aliases.some((a) => normalizeShowMatchKey(a) === targetKey))
      );
    },
    [trackedRules, normalizeShowMatchKey]
  );

  const openTrackUpcomingModal = useCallback((show: WebSeriesDraft) => {
    const cleaned = cleanSeriesTitle(show.seriesTitle) || show.seriesTitle;
    const aliases = cleaned.toLowerCase() !== show.seriesTitle.toLowerCase() ? [show.seriesTitle] : [];

    let maxSeason = 1;
    let maxEp = 0;
    for (const season of show.seasons || []) {
      for (const ep of season.episodes || []) {
        let epMax = ep.episodeNumber || 1;
        // Handle multi-episode bundles like "S02 EP 77 80 COMBINED"
        const rangeMatch = (ep.video.filename || '').match(/\b(?:e|ep|episode)\s*\d{1,4}\s*(?:-|to|\s)\s*(\d{1,4})\b/i);
        if (rangeMatch) {
          const endCand = parseInt(rangeMatch[1], 10);
          if (endCand > epMax && endCand <= epMax + 30) {
            epMax = endCand;
          }
        }
        if (season.seasonNumber > maxSeason || (season.seasonNumber === maxSeason && epMax > maxEp)) {
          maxSeason = season.seasonNumber;
          maxEp = epMax;
        }
      }
    }

    setTrackTitle(cleaned);
    setTrackAliases(aliases);
    setTrackSeason(maxSeason);
    setTrackEpisode(maxEp);
    setTrackPrefQuality(0);
    setTrackAutoNotify(true);
    setTrackAutoSaveMe(true);
    setTrackAutoDownload(false);
    setTrackCurrentChatOnly(false);
    setTrackModalOpen(true);
  }, []);

  const handleSaveTrackModal = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!trackTitle.trim()) return;
    setTrackSaving(true);
    try {
      const sourceChannels = trackCurrentChatOnly && selectedChat?.id ? [String(selectedChat.id)] : [];
      const res = await api.upsertSeriesRule({
        title: trackTitle.trim(),
        aliases: trackAliases,
        last_season: Math.max(0, Number(trackSeason) || 0),
        last_episode: Math.max(0, Number(trackEpisode) || 0),
        preferred_quality: trackPrefQuality,
        auto_notify: trackAutoNotify,
        auto_save_me: trackAutoSaveMe,
        auto_download: trackAutoDownload,
        source_channels: sourceChannels,
        enabled: true,
        scan_now: true,
      });
      await loadTrackedRules();
      const matched = res.scan?.matched || 0;
      addToast({
        type: 'success',
        title: `Tracking "${res.rule.title}"`,
        message:
          matched > 0
            ? `Found ${matched} newer high-quality episode(s) now.`
            : `Watching Telegram for episodes after S${String(res.rule.last_season).padStart(2, '0')}E${String(res.rule.last_episode).padStart(2, '0')}.`,
      });
      setTrackModalOpen(false);
    } catch (err: any) {
      addToast({ type: 'error', title: 'Failed to Track Show', message: err.message });
    } finally {
      setTrackSaving(false);
    }
  };

  // Movie Draft States
  const [movieSortMode, setMovieSortMode] = useState<MovieSortOption>(initialCinemaState.movieSortMode);
  const [movieCollectionType, setMovieCollectionType] = useState<'franchise' | 'year'>(
    initialCinemaState.movieCollectionType,
  );
  const [selectedMovieCollectionId, setSelectedMovieCollectionId] = useState<string>('');

  const scrollStateKey = `${effectiveScope}|${selectedChat.id}|${filter}|${sortBy}`;
  const initialScrollRestore = useMemo(() => readCinemaScrollState(), []);
  const pendingScrollRestoreRef = useRef<CinemaScrollState | null>(initialScrollRestore);
  const [visibleCount, setVisibleCount] = useState<number>(() => {
    if (
      initialScrollRestore &&
      initialScrollRestore.key === `${effectiveScope}|${selectedChat.id}|${filter}|${sortBy}`
    ) {
      return initialScrollRestore.visibleCount;
    }
    return 60;
  });
  const catalogScrollRef = useRef<HTMLDivElement>(null);

  useEffect(() => {
    writeJsonStorage(CINEMA_STATE_STORAGE_KEY, {
      filter,
      sortBy,
      seriesSortMode,
      episodeSortMode,
      seriesViewStyle,
      movieSortMode,
      movieCollectionType,
    } satisfies CinemaPersistedState);
  }, [filter, sortBy, seriesSortMode, episodeSortMode, seriesViewStyle, movieSortMode, movieCollectionType]);
  const [gridContainerEl, setGridContainerEl] = useState<HTMLDivElement | null>(null);
  const [gridContainerWidth, setGridContainerWidth] = useState<number>(0);

  useLayoutEffect(() => {
    if (!gridContainerEl) return;
    const measure = () => {
      const nextWidth = gridContainerEl.clientWidth;
      if (nextWidth > 0) {
        setGridContainerWidth((prev) => (prev === nextWidth ? prev : nextWidth));
      }
    };
    measure();
    const ro = new ResizeObserver(measure);
    ro.observe(gridContainerEl);
    return () => ro.disconnect();
  }, [gridContainerEl]);

  const gridCols = useMemo(
    () => computeCinemaGridCols(gridContainerWidth, viewMode).cols,
    [gridContainerWidth, viewMode],
  );

  // Centered Draggable Filter Navigation State
  const navDragRef = useRef<HTMLDivElement>(null);
  const [isNavDragging, setIsNavDragging] = useState(false);
  const navDragState = useRef({
    isDown: false,
    startX: 0,
    scrollLeft: 0,
    hasMoved: false,
  });

  const handleSetViewMode = (mode: 'large' | 'dense' | 'fit' | 'files') => {
    setViewMode(mode);
    writeStorage('cinema_view_mode', mode);
  };

  const uniformGridClass =
    viewMode === 'fit'
      ? 'cinema-cross-date-grid cinema-cross-date-grid-fit'
      : viewMode === 'large'
        ? 'cinema-cross-date-grid cinema-cross-date-grid-large'
        : 'cinema-cross-date-grid cinema-cross-date-grid-dense';

  const handleSetLibraryMode = useCallback((nextMode: 'old' | 'new') => {
    setLibraryMode(nextMode);
    writeStorage('tg_cinema_library_mode', nextMode);
  }, []);

  const handleSetScope = useCallback((nextScope: 'all' | 'chat') => {
    setScope(nextScope);
    writeStorage('tg_cinema_scope', nextScope);
  }, []);

  const handleSetFilter = useCallback((nextFilter: 'all' | 'movies' | 'series') => {
    setFilter(nextFilter);
    if (libraryMode === 'new' && (nextFilter === 'movies' || nextFilter === 'series') && !readStorage('tg_cinema_scope', '')) {
      setScope('all');
    }
  }, [libraryMode]);

  const notifySyncError = useCallback((key: string, title: string, message: string) => {
    const now = Date.now();
    if (lastSyncToastRef.current.key === key && now - lastSyncToastRef.current.at < 10000) {
      return;
    }
    lastSyncToastRef.current = { key, at: now };
    addToast({ type: 'error', title, message });
  }, [addToast]);

  const refreshLibraryStatus = useCallback(async () => {
    try {
      const st = await api.getLibraryStatus();
      if (mountedRef.current) {
        setLibraryStatus(st);
        setSyncError(null);
      }
    } catch (err) {
      console.debug('Library status unavailable:', err);
    }
  }, []);

  const handleTriggerLibraryScan = useCallback(async () => {
    setTriggeringScan(true);
    setSyncError(null);
    try {
      await api.triggerLibraryScan(true);
      await refreshLibraryStatus();
    } catch (err: any) {
      const msg = err?.message || 'Unable to start library scan.';
      if (mountedRef.current) {
        setSyncError(msg);
      }
      notifySyncError(`scan:${msg}`, 'Scan failed', msg);
    } finally {
      if (mountedRef.current) {
        setTriggeringScan(false);
      }
    }
  }, [notifySyncError, refreshLibraryStatus]);

  const handleManualPauseSync = useCallback(async () => {
    setSyncToggling(true);
    setSyncError(null);
    try {
      const res = await api.pauseLibrarySync();
      if (mountedRef.current) {
        setLibraryStatus((prev) => ({
          ...prev,
          paused: res.paused,
          scanning: res.scanning ?? prev?.scanning,
          status: res.paused ? 'paused' : prev?.status,
        }));
      }
    } catch (err: any) {
      const msg = err?.message || 'Unable to pause background sync.';
      if (mountedRef.current) setSyncError(msg);
      notifySyncError(`pause:${msg}`, 'Pause failed', msg);
    } finally {
      if (mountedRef.current) setSyncToggling(false);
    }
  }, [notifySyncError]);

  const handleManualResumeSync = useCallback(async () => {
    setSyncToggling(true);
    setSyncError(null);
    try {
      const res = await api.resumeLibrarySync();
      if (mountedRef.current) {
        setLibraryStatus((prev) => ({
          ...prev,
          paused: res.paused,
          scanning: res.scanning ?? prev?.scanning,
          status: !res.paused && prev?.status === 'paused'
            ? (res.scanning ? 'scanning' : 'idle')
            : prev?.status,
        }));
      }
      await refreshLibraryStatus();
    } catch (err: any) {
      const msg = err?.message || 'Unable to resume background sync.';
      if (mountedRef.current) setSyncError(msg);
      notifySyncError(`resume:${msg}`, 'Resume failed', msg);
    } finally {
      if (mountedRef.current) setSyncToggling(false);
    }
  }, [notifySyncError, refreshLibraryStatus]);

  const loadVideos = useCallback(async (forceRefresh = false) => {
    const seq = ++loadSeqRef.current;
    setLoading(true);
    setLoadError(null);
    try {
      if (effectiveScope === 'all') {
        if (filter === 'series') {
          const showsRes = await api.getLibraryShows({
            scope: 'all',
            q: deferredSearch || undefined,
            sort: sortBy,
          });
          if (!mountedRef.current || seq !== loadSeqRef.current) return;
          const shows = showsRes.shows || [];
          setLibraryShows(shows);
          if (shows.length > 0) {
            const targetKey =
              selectedLibraryShowKey && shows.some((s) => s.show_key === selectedLibraryShowKey)
                ? selectedLibraryShowKey
                : shows[0].show_key;
            setSelectedLibraryShowKey(targetKey);
            const epsRes = await api.getLibraryShowEpisodes(targetKey, { scope: 'all' });
            if (!mountedRef.current || seq !== loadSeqRef.current) return;
            setVideos(epsRes.videos || []);
          } else {
            const fallbackRes = await api.getLibrary({
              scope: 'all',
              category: 'series',
              q: deferredSearch || undefined,
              sort: sortBy,
            });
            if (!mountedRef.current || seq !== loadSeqRef.current) return;
            setVideos(fallbackRes.videos || []);
          }
        } else {
          setLibraryShows([]);
          const res = await api.getLibrary({
            scope: 'all',
            category: filter === 'movies' ? 'movies' : 'all',
            q: deferredSearch || undefined,
            sort: sortBy,
            limit: 500,
          });
          if (!mountedRef.current || seq !== loadSeqRef.current) return;
          setVideos(res.videos || []);
        }
        if (forceRefresh) {
          void refreshLibraryStatus();
        }
      } else {
        setLibraryShows([]);
        const res = await api.getCinemaVideos(selectedChat.id, forceRefresh);
        if (!mountedRef.current || seq !== loadSeqRef.current) return;
        setVideos(res.videos || []);
      }
      const pendingRestore = pendingScrollRestoreRef.current;
      if (!pendingRestore || pendingRestore.key !== scrollStateKey) {
        scrollRightSideToTop(false);
      }
    } catch (err: any) {
      if (!mountedRef.current || seq !== loadSeqRef.current) return;
      setLoadError(err?.message || 'Failed to load channel video archive.');
    } finally {
      if (mountedRef.current && seq === loadSeqRef.current) {
        setLoading(false);
      }
    }
  }, [effectiveScope, filter, deferredSearch, sortBy, selectedChat.id, selectedLibraryShowKey, refreshLibraryStatus, scrollStateKey]);

  const handleSelectLibraryShow = useCallback(async (showKey: string) => {
    setSelectedLibraryShowKey(showKey);
    setLoadingShowEpisodes(true);
    try {
      const epsRes = await api.getLibraryShowEpisodes(showKey, { scope: 'all' });
      if (mountedRef.current) {
        setVideos(epsRes.videos || []);
      }
    } catch (err: any) {
      if (mountedRef.current) {
        addToast({ type: 'error', title: 'Failed to load show episodes', message: err?.message || 'Unable to fetch episodes.' });
      }
    } finally {
      if (mountedRef.current) {
        setLoadingShowEpisodes(false);
      }
    }
  }, [addToast]);


  const loadContinueWatching = async () => {
    try {
      const items = await api.getContinueWatching();
      setContinueWatching(items || []);
    } catch (e) {
      console.debug('Failed to load continue watching:', e);
    }
  };

  const visibleResetKey = `${effectiveScope}|${selectedChat.id}|${filter}|${search}|${sortBy}`;
  const [prevVisibleResetKey, setPrevVisibleResetKey] = useState(visibleResetKey);
  if (prevVisibleResetKey !== visibleResetKey) {
    setPrevVisibleResetKey(visibleResetKey);
    setVisibleCount(60);
  }
  useEffect(() => {
    pendingScrollRestoreRef.current = null;
  }, [visibleResetKey]);

  useEffect(() => {
    if (prevChatIdRef.current !== selectedChat.id) {
      prevChatIdRef.current = selectedChat.id;
      if (filter === 'all') {
        shouldAnchorBottomRef.current = true;
      }
    }
  }, [selectedChat.id, filter]);

  useEffect(() => {
    const pending = pendingScrollRestoreRef.current;
    if (!pending || pending.key !== scrollStateKey || loading || videos.length === 0) {
      return;
    }
    const rafId = window.requestAnimationFrame(() => {
      const el = catalogScrollRef.current;
      if (el) {
        el.scrollTop = pending.scrollTop;
      }
      pendingScrollRestoreRef.current = null;
    });
    return () => window.cancelAnimationFrame(rafId);
  }, [scrollStateKey, loading, videos.length]);

  useEffect(() => {
    let cancelled = false;
    if (isAllVideosTab) {
      void api.pauseLibrarySync().then((res) => {
        if (cancelled || !mountedRef.current) return;
        setLibraryStatus((prev) => ({
          ...prev,
          paused: res.paused,
          scanning: res.scanning ?? prev?.scanning,
          status: res.paused ? 'paused' : prev?.status,
        }));
      }).catch((err) => {
        console.debug('Failed to pause library sync:', err);
      });
    } else {
      void api.resumeLibrarySync().then((res) => {
        if (cancelled || !mountedRef.current) return;
        setLibraryStatus((prev) => ({
          ...prev,
          paused: res.paused,
          scanning: res.scanning ?? prev?.scanning,
          status: !res.paused && prev?.status === 'paused'
            ? (res.scanning ? 'scanning' : 'idle')
            : prev?.status,
        }));
        void refreshLibraryStatus();
      }).catch((err) => {
        console.debug('Failed to resume library sync:', err);
      });
    }
    return () => {
      cancelled = true;
    };
  }, [isAllVideosTab, refreshLibraryStatus]);

  useEffect(() => {
    if (isAllVideosTab || !isExperimentalCategory || effectiveScope !== 'all') return;
    if (!libraryStatus?.scanning || libraryStatus?.paused) return;
    const pollId = window.setInterval(() => {
      void refreshLibraryStatus();
    }, 4000);
    return () => window.clearInterval(pollId);
  }, [isAllVideosTab, isExperimentalCategory, effectiveScope, libraryStatus?.scanning, libraryStatus?.paused, refreshLibraryStatus]);

  useEffect(() => {
    const initTimer = setTimeout(() => {
      void loadVideos(false);
      void loadContinueWatching();
      if (!isAllVideosTab && isExperimentalCategory && effectiveScope === 'all') {
        void api.getLibraryStatus().then((st) => {
          if (!mountedRef.current) return;
          setLibraryStatus(st);
          const done = st.chats_complete ?? st.chats_done ?? st.chats_scanned ?? 0;
          if (!st.scanning && !st.paused && done === 0) {
            void api.triggerLibraryScan(false).then(() => refreshLibraryStatus()).catch(() => { });
          }
        }).catch(() => { });
      }
      setSelectedIds(new Set());
      const pendingRestore = pendingScrollRestoreRef.current;
      if ((!pendingRestore || pendingRestore.key !== scrollStateKey) && !shouldAnchorBottomRef.current) {
        scrollRightSideToTop(true);
      }
    }, 0);

    const isChatMatching = (
      updateData: any,
      curId: string | number,
      curCanon?: string | null,
      curAliases?: string[] | null,
      curType?: string
    ) => {
      if (!updateData || !curId) return false;
      const targetStr = String(curCanon || curId).trim().toLowerCase();
      const targetRaw = String(curId).trim().toLowerCase();
      const targetAliases = new Set<string>([
        targetStr,
        targetRaw,
        ...(Array.isArray(curAliases) ? curAliases.map((x: string) => String(x).trim().toLowerCase()) : []),
      ]);
      if (curType === 'saved_messages') targetAliases.add('me');

      const candidateIds: string[] = [
        updateData.canonical_peer_id,
        updateData.chat_id,
        updateData.canonical_chat_id,
        ...(Array.isArray(updateData.chat_ids) ? updateData.chat_ids : []),
      ]
        .filter(Boolean)
        .map((x: unknown) => String(x).trim().toLowerCase());

      return candidateIds.some((cid) => targetAliases.has(cid));
    };

    const unsubCinema = socketService.onCinemaUpdate((data) => {
      if (effectiveScope === 'all') {
        void loadVideos(false);
        return;
      }
      if (
        data &&
        isChatMatching(
          data,
          selectedChat.id,
          selectedChat.canonical_peer_id,
          selectedChat.aliases,
          selectedChat.type
        ) &&
        Array.isArray(data.videos)
      ) {
        setVideos(data.videos);
      }
    });

    const unsubMediaIndex = socketService.onMediaIndexProgress((evt) => {
      setLibraryStatus((prev) => ({
        ...prev,
        ...evt,
      }));
      if (!isAllVideosTab && !evt.paused && effectiveScope === 'all' && (evt.status === 'complete' || evt.status === 'idle') && !evt.scanning) {
        void loadVideos(false);
      }
    });

    const unsubRecovery = socketService.onSyncRecovery(() => {
      if (isAllVideosTab) return;
      void loadVideos(false);
    });

    const unsubResume = socketService.onContinueWatchingUpdate(() => {
      void loadContinueWatching();
    });

    return () => {
      clearTimeout(initTimer);
      unsubCinema();
      unsubMediaIndex();
      unsubRecovery();
      unsubResume();
    };
  }, [scope, effectiveScope, isAllVideosTab, isExperimentalCategory, scrollStateKey, selectedChat.id, selectedChat.canonical_peer_id, selectedChat.aliases, selectedChat.type, loadVideos, refreshLibraryStatus]);

  const exportVideosAsM3u = async (
    targetVideos: CinemaVideo[],
    downloadFilename: string,
    toastTitle: string,
  ) => {
    if (!targetVideos.length) return;
    try {
      addToast({
        type: 'info',
        title: 'Preparing VLC playlist',
        message: `Creating short-lived, media-scoped stream links for ${targetVideos.length} item(s)...`,
      });
      const playbackInfo = await Promise.all(
        targetVideos.map((video) => api.getMobilePlaybackInfo(video.chat_id, video.message_id, video.filename)),
      );
      const lines = ['#EXTM3U'];
      const cachingVal = Number(readStorage('tg_network_caching', '1500') || 1500);
      const audioLang = readStorage('tg_audio_lang', 'tam,eng,hin,tel,mal,kan,all');
      const subLang = readStorage('tg_sub_lang', 'eng,tam,hin,all');

      targetVideos.forEach((video, index) => {
        const info = playbackInfo[index];
        const rawUrl = info.lan_ip && info.lan_ip !== '127.0.0.1' ? info.lan_stream_url : info.stream_url;
        const streamUrl = rawUrl ? rawUrl.replace(/[\r\n]/g, '') : '';
        if (!streamUrl) return;
        const safeTitle = cleanFileName(video.filename).replace(/[\r\n]/g, ' ');
        lines.push(`#EXTINF:-1,${safeTitle}`);
        lines.push(`#EXTVLCOPT:network-caching=${cachingVal}`);
        lines.push(`#EXTVLCOPT:file-caching=${cachingVal}`);
        lines.push('#EXTVLCOPT:no-spdif');
        lines.push('#EXTVLCOPT:input-fast-seek');
        lines.push('#EXTVLCOPT:avcodec-hw=any');
        lines.push(`#EXTVLCOPT:sub-language=${subLang}`);
        lines.push(`#EXTVLCOPT:audio-language=${audioLang}`);
        lines.push(streamUrl);
      });

      const blob = new Blob([lines.join('\n')], { type: 'audio/x-mpegurl' });
      const url = URL.createObjectURL(blob);
      const a = document.createElement('a');
      a.href = url;
      a.download = downloadFilename;
      document.body.appendChild(a);
      a.click();
      a.remove();
      URL.revokeObjectURL(url);

      const expiresSec = playbackInfo.find((p) => typeof p?.playback_token_expires_in_seconds === 'number')
        ?.playback_token_expires_in_seconds;
      const expiryLabel = expiresSec
        ? `${Math.max(1, Math.round(expiresSec / 3600))} hour(s)`
        : 'four hours';
      addToast({
        type: 'success',
        title: toastTitle,
        message: `Exported ${targetVideos.length} media-scoped links (${downloadFilename}). Links expire after ${expiryLabel}.`,
      });
    } catch (error) {
      addToast({
        type: 'error',
        title: 'Playlist export failed',
        message: error instanceof Error ? error.message : 'Could not prepare VLC stream links.',
      });
    }
  };

  const handleExportPlaylist = async () => {
    if (selectedIds.size === 0) return;
    const selectedVideos = filteredVideos.filter((v) => selectedIds.has(v.message_id));
    await exportVideosAsM3u(
      selectedVideos,
      `${selectedChat.name || 'Playlist'}.m3u`,
      'Playlist Exported',
    );
  };

  const toggleSelectVideo = useCallback((messageId: number) => {
    setSelectedIds((prev) => {
      const next = new Set(prev);
      if (next.has(messageId)) next.delete(messageId);
      else next.add(messageId);
      return next;
    });
  }, []);

  const handleCardSelectCapture = useCallback(
    (messageId: number) =>
      isSelectionMode
        ? (e: React.MouseEvent) => {
          e.preventDefault();
          e.stopPropagation();
          toggleSelectVideo(messageId);
        }
        : undefined,
    [isSelectionMode, toggleSelectVideo],
  );

  const handleSelectAll = () => {
    const allIds = filteredVideos.map((v) => v.message_id);
    const allSelected = allIds.length > 0 && allIds.every((id) => selectedIds.has(id));

    setSelectedIds((prev) => {
      const next = new Set(prev);
      if (allSelected) {
        allIds.forEach((id) => next.delete(id));
      } else {
        allIds.forEach((id) => next.add(id));
      }
      return next;
    });
  };

  const handleToggleSelectDateGroup = (groupVideos: CinemaVideo[]) => {
    const groupIds = groupVideos.map((v) => v.message_id);
    const allGroupSelected = groupIds.length > 0 && groupIds.every((id) => selectedIds.has(id));

    setSelectedIds((prev) => {
      const next = new Set(prev);
      if (allGroupSelected) {
        groupIds.forEach((id) => next.delete(id));
      } else {
        groupIds.forEach((id) => next.add(id));
      }
      return next;
    });
  };


  const handleCopyStreamLink = async (video: CinemaVideo) => {
    const url = await api.buildMediaAccessUrl(
      'stream',
      video.chat_id,
      video.message_id,
      video.filename,
      Boolean(v3User),
      'stream',
    );
    const ok = await safeCopyToClipboard(url);
    addToast({
      type: ok ? 'success' : 'error',
      title: ok ? 'Stream URL Copied' : 'Copy Failed',
      message: ok ? 'Direct media stream URL copied to clipboard.' : 'Could not access clipboard.',
    });
  };

  const handlePlayInVlc = useCallback(async (video: CinemaVideo) => {
    const key = `${video.chat_id}_${video.message_id}`;
    if (launchingVlcId === key) return;
    setLaunchingVlcId(key);

    const scheduleClearVlc = () => {
      if (vlcTimerRef.current) clearTimeout(vlcTimerRef.current);
      vlcTimerRef.current = setTimeout(() => {
        vlcTimerRef.current = null;
        if (mountedRef.current) setLaunchingVlcId(null);
      }, 2500);
    };

    const isMobile = /Android|iPhone|iPad|iPod/i.test(navigator.userAgent);
    const isRemote = window.location.hostname !== 'localhost' && window.location.hostname !== '127.0.0.1';

    if (isMobile || isRemote) {
      const fullStreamUrl = await api.buildMediaAccessUrl(
        'stream',
        video.chat_id,
        video.message_id,
        video.filename,
        Boolean(v3User),
        'stream',
      );
      await safeCopyToClipboard(fullStreamUrl);
      window.location.href = `vlc://${fullStreamUrl}`;
      addToast({
        type: 'success',
        title: 'Opening in VLC...',
        message: 'Dispatched to VLC App. Direct stream URL copied to clipboard!',
      });
      scheduleClearVlc();
      return;
    }

    addToast({
      type: 'info',
      title: 'Opening in VLC...',
      message: `Preparing streaming session for "${cleanFileName(video.filename)}"`,
    });
    try {
      if (previewVideo) {
        setPreviewVideo(null);
      }
      const result = await api.launchVlc(video.chat_id, video.message_id, video.filename);
      addToast({ type: 'success', title: 'VLC launched', message: result.message || `Playing ${cleanFileName(video.filename)} in VLC.` });
    } catch (error: any) {
      if (error?.message?.includes('local machine') || error?.message?.includes('403')) {
        const fullStreamUrl = await api.buildMediaAccessUrl(
          'stream',
          video.chat_id,
          video.message_id,
          video.filename,
          Boolean(v3User),
          'stream',
        );
        await safeCopyToClipboard(fullStreamUrl);
        window.location.href = `vlc://${fullStreamUrl}`;
        addToast({
          type: 'success',
          title: 'Opening in VLC...',
          message: 'Dispatched to VLC App. Direct stream URL copied to clipboard!',
        });
      } else {
        addToast({
          type: 'error',
          title: 'Could not launch VLC',
          message: error instanceof Error ? error.message : 'Check that VLC is installed on the TPot.G desktop.',
        });
      }
    } finally {
      scheduleClearVlc();
    }
  }, [addToast, launchingVlcId, previewVideo, v3User]);

  const handleTriggerFdm = async (video: CinemaVideo) => {
    try {
      const res = await api.triggerFdm(video.chat_id, video.message_id, video.filename);
      if (res && res.success) {
        addToast({
          type: 'success',
          title: 'Dispatched to FDM',
          message: `Sent "${cleanFileName(video.filename)}" to Free Download Manager!`,
        });
      } else {
        const fullUrl = await api.buildMediaAccessUrl(
          'dl',
          video.chat_id,
          video.message_id,
          video.filename,
          Boolean(v3User),
          'download',
        );
        await safeCopyToClipboard(fullUrl);
        addToast({
          type: 'warning',
          title: 'FDM Auto-Launch Unavailable',
          message: 'Direct media download link copied to clipboard for FDM import.',
        });
      }
    } catch {
      const fullUrl = await api.buildMediaAccessUrl(
        'dl',
        video.chat_id,
        video.message_id,
        video.filename,
        Boolean(v3User),
        'download',
      );
      await safeCopyToClipboard(fullUrl);
      addToast({
        type: 'warning',
        title: 'FDM Auto-Launch Unavailable',
        message: 'Direct media download link copied to clipboard.',
      });
    }
  };

  const handleDirectDownload = async (e: React.MouseEvent, video: CinemaVideo) => {
    e.preventDefault();
    e.stopPropagation();
    const url = await api.buildMediaAccessUrl(
      'dl',
      video.chat_id,
      video.message_id,
      video.filename,
      Boolean(v3User),
      'download',
    );
    const a = document.createElement('a');
    a.href = url;
    a.download = video.filename;
    document.body.appendChild(a);
    a.click();
    a.remove();
  };

  const handleBatchFdm = async () => {
    const selectedVideos = filteredVideos.filter((v) => selectedIds.has(v.message_id));
    if (selectedVideos.length === 0) return;
    let dispatched = 0;
    let failed = 0;
    let lastErrMsg = '';
    for (const v of selectedVideos) {
      try {
        await api.triggerFdm(v.chat_id, v.message_id, v.filename);
        dispatched++;
      } catch (err) {
        failed++;
        lastErrMsg = toContextualError(err, `Dispatching ${v.filename} to FDM`).message;
      }
    }
    if (failed > 0) {
      addToast({
        type: dispatched > 0 ? 'warning' : 'error',
        title: dispatched > 0 ? 'Partial FDM Dispatch' : 'FDM Dispatch Failed',
        message:
          dispatched > 0
            ? `Dispatched ${dispatched} of ${selectedVideos.length} streams; ${failed} failed (${lastErrMsg}).`
            : `Could not dispatch streams to FDM: ${lastErrMsg}`,
      });
    } else if (dispatched > 0) {
      addToast({
        type: 'success',
        title: 'Batch FDM Dispatch',
        message: `Dispatched ${dispatched} of ${selectedVideos.length} streams to Free Download Manager.`,
      });
    } else {
      addToast({
        type: 'warning',
        title: 'Batch FDM Notice',
        message: 'Could not trigger local FDM automatically. Consider exporting .M3U playlist.',
      });
    }
  };

  const handleRemoveContinueWatching = async (item: ContinueWatchingItem) => {
    try {
      await api.removeContinueWatching(item.chat_id, item.message_id);
      setContinueWatching((prev) =>
        prev.filter((c) => !(String(c.chat_id) === String(item.chat_id) && c.message_id === item.message_id))
      );
    } catch (err) {
      const ctx = toContextualError(err, 'Removing Continue Watching item');
      addToast({
        type: 'error',
        title: ctx.title,
        message: ctx.message,
      });
    }
  };

  // Web Series Season Binge Action
  const handleBingeSeason = async (showTitle: string, season: WebSeriesSeason) => {
    if (!season.episodes.length) return;
    const isMobile = /Android|iPhone|iPad|iPod/i.test(navigator.userAgent);
    const isRemote = window.location.hostname !== 'localhost' && window.location.hostname !== '127.0.0.1';
    if (isMobile || isRemote) {
      return handleDownloadSeasonM3u(showTitle, season);
    }
    try {
      const bestEpisodes = pickBestEpisodesPerNumber(season.episodes);
      addToast({
        type: 'info',
        title: `Launching ${showTitle}`,
        message: `Queuing ${bestEpisodes.length} episodes of ${season.seasonLabel} in VLC...`,
      });
      const videoItems = bestEpisodes.map((e) => e.video);
      const res = await api.launchVlcBatch(videoItems, `${showTitle} - ${season.seasonLabel}`);
      if (res.success) {
        addToast({
          type: 'success',
          title: 'VLC Season Binge Started',
          message: res.message || `Playing ${bestEpisodes.length} episodes in VLC Player!`,
        });
      }
    } catch (err: any) {
      addToast({
        type: 'error',
        title: 'Playback Error',
        message: err.message || 'Check that desktop VLC is running on TPot.G.',
      });
    }
  };

  // Web Series Season M3U Export Action
  const handleDownloadSeasonM3u = async (showTitle: string, season: WebSeriesSeason) => {
    if (!season.episodes.length) return;
    const bestEpisodes = pickBestEpisodesPerNumber(season.episodes);
    await exportVideosAsM3u(
      bestEpisodes.map((e) => e.video),
      `${showTitle}_${season.seasonLabel}.m3u`,
      'Season Playlist Downloaded',
    );
  };

  // Toggle selection of all episodes in a season
  const handleSelectSeason = (season: WebSeriesSeason) => {
    const epIds = season.episodes.map((e) => e.video.message_id);
    const allSelected = epIds.length > 0 && epIds.every((id) => selectedIds.has(id));
    setSelectedIds((prev) => {
      const next = new Set(prev);
      if (allSelected) {
        epIds.forEach((id) => next.delete(id));
      } else {
        epIds.forEach((id) => next.add(id));
      }
      return next;
    });
  };

  const toggleExpandSeries = (showId: string) => {
    setExpandedSeries((prev) => ({
      ...prev,
      [showId]: prev[showId] === undefined ? false : !prev[showId],
    }));
  };

  // Movie Collection Binge Action
  const handleBingeMovieCollection = async (collection: MovieCollectionDraft) => {
    if (!collection.movies.length) return;
    const isMobile = /Android|iPhone|iPad|iPod/i.test(navigator.userAgent);
    const isRemote = window.location.hostname !== 'localhost' && window.location.hostname !== '127.0.0.1';
    if (isMobile || isRemote) {
      return handleDownloadMovieCollectionM3u(collection);
    }
    try {
      addToast({
        type: 'info',
        title: `Launching ${collection.collectionTitle}`,
        message: `Queuing ${collection.movies.length} movies in VLC...`,
      });
      const videoItems = collection.movies.map((m) => m.video);
      const res = await api.launchVlcBatch(videoItems, collection.collectionTitle);
      if (res.success) {
        addToast({
          type: 'success',
          title: 'VLC Movie Binge Started',
          message: res.message || `Playing ${collection.movies.length} movies in VLC Player!`,
        });
      }
    } catch (err: any) {
      addToast({
        type: 'error',
        title: 'Playback Error',
        message: err.message || 'Check that desktop VLC is running on TPot.G.',
      });
    }
  };

  // Movie Collection M3U Export Action
  const handleDownloadMovieCollectionM3u = async (collection: MovieCollectionDraft) => {
    if (!collection.movies.length) return;
    await exportVideosAsM3u(
      collection.movies.map((m) => m.video),
      `${collection.collectionTitle.replace(/\s+/g, '_')}.m3u`,
      'Movie Playlist Downloaded',
    );
  };

  // Toggle selection of all movies in a collection
  const handleSelectMovieCollection = (collection: MovieCollectionDraft) => {
    const movieIds = collection.movies.map((m) => m.video.message_id);
    const allSelected = movieIds.length > 0 && movieIds.every((id) => selectedIds.has(id));
    setSelectedIds((prev) => {
      const next = new Set(prev);
      if (allSelected) {
        movieIds.forEach((id) => next.delete(id));
      } else {
        movieIds.forEach((id) => next.add(id));
      }
      return next;
    });
  };

  // Draggable Filter Navigation Mouse Handlers
  const handleNavMouseDown = (e: React.MouseEvent<HTMLDivElement>) => {
    const el = navDragRef.current;
    if (!el) return;
    navDragState.current = {
      isDown: true,
      startX: e.pageX - el.offsetLeft,
      scrollLeft: el.scrollLeft,
      hasMoved: false,
    };
    setIsNavDragging(true);
  };

  const handleNavMouseMove = (e: React.MouseEvent<HTMLDivElement>) => {
    const state = navDragState.current;
    if (!state.isDown || !navDragRef.current) return;
    const x = e.pageX - navDragRef.current.offsetLeft;
    const walk = (x - state.startX) * 1.5;
    if (Math.abs(walk) > 4) {
      state.hasMoved = true;
    }
    navDragRef.current.scrollLeft = state.scrollLeft - walk;
  };

  const handleNavMouseUp = () => {
    navDragState.current.isDown = false;
    setIsNavDragging(false);
  };

  const handleNavMouseLeave = () => {
    navDragState.current.isDown = false;
    setIsNavDragging(false);
  };

  const scopeChatTitle = effectiveScope === 'all' ? undefined : selectedChat?.name;

  // Automatic Movies Drafting & Grouping by Franchise or Release Year
  const {
    franchises: movieFranchises,
    yearCollections: movieYearCollections,
    movieTitleGroups,
  } = useMemo(() => {
    return draftMoviesByFranchiseAndYear(videos, {
      sortBy: movieSortMode,
      filterQuery: deferredSearch,
      chatTitle: scopeChatTitle,
    });
  }, [videos, movieSortMode, deferredSearch, scopeChatTitle]);

  const activeMovieCollections = useMemo(() => {
    if (movieCollectionType === 'year') return movieYearCollections;
    return movieFranchises;
  }, [movieFranchises, movieYearCollections, movieCollectionType]);

  const activeSelectedMovieCollection = useMemo(() => {
    if (!activeMovieCollections.length) return null;
    return activeMovieCollections.find((c) => c.id === selectedMovieCollectionId) || activeMovieCollections[0];
  }, [activeMovieCollections, selectedMovieCollectionId]);

  // Automatic Web Series Drafting & Grouping by Season
  const { drafts: webSeriesDrafts } = useMemo(() => {
    return draftWebSeriesBySeason(videos, {
      seriesSortBy: seriesSortMode,
      episodeSortBy: episodeSortMode,
      filterQuery: deferredSearch,
    });
  }, [videos, seriesSortMode, episodeSortMode, deferredSearch]);

  const activeSelectedShow = useMemo(() => {
    if (!webSeriesDrafts.length) return null;
    return webSeriesDrafts.find((d) => d.id === selectedShowId) || webSeriesDrafts[0];
  }, [webSeriesDrafts, selectedShowId]);

  const selectedChatName = effectiveScope === 'all' ? undefined : selectedChat?.name;
  const filteredVideos = useMemo(
    () =>
      filterAndSortCinemaVideos(
        videos,
        deferredSearch,
        filter,
        sortBy,
        selectedChatName,
      ),
    [videos, deferredSearch, filter, sortBy, selectedChatName],
  );

  // Infinite timeline grouping differentiated by date with break lines
  const dateGroups = useMemo(
    () => groupCinemaVideosByDate(filteredVideos),
    [filteredVideos],
  );

  const visibleDateGroups = useMemo(() => {
    let remaining = visibleCount;
    const result: typeof dateGroups = [];
    for (const group of dateGroups) {
      if (remaining <= 0) break;
      if (group.videos.length <= remaining) {
        result.push(group);
        remaining -= group.videos.length;
      } else {
        result.push({
          ...group,
          videos: group.videos.slice(0, remaining),
        });
        remaining = 0;
      }
    }
    return result;
  }, [dateGroups, visibleCount]);

  const visibleMediaInfoMap = useMemo(() => {
    const map = new Map<string, ReturnType<typeof parseMediaInfo>>();
    for (const group of visibleDateGroups) {
      for (const video of group.videos) {
        map.set(`${video.chat_id}_${video.message_id}`, parseMediaInfo(video.filename));
      }
    }
    return map;
  }, [visibleDateGroups]);

  const totalFilteredSize = useMemo(
    () => filteredVideos.reduce((acc, v) => acc + (v.size || v.file_size || 0), 0),
    [filteredVideos],
  );

  const allFilteredSelected = useMemo(
    () => filteredVideos.length > 0 && filteredVideos.every((v) => selectedIds.has(v.message_id)),
    [filteredVideos, selectedIds],
  );

  const packedDateRows = useMemo(
    () => packDateGroupsIntoRows(visibleDateGroups, gridCols),
    [visibleDateGroups, gridCols],
  );

  const maxChunksInRow = useMemo(
    () => Math.max(1, ...packedDateRows.map((row) => row.chunks.length)),
    [packedDateRows],
  );

  useEffect(() => {
    latestScrollMetaRef.current = {
      key: scrollStateKey,
      visibleCount,
      filteredLength: filteredVideos.length,
      isBottomAnchored: false,
    };
  }, [scrollStateKey, visibleCount, filteredVideos.length]);

  useEffect(() => {
    const el = catalogScrollRef.current;
    if (!el) return;

    const handlePassiveScroll = () => {
      if (scrollRafRef.current === null) {
        scrollRafRef.current = window.requestAnimationFrame(() => {
          scrollRafRef.current = null;
          const { filteredLength } = latestScrollMetaRef.current;
          if (el.scrollHeight - (el.scrollTop + el.clientHeight) < 1000) {
            setVisibleCount((prev) => (prev < filteredLength ? prev + 60 : prev));
          }
        });
      }

      if (scrollSaveTimerRef.current) {
        clearTimeout(scrollSaveTimerRef.current);
      }
      scrollSaveTimerRef.current = setTimeout(() => {
        scrollSaveTimerRef.current = null;
        const { key, visibleCount: vc } = latestScrollMetaRef.current;
        writeJsonStorage(
          CINEMA_SCROLL_STORAGE_KEY,
          {
            key,
            scrollTop: el.scrollTop,
            visibleCount: vc,
          } satisfies CinemaScrollState,
          'session',
        );
      }, 180);
    };

    el.addEventListener('scroll', handlePassiveScroll, { passive: true });
    return () => {
      el.removeEventListener('scroll', handlePassiveScroll);
    };
  }, []);

  const gridMetrics = useMemo(
    () => computeCinemaGridMetrics(gridContainerWidth, viewMode, gridCols, maxChunksInRow),
    [gridContainerWidth, viewMode, gridCols, maxChunksInRow],
  );

  const hasContinueWatching = continueWatching.length > 0;

  const watchProgressMap = useMemo(() => {
    const map = new Map<string, ContinueWatchingItem>();
    continueWatching.forEach((item) => {
      const rawCid = String(item.chat_id).trim();
      const normCid = rawCid.replace(/^-100/, '').replace(/^-/, '');
      map.set(`${rawCid}_${item.message_id}`, item);
      if (normCid) {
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

  const [defaultPlayerPref, setDefaultPlayerPref] = useState<'vlc' | 'web'>(() =>
    readStorage('tg_player_pref', 'vlc') === 'web' ? 'web' : 'vlc'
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

  const handlePlayInVlcRef = useRef(handlePlayInVlc);
  useEffect(() => {
    handlePlayInVlcRef.current = handlePlayInVlc;
  }, [handlePlayInVlc]);

  const handleStartPlay = useCallback((v: CinemaVideo, forceBrowser: boolean = false) => {
    const playerPref = readStorage('tg_player_pref', 'vlc');
    if (playerPref === 'vlc' && !forceBrowser && !previewVideo) {
      void handlePlayInVlcRef.current(v);
      return;
    }
    const prog = getWatchProgress(v.chat_id, v.message_id);
    const resumeSec = prog ? (prog.playback_seconds || prog.last_position_seconds || 0) : (v.playback_seconds || 0);
    setPreviewVideo({
      ...v,
      playback_seconds: resumeSec,
      last_chunk_index: prog?.last_chunk_index,
      last_byte_offset: prog?.last_byte_offset,
    });
  }, [previewVideo, getWatchProgress]);

  const activePlaylist: CinemaVideo[] = useMemo(
    () =>
      resolveCinemaActivePlaylist(
        previewVideo,
        activeSelectedShow,
        webSeriesDrafts,
        activeSelectedMovieCollection,
        activeMovieCollections,
        filteredVideos,
        videos,
        continueWatching,
      ),
    [
      previewVideo,
      activeSelectedShow,
      webSeriesDrafts,
      activeSelectedMovieCollection,
      activeMovieCollections,
      filteredVideos,
      videos,
      continueWatching,
    ],
  );

  const currentVideoIndex = useMemo(
    () =>
      !previewVideo || !activePlaylist.length
        ? -1
        : activePlaylist.findIndex(
            (v) => String(v.chat_id) === String(previewVideo.chat_id) && v.message_id === previewVideo.message_id,
          ),
    [previewVideo, activePlaylist],
  );

  const hasNext = currentVideoIndex >= 0 && currentVideoIndex < activePlaylist.length - 1;
  const hasPrevious = currentVideoIndex > 0;

  const handlePlayNextVideo = () => {
    if (hasNext && activePlaylist[currentVideoIndex + 1]) {
      handleStartPlay(activePlaylist[currentVideoIndex + 1], true);
    }
  };

  const handlePlayPreviousVideo = () => {
    if (hasPrevious && activePlaylist[currentVideoIndex - 1]) {
      handleStartPlay(activePlaylist[currentVideoIndex - 1], true);
    }
  };

  const nextPrewarmVideo = hasNext ? activePlaylist[currentVideoIndex + 1] : null;
  const nextPrewarmChatId = nextPrewarmVideo?.chat_id ?? null;
  const nextPrewarmMsgId = nextPrewarmVideo?.message_id ?? null;

  useEffect(() => {
    if (nextPrewarmChatId === null || nextPrewarmMsgId === null) return;
    const controller = new AbortController();
    api.prewarmMedia(nextPrewarmChatId, nextPrewarmMsgId, { signal: controller.signal }).catch(() => { });
    return () => {
      controller.abort();
    };
  }, [nextPrewarmChatId, nextPrewarmMsgId]);

  return (
    <div id="cinema-view-container" className="w-full h-full p-2 sm:p-2.5 flex flex-col gap-2 min-h-0 overflow-hidden animate-in fade-in duration-300">
      {/* Top Header & Archive Controls (Single consolidated bar on xl+ screens) */}
      <div
        inert={isMobileDrawerActive ? true : undefined}
        aria-hidden={isMobileDrawerActive ? true : undefined}
        className="shrink-0 px-2.5 py-1.5 rounded-xl border border-border/60 bg-card/90 shadow-xs flex flex-wrap 2xl:flex-nowrap items-center justify-between gap-2 relative min-h-[38px]"
      >
        {/* Left: Permanent Chat Dock Toggle + Cinema Catalog Badge + Active Channel Pill */}
        <div className="flex items-center gap-1.5 min-w-0 shrink-0">
          <button
            type="button"
            onClick={handleToggleChannelDock}
            aria-expanded={isChannelDockOpen}
            aria-controls="telegram-chat-dock"
            aria-label={isChannelDockOpen ? 'Close Telegram Chat Dock' : 'Open Channels & Chats Sidebar'}
            title={`${isChannelDockOpen ? 'Close' : 'Open'} Telegram Chat Dock (Ctrl+B)`}
            className={`inline-flex items-center gap-1.5 px-2.5 py-1.5 min-h-[36px] rounded-lg border text-xs font-semibold transition-colors duration-150 ease-out cursor-pointer shrink-0 ${isChannelDockOpen
                ? 'border-sky-500/40 bg-sky-500/15 text-sky-700 dark:text-sky-400 hover:bg-sky-500/25 shadow-2xs'
                : 'border-border/80 bg-muted/40 text-muted-foreground hover:text-foreground hover:bg-muted/70 hover:border-sky-500/40'
              }`}
          >
            {isChannelDockOpen ? (
              <PanelLeftClose className="w-3.5 h-3.5 shrink-0" />
            ) : (
              <PanelLeftOpen className="w-3.5 h-3.5 shrink-0" />
            )}
            <span className={selectedIds.size > 0 ? 'hidden 2xl:inline' : 'hidden sm:inline'}>
              {isChannelDockOpen ? 'Close Chat' : 'Open Chat'}
            </span>
          </button>

          <div className="flex items-center gap-1.5 shrink-0">
            <div className="w-7 h-7 rounded-lg bg-primary/10 text-primary flex items-center justify-center shrink-0 shadow-inner">
              <Clapperboard className="w-3.5 h-3.5" />
            </div>
            <div className="text-xs font-semibold text-foreground flex items-center gap-1.5 shrink-0">
              <span className="truncate hidden 2xl:inline">Cinema Video Catalog</span>
              <span className="truncate 2xl:hidden">Cinema</span>
              <Badge variant="secondary" className="text-[10px] h-3.5 px-1 py-0 font-mono shrink-0">
                {videos.length} Videos
              </Badge>
            </div>
          </div>

          {/* Experimental Method Switcher: Old Method (default) vs New Method (Movies / Web Series only) */}
          {(filter === 'movies' || filter === 'series') && (
            <div
              role="group"
              aria-label="Cinema library method (Experimental)"
              className="inline-flex items-center p-0.5 rounded-full border border-border/80 bg-muted/40 shadow-2xs shrink-0"
              title="Experimental: switch between Old Method (current chat) and New Method (all-conversations index in Movies/Series)"
            >
              <button
                type="button"
                onClick={() => handleSetLibraryMode('old')}
                aria-pressed={libraryMode === 'old'}
                className={`inline-flex items-center gap-1 px-2.5 py-1 min-h-[30px] rounded-full text-[11px] font-semibold transition-colors duration-150 ease-out cursor-pointer ${libraryMode === 'old'
                    ? 'bg-foreground text-background shadow-xs'
                    : 'text-muted-foreground hover:text-foreground'
                  }`}
              >
                <span>Old Method</span>
              </button>
              <button
                type="button"
                onClick={() => handleSetLibraryMode('new')}
                aria-pressed={libraryMode === 'new'}
                className={`inline-flex items-center gap-1 px-2.5 py-1 min-h-[30px] rounded-full text-[11px] font-semibold transition-colors duration-150 ease-out cursor-pointer ${libraryMode === 'new'
                    ? 'bg-primary text-primary-foreground shadow-xs'
                    : 'text-muted-foreground hover:text-foreground'
                  }`}
              >
                <span>New Method</span>
                <span className="text-[9px] px-1 py-0 rounded bg-amber-500/20 text-amber-400 font-mono">EXP</span>
              </button>
            </div>
          )}

          {isExperimentalCategory && (
            <div
              role="group"
              aria-label="Cinema library scope"
              className="inline-flex items-center p-0.5 rounded-full border border-border/80 bg-muted/40 shadow-2xs shrink-0"
            >
              <button
                type="button"
                onClick={() => handleSetScope('all')}
                aria-pressed={scope === 'all'}
                className={`inline-flex items-center gap-1 px-2.5 py-1 min-h-[30px] rounded-full text-[11px] font-semibold transition-colors duration-150 ease-out cursor-pointer ${scope === 'all'
                    ? 'bg-primary text-primary-foreground shadow-xs'
                    : 'text-muted-foreground hover:text-foreground'
                  }`}
                title="Browse indexed media across all Telegram chats"
              >
                <Globe className="w-3 h-3 shrink-0" />
                <span>All Chats</span>
              </button>
              <button
                type="button"
                onClick={() => handleSetScope('chat')}
                aria-pressed={scope === 'chat'}
                className={`inline-flex items-center gap-1 px-2.5 py-1 min-h-[30px] rounded-full text-[11px] font-semibold transition-colors duration-150 ease-out cursor-pointer ${scope === 'chat'
                    ? 'bg-foreground text-background shadow-xs'
                    : 'text-muted-foreground hover:text-foreground'
                  }`}
                title="Browse media in the currently selected chat"
              >
                <Hash className="w-3 h-3 shrink-0" />
                <span>Current Chat</span>
              </button>
            </div>
          )}

          <button
            type="button"
            onClick={() => setChatPickerOpen(true)}
            className={`inline-flex items-center gap-1.5 px-2.5 py-1.5 min-h-[36px] rounded-full border border-border/80 bg-muted/40 hover:bg-muted/70 hover:border-primary/50 transition-colors duration-150 ease-out text-xs font-semibold text-foreground shadow-2xs cursor-pointer max-w-[130px] sm:max-w-[145px] 2xl:max-w-[220px] group shrink-0 ${effectiveScope === 'all' ? 'opacity-65 hover:opacity-100' : ''
              }`}
            title="Switch Telegram Channel or Group"
          >
            <span className="w-2 h-2 rounded-full bg-emerald-500 animate-pulse shrink-0" />
            <Hash className="w-3.5 h-3.5 text-primary shrink-0" />
            <span className="truncate group-hover:text-primary transition-colors">{selectedChat.name}</span>
          </button>
        </div>

        {/* Center: Category Filter Tabs + Sort + Search + Sync */}
        <div className="flex flex-wrap sm:flex-nowrap items-center justify-center gap-1.5 min-w-0 xl:mx-auto">
          <div
            ref={navDragRef}
            onMouseDown={handleNavMouseDown}
            onMouseMove={handleNavMouseMove}
            onMouseUp={handleNavMouseUp}
            onMouseLeave={handleNavMouseLeave}
            role="tablist"
            aria-label="Video category filters"
            className={`inline-flex items-center gap-0.5 p-0.5 rounded-full bg-muted/60 border border-border/60 shadow-2xs select-none touch-pan-x transition-colors duration-150 ease-out shrink-0 ${isNavDragging ? 'cursor-grabbing select-none' : 'cursor-grab'
              }`}
          >
            {(
              [
                { id: 'all', label: 'All Videos' },
                { id: 'movies', label: 'Movies' },
                { id: 'series', label: 'Series / Episodes' },
              ] as const
            ).map((tab) => {
              const isActive = filter === tab.id;
              return (
                <button
                  key={tab.id}
                  role="tab"
                  aria-selected={isActive}
                  onClick={(e) => {
                    if (navDragState.current.hasMoved) {
                      e.preventDefault();
                      return;
                    }
                    handleSetFilter(tab.id);
                  }}
                  className={`text-xs px-3 py-1.5 min-h-[36px] flex items-center justify-center rounded-full transition-colors duration-150 ease-out shrink-0 select-none cursor-pointer ${isActive
                      ? 'bg-foreground text-background font-bold shadow-xs'
                      : 'text-muted-foreground hover:text-foreground hover:bg-muted/60 font-medium'
                    }`}
                >
                  {tab.label}
                </button>
              );
            })}
          </div>

          <div className="flex items-center gap-1 px-2 h-8 rounded-lg border border-border bg-background text-xs shrink-0">
            <ArrowDownUp className="w-3 h-3 text-muted-foreground shrink-0" />
            <InlineSelect
              ariaLabel="Sort videos by"
              value={sortBy}
              onValueChange={(val) => setSortBy(val)}
              options={[
                { value: 'newest', label: 'Date: Newest' },
                { value: 'oldest', label: 'Date: Oldest' },
                { value: 'size', label: 'Largest Size' },
                { value: 'title', label: 'Title (A-Z)' },
              ]}
            />
          </div>

          <div className="relative w-28 sm:w-36 xl:w-40 2xl:w-44 shrink-0">
            <Search className="w-3 h-3 absolute left-2 top-1/2 -translate-y-1/2 text-muted-foreground" aria-hidden="true" />
            <Input
              placeholder="Search archive..."
              value={search}
              onChange={(e) => setSearch(e.target.value)}
              aria-label="Search video archive titles"
              className="pl-7 h-8 text-xs bg-background/60"
            />
          </div>

          <Button
            variant="secondary"
            size="sm"
            onClick={() => loadVideos(true)}
            disabled={loading}
            className="h-8 px-2.5 text-xs cursor-pointer shrink-0"
            title={effectiveScope === 'all' ? 'Refresh Indexed Library' : 'Sync Channel Archive'}
            aria-label={effectiveScope === 'all' ? 'Refresh Indexed Library' : 'Sync Channel Archive'}
          >
            <RefreshCw className={`w-3.5 h-3.5 ${loading ? 'animate-spin' : ''}`} />
          </Button>

          {/* Compact Library Index Progress Pill + Manual Pause/Resume/Scan */}
          {isAllVideosTab && libraryStatus?.paused && (
            <div
              role="status"
              aria-live="polite"
              className="inline-flex items-center gap-1.5 px-2.5 py-0.5 h-8 rounded-full border border-amber-600/30 bg-amber-500/12 text-[11px] font-medium text-amber-900 dark:border-amber-400/35 dark:bg-amber-400/12 dark:text-amber-200 shadow-2xs shrink-0"
              title="Background library syncing is paused while viewing All Videos. Switch to Movies or Series / Episodes to resume."
            >
              <Pause className="w-3 h-3 text-amber-700 dark:text-amber-300 shrink-0" />
              <span className="whitespace-nowrap font-semibold">Sync paused</span>
              <span className="hidden sm:inline text-amber-800/80 dark:text-amber-200/75 text-[10px]">
                • Resumes in Movies/Series
              </span>
            </div>
          )}

          {isExperimentalCategory && (() => {
            const isPaused = Boolean(libraryStatus?.paused || libraryStatus?.status === 'paused');
            const isIndexing = !isPaused && Boolean(libraryStatus?.scanning || libraryStatus?.status === 'scanning');
            const chatsScanned = libraryStatus?.chats_complete ?? libraryStatus?.chats_done ?? libraryStatus?.chats_scanned ?? 0;
            const chatsTotal = libraryStatus?.chats_total ?? 0;
            const totalVideos = libraryStatus?.total_indexed ?? libraryStatus?.total_videos ?? libraryStatus?.videos_indexed ?? 0;
            const pct = chatsTotal > 0 ? Math.min(100, Math.round((chatsScanned / chatsTotal) * 100)) : 0;

            if (syncError) {
              return (
                <div
                  role="status"
                  aria-live="polite"
                  className="inline-flex items-center gap-1.5 pl-2.5 pr-1 py-0.5 h-8 rounded-full border border-destructive/40 bg-destructive/10 text-[11px] text-destructive dark:text-red-300 shadow-2xs shrink-0"
                  title={syncError}
                >
                  <AlertCircle className="w-3.5 h-3.5 shrink-0" />
                  <span className="whitespace-nowrap font-semibold max-w-[160px] truncate">Sync error</span>
                  <button
                    type="button"
                    onClick={() => void handleTriggerLibraryScan()}
                    disabled={triggeringScan}
                    aria-label="Retry library scan"
                    className="inline-flex items-center gap-1 px-2 py-0.5 rounded-full bg-background/90 hover:bg-destructive hover:text-destructive-foreground border border-destructive/40 text-[10px] font-semibold text-foreground transition-colors cursor-pointer disabled:opacity-50 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring"
                  >
                    <RefreshCw className={`w-2.5 h-2.5 ${triggeringScan ? 'animate-spin' : ''}`} />
                    <span>Retry</span>
                  </button>
                </div>
              );
            }

            return (
              <div
                role="status"
                aria-live="polite"
                className={`inline-flex items-center gap-1.5 pl-2.5 pr-1 py-0.5 h-8 rounded-full border text-[11px] shadow-2xs shrink-0 transition-colors ${
                  isPaused
                    ? 'border-amber-600/30 bg-amber-500/10 text-amber-950 dark:border-amber-400/35 dark:bg-amber-400/10 dark:text-amber-100'
                    : isIndexing
                      ? 'border-primary/35 bg-primary/8 text-foreground dark:bg-primary/12'
                      : 'border-border/80 bg-card/85 dark:bg-muted/45 text-foreground'
                }`}
                title={
                  isPaused
                    ? 'Background media index sync is paused. Click Resume to continue from where it left off.'
                    : isIndexing
                      ? `Indexing media across Telegram chats (${chatsScanned}/${chatsTotal}, ${pct}%)`
                      : 'Cross-chat media index status'
                }
              >
                {isPaused ? (
                  <Pause className="w-3 h-3 text-amber-700 dark:text-amber-300 shrink-0" />
                ) : isIndexing ? (
                  <Loader2 className="w-3 h-3 text-primary animate-spin shrink-0" />
                ) : (
                  <span className="w-2 h-2 rounded-full bg-emerald-600 dark:bg-emerald-400 shrink-0" />
                )}
                <span className="whitespace-nowrap font-semibold">
                  {isPaused ? 'Paused' : isIndexing ? 'Syncing' : 'Indexed'}
                </span>
                <span className="whitespace-nowrap font-mono text-[10.5px] text-muted-foreground">
                  {chatsTotal > 0 ? `${chatsScanned}/${chatsTotal}` : `${chatsScanned} chats`}
                  {isIndexing && chatsTotal > 0 ? ` (${pct}%)` : ''}
                  {` • ${totalVideos} videos`}
                </span>
                {isPaused ? (
                  <button
                    type="button"
                    onClick={() => void handleManualResumeSync()}
                    disabled={syncToggling}
                    aria-label="Resume background library sync"
                    className="inline-flex items-center gap-1 px-2 py-0.5 rounded-full bg-background/90 hover:bg-primary hover:text-primary-foreground border border-border/70 text-[10px] font-semibold text-foreground transition-colors cursor-pointer disabled:opacity-50 disabled:cursor-not-allowed focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring"
                  >
                    <Play className="w-2.5 h-2.5 shrink-0" />
                    <span>{syncToggling ? 'Resuming' : 'Resume'}</span>
                  </button>
                ) : isIndexing ? (
                  <button
                    type="button"
                    onClick={() => void handleManualPauseSync()}
                    disabled={syncToggling}
                    aria-label="Pause background library sync"
                    className="inline-flex items-center gap-1 px-2 py-0.5 rounded-full bg-background/90 hover:bg-amber-500/20 hover:border-amber-500/40 border border-border/70 text-[10px] font-semibold text-foreground transition-colors cursor-pointer disabled:opacity-50 disabled:cursor-not-allowed focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring"
                  >
                    <Pause className="w-2.5 h-2.5 shrink-0" />
                    <span>{syncToggling ? 'Pausing' : 'Pause'}</span>
                  </button>
                ) : (
                  <button
                    type="button"
                    onClick={() => void handleTriggerLibraryScan()}
                    disabled={triggeringScan}
                    aria-label="Scan library for new videos"
                    className="px-2 py-0.5 rounded-full bg-background/90 hover:bg-primary hover:text-primary-foreground border border-border/70 text-[10px] font-semibold text-foreground transition-colors cursor-pointer disabled:opacity-50 disabled:cursor-not-allowed focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring"
                    title="Trigger full media index scan"
                  >
                    {triggeringScan ? 'Starting' : 'Scan'}
                  </button>
                )}
              </div>
            );
          })()}
        </div>

        {/* Right: Bulk Selection Actions + Selection Mode Toggle + View Mode Switcher */}
        <div className="flex items-center gap-1.5 flex-wrap shrink-0 ml-auto justify-end">
          {selectedIds.size > 0 && (
            <div
              role="group"
              aria-label="Selected video actions"
              className="flex items-center gap-1 shrink-0"
            >
              <Button
                size="sm"
                variant="secondary"
                onClick={handleExportPlaylist}
                aria-label="Export selected videos as .M3U playlist"
                title={`Export ${selectedIds.size} selected video(s) as .M3U playlist`}
                className="h-8 px-2 min-[1440px]:px-2.5 text-xs font-semibold gap-1 cursor-pointer text-sky-700 dark:text-sky-400 hover:bg-sky-500/10"
              >
                <Download className="w-3.5 h-3.5 shrink-0" />
                <span className="hidden min-[1440px]:inline">M3U</span>
              </Button>
              <Button
                size="sm"
                variant="secondary"
                onClick={handleBatchFdm}
                aria-label="Download selected videos with FDM"
                title={`Send ${selectedIds.size} selected video(s) to Free Download Manager`}
                className="h-8 px-2 min-[1440px]:px-2.5 text-xs font-semibold gap-1 cursor-pointer text-emerald-700 dark:text-emerald-400 hover:bg-emerald-500/10"
              >
                <ExternalLink className="w-3.5 h-3.5 shrink-0" />
                <span className="hidden min-[1440px]:inline">FDM</span>
              </Button>
              <Button
                size="sm"
                variant="secondary"
                onClick={() => setSelectedIds(new Set())}
                aria-label="Clear selection"
                title="Clear selected videos"
                className="h-8 px-2 min-[1440px]:px-2.5 text-xs font-semibold gap-1 cursor-pointer text-destructive hover:bg-destructive/10"
              >
                <X className="w-3.5 h-3.5 shrink-0" />
                <span className="hidden min-[1440px]:inline">Clear</span>
              </Button>
            </div>
          )}

          <button
            type="button"
            onClick={() => setIsSelectionMode((v) => !v)}
            aria-pressed={isSelectionMode}
            aria-label={isSelectionMode ? 'Hide grid selection checkboxes' : 'Show checkboxes for grid selection'}
            title={isSelectionMode ? 'Hide grid selection checkboxes' : 'Select files in grid'}
            className={`inline-flex items-center gap-1.5 px-2.5 py-1.5 min-h-[36px] rounded-lg border text-xs font-semibold transition-colors duration-150 ease-out cursor-pointer shrink-0 ${isSelectionMode || selectedIds.size > 0
                ? 'border-primary/50 bg-primary/15 text-primary hover:bg-primary/25 shadow-2xs'
                : 'border-border/80 bg-muted/40 text-muted-foreground hover:text-foreground hover:bg-muted/70'
              }`}
          >
            <CheckSquare className="w-3.5 h-3.5 shrink-0" />
            <span className="hidden lg:inline">{isSelectionMode ? 'Done' : 'Select'}</span>
            {selectedIds.size > 0 && (
              <span className="px-1.5 py-0.2 rounded-full bg-primary text-primary-foreground text-[10px] font-mono">
                {selectedIds.size}
              </span>
            )}
          </button>

          <div role="group" aria-label="View display mode" className="flex items-center p-0.5 rounded-lg border border-border bg-background">
            <button
              onClick={() => handleSetViewMode('large')}
              aria-label="Switch to large grid layout"
              aria-pressed={viewMode === 'large'}
              className={`p-2 min-w-[36px] min-h-[36px] flex items-center justify-center rounded-md transition-colors duration-150 ease-out cursor-pointer ${viewMode === 'large'
                  ? 'bg-primary text-primary-foreground shadow-xs'
                  : 'text-muted-foreground hover:text-foreground'
                }`}
              title="Large Poster Grid"
            >
              <LayoutGrid className="w-4 h-4" />
            </button>
            <button
              onClick={() => handleSetViewMode('dense')}
              aria-label="Switch to dense grid layout"
              aria-pressed={viewMode === 'dense'}
              className={`p-2 min-w-[36px] min-h-[36px] flex items-center justify-center rounded-md transition-colors duration-150 ease-out cursor-pointer ${viewMode === 'dense'
                  ? 'bg-primary text-primary-foreground shadow-xs'
                  : 'text-muted-foreground hover:text-foreground'
                }`}
              title="Dense Media Grid"
            >
              <Grid3x3 className="w-4 h-4" />
            </button>
            <button
              onClick={() => handleSetViewMode('fit')}
              aria-label="Switch to screen-fit compact grid"
              aria-pressed={viewMode === 'fit'}
              className={`p-2 min-w-[36px] min-h-[36px] flex items-center justify-center rounded-md transition-colors duration-150 ease-out cursor-pointer ${viewMode === 'fit'
                  ? 'bg-primary text-primary-foreground shadow-xs'
                  : 'text-muted-foreground hover:text-foreground'
                }`}
              title="Fit Screen (Compact View)"
            >
              <LayoutGrid className="w-4 h-4" />
            </button>
            <button
              onClick={() => handleSetViewMode('files')}
              aria-label="Switch to files table layout"
              aria-pressed={viewMode === 'files'}
              className={`p-2 min-w-[36px] min-h-[36px] flex items-center justify-center rounded-md transition-colors duration-150 ease-out cursor-pointer ${viewMode === 'files'
                  ? 'bg-primary text-primary-foreground shadow-xs'
                  : 'text-muted-foreground hover:text-foreground'
                }`}
              title="Files Explorer Table"
            >
              <List className="w-4 h-4" />
            </button>
          </div>

          {hasContinueWatching && (
            <button
              type="button"
              onClick={handleToggleContinueWatching}
              aria-expanded={isContinueWatchingOpen}
              aria-controls="continue-watching-dock"
              aria-label={isContinueWatchingOpen ? 'Close Continue Watching Dock' : 'Open Continue Watching'}
              title={`${isContinueWatchingOpen ? 'Close' : 'Open'} Continue Watching (${continueWatching.length})`}
              className={`inline-flex items-center gap-1.5 px-2.5 py-1.5 min-h-[36px] rounded-lg border text-xs font-semibold transition-colors duration-150 ease-out cursor-pointer shrink-0 ${isContinueWatchingOpen
                  ? 'border-amber-500/40 bg-amber-500/15 text-amber-700 dark:text-amber-400 hover:bg-amber-500/25 shadow-2xs'
                  : 'border-border/80 bg-muted/40 text-muted-foreground hover:text-foreground hover:bg-muted/70 hover:border-amber-500/40'
                }`}
            >
              <span className={selectedIds.size > 0 ? 'hidden 2xl:inline' : 'hidden sm:inline'}>
                {isContinueWatchingOpen ? 'Close Resume' : 'Open Resume'}
              </span>
              {isContinueWatchingOpen ? (
                <PanelRightClose className="w-3.5 h-3.5 shrink-0" />
              ) : (
                <PanelRightOpen className="w-3.5 h-3.5 shrink-0" />
              )}
            </button>
          )}
        </div>
      </div>

      {/* Main Layout Area: Docked Left Channels, Center Scrolling Files Catalog, Docked Right Continue Watching */}
      <div className="flex-1 min-h-0 flex flex-row gap-2 sm:gap-2.5 items-stretch w-full overflow-hidden relative">
        {/* Left Side Docked Telegram Chat Picker (toggled via permanent upper-left button) */}
        {isChannelDockOpen && (
          <DockedChannelPicker
            selectedChat={selectedChat}
            selectedChatId={selectedChat.id}
            onSelect={setSelectedChat}
            onPlayVideo={handleStartPlay}
            onPlayVlc={handlePlayInVlc}
            onClose={handleCloseChannelDock}
          />
        )}

        {/* Video Catalog (Expands to full remaining width; ONLY container that scrolls!) */}
        <div
          ref={catalogScrollRef}
          id="cinema-files-catalog"
          inert={isMobileDrawerActive ? true : undefined}
          aria-hidden={isMobileDrawerActive ? true : undefined}
          className="flex-1 min-w-0 h-full overflow-y-auto space-y-2.5 pr-1 scrollbar-thin cinema-scroll-smooth"
        >

          {loadError && (
            <div className="p-3 rounded-xl bg-destructive/10 border border-destructive/20 text-destructive text-xs flex items-center justify-between gap-2">
              <span className="flex items-center gap-2 min-w-0">
                <AlertCircle className="w-4 h-4 shrink-0" />
                <span className="truncate">{loadError}</span>
              </span>
              <Button size="sm" variant="outline" onClick={() => loadVideos(true)} className="h-7 px-2.5 text-xs shrink-0 cursor-pointer">
                Retry
              </Button>
            </div>
          )}

          {(filter === 'movies' || filter === 'series') && loading && videos.length === 0 && (
            <div className={uniformGridClass}>
              {Array.from({ length: 8 }).map((_, i) => (
                <div key={i} className="h-full rounded-2xl border border-border/60 bg-card/40 overflow-hidden space-y-3 p-3">
                  <Skeleton className="w-full aspect-video rounded-xl" />
                  <Skeleton className="h-4 w-3/4 rounded" />
                  <Skeleton className="h-3 w-1/2 rounded" />
                </div>
              ))}
            </div>
          )}

          {/* Dedicated Movies Showcase (active when filter === 'movies') */}
          {filter === 'movies' && (!loading || videos.length > 0) && (
            <div className="space-y-4">
              {/* Movies Toolbar */}
              <div className="p-3.5 rounded-2xl border border-border/70 bg-card/90 flex flex-col md:flex-row items-start md:items-center justify-between gap-3 shadow-xs">
                <div className="flex items-center gap-2.5 min-w-0">
                  <div className="w-8 h-8 rounded-xl bg-primary/15 text-primary flex items-center justify-center shrink-0 shadow-inner">
                    <Film className="w-4 h-4" />
                  </div>
                  <div className="min-w-0">
                    <div className="text-xs font-semibold text-foreground flex items-center gap-2 flex-wrap">
                      <span>Curated Movie Catalog</span>
                      <Badge variant="secondary" className="text-[10px] font-mono px-2 py-0">
                        {movieTitleGroups.length} {movieTitleGroups.length === 1 ? 'Title' : 'Titles'} • Auto Highest Quality
                      </Badge>
                      {loading && (
                        <Badge variant="outline" className="text-[10px] gap-1 bg-primary/10 text-primary border-primary/35 font-medium">
                          <Loader2 className="w-3 h-3 animate-spin" /> Syncing
                        </Badge>
                      )}
                    </div>
                    <p className="text-[11px] text-muted-foreground mt-0.5">
                      Canonical titles with auto-selected highest resolution release &amp; single-file playback.
                    </p>
                  </div>
                </div>

                <div className="flex items-center gap-2.5 flex-wrap">
                  <div className="flex items-center p-0.5 rounded-lg border border-border bg-background text-xs">
                    <button
                      type="button"
                      onClick={() => setMovieCollectionType('year')}
                      className={`px-2 py-1 rounded-md transition-colors duration-150 ease-out cursor-pointer ${movieCollectionType === 'year'
                          ? 'bg-primary text-primary-foreground font-semibold shadow-xs'
                          : 'text-muted-foreground hover:text-foreground'
                        }`}
                    >
                      Years ({movieYearCollections.length})
                    </button>
                    <button
                      type="button"
                      onClick={() => setMovieCollectionType('franchise')}
                      className={`px-2 py-1 rounded-md transition-colors duration-150 ease-out cursor-pointer ${movieCollectionType === 'franchise'
                          ? 'bg-primary text-primary-foreground font-semibold shadow-xs'
                          : 'text-muted-foreground hover:text-foreground'
                        }`}
                    >
                      Franchises ({movieFranchises.length})
                    </button>
                  </div>

                  {/* Movie Sort Mode */}
                  <div className="flex items-center gap-1.5 px-2.5 h-8 rounded-lg border border-border bg-background text-xs">
                    <ArrowDownUp className="w-3.5 h-3.5 text-muted-foreground shrink-0" />
                    <span className="text-muted-foreground font-medium">Sort:</span>
                    <InlineSelect
                      ariaLabel="Sort Movie Collections By"
                      value={movieSortMode}
                      onValueChange={(val) => setMovieSortMode(val as MovieSortOption)}
                      options={[
                        { value: 'upload-year-desc', label: 'Upload Year: Newest → Oldest' },
                        { value: 'upload-year-asc', label: 'Upload Year: Oldest → Newest' },
                        { value: 'date-desc', label: 'Date: Newest First' },
                        { value: 'date-asc', label: 'Date: Oldest First' },
                        { value: 'year-desc', label: 'Release Year: Newest First' },
                        { value: 'year-asc', label: 'Release Year: Oldest First' },
                        { value: 'title-asc', label: 'Title (A-Z)' },
                        { value: 'size-desc', label: 'Largest Size' },
                      ]}
                    />
                  </div>
                </div>
              </div>

              {/* Split View for Movies (Default & Exclusive Layout) */}
              {activeMovieCollections.length === 0 ? (
                <div className="p-12 text-center rounded-2xl border border-dashed border-border/80 bg-card/20 flex flex-col items-center justify-center gap-2">
                  <Film className="w-10 h-10 text-muted-foreground/40 mb-1" />
                  <p className="text-sm font-semibold text-foreground">No Movie Collections Found</p>
                  <p className="text-xs text-muted-foreground max-w-sm">
                    No matching movie franchises or release year groupings found in this channel.
                  </p>
                </div>
              ) : (
                <div className="flex flex-col lg:flex-row gap-4 items-start w-full">
                  {/* Left Pane: Movie Collections List */}
                  <div className="w-full lg:w-64 xl:w-72 2xl:w-80 shrink-0 space-y-2 p-3 rounded-2xl border border-border/70 bg-card/90 shadow-xs">
                    <div className="flex items-center justify-between pb-2 border-b border-border/40 px-1">
                      <span className="text-xs font-semibold text-foreground">
                        {movieCollectionType === 'franchise'
                          ? `Franchises (${activeMovieCollections.length})`
                          : `Years (${activeMovieCollections.length})`}
                      </span>
                      <span className="text-[10px] text-muted-foreground font-mono">Select Collection</span>
                    </div>
                    <div className="space-y-1.5 max-h-[calc(100vh-210px)] overflow-y-auto scrollbar-thin pr-1">
                      {activeMovieCollections.map((collection) => {
                        const isSelected = activeSelectedMovieCollection?.id === collection.id;
                        return (
                          <button
                            key={collection.id}
                            onClick={() => setSelectedMovieCollectionId(collection.id)}
                            className={`w-full text-left p-2.5 rounded-xl border transition-colors duration-150 ease-out cursor-pointer flex items-center gap-2.5 ${isSelected
                                ? 'border-primary bg-primary/10 ring-1 ring-primary/40 text-foreground'
                                : 'border-border/60 hover:bg-muted/40 text-muted-foreground hover:text-foreground'
                              }`}
                          >
                            <div className="w-10 h-10 rounded-lg overflow-hidden bg-zinc-950 border border-border/60 shrink-0 flex items-center justify-center">
                              {collection.leadThumbUrl ? (
                                <img src={collection.leadThumbUrl} alt="" loading="lazy" decoding="async" className="w-full h-full object-cover" />
                              ) : (
                                <Clapperboard className="w-5 h-5 text-primary/50" />
                              )}
                            </div>
                            <div className="min-w-0 flex-1">
                              <div className="text-xs font-semibold truncate text-foreground leading-snug">
                                {collection.collectionTitle}
                              </div>
                              <div className="flex flex-wrap items-center gap-x-1.5 gap-y-0.5 text-[10px] text-muted-foreground mt-0.5 font-mono">
                                <span className="whitespace-nowrap">{collection.totalMovies} {collection.totalMovies === 1 ? 'Movie' : 'Movies'}</span>
                                <span>•</span>
                                <span className="whitespace-nowrap">{formatBytes(collection.totalBytes)}</span>
                                {collection.latestDateFormatted && (
                                  <>
                                    <span>•</span>
                                    <span className="text-primary whitespace-nowrap">{collection.latestDateFormatted}</span>
                                  </>
                                )}
                              </div>
                            </div>
                          </button>
                        );
                      })}
                    </div>
                  </div>

                  {/* Right Pane: Selected Collection's Movies Grid */}
                  {activeSelectedMovieCollection && (() => {
                    const allSelected =
                      activeSelectedMovieCollection.movies.length > 0 &&
                      activeSelectedMovieCollection.movies.every((m) => selectedIds.has(m.video.message_id));

                    return (
                      <div className="flex-1 min-w-0 w-full rounded-2xl border border-border/80 bg-card/95 p-4 sm:p-5 shadow-xs space-y-4">
                        {/* Collection Header & Quick Actions */}
                        <div className="flex flex-col sm:flex-row items-start sm:items-center justify-between gap-3 pb-3 border-b border-border/40">
                          <div className="flex items-center gap-3">
                            <div className="w-12 h-12 rounded-xl overflow-hidden bg-zinc-950 border border-border/60 shrink-0 flex items-center justify-center">
                              {activeSelectedMovieCollection.leadThumbUrl ? (
                                <img src={activeSelectedMovieCollection.leadThumbUrl} alt="" loading="lazy" decoding="async" className="w-full h-full object-cover" />
                              ) : (
                                <Clapperboard className="w-6 h-6 text-primary" />
                              )}
                            </div>
                            <div>
                              <h3 className="text-sm sm:text-base font-bold text-foreground">
                                {activeSelectedMovieCollection.collectionTitle}
                              </h3>
                              <div className="flex items-center gap-2 text-xs text-muted-foreground mt-0.5 flex-wrap font-mono">
                                <Badge variant="outline" className="text-[10px] h-4.5 px-1.5 border-primary/30 text-primary font-semibold">
                                  {activeSelectedMovieCollection.totalMovies} {activeSelectedMovieCollection.totalMovies === 1 ? 'Movie' : 'Movies'}
                                </Badge>
                                <span>{formatBytes(activeSelectedMovieCollection.totalBytes)}</span>
                                {activeSelectedMovieCollection.latestYear && (
                                  <>
                                    <span>•</span>
                                    <span>
                                      {activeSelectedMovieCollection.earliestYear && activeSelectedMovieCollection.earliestYear !== activeSelectedMovieCollection.latestYear
                                        ? `${activeSelectedMovieCollection.earliestYear} – ${activeSelectedMovieCollection.latestYear}`
                                        : `${activeSelectedMovieCollection.latestYear}`}
                                    </span>
                                  </>
                                )}
                                {activeSelectedMovieCollection.latestDateFormatted && (
                                  <span className="flex items-center gap-1 text-primary">
                                    <Calendar className="w-3 h-3" />
                                    Latest: {activeSelectedMovieCollection.latestDateFormatted}
                                  </span>
                                )}
                              </div>
                            </div>
                          </div>

                          {/* Action Buttons for Collection */}
                          <div className="flex items-center gap-2 flex-wrap">
                            <Button
                              size="sm"
                              variant="default"
                              onClick={() => handleBingeMovieCollection(activeSelectedMovieCollection)}
                              className="h-8 px-3 text-xs gap-1.5 font-medium bg-gradient-to-r from-orange-500 to-amber-500 hover:from-orange-600 hover:to-amber-600 text-white shadow-xs cursor-pointer"
                              title={`Play all ${activeSelectedMovieCollection.movies.length} movies in VLC`}
                            >
                              <Play className="w-3.5 h-3.5 fill-current" />
                              <span>Binge in VLC</span>
                            </Button>
                            <Button
                              size="sm"
                              variant="secondary"
                              onClick={() => handleDownloadMovieCollectionM3u(activeSelectedMovieCollection)}
                              className="h-8 px-2.5 text-xs gap-1 cursor-pointer"
                              title="Download Collection M3U Playlist"
                            >
                              <Download className="w-3 h-3" />
                              <span>Playlist</span>
                            </Button>
                            <Button
                              size="sm"
                              variant="outline"
                              onClick={() => handleSelectMovieCollection(activeSelectedMovieCollection)}
                              className={`h-8 px-2 text-xs gap-1 cursor-pointer ${allSelected ? 'bg-primary/10 text-primary border-primary/40' : ''
                                }`}
                            >
                              <CheckSquare className="w-3 h-3" />
                              <span>{allSelected ? 'Deselect All' : 'Select All'}</span>
                            </Button>
                          </div>
                        </div>

                        {/* Movie Cards Grid */}
                        <div className={`${uniformGridClass} pt-1`}>
                          {activeSelectedMovieCollection.movies.map((item) => {
                            const movieVideo = item.video;
                            const movieThumb = getCinemaThumbUrl(movieVideo, scope);
                            const isMovieSelected = selectedIds.has(movieVideo.message_id);

                            return (
                              <div
                                key={`${movieVideo.chat_id}_${movieVideo.message_id}`}
                                onClickCapture={handleCardSelectCapture(movieVideo.message_id)}
                                role={isSelectionMode ? 'checkbox' : undefined}
                                aria-checked={isSelectionMode ? isMovieSelected : undefined}
                                style={{ contain: 'layout style paint', contentVisibility: 'auto', containIntrinsicSize: 'auto 240px' }}
                                className={`relative h-full rounded-xl border bg-background/85 hover:bg-accent/55 p-2.5 transition-colors duration-150 ease-out flex flex-col justify-between shadow-xs group ${isSelectionMode ? 'cursor-pointer select-none' : ''
                                  } ${isMovieSelected
                                    ? 'border-primary ring-2 ring-primary/40 bg-primary/10'
                                    : isSelectionMode
                                      ? 'border-border/80 hover:border-primary/70 hover:bg-primary/5'
                                      : 'border-border/60 hover:border-primary/40'
                                  }`}
                              >
                                {/* Thumbnail Frame */}
                                <div className="relative aspect-video rounded-lg overflow-hidden bg-zinc-950 flex items-center justify-center">
                                  <div className="absolute inset-0 flex items-center justify-center bg-zinc-900 pointer-events-none z-0">
                                    <Film className="w-6 h-6 text-zinc-600" />
                                  </div>
                                  <img
                                    src={movieThumb}
                                    alt=""
                                    aria-hidden="true"
                                    loading="lazy"
                                    className="relative z-[1] w-full h-full object-cover transition-transform group-hover:scale-105 duration-300"
                                    onError={(e) => {
                                      (e.currentTarget as HTMLElement).style.display = 'none';
                                    }}
                                  />
                                  {isSelectionMode && (
                                    <div
                                      className={`absolute top-1.5 right-1.5 z-30 w-5 h-5 rounded-md border flex items-center justify-center shadow-sm ${isMovieSelected
                                          ? 'bg-primary border-primary text-primary-foreground'
                                          : 'bg-black/65 border-white/50 text-transparent'
                                        }`}
                                    >
                                      <Check className="w-3 h-3 stroke-[3]" />
                                    </div>
                                  )}
                                  <div className="absolute top-1.5 left-1.5 z-10 flex items-center gap-1 flex-wrap">
                                    {item.partNumber && (
                                      <span className="px-1.5 py-0.5 rounded text-[9px] font-mono font-bold uppercase bg-primary text-primary-foreground shadow-xs">
                                        Part {item.partNumber}
                                      </span>
                                    )}
                                    {item.resolution && (
                                      <span className="px-1 py-0.5 rounded text-[8px] font-mono font-semibold bg-black/75 text-emerald-400 border border-emerald-500/30">
                                        {item.resolution}
                                      </span>
                                    )}
                                  </div>
                                  <div className="absolute bottom-1.5 right-1.5 z-10">
                                    <span className="px-1.5 py-0.5 rounded text-[9px] font-mono bg-black/80 text-white">
                                      {item.durationFormatted}
                                    </span>
                                  </div>
                                  <div
                                    className="absolute inset-0 bg-black/40 opacity-0 group-hover:opacity-100 transition-opacity flex items-center justify-center z-20 pointer-events-none"
                                  >
                                    <button
                                      type="button"
                                      onClick={(e) => {
                                        e.stopPropagation();
                                        handleStartPlay(movieVideo);
                                      }}
                                      aria-label={`Play ${item.cleanTitle}`}
                                      className="w-9 h-9 rounded-full bg-primary text-primary-foreground flex items-center justify-center shadow-lg group-hover:scale-110 transition-transform cursor-pointer pointer-events-auto"
                                      title={defaultPlayerPref === 'vlc' ? 'Play in VLC (Default)' : 'Open in Browser Preview (Default)'}
                                    >
                                      <Play className="w-4 h-4 fill-current ml-0.5" />
                                    </button>
                                  </div>
                                </div>

                                {/* Movie Meta */}
                                <div className="pt-2 space-y-1.5 flex-1 flex flex-col justify-between">
                                  <div>
                                    <div className="flex items-center justify-between gap-1.5">
                                      <button
                                        type="button"
                                        onClick={() => handleStartPlay(movieVideo)}
                                        className="text-left text-xs font-semibold text-foreground line-clamp-1 hover:text-primary transition-colors cursor-pointer min-w-0 flex-1"
                                        title={item.cleanTitle}
                                      >
                                        {item.cleanTitle}
                                      </button>
                                    </div>
                                    <div className="flex items-center justify-between text-[10px] text-muted-foreground font-mono mt-1">
                                      <span>{item.sizeFormatted}</span>
                                      {item.formattedDate && (
                                        <span className="flex items-center gap-1 text-primary">
                                          <Calendar className="w-2.5 h-2.5" />
                                          {item.formattedDate}
                                        </span>
                                      )}
                                    </div>
                                    {renderAllChatsBadges(movieVideo, scope)}
                                  </div>

                                  {/* Actions */}
                                  <div className="flex items-center gap-1.5 pt-1.5 border-t border-border/40">
                                    <Button
                                      size="sm"
                                      variant="default"
                                      onClick={() => handleStartPlay(movieVideo)}
                                      className="h-6 flex-1 text-[10px] px-2 gap-1 cursor-pointer bg-primary text-primary-foreground hover:opacity-90 font-medium"
                                    >
                                      <Play className="w-2.5 h-2.5 fill-current" />
                                      <span>{defaultPlayerPref === 'vlc' ? 'Play (VLC)' : 'Play'}</span>
                                    </Button>
                                    {defaultPlayerPref === 'vlc' ? (
                                      <Button
                                        size="sm"
                                        variant="secondary"
                                        onClick={() => handleStartPlay(movieVideo, true)}
                                        className="h-6 px-2 text-[10px] gap-1 font-medium cursor-pointer text-primary hover:bg-primary/10 transition-colors"
                                        title="Open in Browser Preview"
                                      >
                                        <span>Preview</span>
                                      </Button>
                                    ) : (
                                      <Button
                                        size="sm"
                                        variant="secondary"
                                        disabled={launchingVlcId === `${movieVideo.chat_id}_${movieVideo.message_id}`}
                                        onClick={() => void handlePlayInVlc(movieVideo)}
                                        className="h-6 px-2 text-[10px] gap-1 font-medium cursor-pointer text-orange-700 dark:text-orange-400 hover:bg-orange-500/10 transition-colors"
                                        title="Play in VLC"
                                      >
                                        {launchingVlcId === `${movieVideo.chat_id}_${movieVideo.message_id}` ? (
                                          <Loader2 className="w-2.5 h-2.5 animate-spin" />
                                        ) : null}
                                        <span>{launchingVlcId === `${movieVideo.chat_id}_${movieVideo.message_id}` ? 'Opening...' : 'VLC'}</span>
                                      </Button>
                                    )}
                                    <button
                                      type="button"
                                      onClick={() => handleCopyStreamLink(movieVideo)}
                                      className="w-6 h-6 rounded text-muted-foreground hover:text-foreground flex items-center justify-center hover:bg-muted/60 transition-colors cursor-pointer"
                                      title="Copy link"
                                      aria-label={`Copy link for ${item.cleanTitle}`}
                                    >
                                      <Copy className="w-3 h-3" />
                                    </button>
                                  </div>
                                </div>
                              </div>
                            );
                          })}
                        </div>
                      </div>
                    );
                  })()}
                </div>
              )}
            </div>
          )}

          {/* Dedicated Web Series by Season Showcase (active when filter === 'series') */}
          {filter === 'series' && webSeriesDrafts.length > 0 && (
            <div className="space-y-4">
              {/* Web Series Toolbar */}
              <div className="p-3.5 rounded-2xl border border-border/70 bg-card/90 flex flex-col md:flex-row items-start md:items-center justify-between gap-3 shadow-xs">
                <div className="flex items-center gap-2.5 min-w-0">
                  <div className="w-8 h-8 rounded-xl bg-primary/15 text-primary flex items-center justify-center shrink-0 shadow-inner">
                    <Tv className="w-4 h-4" />
                  </div>
                  <div className="min-w-0">
                    <div className="text-xs font-semibold text-foreground flex items-center gap-2 flex-wrap">
                      <span>Drafted Web Series</span>
                      <Badge variant="secondary" className="text-[10px] font-mono px-2 py-0">
                        {webSeriesDrafts.length} {webSeriesDrafts.length === 1 ? 'Show Found' : 'Shows Found'}
                      </Badge>
                      {loading && (
                        <Badge variant="outline" className="text-[10px] gap-1 bg-primary/10 text-primary border-primary/35 font-medium">
                          <Loader2 className="w-3 h-3 animate-spin" /> Syncing
                        </Badge>
                      )}
                    </div>
                    <p className="text-[11px] text-muted-foreground mt-0.5">
                      Organized by seasons with date-based sorting and continuous playback.
                    </p>
                  </div>
                </div>

                <div className="flex items-center gap-2.5 flex-wrap">
                  {/* Series Sort Order */}
                  <div className="flex items-center gap-1.5 px-2.5 h-8 rounded-lg border border-border bg-background text-xs">
                    <ArrowDownUp className="w-3.5 h-3.5 text-muted-foreground shrink-0" />
                    <span className="text-muted-foreground font-medium">Show:</span>
                    <InlineSelect
                      ariaLabel="Sort Web Series By"
                      value={seriesSortMode}
                      onValueChange={(val) => setSeriesSortMode(val as SeriesSortOption)}
                      options={[
                        { value: 'date-desc', label: 'Date: Newest First' },
                        { value: 'date-asc', label: 'Date: Oldest First' },
                        { value: 'title-asc', label: 'Title (A-Z)' },
                        { value: 'episodes-desc', label: 'Most Episodes' },
                      ]}
                    />
                  </div>

                  {/* Episode Sort Order within Seasons */}
                  <div className="flex items-center gap-1.5 px-2.5 h-8 rounded-lg border border-border bg-background text-xs">
                    <SlidersHorizontal className="w-3.5 h-3.5 text-muted-foreground shrink-0" />
                    <span className="text-muted-foreground font-medium">Episodes:</span>
                    <InlineSelect
                      ariaLabel="Sort Episodes By"
                      value={episodeSortMode}
                      onValueChange={(val) => setEpisodeSortMode(val as EpisodeSortOption)}
                      options={[
                        { value: 'episode-asc', label: 'Episode 1 → N' },
                        { value: 'episode-desc', label: 'Episode N → 1' },
                        { value: 'date-desc', label: 'Date: Newest First' },
                        { value: 'date-asc', label: 'Date: Oldest First' },
                      ]}
                    />
                  </div>

                  {/* View Style Toggle: Split vs Grouped vs Flat */}
                  <div className="flex items-center p-0.5 rounded-lg border border-border bg-background text-xs">
                    <button
                      type="button"
                      onClick={() => setSeriesViewStyle('split')}
                      className={`px-2.5 py-1 rounded-md transition-colors duration-150 ease-out cursor-pointer ${seriesViewStyle === 'split'
                          ? 'bg-primary text-primary-foreground font-semibold shadow-xs'
                          : 'text-muted-foreground hover:text-foreground'
                        }`}
                    >
                      Split View
                    </button>
                    <button
                      type="button"
                      onClick={() => setSeriesViewStyle('grouped')}
                      className={`px-2.5 py-1 rounded-md transition-colors duration-150 ease-out cursor-pointer ${seriesViewStyle === 'grouped'
                          ? 'bg-primary text-primary-foreground font-semibold shadow-xs'
                          : 'text-muted-foreground hover:text-foreground'
                        }`}
                    >
                      Stacked Bundles
                    </button>
                  </div>
                </div>
              </div>

              {/* Split View (Shows List on Left, Seasons & Episodes on Right) */}
              {seriesViewStyle === 'split' && (
                webSeriesDrafts.length === 0 ? (
                  <div className="p-12 text-center rounded-2xl border border-dashed border-border/80 bg-card/20 flex flex-col items-center justify-center gap-2">
                    <Tv className="w-10 h-10 text-muted-foreground/40 mb-1" />
                    <p className="text-sm font-semibold text-foreground">No Web Series Detected</p>
                    <p className="text-xs text-muted-foreground max-w-sm">
                      No multi-episode web series naming patterns (e.g. S01E01, Season 1 Ep 2) were found in this channel.
                    </p>
                  </div>
                ) : (
                  <div className="flex flex-col lg:flex-row gap-5 items-start w-full">
                    {/* Left Pane: Shows List */}
                    <div className="w-full lg:w-60 xl:w-72 2xl:w-80 shrink-0 space-y-2 p-3 rounded-2xl border border-border/70 bg-card/90 shadow-xs">
                      <div className="flex items-center justify-between pb-2 border-b border-border/40 px-1">
                        <span className="text-xs font-semibold text-foreground">
                          Web Series ({effectiveScope === 'all' && libraryShows.length > 0 ? libraryShows.length : webSeriesDrafts.length})
                        </span>
                        <span className="text-[10px] text-muted-foreground font-mono">
                          {loadingShowEpisodes ? 'Loading...' : 'Select a Show'}
                        </span>
                      </div>
                      <div className="space-y-1.5 max-h-[320px] lg:max-h-[calc(100vh-210px)] overflow-y-auto scrollbar-thin pr-1">
                        {effectiveScope === 'all' && libraryShows.length > 0
                          ? libraryShows.map((show) => {
                            const isSelected = selectedLibraryShowKey === show.show_key;
                            const showThumb =
                              show.thumb_url ||
                              (show.sample_chat_id !== undefined && show.sample_message_id !== undefined
                                ? `/api/library/thumb/${encodeURIComponent(String(show.sample_chat_id))}/${show.sample_message_id}`
                                : undefined);
                            return (
                              <button
                                key={show.show_key}
                                onClick={() => void handleSelectLibraryShow(show.show_key)}
                                className={`w-full text-left p-2.5 rounded-xl border transition-colors duration-150 ease-out cursor-pointer flex items-center gap-2.5 ${isSelected
                                    ? 'border-primary bg-primary/10 ring-1 ring-primary/40 text-foreground'
                                    : 'border-border/60 hover:bg-muted/40 text-muted-foreground hover:text-foreground'
                                  }`}
                              >
                                <div className="w-10 h-10 rounded-lg overflow-hidden bg-zinc-950 border border-border/60 shrink-0 flex items-center justify-center">
                                  {showThumb ? (
                                    <img src={showThumb} alt="" loading="lazy" decoding="async" className="w-full h-full object-cover" />
                                  ) : (
                                    <Clapperboard className="w-5 h-5 text-primary/50" />
                                  )}
                                </div>
                                <div className="min-w-0 flex-1">
                                  <div className="text-xs font-semibold truncate text-foreground leading-snug">
                                    {show.title}
                                  </div>
                                  <div className="flex items-center gap-1.5 text-[10px] text-muted-foreground mt-0.5 font-mono">
                                    <span>{show.season_count}S</span>
                                    <span>•</span>
                                    <span>{show.episode_count}{show.episode_count === 1 ? 'EP' : 'EPs'}</span>
                                    {show.latest_date && (
                                      <>
                                        <span>•</span>
                                        <span className="text-primary truncate">{formatMediaDate(show.latest_date)}</span>
                                      </>
                                    )}
                                  </div>
                                  {renderAllChatsBadges(show, scope)}
                                </div>
                              </button>
                            );
                          })
                          : webSeriesDrafts.map((draft) => {
                            const isSelected = activeSelectedShow?.id === draft.id;
                            return (
                              <button
                                key={draft.id}
                                onClick={() => setSelectedShowId(draft.id)}
                                className={`w-full text-left p-2.5 rounded-xl border transition-colors duration-150 ease-out cursor-pointer flex items-center gap-2.5 ${isSelected
                                    ? 'border-primary bg-primary/10 ring-1 ring-primary/40 text-foreground'
                                    : 'border-border/60 hover:bg-muted/40 text-muted-foreground hover:text-foreground'
                                  }`}
                              >
                                <div className="w-10 h-10 rounded-lg overflow-hidden bg-zinc-950 border border-border/60 shrink-0 flex items-center justify-center">
                                  {draft.leadThumbUrl ? (
                                    <img src={draft.leadThumbUrl} alt="" loading="lazy" decoding="async" className="w-full h-full object-cover" />
                                  ) : (
                                    <Clapperboard className="w-5 h-5 text-primary/50" />
                                  )}
                                </div>
                                <div className="min-w-0 flex-1">
                                  <div className="text-xs font-semibold truncate text-foreground leading-snug">
                                    {draft.seriesTitle}
                                  </div>
                                  <div className="flex items-center gap-1.5 text-[10px] text-muted-foreground mt-0.5 font-mono">
                                    <span>{draft.totalSeasons}S</span>
                                    <span>•</span>
                                    <span>{draft.totalEpisodes}{draft.totalEpisodes === 1 ? 'EP' : 'EPs'}</span>
                                    {draft.latestDateFormatted && (
                                      <>
                                        <span>•</span>
                                        <span className="text-primary truncate">{draft.latestDateFormatted}</span>
                                      </>
                                    )}
                                  </div>
                                </div>
                              </button>
                            );
                          })}
                      </div>
                    </div>

                    {/* Right Pane: Selected Show's Seasons & Episodes */}
                    {activeSelectedShow && (() => {
                      const currentSeasonNum = activeSeasons[activeSelectedShow.id] || activeSelectedShow.seasons[0]?.seasonNumber || 1;
                      const currentSeason = activeSelectedShow.seasons.find((s) => s.seasonNumber === currentSeasonNum) || activeSelectedShow.seasons[0];
                      const allSeasonSelected = currentSeason?.episodes.length > 0 && currentSeason.episodes.every((e) => selectedIds.has(e.video.message_id));

                      return (
                        <div className="flex-1 min-w-0 w-full rounded-2xl border border-border/80 bg-card/95 p-4 sm:p-5 shadow-xs space-y-4">
                          {/* Show Header & Quick Actions */}
                          <div className="flex flex-col sm:flex-row items-start sm:items-center justify-between gap-3 pb-3 border-b border-border/40">
                            <div className="flex items-center gap-3">
                              <div className="w-12 h-12 rounded-xl overflow-hidden bg-zinc-950 border border-border/60 shrink-0 flex items-center justify-center">
                                {activeSelectedShow.leadThumbUrl ? (
                                  <img src={activeSelectedShow.leadThumbUrl} alt="" loading="lazy" decoding="async" className="w-full h-full object-cover" />
                                ) : (
                                  <Tv className="w-6 h-6 text-primary" />
                                )}
                              </div>
                              <div>
                                <h3 className="text-sm sm:text-base font-bold text-foreground">
                                  {activeSelectedShow.seriesTitle}
                                </h3>
                                <div className="flex items-center gap-2 text-xs text-muted-foreground mt-0.5 flex-wrap font-mono">
                                  <Badge variant="outline" className="text-[10px] h-4.5 px-1.5 border-primary/30 text-primary font-semibold">
                                    {activeSelectedShow.totalSeasons} {activeSelectedShow.totalSeasons === 1 ? 'Season' : 'Seasons'}
                                  </Badge>
                                  <span>{activeSelectedShow.totalEpisodes} {activeSelectedShow.totalEpisodes === 1 ? 'Episode' : 'Episodes'}</span>
                                  <span>•</span>
                                  <span>{formatBytes(activeSelectedShow.totalBytes)}</span>
                                  {activeSelectedShow.latestDateFormatted && (
                                    <span className="flex items-center gap-1 text-primary">
                                      <Calendar className="w-3 h-3" />
                                      Latest: {activeSelectedShow.latestDateFormatted}
                                    </span>
                                  )}
                                </div>
                              </div>
                            </div>

                            {/* Action Buttons for Active Season */}
                            {currentSeason && (
                              <div className="flex items-center gap-2 flex-wrap">
                                <Button
                                  size="sm"
                                  variant="default"
                                  onClick={() => handleBingeSeason(activeSelectedShow.seriesTitle, currentSeason)}
                                  className="h-8 px-3 text-xs gap-1.5 font-medium bg-gradient-to-r from-orange-500 to-amber-500 hover:from-orange-600 hover:to-amber-600 text-white shadow-xs cursor-pointer"
                                  title={`Play all ${currentSeason.episodes.length} episodes of ${currentSeason.seasonLabel} in VLC`}
                                >
                                  <Play className="w-3.5 h-3.5 fill-current" />
                                  <span>Binge {currentSeason.seasonLabel}</span>
                                </Button>
                                <Button
                                  size="sm"
                                  variant="secondary"
                                  onClick={() => handleDownloadSeasonM3u(activeSelectedShow.seriesTitle, currentSeason)}
                                  className="h-8 px-2.5 text-xs gap-1 cursor-pointer"
                                  title="Download Season M3U Playlist"
                                >
                                  <Download className="w-3 h-3" />
                                  <span>Playlist</span>
                                </Button>
                                <Button
                                  size="sm"
                                  variant="outline"
                                  onClick={() => handleSelectSeason(currentSeason)}
                                  className={`h-8 px-2 text-xs gap-1 cursor-pointer ${allSeasonSelected ? 'bg-primary/10 text-primary border-primary/40' : ''
                                    }`}
                                >
                                  <CheckSquare className="w-3 h-3" />
                                  <span>{allSeasonSelected ? 'Deselect Season' : 'Select Season'}</span>
                                </Button>
                                <Button
                                  size="sm"
                                  variant={isShowTracked(activeSelectedShow.seriesTitle) ? 'secondary' : 'outline'}
                                  onClick={() => openTrackUpcomingModal(activeSelectedShow)}
                                  className={`h-8 px-2.5 text-xs gap-1 cursor-pointer ${isShowTracked(activeSelectedShow.seriesTitle)
                                      ? 'border-emerald-500/40 bg-emerald-500/15 text-emerald-700 dark:text-emerald-400'
                                      : 'border-primary/40 text-primary hover:bg-primary/10'
                                    }`}
                                  title="Watch Telegram channels automatically for the next high-quality episode"
                                >
                                  <Bell className="w-3 h-3" />
                                  <span>{isShowTracked(activeSelectedShow.seriesTitle) ? 'Tracking Next' : 'Track Next'}</span>
                                </Button>
                              </div>
                            )}
                          </div>

                          {/* Season Selector Tabs */}
                          {activeSelectedShow.seasons.length > 0 && (
                            <div className="flex items-center gap-1.5 overflow-x-auto pb-1 scrollbar-none">
                              {activeSelectedShow.seasons.map((season) => {
                                const isActive = season.seasonNumber === currentSeasonNum;
                                return (
                                  <button
                                    type="button"
                                    key={season.seasonNumber}
                                    onClick={() => setActiveSeasons((prev) => ({ ...prev, [activeSelectedShow.id]: season.seasonNumber }))}
                                    className={`text-xs px-3 py-1.5 rounded-lg transition-colors duration-150 ease-out cursor-pointer flex items-center gap-1.5 font-medium shrink-0 ${isActive
                                        ? 'bg-primary text-primary-foreground font-semibold shadow-xs'
                                        : 'bg-muted/40 text-muted-foreground hover:bg-muted hover:text-foreground'
                                      }`}
                                  >
                                    <span>{season.seasonLabel}</span>
                                    <span className={`text-[10px] font-mono px-1 py-0.2 rounded shrink-0 ${isActive ? 'bg-primary-foreground/15 text-primary-foreground' : 'bg-muted text-muted-foreground'}`}>
                                      {season.totalEpisodes} {season.totalEpisodes === 1 ? 'EP' : 'EPs'}
                                    </span>
                                    <span className="text-[10px] opacity-75 font-mono">
                                      {formatBytes(season.totalBytes)}
                                    </span>
                                  </button>
                                );
                              })}
                            </div>
                          )}

                          {/* Episodes Grid in Right Pane */}
                          {currentSeason && (
                            <div className={`${uniformGridClass} pt-1`}>
                              {currentSeason.episodes.map((ep) => {
                                const epVideo = ep.video;
                                const epThumb = getCinemaThumbUrl(epVideo, scope);
                                const isEpSelected = selectedIds.has(epVideo.message_id);

                                return (
                                  <div
                                    key={`${epVideo.chat_id}_${epVideo.message_id}`}
                                    onClickCapture={handleCardSelectCapture(epVideo.message_id)}
                                    role={isSelectionMode ? 'checkbox' : undefined}
                                    aria-checked={isSelectionMode ? isEpSelected : undefined}
                                    style={{ contain: 'layout style paint', contentVisibility: 'auto', containIntrinsicSize: 'auto 240px' }}
                                className={`relative h-full rounded-xl border bg-background/85 hover:bg-accent/55 p-2.5 transition-colors duration-150 ease-out flex flex-col justify-between shadow-xs group ${isSelectionMode ? 'cursor-pointer select-none' : ''
                                      } ${isEpSelected
                                        ? 'border-primary ring-2 ring-primary/40 bg-primary/10'
                                        : isSelectionMode
                                          ? 'border-border/80 hover:border-primary/70 hover:bg-primary/5'
                                          : 'border-border/60 hover:border-primary/40'
                                      }`}
                                  >
                                    {/* Thumbnail Frame */}
                                    <div className="relative aspect-video rounded-lg overflow-hidden bg-zinc-950 flex items-center justify-center">
                                      <div className="absolute inset-0 flex items-center justify-center bg-zinc-900 pointer-events-none z-0">
                                        <Film className="w-6 h-6 text-zinc-600" />
                                      </div>
                                      <img
                                        src={epThumb}
                                        alt=""
                                        aria-hidden="true"
                                        loading="lazy"
                                        className="relative z-[1] w-full h-full object-cover transition-transform group-hover:scale-105 duration-300"
                                        onError={(e) => {
                                          (e.currentTarget as HTMLElement).style.display = 'none';
                                        }}
                                      />
                                      {isSelectionMode && (
                                        <div
                                          className={`absolute top-1.5 right-1.5 z-30 w-5 h-5 rounded-md border flex items-center justify-center shadow-sm ${isEpSelected
                                              ? 'bg-primary border-primary text-primary-foreground'
                                              : 'bg-black/65 border-white/50 text-transparent'
                                            }`}
                                        >
                                          <Check className="w-3 h-3 stroke-[3]" />
                                        </div>
                                      )}
                                      <div className="absolute top-1.5 left-1.5 z-10 flex items-center gap-1">
                                        <span className="px-1.5 py-0.5 rounded text-[9px] font-mono font-bold uppercase bg-primary text-primary-foreground shadow-xs">
                                          {ep.episodeLabel}
                                        </span>
                                      </div>
                                      <div className="absolute bottom-1.5 right-1.5 z-10">
                                        <span className="px-1.5 py-0.5 rounded text-[9px] font-mono bg-black/80 text-white">
                                          {ep.durationFormatted}
                                        </span>
                                      </div>
                                      <div
                                        className="absolute inset-0 bg-black/40 opacity-0 group-hover:opacity-100 transition-opacity flex items-center justify-center z-20 pointer-events-none"
                                      >
                                        <button
                                          type="button"
                                          onClick={(e) => {
                                            e.stopPropagation();
                                            handleStartPlay(epVideo);
                                          }}
                                          aria-label={`Play ${ep.displayTitle}`}
                                          className="w-9 h-9 rounded-full bg-primary text-primary-foreground flex items-center justify-center shadow-lg group-hover:scale-110 transition-transform cursor-pointer pointer-events-auto"
                                          title={defaultPlayerPref === 'vlc' ? 'Play in VLC (Default)' : 'Open in Browser Preview (Default)'}
                                        >
                                          <Play className="w-4 h-4 fill-current ml-0.5" />
                                        </button>
                                      </div>
                                    </div>

                                    {/* Episode Meta */}
                                    <div className="pt-2 space-y-1.5 flex-1 flex flex-col justify-between">
                                      <div>
                                        <div className="flex items-center justify-between gap-1.5">
                                          <button
                                            type="button"
                                            onClick={() => handleStartPlay(epVideo)}
                                            className="text-left text-xs font-semibold text-foreground line-clamp-1 hover:text-primary transition-colors cursor-pointer min-w-0 flex-1"
                                            title={ep.displayTitle}
                                          >
                                            {ep.displayTitle}
                                          </button>
                                        </div>
                                        <div className="flex items-center justify-between text-[10px] text-muted-foreground font-mono mt-1">
                                          <span>{ep.sizeFormatted}</span>
                                          {ep.formattedDate && (
                                            <span className="flex items-center gap-1 text-primary">
                                              <Calendar className="w-2.5 h-2.5" />
                                              {ep.formattedDate}
                                            </span>
                                          )}
                                        </div>
                                        {renderAllChatsBadges(epVideo, scope)}
                                      </div>

                                      {/* Actions */}
                                      <div className="flex items-center gap-1.5 pt-1.5 border-t border-border/40">
                                        <Button
                                          size="sm"
                                          variant="default"
                                          onClick={() => handleStartPlay(epVideo)}
                                          className="h-6 flex-1 text-[10px] px-2 gap-1 cursor-pointer bg-primary text-primary-foreground hover:opacity-90 font-medium"
                                        >
                                          <Play className="w-2.5 h-2.5 fill-current" />
                                          <span>{defaultPlayerPref === 'vlc' ? 'Play (VLC)' : 'Play'}</span>
                                        </Button>
                                        {defaultPlayerPref === 'vlc' ? (
                                          <Button
                                            size="sm"
                                            variant="secondary"
                                            onClick={() => handleStartPlay(epVideo, true)}
                                            className="h-6 px-2 text-[10px] gap-1 font-medium cursor-pointer text-primary hover:bg-primary/10 transition-colors"
                                            title="Open in Browser Preview"
                                          >
                                            <span>Preview</span>
                                          </Button>
                                        ) : (
                                          <Button
                                            size="sm"
                                            variant="secondary"
                                            onClick={() => void handlePlayInVlc(epVideo)}
                                            className="h-6 px-2 text-[10px] gap-1 font-medium cursor-pointer text-orange-700 dark:text-orange-400 hover:bg-orange-500/10 transition-colors"
                                            title="Play in VLC"
                                          >
                                            <span>VLC</span>
                                          </Button>
                                        )}
                                        <button
                                          type="button"
                                          onClick={() => handleCopyStreamLink(epVideo)}
                                          className="w-6 h-6 rounded text-muted-foreground hover:text-foreground flex items-center justify-center hover:bg-muted/60 transition-colors cursor-pointer"
                                          title="Copy link"
                                          aria-label={`Copy link for ${ep.displayTitle}`}
                                        >
                                          <Copy className="w-3 h-3" />
                                        </button>
                                      </div>
                                    </div>
                                  </div>
                                );
                              })}
                            </div>
                          )}
                        </div>
                      );
                    })()}
                  </div>
                )
              )}

              {/* Web Series Draft Cards (Stacked Bundles view) */}
              {seriesViewStyle === 'grouped' && (
                webSeriesDrafts.length === 0 ? (
                  <div className="p-12 text-center rounded-2xl border border-dashed border-border/80 bg-card/20 flex flex-col items-center justify-center gap-2">
                    <Tv className="w-10 h-10 text-muted-foreground/40 mb-1" />
                    <p className="text-sm font-semibold text-foreground">No Web Series Detected</p>
                    <p className="text-xs text-muted-foreground max-w-sm">
                      No multi-episode web series naming patterns (e.g. S01E01, Season 1 Ep 2) were found in this channel.
                    </p>
                  </div>
                ) : (
                  <div className="space-y-4">
                    {webSeriesDrafts.map((draft) => {
                      const activeSeasonNum = activeSeasons[draft.id] || draft.seasons[0]?.seasonNumber || 1;
                      const activeSeason = draft.seasons.find((s) => s.seasonNumber === activeSeasonNum) || draft.seasons[0];
                      const isExpanded = expandedSeries[draft.id] !== false;
                      const allSeasonSelected = activeSeason?.episodes.length > 0 && activeSeason.episodes.every((e) => selectedIds.has(e.video.message_id));

                      return (
                        <div
                          key={draft.id}
                          style={{ contentVisibility: 'auto', containIntrinsicSize: 'auto 300px' }}
                          className="rounded-2xl border border-border/80 bg-card/95 overflow-hidden shadow-xs hover:border-primary/40 transition-colors duration-150 ease-out p-4 space-y-3.5"
                        >
                          {/* Show Header */}
                          <div className="flex flex-col md:flex-row items-start md:items-center justify-between gap-3">
                            <div className="flex items-center gap-3 min-w-0">
                              {/* Poster / Thumbnail Lead */}
                              <div className="relative w-14 h-14 rounded-xl overflow-hidden bg-zinc-950 border border-border/60 shrink-0 shadow-sm flex items-center justify-center">
                                {draft.leadThumbUrl ? (
                                  <img
                                    src={draft.leadThumbUrl}
                                    alt=""
                                    aria-hidden="true"
                                    loading="lazy"
                                    className="w-full h-full object-cover"
                                    onError={(e) => {
                                      (e.currentTarget as HTMLElement).style.display = 'none';
                                    }}
                                  />
                                ) : (
                                  <Clapperboard className="w-6 h-6 text-primary/40" />
                                )}
                              </div>

                              <div className="min-w-0">
                                <h4 className="text-sm font-semibold text-foreground truncate" title={draft.seriesTitle}>
                                  {draft.seriesTitle}
                                </h4>
                                <div className="flex items-center gap-1.5 mt-1 text-[11px] text-muted-foreground flex-wrap">
                                  <Badge variant="outline" className="text-[10px] h-4.5 px-1.5 border-primary/30 text-primary font-semibold">
                                    {draft.totalSeasons} {draft.totalSeasons === 1 ? 'Season' : 'Seasons'}
                                  </Badge>
                                  <span>•</span>
                                  <span>{draft.totalEpisodes} Total Episodes</span>
                                  <span>•</span>
                                  <span className="font-mono">{formatBytes(draft.totalBytes)}</span>
                                  {draft.latestDateFormatted && (
                                    <>
                                      <span>•</span>
                                      <span className="flex items-center gap-1 font-mono text-[10px] text-primary">
                                        <Calendar className="w-2.5 h-2.5" />
                                        Latest: {draft.latestDateFormatted}
                                      </span>
                                    </>
                                  )}
                                </div>
                              </div>
                            </div>

                            {/* Show & Season Action Buttons */}
                            {activeSeason && (
                              <div className="flex items-center gap-2 flex-wrap">
                                <Button
                                  size="sm"
                                  variant="default"
                                  onClick={() => handleBingeSeason(draft.seriesTitle, activeSeason)}
                                  className="h-8 px-3 text-xs gap-1.5 font-medium bg-gradient-to-r from-orange-500 to-amber-500 hover:from-orange-600 hover:to-amber-600 text-white shadow-xs cursor-pointer"
                                  title={`Play entire ${activeSeason.seasonLabel} (${activeSeason.episodes.length} episodes) sequentially in desktop VLC`}
                                >
                                  <Play className="w-3 h-3 fill-current" />
                                  <span>Binge {activeSeason.seasonLabel}</span>
                                </Button>

                                <Button
                                  size="sm"
                                  variant="secondary"
                                  onClick={() => handleDownloadSeasonM3u(draft.seriesTitle, activeSeason)}
                                  className="h-8 px-2.5 text-xs gap-1 cursor-pointer"
                                  title={`Download ${activeSeason.seasonLabel} M3U playlist file`}
                                >
                                  <Download className="w-3 h-3" />
                                  <span>Playlist</span>
                                </Button>

                                <Button
                                  size="sm"
                                  variant="outline"
                                  onClick={() => handleSelectSeason(activeSeason)}
                                  className={`h-8 px-2 text-xs gap-1 cursor-pointer ${allSeasonSelected ? 'bg-primary/10 text-primary border-primary/40' : ''
                                    }`}
                                  title="Toggle batch selection for all episodes in this season"
                                >
                                  <CheckSquare className="w-3 h-3" />
                                  <span>{allSeasonSelected ? 'Deselect Season' : 'Select Season'}</span>
                                </Button>

                                <button
                                  onClick={() => toggleExpandSeries(draft.id)}
                                  className="text-xs text-muted-foreground hover:text-foreground flex items-center gap-1 px-2 py-1 rounded-md hover:bg-muted/50 transition-colors cursor-pointer"
                                  title="Toggle episode drawer"
                                >
                                  {isExpanded ? <ChevronUp className="w-3.5 h-3.5" /> : <ChevronDown className="w-3.5 h-3.5" />}
                                  <span>{isExpanded ? 'Hide' : 'Episodes'}</span>
                                </button>
                              </div>
                            )}
                          </div>

                          {/* Season Tabs Selector */}
                          {draft.seasons.length > 0 && (
                            <div className="flex items-center gap-1.5 overflow-x-auto pb-1 scrollbar-none pt-1 border-t border-border/40">
                              {draft.seasons.map((season) => {
                                const isActive = season.seasonNumber === activeSeasonNum;
                                return (
                                  <button
                                    type="button"
                                    key={season.seasonNumber}
                                    onClick={() => setActiveSeasons((prev) => ({ ...prev, [draft.id]: season.seasonNumber }))}
                                    className={`text-xs px-3 py-1.5 rounded-lg transition-colors duration-150 ease-out cursor-pointer flex items-center gap-1.5 font-medium shrink-0 ${isActive
                                        ? 'bg-primary text-primary-foreground font-semibold shadow-xs'
                                        : 'bg-muted/40 text-muted-foreground hover:bg-muted hover:text-foreground'
                                      }`}
                                  >
                                    <span>{season.seasonLabel}</span>
                                    <span className={`text-[10px] font-mono px-1 py-0.2 rounded shrink-0 ${isActive ? 'bg-primary-foreground/15 text-primary-foreground' : 'bg-muted text-muted-foreground'}`}>
                                      {season.totalEpisodes} {season.totalEpisodes === 1 ? 'EP' : 'EPs'}
                                    </span>
                                    <span className="text-[10px] opacity-75 font-mono">
                                      {formatBytes(season.totalBytes)}
                                    </span>
                                  </button>
                                );
                              })}
                            </div>
                          )}

                          {/* Expandable Episode Drawer */}
                          {isExpanded && activeSeason && (
                            <div className="pt-2">
                              {/* Horizontal Episode Track */}
                              <div className="flex items-stretch gap-3 overflow-x-auto pb-3 scrollbar-thin scroll-smooth">
                                {activeSeason.episodes.map((ep) => {
                                  const epVideo = ep.video;
                                  const epThumb = getCinemaThumbUrl(epVideo, scope);
                                  const isEpSelected = selectedIds.has(epVideo.message_id);

                                  return (
                                    <div
                                      key={`${epVideo.chat_id}_${epVideo.message_id}`}
                                      onClickCapture={handleCardSelectCapture(epVideo.message_id)}
                                      role={isSelectionMode ? 'checkbox' : undefined}
                                      aria-checked={isSelectionMode ? isEpSelected : undefined}
                                      style={{ contain: 'layout style paint' }}
                                      className={`relative w-64 sm:w-72 shrink-0 rounded-xl border bg-background/85 hover:bg-accent/55 p-2.5 transition-colors duration-150 ease-out flex flex-col justify-between shadow-xs group ${isSelectionMode ? 'cursor-pointer select-none' : ''
                                        } ${isEpSelected
                                          ? 'border-primary ring-2 ring-primary/40 bg-primary/10'
                                          : isSelectionMode
                                            ? 'border-border/80 hover:border-primary/70 hover:bg-primary/5'
                                            : 'border-border/60 hover:border-primary/40'
                                        }`}
                                    >
                                      {/* Episode Thumbnail Frame */}
                                      <div className="relative aspect-video rounded-lg overflow-hidden bg-zinc-950 flex items-center justify-center">
                                        {/* Fallback */}
                                        <div className="absolute inset-0 flex items-center justify-center bg-zinc-900 pointer-events-none z-0">
                                          <Film className="w-6 h-6 text-zinc-600" />
                                        </div>

                                        <img
                                          src={epThumb}
                                          alt=""
                                          aria-hidden="true"
                                          loading="lazy"
                                          className="relative z-[1] w-full h-full object-cover transition-transform group-hover:scale-105 duration-300"
                                          onError={(e) => {
                                            (e.currentTarget as HTMLElement).style.display = 'none';
                                          }}
                                        />

                                        {isSelectionMode && (
                                          <div
                                            className={`absolute top-1.5 right-1.5 z-30 w-5 h-5 rounded-md border flex items-center justify-center shadow-sm ${isEpSelected
                                                ? 'bg-primary border-primary text-primary-foreground'
                                                : 'bg-black/65 border-white/50 text-transparent'
                                              }`}
                                          >
                                            <Check className="w-3 h-3 stroke-[3]" />
                                          </div>
                                        )}

                                        {/* Badges Overlay */}
                                        <div className="absolute top-1.5 left-1.5 z-10 flex items-center gap-1">
                                          <span className="px-1.5 py-0.5 rounded text-[9px] font-mono font-bold uppercase bg-primary text-primary-foreground shadow-xs">
                                            {ep.episodeLabel}
                                          </span>
                                        </div>

                                        <div className="absolute bottom-1.5 right-1.5 z-10">
                                          <span className="px-1.5 py-0.5 rounded text-[9px] font-mono bg-black/80 text-white">
                                            {ep.durationFormatted}
                                          </span>
                                        </div>

                                        {/* Play Hover Overlay */}
                                        <div
                                          className="absolute inset-0 bg-black/40 opacity-0 group-hover:opacity-100 transition-opacity flex items-center justify-center z-20 pointer-events-none"
                                        >
                                          <button
                                            type="button"
                                            onClick={(e) => {
                                              e.stopPropagation();
                                              handleStartPlay(epVideo);
                                            }}
                                            aria-label={`Play ${ep.displayTitle}`}
                                            className="w-10 h-10 rounded-full bg-primary text-primary-foreground flex items-center justify-center shadow-lg group-hover:scale-110 transition-transform cursor-pointer pointer-events-auto"
                                            title={defaultPlayerPref === 'vlc' ? 'Play in VLC (Default)' : 'Open in Browser Preview (Default)'}
                                          >
                                            <Play className="w-4 h-4 fill-current ml-0.5" />
                                          </button>
                                        </div>
                                      </div>

                                      {/* Episode Info */}
                                      <div className="pt-2 space-y-1.5 flex-1 flex flex-col justify-between">
                                        <div>
                                          <div className="flex items-center justify-between gap-1.5">
                                            <button
                                              type="button"
                                              onClick={() => handleStartPlay(epVideo)}
                                              className="text-left text-xs font-semibold text-foreground line-clamp-1 hover:text-primary transition-colors cursor-pointer min-w-0 flex-1"
                                              title={ep.displayTitle}
                                            >
                                              {ep.displayTitle}
                                            </button>
                                          </div>
                                          <div className="flex items-center justify-between text-[10px] text-muted-foreground font-mono mt-1">
                                            <span>{ep.sizeFormatted}</span>
                                            {ep.formattedDate && (
                                              <span className="flex items-center gap-1">
                                                <Calendar className="w-2.5 h-2.5 text-muted-foreground/60" />
                                                {ep.formattedDate}
                                              </span>
                                            )}
                                          </div>
                                          {renderAllChatsBadges(epVideo, scope)}
                                        </div>

                                        {/* Episode Actions */}
                                        <div className="flex items-center gap-1.5 pt-1.5 border-t border-border/40">
                                          <Button
                                            size="sm"
                                            variant="default"
                                            onClick={() => handleStartPlay(epVideo)}
                                            className="h-6 flex-1 text-[10px] px-2 gap-1 cursor-pointer bg-primary text-primary-foreground hover:opacity-90 font-medium"
                                          >
                                            <Play className="w-2.5 h-2.5 fill-current" />
                                            <span>{defaultPlayerPref === 'vlc' ? 'Play (VLC)' : 'Play'}</span>
                                          </Button>
                                          {defaultPlayerPref === 'vlc' ? (
                                            <Button
                                              size="sm"
                                              variant="secondary"
                                              onClick={() => handleStartPlay(epVideo, true)}
                                              className="h-6 px-2 text-[10px] gap-1 font-medium cursor-pointer text-primary hover:bg-primary/10 transition-colors"
                                              title="Open in Browser Preview"
                                            >
                                              <span>Preview</span>
                                            </Button>
                                          ) : (
                                            <Button
                                              size="sm"
                                              variant="secondary"
                                              onClick={() => void handlePlayInVlc(epVideo)}
                                              className="h-6 px-2 text-[10px] gap-1 font-medium cursor-pointer text-orange-700 dark:text-orange-400 hover:bg-orange-500/10 transition-colors"
                                              title="Play in desktop VLC"
                                            >
                                              <span>VLC</span>
                                            </Button>
                                          )}
                                          <button
                                            type="button"
                                            onClick={() => handleCopyStreamLink(epVideo)}
                                            className="w-6 h-6 rounded text-muted-foreground hover:text-foreground flex items-center justify-center hover:bg-muted/60 transition-colors cursor-pointer"
                                            title="Copy direct stream link"
                                            aria-label={`Copy link for ${ep.displayTitle}`}
                                          >
                                            <Copy className="w-3 h-3" />
                                          </button>
                                        </div>
                                      </div>
                                    </div>
                                  );
                                })}
                              </div>
                            </div>
                          )}
                        </div>
                      );
                    })}
                  </div>
                )
              )}
            </div>
          )}

          {/* Videos Grid / Table Content (Shown when in all, hd, or flat mode for series/movies) */}
          {((filter !== 'series' && filter !== 'movies') || (filter === 'series' && webSeriesDrafts.length === 0)) && (
            <>
              {loading && videos.length === 0 ? (
                <div className="space-y-3">
                  <div className="rounded-xl border border-border/60 bg-card/60 px-3.5 py-2.5 space-y-1.5">
                    <div className="flex items-center justify-between text-[11px] font-mono text-muted-foreground">
                      <span>Loading Telegram media catalog...</span>
                      <span className="text-primary animate-pulse">Syncing</span>
                    </div>
                    <div
                      role="progressbar"
                      aria-label="Loading Telegram media catalog"
                      className="w-full h-1.5 rounded-full bg-muted overflow-hidden"
                    >
                      <div className="h-full rounded-full bg-gradient-to-r from-primary via-sky-400 to-primary tg-progress-indeterminate" />
                    </div>
                  </div>
                  <div className={uniformGridClass}>
                    {Array.from({ length: 8 }).map((_, i) => (
                      <div key={i} className="h-full rounded-2xl border border-border/60 bg-card/40 overflow-hidden space-y-3 p-3">
                        <Skeleton className="w-full aspect-video rounded-xl" />
                        <Skeleton className="h-4 w-3/4 rounded" />
                        <Skeleton className="h-3 w-1/2 rounded" />
                        <div className="grid grid-cols-3 gap-2 pt-2">
                          <Skeleton className="h-7 rounded" />
                          <Skeleton className="h-7 rounded" />
                          <Skeleton className="h-7 rounded" />
                        </div>
                      </div>
                    ))}
                  </div>
                </div>
              ) : filteredVideos.length === 0 ? (
                <div className="p-16 text-center rounded-2xl border border-dashed border-border/80 bg-card/20 flex flex-col items-center justify-center gap-2">
                  <Film className="w-10 h-10 text-muted-foreground/40 mb-1" />
                  <p className="text-sm font-semibold text-foreground">No Videos Found</p>
                  <p className="text-xs text-muted-foreground max-w-sm">
                    No video files found matching your search. Choose a different Telegram channel or click Sync.
                  </p>
                </div>
              ) : viewMode !== 'files' ? (
                <div
                  id="cinema-media-grid"
                  ref={setGridContainerEl}
                  data-grid-cols={gridMetrics.cols}
                  data-card-width={gridMetrics.cardWidth}
                  className="w-full cinema-date-panels-flow"
                >
                  {packedDateRows.map((row, rowIdx) => {
                    return (
                      <div
                        key={row.chunks.map((c) => c.sliceKey).join('|') || `row-${rowIdx}`}
                        data-date-row={rowIdx}
                        data-row-cols={gridMetrics.cols}
                        className="cinema-date-row"
                        style={{ gap: `${gridMetrics.gap}px`, contentVisibility: 'auto', containIntrinsicSize: 'auto 340px' }}
                      >
                        {row.chunks.map((chunk) => {
                          const { group, videos: chunkVideos, sliceKey, isContinuation, totalCount } = chunk;
                          const groupSelected = chunkVideos.length > 0 && chunkVideos.every((v) => selectedIds.has(v.message_id));
                          const count = chunkVideos.length;
                          const isSoloRow = row.chunks.length === 1;
                          const isFullPanel = (isSoloRow && count >= gridMetrics.cols) || gridMetrics.cols <= 1;
                          const panelCols = isFullPanel ? gridMetrics.cols : count;
                          const isSingleCardNarrow = !isFullPanel && panelCols === 1 && gridMetrics.cols > 1;
                          const panelWidth =
                            CINEMA_PANEL_CHROME_X +
                            panelCols * gridMetrics.cardWidth +
                            Math.max(0, panelCols - 1) * gridMetrics.gap;
                          const panelStyle: React.CSSProperties =
                            gridMetrics.cols <= 1
                              ? { width: '100%', flex: '1 1 100%' }
                              : { width: `${panelWidth}px`, flex: `0 0 ${panelWidth}px` };
                          const innerGridStyle: React.CSSProperties = {
                            gridTemplateColumns: `repeat(${panelCols}, ${gridMetrics.cardWidth}px)`,
                            columnGap: `${gridMetrics.gap}px`,
                            rowGap: `${gridMetrics.gap}px`,
                            width: gridMetrics.cols <= 1 ? '100%' : 'fit-content',
                          };

                          return (
                            <div
                              key={sliceKey}
                              data-date-container={sliceKey}
                              data-date-key={group.key}
                              data-date-count={count}
                              data-date-total-count={totalCount}
                              data-panel-cols={panelCols}
                              data-panel-full={isFullPanel ? 'true' : 'false'}
                              data-panel-continuation={isContinuation ? 'true' : 'false'}
                              style={{ ...panelStyle, contain: 'layout style' }}
                              className="cinema-date-panel rounded-2xl border border-border/60 bg-card/90 overflow-hidden shadow-xs flex flex-col"
                            >
                              {/* Date Container Header (matching h-10 bar for continuation panels so row cards align) */}
                              <div
                                data-date-marker={!isContinuation ? group.key : undefined}
                                data-date-continuation-header={isContinuation ? 'true' : undefined}
                                className={`cinema-date-header h-10 shrink-0 ${isSingleCardNarrow ? 'px-2.5' : 'px-3.5'} ${isContinuation
                                    ? 'bg-muted/25 border-b border-border/50'
                                    : 'bg-gradient-to-r from-emerald-500/15 via-card/85 to-card/70 border-b border-emerald-500/25'
                                  } flex items-center justify-between gap-1.5 select-none`}
                              >
                                <div className="flex items-center gap-1.5 min-w-0 flex-1 overflow-hidden">
                                  <span
                                    className={`rounded-full shrink-0 ${isContinuation
                                        ? 'w-2 h-2 bg-emerald-500/45'
                                        : 'w-2.5 h-2.5 bg-emerald-500 shadow-xs shadow-emerald-500/40'
                                      }`}
                                  />
                                  <span
                                    className={`text-sm truncate ${isContinuation
                                        ? 'font-semibold text-muted-foreground'
                                        : 'font-bold text-foreground'
                                      }`}
                                    title={isContinuation ? `${group.label} (cont.)` : group.label}
                                  >
                                    {group.label}
                                  </span>
                                  {isContinuation ? (
                                    !isSingleCardNarrow && (
                                      <span className="text-[11px] text-muted-foreground/60 font-medium shrink-0">
                                        cont.
                                      </span>
                                    )
                                  ) : (
                                    !isSingleCardNarrow && group.subLabel && (
                                      <span className="text-xs text-muted-foreground/70 font-mono hidden sm:inline shrink-0">
                                        {group.subLabel}
                                      </span>
                                    )
                                  )}
                                </div>

                                {isSelectionMode && (
                                  <button
                                    type="button"
                                    onClick={(e) => {
                                      e.stopPropagation();
                                      const vIds = chunkVideos.map((v) => v.message_id);
                                      const allSel = vIds.every((id) => selectedIds.has(id));
                                      setSelectedIds((prev) => {
                                        const next = new Set(prev);
                                        if (allSel) {
                                          vIds.forEach((id) => next.delete(id));
                                        } else {
                                          vIds.forEach((id) => next.add(id));
                                        }
                                        return next;
                                      });
                                    }}
                                    title={groupSelected ? `Deselect all in ${group.label}` : `Select all in ${group.label}`}
                                    aria-label={groupSelected ? `Deselect all ${chunkVideos.length} files in ${group.label}` : `Select all ${chunkVideos.length} files in ${group.label}`}
                                    className={`h-6 ${isSingleCardNarrow ? 'px-1.5' : 'px-2'} text-[10px] font-semibold shrink-0 rounded-lg cursor-pointer transition-colors ${groupSelected
                                        ? 'bg-emerald-500/15 text-emerald-700 dark:text-emerald-400 border border-emerald-500/40 hover:bg-emerald-500/25'
                                        : 'bg-muted/50 text-muted-foreground hover:text-foreground hover:bg-muted border border-border/50'
                                      }`}
                                  >
                                    {groupSelected ? 'Deselect all' : 'Select all'}
                                  </button>
                                )}
                              </div>

                              {/* Cards Grid Inside Date Container */}
                              <div className="p-1.5 grid items-stretch flex-1" style={innerGridStyle}>
                                {chunkVideos.map((video) => {
                                  const media = visibleMediaInfoMap.get(`${video.chat_id}_${video.message_id}`) || parseMediaInfo(video.filename);
                                  const cardDensity = CINEMA_CARD_DENSITY_STYLES[viewMode === 'fit' || viewMode === 'large' ? viewMode : 'dense'];
                                  const thumbUrl = getCinemaThumbUrl(video, scope);
                                  const isSelected = selectedIds.has(video.message_id);
                                  const fileSize = video.size || video.file_size || 0;
                                  const resolution =
                                    media.resolution ||
                                    video.resolution ||
                                    (video.height
                                      ? (video.height >= 2160
                                        ? '4K'
                                        : video.height >= 1080
                                          ? '1080p'
                                          : video.height >= 720
                                            ? '720p'
                                            : `${video.height}p`)
                                      : null);

                                  return (
                                    <div
                                      key={`${video.chat_id}_${video.message_id}`}
                                      data-date-group={group.key}
                                      onClickCapture={handleCardSelectCapture(video.message_id)}
                                      role={isSelectionMode ? 'checkbox' : undefined}
                                      aria-checked={isSelectionMode ? isSelected : undefined}
                                      style={{ contain: 'layout style paint' }}
                                      className={`group relative rounded-2xl border bg-card/95 overflow-hidden shadow-xs transition-colors duration-150 ease-out flex flex-col justify-between cinema-media-card ${isSelectionMode ? 'cursor-pointer select-none' : ''
                                        } ${isSelected
                                          ? 'border-primary ring-2 ring-primary/40 bg-primary/10'
                                          : isSelectionMode
                                            ? 'border-border/80 hover:border-primary/70 hover:bg-primary/5'
                                            : 'border-border/70 hover:border-primary/50'
                                        }`}
                                    >
                                      <div
                                        role="button"
                                        tabIndex={0}
                                        aria-label={isSelectionMode ? `Toggle selection for ${media.cleanTitle}` : `Play ${media.cleanTitle}`}
                                        onKeyDown={(e) => {
                                          if (e.key === 'Enter' || e.key === ' ') {
                                            e.preventDefault();
                                            if (isSelectionMode) {
                                              toggleSelectVideo(video.message_id);
                                            } else {
                                              handleStartPlay(video);
                                            }
                                          }
                                        }}
                                        className="relative aspect-video bg-zinc-950/90 overflow-hidden flex items-center justify-center cursor-pointer shrink-0 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-primary"
                                        onClick={() => handleStartPlay(video)}
                                      >
                                        <div className="absolute inset-0 flex items-center justify-center bg-gradient-to-br from-zinc-900 via-zinc-950 to-zinc-900 pointer-events-none z-0">
                                          <Clapperboard className="w-8 h-8 text-primary/30" />
                                        </div>

                                        <img
                                          src={thumbUrl}
                                          alt=""
                                          aria-hidden="true"
                                          loading="lazy"
                                          decoding="async"
                                          className="relative z-[1] w-full h-full object-cover transition-transform duration-300 group-hover:scale-105"
                                          onError={(e) => {
                                            (e.currentTarget as HTMLElement).style.display = 'none';
                                          }}
                                        />

                                        <div className="absolute inset-0 bg-gradient-to-t from-black/85 via-black/20 to-transparent pointer-events-none z-10" />
                                        <div className="absolute inset-0 bg-black/50 opacity-0 group-hover:opacity-100 transition-opacity pointer-events-none z-20" />

                                        <div className="absolute top-2.5 left-2.5 right-2.5 flex items-center justify-between gap-1.5 z-40">
                                          <div className="flex items-center gap-1 flex-wrap min-w-0">
                                            {isSelectionMode && (
                                              <span
                                                className={`w-5 h-5 rounded-md border flex items-center justify-center shadow-sm shrink-0 ${isSelected
                                                    ? 'bg-primary border-primary text-primary-foreground'
                                                    : 'bg-black/65 border-white/50 text-transparent'
                                                  }`}
                                              >
                                                <Check className="w-3 h-3 stroke-[3]" />
                                              </span>
                                            )}
                                            {resolution && (
                                              <span className="px-1.5 py-0.5 rounded text-[10px] font-extrabold uppercase bg-emerald-600 text-white shadow-xs tracking-wider">
                                                {resolution}
                                              </span>
                                            )}
                                            {media.audio && (
                                              <span className="px-1.5 py-0.5 rounded text-[10px] font-semibold uppercase bg-black/75 text-emerald-400 border border-emerald-500/30">
                                                {media.audio}
                                              </span>
                                            )}
                                            {media.season ? (
                                              <span className="px-1.5 py-0.5 rounded text-[10px] font-mono font-bold uppercase bg-primary text-primary-foreground shadow-xs">
                                                {media.season}
                                              </span>
                                            ) : !media.episode && media.seasonEpisode ? (
                                              <span className="px-1.5 py-0.5 rounded text-[10px] font-mono font-bold uppercase bg-primary text-primary-foreground shadow-xs">
                                                {media.seasonEpisode}
                                              </span>
                                            ) : null}
                                          </div>
                                          {media.episode && (
                                            <span className="shrink-0 px-1.5 py-0.5 rounded text-[10px] font-mono font-bold uppercase bg-primary text-primary-foreground shadow-xs">
                                              {media.episode}
                                            </span>
                                          )}
                                        </div>

                                        <div className="absolute bottom-2.5 left-2.5 right-2.5 text-[10px] flex items-center justify-between z-20">
                                          <span className="font-mono text-zinc-300 font-medium bg-black/75 px-1.5 py-0.5 rounded border border-white/10">
                                            {formatBytes(fileSize)}
                                          </span>
                                          <span className="px-1.5 py-0.5 rounded-md font-mono font-medium bg-black/80 text-white border border-white/10">
                                            {formatDuration(video.duration)}
                                          </span>
                                        </div>

                                        {(() => {
                                          const cardProg = getWatchProgress(video.chat_id, video.message_id);
                                          const cardPct = cardProg ? (cardProg.percent !== undefined ? cardProg.percent : (cardProg.progress_percent !== undefined ? Math.round(cardProg.progress_percent) : 0)) : 0;
                                          if (cardPct <= 0) return null;
                                          const progressColor = cardPct >= 80 ? 'bg-emerald-400' : cardPct >= 40 ? 'bg-amber-400' : 'bg-sky-400';
                                          return (
                                            <div className="absolute bottom-0 left-0 right-0 h-1.5 bg-black/70 z-20 overflow-hidden">
                                              <div
                                                className={`${progressColor} h-full rounded-r transition-[width] duration-150 ease-out`}
                                                style={{ width: `${Math.max(5, cardPct)}%` }}
                                                title={`Watched: ${cardPct}%${cardProg?.last_chunk_index ? ` • Chunk #${cardProg.last_chunk_index}` : ''}`}
                                              />
                                            </div>
                                          );
                                        })()}
                                      </div>

                                      <div className={`${cardDensity.body} flex-1 flex flex-col justify-between`}>
                                        <div>
                                          <div className="flex items-center justify-between gap-1.5 min-w-0">
                                            <button
                                              type="button"
                                              className={`text-left ${cardDensity.title} font-semibold text-foreground line-clamp-1 leading-tight hover:text-primary transition-colors cursor-pointer min-w-0 flex-1`}
                                              title={video.filename}
                                              onClick={() => handleStartPlay(video)}
                                            >
                                              {media.cleanTitle}
                                            </button>
                                          </div>
                                          {renderAllChatsBadges(video, scope)}
                                        </div>

                                        <div className={`flex items-center ${cardDensity.actionRow} border-t border-border/40`}>
                                          {defaultPlayerPref === 'vlc' ? (
                                            <Button
                                              size="sm"
                                              variant="secondary"
                                              onClick={() => handleStartPlay(video, true)}
                                              aria-label={`Open ${media.cleanTitle} in Browser Preview`}
                                              className={`${cardDensity.actionBtn} text-primary hover:bg-primary/10`}
                                              title="Open in Browser Preview"
                                            >
                                              <Play className={cardDensity.actionIcon} />
                                              <span className="truncate">Preview</span>
                                            </Button>
                                          ) : (
                                            <Button
                                              size="sm"
                                              variant="secondary"
                                              onClick={() => void handlePlayInVlc(video)}
                                              disabled={launchingVlcId === `${video.chat_id}_${video.message_id}`}
                                              aria-label={`Play ${media.cleanTitle} in desktop VLC`}
                                              className={`${cardDensity.actionBtn} text-orange-700 dark:text-orange-400 hover:bg-orange-500/10`}
                                              title="Play in Desktop VLC"
                                            >
                                              {launchingVlcId === `${video.chat_id}_${video.message_id}` ? (
                                                <>
                                                  <Loader2 className={`${cardDensity.actionIcon} animate-spin`} />
                                                  <span className="truncate">VLC...</span>
                                                </>
                                              ) : (
                                                <>
                                                  <svg className={cardDensity.actionIcon} viewBox="0 0 24 24" fill="none" xmlns="http://www.w3.org/2000/svg">
                                                    <path d="M12 2L9.5 9H14.5L12 2Z" fill="#FF8800" />
                                                    <path d="M8.5 12L6 18H18L15.5 12H8.5Z" fill="#FF6600" />
                                                    <path d="M5 20C5 20 4 22 5.5 22H18.5C20 22 19 20 19 20H5Z" fill="#FF6600" />
                                                    <path d="M9.5 9L8.5 12H15.5L14.5 9H9.5Z" fill="#FF7700" />
                                                  </svg>
                                                  <span className="truncate">VLC</span>
                                                </>
                                              )}
                                            </Button>
                                          )}

                                          <Button
                                            size="sm"
                                            variant="secondary"
                                            onClick={() => void handleTriggerFdm(video)}
                                            aria-label={`Send ${media.cleanTitle} to FDM Downloader`}
                                            className={`${cardDensity.actionBtn} text-emerald-700 dark:text-emerald-400 hover:bg-emerald-500/10`}
                                            title="Send to FDM Downloader"
                                          >
                                            <ExternalLink className={cardDensity.actionIcon} />
                                            <span className="truncate">FDM</span>
                                          </Button>

                                          <Button
                                            size="sm"
                                            variant="secondary"
                                            asChild
                                            className={`${cardDensity.actionBtn} text-sky-700 dark:text-sky-400 hover:bg-sky-500/10`}
                                            title="Direct File Download"
                                          >
                                            <a
                                              href={`/dl/${encodeURIComponent(String(video.chat_id))}/${video.message_id}/${encodeURIComponent(video.filename)}`}
                                              download={video.filename}
                                              aria-label={`Download ${media.cleanTitle}`}
                                              onClick={(e) => void handleDirectDownload(e, video)}
                                            >
                                              <Download className={cardDensity.actionIcon} />
                                              <span className="truncate">DL</span>
                                            </a>
                                          </Button>

                                          <DropdownMenu>
                                            <DropdownMenuTrigger asChild>
                                              <Button
                                                size="sm"
                                                variant="ghost"
                                                aria-label={`More media options for ${media.cleanTitle}`}
                                                className={`${cardDensity.moreBtn} text-muted-foreground hover:text-foreground hover:bg-muted/60 cursor-pointer`}
                                              >
                                                <MoreVertical className="w-4 h-4" />
                                              </Button>
                                            </DropdownMenuTrigger>
                                            <DropdownMenuContent align="end" className="w-56 bg-card border-border shadow-md">
                                              <DropdownMenuItem
                                                onClick={() => setQrModalVideo(video)}
                                                className="cursor-pointer gap-2 py-2 text-xs"
                                              >
                                                <QrCode className="w-4 h-4 text-amber-600 dark:text-amber-400 shrink-0" />
                                                <span>Mobile / TV (QR Code)</span>
                                              </DropdownMenuItem>
                                              <DropdownMenuSeparator className="bg-border/50" />
                                              <DropdownMenuItem
                                                onClick={() => handleCopyStreamLink(video)}
                                                className="cursor-pointer gap-2 py-2 text-xs"
                                              >
                                                <Copy className="w-4 h-4 text-muted-foreground shrink-0" />
                                                <span>Copy Direct Stream URL</span>
                                              </DropdownMenuItem>
                                            </DropdownMenuContent>
                                          </DropdownMenu>
                                        </div>
                                      </div>
                                    </div>
                                  );
                                })}
                              </div>
                            </div>
                          );
                        })}
                      </div>
                    );
                  })}
                </div>
              ) : (
                /* Files Explorer Table View */
                <div className="rounded-2xl border border-border/70 bg-card/90 overflow-hidden shadow-xs">
                  <div className="overflow-x-auto">
                    <table className="w-full text-left text-xs">
                      <thead className="bg-muted/40 border-b border-border text-muted-foreground font-semibold">
                        <tr>
                          <th className="py-2 px-2.5 w-10 text-center">
                            <button
                              type="button"
                              onClick={handleSelectAll}
                              className="w-4 h-4 rounded border border-muted-foreground/40 inline-flex items-center justify-center cursor-pointer"
                              title="Select / Deselect All Filtered Videos"
                              aria-label="Select or deselect all filtered videos"
                            >
                              {allFilteredSelected && (
                                <Check className="w-3 h-3 text-primary stroke-[3]" />
                              )}
                            </button>
                          </th>
                          <th className="py-2 px-2.5">Title & Media Details</th>
                          <th className="py-2 px-2.5 w-28">Format / Quality</th>
                          <th className="py-2 px-2.5 w-24">Duration</th>
                          <th className="py-2 px-2.5 w-24">Size</th>
                          <th className="py-2 px-2.5 w-28">Date</th>
                          <th className="py-2 px-2.5 w-44 text-right">Actions</th>
                        </tr>
                      </thead>
                      <tbody className="divide-y divide-border/40">
                        {visibleDateGroups.map((group) => {
                          const groupSelected = group.videos.length > 0 && group.videos.every((v) => selectedIds.has(v.message_id));
                          return (
                            <React.Fragment key={`date-group-table-${group.key}`}>
                              {/* Date Break Line in Table */}
                              <tr className="bg-muted/15 select-none hover:bg-muted/15">
                                <td colSpan={7} className="py-1.5 px-3">
                                  <div className="flex items-center justify-start sm:justify-center gap-2">
                                    <div className="hidden sm:block h-px flex-1 bg-gradient-to-r from-transparent via-border to-border/70" />
                                    <div className="sticky left-2 w-fit max-w-[calc(100vw-3.5rem)] sm:max-w-full sm:static flex flex-wrap items-center gap-1.5 px-2.5 py-1 rounded-2xl sm:rounded-full text-xs font-semibold bg-card/95 text-foreground border border-border shadow-xs">
                                      <Calendar className="w-3 h-3 text-primary shrink-0" />
                                      <span>{group.label}</span>
                                      {group.subLabel && (
                                        <span className="text-[10px] text-muted-foreground font-mono font-normal">({group.subLabel})</span>
                                      )}
                                      <span className="text-[10px] text-muted-foreground font-mono bg-muted/60 px-1.5 py-0.2 rounded-full font-normal">
                                        {group.videos.length} {group.videos.length === 1 ? 'file' : 'files'} • {formatBytes(group.totalSize)}
                                      </span>
                                      <button
                                        type="button"
                                        onClick={() => handleToggleSelectDateGroup(group.videos)}
                                        title={groupSelected ? `Deselect all on ${group.label}` : `Select all on ${group.label}`}
                                        aria-label={groupSelected ? `Deselect all on ${group.label}` : `Select all on ${group.label}`}
                                        className={`ml-1 px-1.5 py-0.2 rounded text-[10px] font-mono transition-colors cursor-pointer border ${groupSelected
                                            ? 'bg-primary text-primary-foreground border-primary font-bold'
                                            : 'bg-muted/40 text-muted-foreground hover:text-foreground border-border/60 hover:bg-muted'
                                          }`}
                                      >
                                        {groupSelected ? 'Deselect' : 'Select'}
                                      </button>
                                    </div>
                                    <div className="hidden sm:block h-px flex-1 bg-gradient-to-l from-transparent via-border to-border/70" />
                                  </div>
                                </td>
                              </tr>

                              {/* Infinite Video Rows for this Date */}
                              {group.videos.map((video) => {
                                const media = visibleMediaInfoMap.get(`${video.chat_id}_${video.message_id}`) || parseMediaInfo(video.filename);
                                const isSelected = selectedIds.has(video.message_id);
                                const fileSize = video.size || video.file_size || 0;
                                const resolution =
                                  media.resolution ||
                                  video.resolution ||
                                  (video.height
                                    ? (video.height >= 2160
                                      ? '4K'
                                      : video.height >= 1080
                                        ? '1080p'
                                        : video.height >= 720
                                          ? '720p'
                                          : `${video.height}p`)
                                    : null);
                                const ext = (video.filename.split('.').pop() || '').toUpperCase();

                                return (
                                  <tr
                                    key={`${video.chat_id}_${video.message_id}`}
                                    style={{ contentVisibility: 'auto', containIntrinsicSize: '0 38px' }}
                                    className={`hover:bg-muted/30 transition-colors ${isSelected ? 'bg-primary/5' : ''
                                      }`}
                                  >
                                    <td className="py-1.5 px-2.5 text-center">
                                      <button
                                        onClick={(e) => {
                                          e.stopPropagation();
                                          toggleSelectVideo(video.message_id);
                                        }}
                                        className={`w-3.5 h-3.5 rounded inline-flex items-center justify-center transition-colors duration-150 ease-out cursor-pointer ${isSelected
                                            ? 'bg-primary text-primary-foreground'
                                            : 'border border-border hover:border-primary'
                                          }`}
                                      >
                                        {isSelected ? <Check className="w-2.5 h-2.5 stroke-[3]" /> : null}
                                      </button>
                                    </td>

                                    <td className="py-1.5 px-2.5">
                                      <div className="font-semibold text-foreground flex items-center gap-2">
                                        <span className="truncate max-w-sm">{media.cleanTitle}</span>
                                        {media.year && (
                                          <span className="text-[10px] font-mono text-muted-foreground bg-muted px-1.5 py-0.2 rounded shrink-0">
                                            {media.year}
                                          </span>
                                        )}
                                        {media.seasonEpisode && (
                                          <Badge variant="outline" className="text-[9px] px-1 py-0 h-4 border-primary/30 text-primary shrink-0">
                                            {media.seasonEpisode}
                                          </Badge>
                                        )}
                                      </div>
                                      <div className="text-[10px] text-muted-foreground/60 truncate max-w-md font-mono" title={video.filename}>
                                        {video.filename}
                                      </div>
                                      {renderAllChatsBadges(video, scope)}
                                    </td>

                                    <td className="py-1.5 px-2.5">
                                      <div className="flex items-center gap-1 flex-wrap">
                                        {ext && (
                                          <span className="px-1 py-0.2 rounded text-[9px] font-mono font-bold bg-muted/80 text-foreground border border-border/70">
                                            {ext}
                                          </span>
                                        )}
                                        {resolution && (
                                          <span className="px-1 py-0.2 rounded text-[9px] font-extrabold uppercase bg-emerald-500/15 text-emerald-700 dark:text-emerald-400 border border-emerald-500/30">
                                            {resolution}
                                          </span>
                                        )}
                                        {media.audio && (
                                          <span className="px-1 py-0.2 rounded text-[9px] font-medium bg-muted text-muted-foreground">
                                            {media.audio}
                                          </span>
                                        )}
                                        {!ext && !resolution && !media.audio && (
                                          <span className="text-muted-foreground text-[10px]">--</span>
                                        )}
                                      </div>
                                    </td>

                                    <td className="py-1.5 px-2.5 font-mono text-muted-foreground">
                                      {formatDuration(video.duration)}
                                    </td>

                                    <td className="py-1.5 px-2.5 font-mono font-medium text-foreground">
                                      {formatBytes(fileSize)}
                                    </td>

                                    <td className="py-1.5 px-2.5 font-mono text-muted-foreground whitespace-nowrap">
                                      {formatMediaDate(video.date) || '--'}
                                    </td>

                                    <td className="py-1.5 px-2.5 text-right">
                                      <div className="inline-flex items-center gap-1.5">
                                        <Button
                                          size="sm"
                                          variant="default"
                                          onClick={() => handleStartPlay(video, true)}
                                          className="h-6 text-[11px] px-2 gap-1 cursor-pointer font-medium bg-primary text-primary-foreground hover:opacity-90"
                                          title="Stream in Browser (Auto-Resumes)"
                                        >
                                          <Play className="w-2.5 h-2.5 fill-current" />
                                          <span>Stream</span>
                                        </Button>

                                        <Button
                                          size="sm"
                                          variant="secondary"
                                          disabled={launchingVlcId === `${video.chat_id}_${video.message_id}`}
                                          onClick={() => void handlePlayInVlc(video)}
                                          className="h-6 px-2 text-[11px] font-medium gap-1 text-orange-700 dark:text-orange-400 hover:bg-orange-500/10 transition-colors cursor-pointer"
                                          title="Play in Desktop VLC"
                                        >
                                          {launchingVlcId === `${video.chat_id}_${video.message_id}` ? (
                                            <Loader2 className="w-2.5 h-2.5 animate-spin" />
                                          ) : (
                                            <PlayCircle className="w-2.5 h-2.5" />
                                          )}
                                          <span>{launchingVlcId === `${video.chat_id}_${video.message_id}` ? '...' : 'VLC'}</span>
                                        </Button>

                                        <DropdownMenu>
                                          <DropdownMenuTrigger asChild>
                                            <Button
                                              size="sm"
                                              variant="ghost"
                                              aria-label={`More actions for ${media.cleanTitle}`}
                                              className="h-6 w-6 p-0 cursor-pointer text-muted-foreground hover:text-foreground"
                                            >
                                              <MoreVertical className="w-3.5 h-3.5" />
                                            </Button>
                                          </DropdownMenuTrigger>
                                          <DropdownMenuContent align="end" className="w-52 bg-card border-border shadow-md">
                                            <DropdownMenuItem
                                              onClick={() => setQrModalVideo(video)}
                                              className="cursor-pointer gap-2 py-2 text-xs"
                                            >
                                              <QrCode className="w-3.5 h-3.5 text-amber-600 dark:text-amber-400" />
                                              <span>Stream to Mobile / TV (QR)</span>
                                            </DropdownMenuItem>
                                            <DropdownMenuItem
                                              onClick={() => void handleTriggerFdm(video)}
                                              className="cursor-pointer gap-2 py-2 text-xs"
                                            >
                                              <ExternalLink className="w-3.5 h-3.5 text-emerald-600 dark:text-emerald-400" />
                                              <span>Send to FDM Downloader</span>
                                            </DropdownMenuItem>
                                            <DropdownMenuItem asChild className="cursor-pointer gap-2 py-2 text-xs">
                                              <a
                                                href={`/dl/${encodeURIComponent(String(video.chat_id))}/${video.message_id}/${encodeURIComponent(video.filename)}`}
                                                download={video.filename}
                                                onClick={(e) => void handleDirectDownload(e, video)}
                                                className="flex items-center gap-2 w-full text-foreground"
                                              >
                                                <Download className="w-3.5 h-3.5 text-sky-600 dark:text-sky-400" />
                                                <span>Direct File Download</span>
                                              </a>
                                            </DropdownMenuItem>
                                            <DropdownMenuSeparator className="bg-border/50" />
                                            <DropdownMenuItem
                                              onClick={() => handleCopyStreamLink(video)}
                                              className="cursor-pointer gap-2 py-2 text-xs"
                                            >
                                              <Copy className="w-3.5 h-3.5 text-muted-foreground" />
                                              <span>Copy Direct Stream URL</span>
                                            </DropdownMenuItem>
                                          </DropdownMenuContent>
                                        </DropdownMenu>
                                      </div>
                                    </td>
                                  </tr>
                                );
                              })}
                            </React.Fragment>
                          );
                        })}
                      </tbody>
                    </table>
                  </div>
                </div>
              )}

              {/* Infinite Timeline Archive Summary */}
              {filteredVideos.length > 0 && (
                <div className="flex flex-col sm:flex-row items-center justify-between gap-4 p-4 rounded-2xl border border-border/60 bg-card/85 shadow-xs select-none">
                  <div className="text-xs text-muted-foreground flex items-center gap-2">
                    <Film className="w-4 h-4 text-primary" />
                    <span>
                      Showing <span className="font-semibold text-foreground">{Math.min(visibleCount, filteredVideos.length)}</span> of{' '}
                      <span className="font-semibold text-foreground">{filteredVideos.length}</span> videos across{' '}
                      <span className="font-semibold text-foreground">{dateGroups.length}</span> date timeline sections
                    </span>
                    {visibleCount < filteredVideos.length && (
                      <Button
                        size="sm"
                        variant="outline"
                        onClick={() => setVisibleCount((prev) => Math.min(prev + 120, filteredVideos.length))}
                        className="ml-2 h-6 text-[10px] px-2 cursor-pointer"
                      >
                        Load More
                      </Button>
                    )}
                  </div>

                  <div className="flex items-center gap-3 text-xs text-muted-foreground font-mono">
                    <span>
                      Total Volume:{' '}
                      <span className="font-semibold text-foreground">
                        {formatBytes(totalFilteredSize)}
                      </span>
                    </span>
                    <span>•</span>
                    <button
                      onClick={handleSelectAll}
                      className="text-primary hover:underline font-semibold cursor-pointer"
                    >
                      {allFilteredSelected
                        ? 'Deselect All'
                        : 'Select All'}
                    </button>
                  </div>
                </div>
              )}
            </>)}
        </div>

        {/* Right Side Docked Continue Watching Shelf */}
        {isContinueWatchingOpen && hasContinueWatching ? (
          <DockedContinueWatching
            items={continueWatching}
            onPlay={(item) => {
              const seconds = item.playback_seconds || item.last_position_seconds || 0;
              const total = item.total_seconds || item.duration_seconds || 0;
              const thumbUrl =
                item.thumb_url ||
                item.thumbnail_url ||
                `/stream/${encodeURIComponent(String(item.chat_id))}/${item.message_id}/thumb`;
              const videoObj: CinemaVideo = {
                chat_id: item.chat_id,
                message_id: item.message_id,
                filename: item.filename,
                size: (item as any).file_size || 0,
                duration: total,
                thumb_url: thumbUrl,
                playback_seconds: seconds,
                last_chunk_index: item.last_chunk_index,
                last_byte_offset: item.last_byte_offset,
              };
              const playerPref = readStorage('tg_player_pref', 'vlc');
              if (playerPref === 'vlc') {
                void handlePlayInVlc(videoObj);
              } else {
                setPreviewVideo(videoObj);
              }
            }}
            onRemove={handleRemoveContinueWatching}
            onClose={handleCloseContinueWatching}
          />
        ) : null}
      </div>

      {/* Global Modals */}
      <ChatPickerModal
        open={isChatPickerOpen}
        onOpenChange={setChatPickerOpen}
        onSelect={setSelectedChat}
        selectedChatId={selectedChat.id}
      />

      <VideoPlayerModal
        video={previewVideo}
        open={Boolean(previewVideo)}
        onOpenChange={(open) => {
          if (!open) {
            setPreviewVideo(null);
            loadContinueWatching();
          }
        }}
        onNext={hasNext ? handlePlayNextVideo : undefined}
        onPrevious={hasPrevious ? handlePlayPreviousVideo : undefined}
        hasNext={hasNext}
        hasPrevious={hasPrevious}
      />

      <MobileQrModal
        video={qrModalVideo}
        open={Boolean(qrModalVideo)}
        onOpenChange={(open) => !open && setQrModalVideo(null)}
      />

      <Dialog open={trackModalOpen} onOpenChange={setTrackModalOpen}>
        <DialogContent className="sm:max-w-md">
          <DialogHeader>
            <DialogTitle className="flex items-center gap-2 text-base">
              <Bell className="w-4 h-4 text-primary" />
              <span>Track Upcoming Episodes</span>
            </DialogTitle>
          </DialogHeader>
          <form onSubmit={handleSaveTrackModal} className="space-y-3">
            <div className="space-y-1">
              <label htmlFor="cinema-track-title" className="text-xs font-medium text-muted-foreground">Show Title</label>
              <Input
                id="cinema-track-title"
                value={trackTitle}
                onChange={(e) => setTrackTitle(e.target.value)}
                placeholder="e.g. Heart Beat"
                className="h-8 text-xs"
              />
            </div>
            <div className="grid grid-cols-2 gap-3">
              <div className="space-y-1">
                <label htmlFor="cinema-track-season" className="text-xs font-medium text-muted-foreground">Last Seen Season</label>
                <Input
                  id="cinema-track-season"
                  type="number"
                  min={0}
                  value={trackSeason}
                  onChange={(e) => setTrackSeason(Number(e.target.value) || 0)}
                  className="h-8 text-xs"
                />
              </div>
              <div className="space-y-1">
                <label htmlFor="cinema-track-ep" className="text-xs font-medium text-muted-foreground">Last Seen Episode</label>
                <Input
                  id="cinema-track-ep"
                  type="number"
                  min={0}
                  value={trackEpisode}
                  onChange={(e) => setTrackEpisode(Number(e.target.value) || 0)}
                  className="h-8 text-xs"
                />
              </div>
            </div>
            <div className="space-y-1">
              <label htmlFor="cinema-track-quality" className="text-xs font-medium text-muted-foreground">Quality Preference</label>
              <select
                id="cinema-track-quality"
                value={trackPrefQuality}
                onChange={(e) => setTrackPrefQuality(Number(e.target.value))}
                className="w-full h-8 rounded-md border border-input bg-background text-foreground px-2.5 text-xs focus:outline-none focus:ring-1 focus:ring-primary cursor-pointer"
              >
                <option value={0} className="bg-card text-foreground">Auto Best (4K &gt; 1080p &gt; 720p, Upgrade on better release)</option>
                <option value={1080} className="bg-card text-foreground">1080p Target (upgrade up to 1080p)</option>
                <option value={720} className="bg-card text-foreground">720p Target</option>
              </select>
            </div>
            <div className="space-y-2 pt-1 text-xs">
              <label htmlFor="cinema-track-notify" className="flex items-center gap-2 cursor-pointer">
                <Checkbox id="cinema-track-notify" checked={trackAutoNotify} onCheckedChange={(v) => setTrackAutoNotify(Boolean(v))} />
                <span>Notify me &amp; show in Upcoming Watchlist</span>
              </label>
              <label htmlFor="cinema-track-save" className="flex items-center gap-2 cursor-pointer">
                <Checkbox id="cinema-track-save" checked={trackAutoSaveMe} onCheckedChange={(v) => setTrackAutoSaveMe(Boolean(v))} />
                <span>Auto-forward best release to Saved Messages</span>
              </label>
              <label htmlFor="cinema-track-dl" className="flex items-center gap-2 cursor-pointer">
                <Checkbox id="cinema-track-dl" checked={trackAutoDownload} onCheckedChange={(v) => setTrackAutoDownload(Boolean(v))} />
                <span>Auto-download best release via FDM / Download Manager</span>
              </label>
              <label htmlFor="cinema-track-chat" className="flex items-center gap-2 cursor-pointer text-muted-foreground">
                <Checkbox id="cinema-track-chat" checked={trackCurrentChatOnly} onCheckedChange={(v) => setTrackCurrentChatOnly(Boolean(v))} />
                <span>Only watch this chat ({selectedChat.name}) instead of all chats</span>
              </label>
            </div>
            <DialogFooter className="pt-2">
              <Button type="button" variant="outline" size="sm" onClick={() => setTrackModalOpen(false)} className="cursor-pointer">
                Cancel
              </Button>
              <Button type="submit" size="sm" disabled={trackSaving} className="cursor-pointer">
                {trackSaving ? 'Scanning...' : 'Track & Scan Now'}
              </Button>
            </DialogFooter>
          </form>
        </DialogContent>
      </Dialog>
    </div>
  );
};
