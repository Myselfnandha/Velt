import React, { useCallback, useEffect, useMemo, useState } from 'react';
import {
  CinemaMediaCard,
  MediaCardGrid,
  MediaCollectionListItem,
  MediaSplitPane,
} from '@/components/media';
import { ErrorStateBanner } from '@/components/ErrorStateBanner';
import type { ContextualErrorInfo } from '@/components/ErrorStateBanner';
import { Badge } from '@/components/ui/badge';
import { Button } from '@/components/ui/button';
import {
  Dialog,
  DialogContent,
  DialogDescription,
  DialogHeader,
  DialogTitle,
} from '@/components/ui/dialog';
import { useApp } from '@/context/AppContext';
import { api, toContextualError } from '@/services/api';
import type {
  OttProvider,
  ReleaseItem,
  ReleaseRatings,
  ReleaseWindow,
  WatchlistItem,
} from '@/types';
import {
  Bookmark,
  BookmarkCheck,
  Calendar,
  CalendarClock,
  CalendarDays,
  CalendarRange,
  CheckCircle2,
  ChevronLeft,
  ChevronRight,
  Clock,
  Eye,
  Film,
  History,
  Info,
  KeyRound,
  Loader2,
  RefreshCw,
  Sparkles,
  Star,
  Trash2,
  Tv,
  TvMinimalPlay,
  Users,
} from 'lucide-react';

type SidebarSelection = ReleaseWindow | 'watchlist';
type TypeFilter = 'all' | 'movie' | 'series';

interface WindowOption {
  id: ReleaseWindow;
  label: string;
  subtitle: string;
  icon: React.ReactNode;
}

const WINDOW_OPTIONS: WindowOption[] = [
  {
    id: 'today',
    label: 'Today',
    subtitle: 'Releasing today',
    icon: <Sparkles className="w-4 h-4 text-emerald-400" />,
  },
  {
    id: 'this_week',
    label: 'This Week',
    subtitle: 'Current 7-day slate',
    icon: <CalendarDays className="w-4 h-4 text-sky-400" />,
  },
  {
    id: 'upcoming',
    label: 'Upcoming',
    subtitle: 'Coming soon',
    icon: <CalendarClock className="w-4 h-4 text-amber-400" />,
  },
  {
    id: 'this_month',
    label: 'This Month',
    subtitle: 'Current month',
    icon: <Calendar className="w-4 h-4 text-primary" />,
  },
  {
    id: 'last_month',
    label: 'Last Month',
    subtitle: 'Past 30 days',
    icon: <CalendarRange className="w-4 h-4 text-indigo-400" />,
  },
  {
    id: 'last_6_months',
    label: 'Last 6 Months',
    subtitle: 'Recent half year',
    icon: <Clock className="w-4 h-4 text-violet-400" />,
  },
  {
    id: 'last_year',
    label: 'Last Year',
    subtitle: 'Past 12 months',
    icon: <History className="w-4 h-4 text-zinc-400" />,
  },
];

const TYPE_OPTIONS: { id: TypeFilter; label: string }[] = [
  { id: 'all', label: 'All' },
  { id: 'movie', label: 'Movies' },
  { id: 'series', label: 'Series' },
];

const LANGUAGE_OPTIONS: { code: string; label: string }[] = [
  { code: 'all', label: 'All' },
  { code: 'ta', label: 'Tamil' },
  { code: 'en', label: 'English' },
  { code: 'hi', label: 'Hindi' },
  { code: 'te', label: 'Telugu' },
  { code: 'ml', label: 'Malayalam' },
];

const DEFAULT_REGION = 'IN';
const DEFAULT_ATTRIBUTION = {
  tmdb: 'This product uses the TMDB API but is not endorsed or certified by TMDB.',
  justwatch: 'Streaming availability data provided by JustWatch.',
};

const CACHED_IMAGE_HOSTS = new Set([
  'static.tvmaze.com',
  'm.media-amazon.com',
  'image.tmdb.org',
  'img.omdbapi.com',
]);

function getCachedImageUrl(url?: string): string | undefined {
  if (!url) return undefined;
  try {
    const parsed = new URL(url);
    if (parsed.protocol === 'https:' && CACHED_IMAGE_HOSTS.has(parsed.hostname)) {
      return `/api/releases/image?url=${encodeURIComponent(url)}`;
    }
  } catch {
    return url;
  }
  return url;
}

function formatShortDate(dateStr?: string | null): string | undefined {
  if (!dateStr) return undefined;
  const parsed = new Date(dateStr);
  if (Number.isNaN(parsed.getTime())) return dateStr;
  return parsed.toLocaleDateString('en-IN', { day: 'numeric', month: 'short', year: 'numeric' });
}

function formatDurationOrSeries(item: Pick<ReleaseItem, 'media_type' | 'runtime_mins' | 'seasons_count' | 'episodes_count'>): string | null {
  if (item.media_type === 'series') {
    const parts: string[] = [];
    if (item.seasons_count && item.seasons_count > 0) parts.push(`${item.seasons_count}S`);
    if (item.episodes_count && item.episodes_count > 0) parts.push(`${item.episodes_count}E`);
    return parts.length > 0 ? parts.join(' • ') : null;
  }
  if (item.runtime_mins && item.runtime_mins > 0) {
    const h = Math.floor(item.runtime_mins / 60);
    const m = item.runtime_mins % 60;
    return h > 0 ? `${h}h ${m}m` : `${m}m`;
  }
  return null;
}

function cbfcBadgeClass(cert?: string | null): string {
  const c = (cert || '').toUpperCase().trim();
  if (c === 'A' || c.includes('18')) {
    return 'border-rose-500/50 bg-rose-950/90 text-rose-200';
  }
  if (c.includes('16')) {
    return 'border-orange-500/50 bg-orange-950/90 text-orange-200';
  }
  if (c.includes('13') || c === 'UA' || c === 'U/A') {
    return 'border-amber-500/50 bg-amber-950/90 text-amber-200';
  }
  if (c.includes('7')) {
    return 'border-sky-500/50 bg-sky-950/90 text-sky-200';
  }
  if (c === 'U') {
    return 'border-emerald-500/50 bg-emerald-950/90 text-emerald-200';
  }
  return 'border-zinc-500/50 bg-zinc-900/90 text-zinc-200';
}

function formatRating(val: number | null | undefined, suffix = '', decimals = 1): string | null {
  if (val === null || val === undefined || Number.isNaN(val)) return null;
  const formatted = Number.isInteger(val) && decimals === 0 ? String(val) : val.toFixed(decimals);
  return `${formatted}${suffix}`;
}

function formatProviderKind(kind: string): string {
  switch (kind) {
    case 'flatrate':
      return 'Stream';
    case 'free':
      return 'Free';
    case 'ads':
      return 'Free w/ Ads';
    case 'rent':
      return 'Rent';
    case 'buy':
      return 'Buy';
    default:
      return kind;
  }
}

function ratingChipEntries(ratings?: ReleaseRatings | null): { key: string; label: string; value: string; accent: string }[] {
  if (!ratings) return [];
  const entries: { key: string; label: string; value: string; accent: string }[] = [];
  const imdb = formatRating(ratings.imdb, '', 1);
  if (imdb) entries.push({ key: 'imdb', label: 'IMDb', value: imdb, accent: 'border-amber-500/35 bg-amber-500/10 text-amber-300' });
  const rt = formatRating(ratings.rt_critics, '%', 0);
  if (rt) entries.push({ key: 'rt', label: 'RT', value: rt, accent: 'border-rose-500/35 bg-rose-500/10 text-rose-300' });
  const lb = formatRating(ratings.letterboxd, '', 1);
  if (lb) entries.push({ key: 'lb', label: 'LB', value: lb, accent: 'border-emerald-500/35 bg-emerald-500/10 text-emerald-300' });
  const tmdb = formatRating(ratings.tmdb, '', 1);
  if (tmdb) entries.push({ key: 'tmdb', label: 'TMDB', value: tmdb, accent: 'border-sky-500/35 bg-sky-500/10 text-sky-300' });
  return entries;
}

function allSevenRatings(ratings?: ReleaseRatings | null): { key: string; label: string; value: string | null; sub?: string; accent: string }[] {
  const r = ratings || {};
  return [
    {
      key: 'imdb',
      label: 'IMDb',
      value: formatRating(r.imdb, ' / 10', 1),
      sub: r.imdb_votes ? `${r.imdb_votes.toLocaleString()} votes` : undefined,
      accent: 'text-amber-400',
    },
    {
      key: 'rt_critics',
      label: 'RT Critics',
      value: formatRating(r.rt_critics, '%', 0),
      accent: 'text-rose-400',
    },
    {
      key: 'rt_audience',
      label: 'RT Audience',
      value: formatRating(r.rt_audience, '%', 0),
      accent: 'text-orange-400',
    },
    {
      key: 'metacritic',
      label: 'Metacritic',
      value: formatRating(r.metacritic, '', 0),
      sub: r.metacritic !== null && r.metacritic !== undefined ? 'out of 100' : undefined,
      accent: 'text-lime-400',
    },
    {
      key: 'letterboxd',
      label: 'Letterboxd',
      value: formatRating(r.letterboxd, ' / 5', 1),
      accent: 'text-emerald-400',
    },
    {
      key: 'trakt',
      label: 'Trakt',
      value: formatRating(r.trakt, '%', 0),
      accent: 'text-purple-400',
    },
    {
      key: 'tmdb',
      label: 'TMDB',
      value: formatRating(r.tmdb, ' / 10', 1),
      accent: 'text-sky-400',
    },
  ];
}

function ProviderChips({
  providers,
  isOnOtt,
  maxVisible = 2,
}: {
  providers: OttProvider[];
  isOnOtt: boolean;
  maxVisible?: number;
}) {
  if (!isOnOtt || providers.length === 0) {
    return (
      <span className="inline-flex items-center gap-1 px-1.5 py-0.5 rounded-md border border-amber-500/35 bg-amber-500/10 text-amber-300 text-[10px] font-medium whitespace-nowrap">
        <Clock className="w-2.5 h-2.5 shrink-0" />
        Not on OTT
      </span>
    );
  }
  const visible = providers.slice(0, maxVisible);
  const extra = providers.length - visible.length;
  return (
    <div className="flex items-center gap-1 flex-wrap min-w-0">
      {visible.map((p) => (
        <span
          key={`${p.name}-${p.kind}`}
          title={`${p.name} (${formatProviderKind(p.kind)})`}
          className="inline-flex items-center gap-1 px-1.5 py-0.5 rounded-md border border-emerald-500/30 bg-emerald-500/10 text-emerald-300 text-[10px] font-medium max-w-[110px]"
        >
          {p.logo_url && (
            <img
              src={p.logo_url}
              alt=""
              aria-hidden="true"
              loading="lazy"
              className="w-3 h-3 rounded-[3px] object-cover shrink-0"
              onError={(e) => {
                e.currentTarget.style.display = 'none';
              }}
            />
          )}
          <span className="truncate">{p.name}</span>
        </span>
      ))}
      {extra > 0 && (
        <span className="px-1.5 py-0.5 rounded-md border border-border/60 bg-muted/60 text-muted-foreground text-[10px] font-mono">
          +{extra}
        </span>
      )}
    </div>
  );
}

function watchlistStatusBadge(status: WatchlistItem['status'], isOnOtt: boolean) {
  if (status === 'found_telegram') {
    return {
      label: 'Found on TG',
      cls: 'border-sky-500/45 bg-sky-950/90 text-sky-200',
    };
  }
  if (status === 'released_ott' || isOnOtt) {
    return {
      label: 'On OTT',
      cls: 'border-emerald-500/45 bg-emerald-950/90 text-emerald-200',
    };
  }
  return {
    label: 'Watching OTT',
    cls: 'border-amber-500/45 bg-amber-950/90 text-amber-200',
  };
}

export const ReleasesView: React.FC = () => {
  const { addToast } = useApp();

  const [selection, setSelection] = useState<SidebarSelection>('this_week');
  const [typeFilter, setTypeFilter] = useState<TypeFilter>('all');
  const [langFilter, setLangFilter] = useState<string>('all');
  const [notOnOttOnly, setNotOnOttOnly] = useState(false);
  const [page, setPage] = useState(1);

  const [configured, setConfigured] = useState<boolean>(true);
  const [configMessage, setConfigMessage] = useState<string | null>(null);
  const [attribution, setAttribution] = useState(DEFAULT_ATTRIBUTION);

  const [items, setItems] = useState<ReleaseItem[]>([]);
  const [totalResults, setTotalResults] = useState(0);
  const [loading, setLoading] = useState(true);
  const [refreshing, setRefreshing] = useState(false);
  const [error, setError] = useState<ContextualErrorInfo | null>(null);

  const [watchlist, setWatchlist] = useState<WatchlistItem[]>([]);
  const [watchlistLoading, setWatchlistLoading] = useState(false);
  // track per-item toggle state so double-clicks don't race watchlist requests
  const [watchlistBusyKeys, setWatchlistBusyKeys] = useState<Record<string, boolean>>({});
  const [newlyAvailableIds, setNewlyAvailableIds] = useState<number[]>([]);

  const [selectedItem, setSelectedItem] = useState<ReleaseItem | null>(null);
  const [detailLoading, setDetailLoading] = useState(false);
  const [detailError, setDetailError] = useState<string | null>(null);

  const isWatchlistMode = selection === 'watchlist';

  const watchlistByKey = useMemo(() => {
    const map = new Map<string, WatchlistItem>();
    for (const w of watchlist) {
      map.set(`${w.media_type}:${w.tmdb_id}`, w);
    }
    return map;
  }, [watchlist]);

  const fetchWatchlist = useCallback(async () => {
    setWatchlistLoading(true);
    try {
      const res = await api.getReleaseWatchlist();
      setWatchlist(Array.isArray(res.items) ? res.items : []);
    } catch (err) {
      console.debug('Watchlist load failed:', err);
    } finally {
      setWatchlistLoading(false);
    }
  }, []);

  const fetchReleases = useCallback(
    async (opts?: { silent?: boolean }) => {
      if (isWatchlistMode) return;
      if (opts?.silent) setRefreshing(true);
      else setLoading(true);
      setError(null);
      try {
        const res = await api.getReleases({
          window: selection,
          type: typeFilter,
          lang: langFilter,
          region: DEFAULT_REGION,
          not_on_ott: notOnOttOnly,
          page,
        });
        setConfigured(res.configured);
        setConfigMessage(res.message ?? null);
        if (res.attribution?.tmdb || res.attribution?.justwatch) {
          setAttribution({
            tmdb: res.attribution.tmdb || DEFAULT_ATTRIBUTION.tmdb,
            justwatch: res.attribution.justwatch || DEFAULT_ATTRIBUTION.justwatch,
          });
        }
        setItems(Array.isArray(res.items) ? res.items : []);
        setTotalResults(typeof res.total_results === 'number' ? res.total_results : 0);
      } catch (err) {
        setError(toContextualError(err, 'Loading releases feed', 'Failed to fetch releases catalog.'));
      } finally {
        setLoading(false);
        setRefreshing(false);
      }
    },
    [isWatchlistMode, selection, typeFilter, langFilter, notOnOttOnly, page]
  );

  useEffect(() => {
    void fetchWatchlist();
  }, [fetchWatchlist]);

  useEffect(() => {
    if (!isWatchlistMode) {
      void fetchReleases();
    }
  }, [isWatchlistMode, fetchReleases]);

  const handleSelectWindow = (next: SidebarSelection) => {
    setSelection(next);
    setPage(1);
    setError(null);
  };

  const handleRefresh = async () => {
    if (isWatchlistMode) {
      setRefreshing(true);
      setError(null);
      try {
        const res = await api.refreshReleaseWatchlist();
        const freshIds = (res.newly_available || []).map((x) => x.id);
        setNewlyAvailableIds(freshIds);
        await fetchWatchlist();
        if (freshIds.length > 0) {
          addToast({
            type: 'success',
            message: `${freshIds.length} watchlisted ${freshIds.length === 1 ? 'title is' : 'titles are'} now available on OTT!`,
          });
        } else {
          addToast({
            type: 'info',
            message: `Checked ${res.checked} watchlisted titles — no new OTT arrivals yet.`,
          });
        }
      } catch (err) {
        setError(toContextualError(err, 'Refreshing watchlist', 'Failed to refresh OTT availability.'));
      } finally {
        setRefreshing(false);
      }
      return;
    }
    await fetchReleases({ silent: true });
    await fetchWatchlist();
  };

  const handleToggleWatchlist = async (item: ReleaseItem) => {
    const key = `${item.media_type}:${item.tmdb_id}`;
    if (watchlistBusyKeys[key]) return;
    setWatchlistBusyKeys((prev) => ({ ...prev, [key]: true }));
    const existing = watchlistByKey.get(key);
    const existingId = existing?.id ?? item.watchlist_id ?? null;

    try {
      if (existingId) {
        await api.removeReleaseWatchlist(existingId);
        setWatchlist((prev) => prev.filter((w) => w.id !== existingId));
        setItems((prev) =>
          prev.map((x) =>
            x.media_type === item.media_type && x.tmdb_id === item.tmdb_id
              ? { ...x, in_watchlist: false, watchlist_id: null }
              : x
          )
        );
        setSelectedItem((prev) =>
          prev && prev.media_type === item.media_type && prev.tmdb_id === item.tmdb_id
            ? { ...prev, in_watchlist: false, watchlist_id: null }
            : prev
        );
        addToast({ type: 'info', message: `Removed "${item.title}" from watchlist.` });
      } else {
        const res = await api.addReleaseWatchlist({
          media_type: item.media_type,
          tmdb_id: item.tmdb_id,
          title: item.title,
          year: item.year ?? undefined,
          imdb_id: item.imdb_id ?? undefined,
          target_region: DEFAULT_REGION,
          auto_notify: true,
        });
        const created = res.item;
        setWatchlist((prev) => [created, ...prev.filter((w) => w.id !== created.id)]);
        setItems((prev) =>
          prev.map((x) =>
            x.media_type === item.media_type && x.tmdb_id === item.tmdb_id
              ? { ...x, in_watchlist: true, watchlist_id: created.id }
              : x
          )
        );
        setSelectedItem((prev) =>
          prev && prev.media_type === item.media_type && prev.tmdb_id === item.tmdb_id
            ? { ...prev, in_watchlist: true, watchlist_id: created.id }
            : prev
        );
        addToast({ type: 'success', message: `Added "${item.title}" to OTT watchlist.` });
      }
    } catch (err) {
      addToast({
        type: 'error',
        message: err instanceof Error ? err.message : 'Could not update watchlist.',
      });
    } finally {
      setWatchlistBusyKeys((prev) => {
        const next = { ...prev };
        delete next[key];
        return next;
      });
    }
  };

  const handleRemoveWatchlistItem = async (w: WatchlistItem) => {
    const key = `${w.media_type}:${w.tmdb_id}`;
    if (watchlistBusyKeys[key]) return;
    setWatchlistBusyKeys((prev) => ({ ...prev, [key]: true }));
    try {
      await api.removeReleaseWatchlist(w.id);
      setWatchlist((prev) => prev.filter((item) => item.id !== w.id));
      setNewlyAvailableIds((prev) => prev.filter((id) => id !== w.id));
      setItems((prev) =>
        prev.map((x) =>
          x.media_type === w.media_type && x.tmdb_id === w.tmdb_id
            ? { ...x, in_watchlist: false, watchlist_id: null }
            : x
        )
      );
      addToast({ type: 'info', message: `Removed "${w.title}" from watchlist.` });
    } catch (err) {
      addToast({
        type: 'error',
        message: err instanceof Error ? err.message : 'Failed to remove item.',
      });
    } finally {
      setWatchlistBusyKeys((prev) => {
        const next = { ...prev };
        delete next[key];
        return next;
      });
    }
  };

  const openDetailModal = async (seed: ReleaseItem) => {
    setSelectedItem(seed);
    setDetailError(null);
    setDetailLoading(true);
    try {
      const full = await api.getReleaseDetail(seed.media_type, seed.tmdb_id, DEFAULT_REGION);
      const wl = watchlistByKey.get(`${full.media_type}:${full.tmdb_id}`);
      setSelectedItem({
        ...full,
        in_watchlist: Boolean(wl) || full.in_watchlist,
        watchlist_id: wl?.id ?? full.watchlist_id ?? null,
      });
    } catch (err) {
      setDetailError(err instanceof Error ? err.message : 'Unable to load full release details.');
    } finally {
      setDetailLoading(false);
    }
  };

  const openDetailFromWatchlist = async (w: WatchlistItem) => {
    const seed: ReleaseItem = {
      tmdb_id: w.tmdb_id,
      imdb_id: w.imdb_id ?? null,
      media_type: w.media_type,
      title: w.title,
      year: w.year ?? null,
      cbfc_descriptors: [],
      genres: [],
      overview: '',
      poster_url: w.poster_url ?? null,
      cast: [],
      ratings: {},
      ott_providers: w.ott_providers ?? [],
      is_on_ott: w.is_on_ott,
      in_watchlist: true,
      watchlist_id: w.id,
    };
    await openDetailModal(seed);
  };

  const filteredWatchlist = useMemo(() => {
    return watchlist.filter((w) => {
      if (typeFilter !== 'all' && w.media_type !== typeFilter) return false;
      if (notOnOttOnly && w.is_on_ott) return false;
      return true;
    });
  }, [watchlist, typeFilter, notOnOttOnly]);

  const activeWindowLabel = isWatchlistMode
    ? 'Watchlist'
    : WINDOW_OPTIONS.find((w) => w.id === selection)?.label ?? 'Releases';

  const hasNextPage = !isWatchlistMode && items.length > 0 && page * 20 < totalResults;

  const leftHeader = (
    <div className="flex items-center justify-between w-full gap-2">
      <div className="flex items-center gap-2 min-w-0">
        <CalendarClock className="w-4 h-4 text-primary shrink-0" />
        <span className="text-xs font-bold tracking-tight text-foreground truncate">
          Releases
        </span>
      </div>
      <Badge variant="outline" className="text-[10px] px-1.5 py-0 h-4 border-border/70 text-muted-foreground font-mono">
        {DEFAULT_REGION}
      </Badge>
    </div>
  );

  const leftItems = (
    <>
      {WINDOW_OPTIONS.map((opt) => (
        <MediaCollectionListItem
          key={opt.id}
          selected={selection === opt.id}
          onClick={() => handleSelectWindow(opt.id)}
          title={opt.label}
          fallback={opt.icon}
          metaParts={[opt.subtitle]}
        />
      ))}

      <div className="my-2 border-t border-border/50" />

      <MediaCollectionListItem
        selected={selection === 'watchlist'}
        onClick={() => handleSelectWindow('watchlist')}
        title={`Watchlist (${watchlist.length})`}
        fallback={<BookmarkCheck className="w-4 h-4 text-amber-400" />}
        metaParts={[
          watchlist.filter((w) => !w.is_on_ott).length > 0
            ? `${watchlist.filter((w) => !w.is_on_ott).length} awaiting OTT`
            : 'Track OTT arrivals',
        ]}
        statusIndicator={
          newlyAvailableIds.length > 0 ? (
            <span className="min-w-4 h-4 px-1 rounded-full bg-emerald-500/20 border border-emerald-500/40 text-emerald-300 text-[9px] font-bold flex items-center justify-center">
              {newlyAvailableIds.length}
            </span>
          ) : undefined
        }
      />
    </>
  );

  const renderReleaseCard = (item: ReleaseItem) => {
    const key = `${item.media_type}:${item.tmdb_id}`;
    const inWatchlist = watchlistByKey.has(key) || item.in_watchlist;
    const isBusy = Boolean(watchlistBusyKeys[key]);
    const durLabel = formatDurationOrSeries(item);
    const chips = ratingChipEntries(item.ratings);
    const dateLabel = formatShortDate(item.release_date);
    const metaLeftParts = [
      item.year ? String(item.year) : null,
      item.original_language ? item.original_language.toUpperCase() : null,
    ].filter(Boolean);

    return (
      <CinemaMediaCard
        key={key}
        density="dense"
        thumbUrl={getCachedImageUrl(item.backdrop_url || item.poster_url || undefined)}
        fallback={
          item.media_type === 'series' ? (
            <Tv className="w-6 h-6 text-zinc-600" />
          ) : (
            <Film className="w-6 h-6 text-zinc-600" />
          )
        }
        topLeftBadges={
          <>
            {item.cbfc_cert && (
              <span
                className={`px-1.5 py-0.5 rounded-md border text-[9px] font-bold tracking-wide backdrop-blur-xs ${cbfcBadgeClass(item.cbfc_cert)}`}
              >
                {item.cbfc_cert}
              </span>
            )}
            <span className="px-1.5 py-0.5 rounded-md border border-zinc-600/60 bg-zinc-950/80 text-zinc-200 text-[9px] font-medium backdrop-blur-xs uppercase">
              {item.media_type === 'series' ? 'Series' : 'Movie'}
            </span>
          </>
        }
        topRightBadges={
          !item.is_on_ott ? (
            <span className="px-1.5 py-0.5 rounded-md border border-amber-500/50 bg-amber-950/90 text-amber-200 text-[9px] font-semibold backdrop-blur-xs">
              Not on OTT
            </span>
          ) : (
            <span className="px-1.5 py-0.5 rounded-md border border-emerald-500/45 bg-emerald-950/90 text-emerald-200 text-[9px] font-semibold backdrop-blur-xs">
              OTT
            </span>
          )
        }
        bottomRightBadge={
          durLabel ? (
            <span className="px-1.5 py-0.5 rounded-md bg-black/80 text-zinc-100 text-[10px] font-mono tabular-nums backdrop-blur-xs">
              {durLabel}
            </span>
          ) : undefined
        }
        hoverOverlay={
          <button
            type="button"
            onClick={() => void openDetailModal(item)}
            aria-label={`View details for ${item.title}`}
            className="absolute inset-0 bg-black/45 opacity-0 group-hover:opacity-100 transition-opacity flex items-center justify-center z-20 cursor-pointer"
          >
            <span className="inline-flex items-center gap-1.5 px-3 py-1.5 rounded-full bg-background/95 border border-border text-foreground text-xs font-semibold shadow-lg">
              <Eye className="w-3.5 h-3.5 text-primary" />
              Details
            </span>
          </button>
        }
        title={item.title}
        titleAttr={item.title}
        onTitleClick={() => void openDetailModal(item)}
        extraMeta={
          <div className="space-y-1.5 mt-1">
            {(metaLeftParts.length > 0 || dateLabel) && (
              <div className="flex items-center justify-between gap-2 text-[10px] text-muted-foreground leading-none">
                <span className="truncate">{metaLeftParts.join(' • ')}</span>
                {dateLabel && (
                  <span className="shrink-0 font-mono tabular-nums">{dateLabel}</span>
                )}
              </div>
            )}
            {chips.length > 0 && (
              <div className="flex items-center gap-1 flex-wrap">
                {chips.map((c) => (
                  <span
                    key={c.key}
                    className={`inline-flex items-center gap-1 px-1.5 py-0.5 rounded border text-[9px] font-mono font-semibold ${c.accent}`}
                  >
                    <span className="opacity-80">{c.label}</span>
                    <span>{c.value}</span>
                  </span>
                ))}
              </div>
            )}
            <ProviderChips providers={item.ott_providers || []} isOnOtt={item.is_on_ott} />
          </div>
        }
        actions={
          <>
            <Button
              type="button"
              size="sm"
              variant={inWatchlist ? 'secondary' : !item.is_on_ott ? 'default' : 'outline'}
              disabled={isBusy}
              onClick={() => void handleToggleWatchlist(item)}
              className={`flex-1 h-7 text-[11px] gap-1.5 cursor-pointer ${
                inWatchlist
                  ? 'border border-emerald-500/40 bg-emerald-500/15 text-emerald-300 hover:bg-emerald-500/25'
                  : !item.is_on_ott
                    ? 'shadow-xs'
                    : ''
              }`}
            >
              {isBusy ? (
                <Loader2 className="w-3 h-3 animate-spin" />
              ) : inWatchlist ? (
                <BookmarkCheck className="w-3.5 h-3.5" />
              ) : (
                <Bookmark className="w-3.5 h-3.5" />
              )}
              <span>{inWatchlist ? 'Watchlisted' : 'Watchlist'}</span>
            </Button>
            <Button
              type="button"
              size="icon-sm"
              variant="ghost"
              onClick={() => void openDetailModal(item)}
              aria-label={`Open details for ${item.title}`}
              title="Details"
              className="h-7 w-7 shrink-0 cursor-pointer"
            >
              <Info className="w-3.5 h-3.5" />
            </Button>
          </>
        }
      />
    );
  };

  const renderWatchlistCard = (w: WatchlistItem) => {
    const key = `${w.media_type}:${w.tmdb_id}`;
    const isBusy = Boolean(watchlistBusyKeys[key]);
    const isNew = newlyAvailableIds.includes(w.id);
    const badge = watchlistStatusBadge(w.status, w.is_on_ott);

    const metaLeftText = [w.year ? String(w.year) : null, w.target_region].filter(Boolean).join(' • ');
    const checkedDate = w.last_checked_at ? formatShortDate(w.last_checked_at) : undefined;

    return (
      <CinemaMediaCard
        key={`wl-${w.id}`}
        density="dense"
        tone={isNew ? 'upgraded' : 'default'}
        thumbUrl={getCachedImageUrl(w.poster_url || undefined)}
        fallback={
          w.media_type === 'series' ? (
            <Tv className="w-6 h-6 text-zinc-600" />
          ) : (
            <Film className="w-6 h-6 text-zinc-600" />
          )
        }
        topLeftBadges={
          <span className={`px-1.5 py-0.5 rounded-md border text-[9px] font-bold backdrop-blur-xs ${badge.cls}`}>
            {isNew ? 'NEW on OTT' : badge.label}
          </span>
        }
        topRightBadges={
          <span className="px-1.5 py-0.5 rounded-md border border-zinc-600/60 bg-zinc-950/80 text-zinc-200 text-[9px] font-mono backdrop-blur-xs uppercase">
            {w.media_type === 'series' ? 'Series' : 'Movie'}
          </span>
        }
        hoverOverlay={
          <button
            type="button"
            onClick={() => void openDetailFromWatchlist(w)}
            aria-label={`View details for ${w.title}`}
            className="absolute inset-0 bg-black/45 opacity-0 group-hover:opacity-100 transition-opacity flex items-center justify-center z-20 cursor-pointer"
          >
            <span className="inline-flex items-center gap-1.5 px-3 py-1.5 rounded-full bg-background/95 border border-border text-foreground text-xs font-semibold shadow-lg">
              <Eye className="w-3.5 h-3.5 text-primary" />
              Details
            </span>
          </button>
        }
        title={w.title}
        titleAttr={w.title}
        onTitleClick={() => void openDetailFromWatchlist(w)}
        extraMeta={
          <div className="space-y-1.5 mt-1">
            {(metaLeftText || checkedDate) && (
              <div className="flex items-center justify-between gap-2 text-[10px] text-muted-foreground leading-none">
                <span className="truncate">{metaLeftText}</span>
                {checkedDate && (
                  <span className="shrink-0 font-mono tabular-nums">{checkedDate}</span>
                )}
              </div>
            )}
            <ProviderChips providers={w.ott_providers || []} isOnOtt={w.is_on_ott} />
          </div>
        }
        actions={
          <>
            <Button
              type="button"
              size="sm"
              variant="outline"
              onClick={() => void openDetailFromWatchlist(w)}
              className="flex-1 h-7 text-[11px] gap-1.5 cursor-pointer"
            >
              <Info className="w-3.5 h-3.5" />
              <span>Details</span>
            </Button>
            <Button
              type="button"
              size="icon-sm"
              variant="ghost"
              disabled={isBusy}
              onClick={() => void handleRemoveWatchlistItem(w)}
              aria-label={`Remove ${w.title} from watchlist`}
              title="Remove from watchlist"
              className="h-7 w-7 shrink-0 text-muted-foreground hover:text-rose-400 cursor-pointer"
            >
              {isBusy ? <Loader2 className="w-3.5 h-3.5 animate-spin" /> : <Trash2 className="w-3.5 h-3.5" />}
            </Button>
          </>
        }
      />
    );
  };

  const rightContent = (
    <div className="flex flex-col min-h-full gap-4">
      <div className="flex flex-wrap items-center justify-between gap-2 pb-3 border-b border-border/50">
        <div className="flex flex-wrap items-center gap-2 min-w-0">
          <h2 className="text-sm font-bold tracking-tight text-foreground mr-1 whitespace-nowrap">
            {activeWindowLabel}
          </h2>

          <div
            role="group"
            aria-label="Filter by media type"
            className="inline-flex items-center p-0.5 rounded-xl bg-muted/60 border border-border/60"
          >
            {TYPE_OPTIONS.map((t) => (
              <button
                key={t.id}
                type="button"
                onClick={() => {
                  setTypeFilter(t.id);
                  setPage(1);
                }}
                aria-pressed={typeFilter === t.id}
                className={`px-2.5 py-1 rounded-lg text-[11px] font-medium transition-colors cursor-pointer whitespace-nowrap ${
                  typeFilter === t.id
                    ? 'bg-background text-foreground shadow-xs border border-border/60'
                    : 'text-muted-foreground hover:text-foreground border border-transparent'
                }`}
              >
                {t.label}
              </button>
            ))}
          </div>

          {!isWatchlistMode && (
            <div
              role="group"
              aria-label="Filter by language"
              className="flex flex-wrap items-center gap-1"
            >
              {LANGUAGE_OPTIONS.map((l) => (
                <button
                  key={l.code}
                  type="button"
                  onClick={() => {
                    setLangFilter(l.code);
                    setPage(1);
                  }}
                  aria-pressed={langFilter === l.code}
                  className={`px-2 py-1 rounded-lg text-[11px] font-medium border transition-colors cursor-pointer whitespace-nowrap ${
                    langFilter === l.code
                      ? 'border-primary/50 bg-primary/15 text-primary'
                      : 'border-border/60 bg-background/50 text-muted-foreground hover:text-foreground hover:border-border'
                  }`}
                >
                  {l.label}
                </button>
              ))}
            </div>
          )}
        </div>

        <div className="flex items-center gap-1.5 shrink-0">
          <button
            type="button"
            onClick={() => {
              setNotOnOttOnly((prev) => !prev);
              setPage(1);
            }}
            aria-pressed={notOnOttOnly}
            className={`inline-flex items-center gap-1.5 px-2.5 py-1.5 rounded-xl text-[11px] font-medium border transition-colors cursor-pointer whitespace-nowrap ${
              notOnOttOnly
                ? 'border-amber-500/50 bg-amber-500/15 text-amber-300'
                : 'border-border/60 bg-background/60 text-muted-foreground hover:text-foreground'
            }`}
          >
            <TvMinimalPlay className="w-3.5 h-3.5" />
            <span>Not on OTT</span>
          </button>

          <Button
            type="button"
            size="sm"
            variant="outline"
            disabled={refreshing || loading}
            onClick={() => void handleRefresh()}
            className="h-7 px-2.5 text-[11px] gap-1.5 cursor-pointer"
          >
            <RefreshCw className={`w-3.5 h-3.5 ${refreshing ? 'animate-spin' : ''}`} />
            <span>{isWatchlistMode ? 'Check OTT' : 'Refresh'}</span>
          </Button>
        </div>
      </div>

      {!isWatchlistMode && !configured && !loading && (
        <div className="rounded-xl border border-amber-500/40 bg-amber-500/10 p-4 flex items-start gap-3">
          <div className="w-9 h-9 rounded-lg bg-amber-500/15 border border-amber-500/30 flex items-center justify-center text-amber-300 shrink-0">
            <KeyRound className="w-4 h-4" />
          </div>
          <div className="space-y-1 min-w-0">
            <h3 className="text-xs font-bold text-foreground">
              Release Tracker API Key Not Configured
            </h3>
            <p className="text-xs text-muted-foreground leading-relaxed">
              {configMessage ||
                'Add TMDB_API_KEY to your backend environment (.env) to browse release windows, India CBFC certifications, and OTT availability. Optionally add MDBLIST_API_KEY for IMDb, Rotten Tomatoes, Metacritic, Letterboxd, and Trakt ratings.'}
            </p>
            <div className="flex flex-wrap items-center gap-2 pt-1 font-mono text-[10px]">
              <code className="px-2 py-0.5 rounded bg-background/80 border border-border/70 text-amber-200">
                TMDB_API_KEY=your_key
              </code>
              <code className="px-2 py-0.5 rounded bg-background/80 border border-border/70 text-muted-foreground">
                MDBLIST_API_KEY=optional_key
              </code>
            </div>
          </div>
        </div>
      )}

      {isWatchlistMode && newlyAvailableIds.length > 0 && (
        <div className="rounded-xl border border-emerald-500/40 bg-emerald-500/10 px-3.5 py-2.5 flex items-center justify-between gap-2">
          <div className="flex items-center gap-2 text-xs text-emerald-200">
            <CheckCircle2 className="w-4 h-4 shrink-0 text-emerald-400" />
            <span>
              <strong>{newlyAvailableIds.length}</strong>{' '}
              {newlyAvailableIds.length === 1 ? 'title just arrived' : 'titles just arrived'} on OTT!
            </span>
          </div>
          <Button
            type="button"
            variant="ghost"
            size="sm"
            onClick={() => setNewlyAvailableIds([])}
            className="h-6 text-[10px] cursor-pointer"
          >
            Dismiss
          </Button>
        </div>
      )}

      {error && (
        <ErrorStateBanner
          error={error}
          onRetry={() => void handleRefresh()}
          retryLabel="Retry"
        />
      )}

      <div className="flex-1 min-h-0">
        {isWatchlistMode ? (
          watchlistLoading ? (
            <MediaCardGrid>
              {Array.from({ length: 4 }).map((_, i) => (
                <div key={i} className="h-56 rounded-xl border border-border/50 bg-muted/30 animate-pulse" />
              ))}
            </MediaCardGrid>
          ) : filteredWatchlist.length === 0 ? (
            <div className="flex flex-col items-center justify-center text-center py-14 gap-2.5">
              <Bookmark className="w-9 h-9 text-muted-foreground/60" />
              <p className="text-sm font-semibold text-foreground">Your watchlist is empty</p>
              <p className="text-xs text-muted-foreground max-w-sm">
                Click Watchlist on any theatrical or upcoming title to track when it lands on OTT in {DEFAULT_REGION}.
              </p>
            </div>
          ) : (
            <MediaCardGrid>{filteredWatchlist.map(renderWatchlistCard)}</MediaCardGrid>
          )
        ) : loading ? (
          <MediaCardGrid>
            {Array.from({ length: 8 }).map((_, i) => (
              <div key={i} className="h-60 rounded-xl border border-border/50 bg-muted/30 animate-pulse" />
            ))}
          </MediaCardGrid>
        ) : !configured ? null : items.length === 0 ? (
          <div className="flex flex-col items-center justify-center text-center py-14 gap-2.5">
            <CalendarDays className="w-9 h-9 text-muted-foreground/60" />
            <p className="text-sm font-semibold text-foreground">No releases match these filters</p>
            <p className="text-xs text-muted-foreground max-w-sm">
              Try switching the release window, language, or turning off the Not on OTT filter.
            </p>
          </div>
        ) : (
          <MediaCardGrid>{items.map(renderReleaseCard)}</MediaCardGrid>
        )}
      </div>

      {!isWatchlistMode && configured && items.length > 0 && (page > 1 || hasNextPage) && (
        <div className="flex items-center justify-between pt-2 border-t border-border/40 text-xs">
          <span className="text-muted-foreground font-mono text-[11px]">
            Page {page}
            {totalResults > 0 ? ` • ${totalResults.toLocaleString()} results` : ''}
          </span>
          <div className="flex items-center gap-1.5">
            <Button
              type="button"
              size="sm"
              variant="outline"
              disabled={page <= 1 || loading}
              onClick={() => setPage((p) => Math.max(1, p - 1))}
              className="h-7 px-2.5 text-[11px] gap-1 cursor-pointer"
            >
              <ChevronLeft className="w-3.5 h-3.5" />
              Prev
            </Button>
            <Button
              type="button"
              size="sm"
              variant="outline"
              disabled={!hasNextPage || loading}
              onClick={() => setPage((p) => p + 1)}
              className="h-7 px-2.5 text-[11px] gap-1 cursor-pointer"
            >
              Next
              <ChevronRight className="w-3.5 h-3.5" />
            </Button>
          </div>
        </div>
      )}

      <footer className="mt-auto pt-3 border-t border-border/40 flex flex-wrap items-center justify-between gap-2 text-[10px] text-muted-foreground">
        <div className="flex items-center gap-2">
          <span className="inline-flex items-center px-1.5 py-0.5 rounded bg-sky-500/15 border border-sky-500/30 text-sky-300 font-bold tracking-wider text-[9px]">
            TMDB
          </span>
          <span>{attribution.tmdb}</span>
        </div>
        <div className="flex items-center gap-2">
          <span className="inline-flex items-center px-1.5 py-0.5 rounded bg-amber-500/15 border border-amber-500/30 text-amber-300 font-bold tracking-wider text-[9px]">
            JustWatch
          </span>
          <span>{attribution.justwatch}</span>
        </div>
      </footer>
    </div>
  );

  const activeWatchlistEntry = selectedItem
    ? watchlistByKey.get(`${selectedItem.media_type}:${selectedItem.tmdb_id}`)
    : undefined;
  const isSelectedInWatchlist = Boolean(activeWatchlistEntry) || Boolean(selectedItem?.in_watchlist);
  const selectedKey = selectedItem ? `${selectedItem.media_type}:${selectedItem.tmdb_id}` : '';
  const isSelectedBusy = selectedKey ? Boolean(watchlistBusyKeys[selectedKey]) : false;

  return (
    <div className="flex-1 min-h-0 h-full w-full flex flex-col p-3 sm:p-4 lg:p-5 overflow-y-auto lg:overflow-hidden">
      <MediaSplitPane
        leftHeader={leftHeader}
        leftItems={leftItems}
        rightContent={rightContent}
        resetScrollKey={`${selection}-${typeFilter}-${langFilter}-${notOnOttOnly}-${page}`}
      />

      <Dialog open={Boolean(selectedItem)} onOpenChange={(open) => !open && setSelectedItem(null)}>
        <DialogContent className="sm:max-w-3xl max-h-[90vh] overflow-y-auto scrollbar-thin p-0 gap-0 border-border/70">
          {selectedItem && (
            <>
              <div className="relative h-44 sm:h-56 w-full bg-zinc-950 overflow-hidden rounded-t-xl">
                {(selectedItem.backdrop_url || selectedItem.poster_url) && (
                  <img
                    src={getCachedImageUrl(selectedItem.backdrop_url || selectedItem.poster_url || undefined)}
                    alt=""
                    aria-hidden="true"
                    className="w-full h-full object-cover opacity-55"
                  />
                )}
                <div className="absolute inset-0 bg-gradient-to-t from-popover via-popover/60 to-transparent" />
                <div className="absolute bottom-3 left-4 right-4 flex items-end gap-3">
                  {selectedItem.poster_url && (
                    <img
                      src={getCachedImageUrl(selectedItem.poster_url)}
                      alt={selectedItem.title}
                      className="w-16 sm:w-20 aspect-[2/3] rounded-lg object-cover border border-white/15 shadow-xl shrink-0 hidden sm:block"
                    />
                  )}
                  <div className="min-w-0 flex-1 space-y-1">
                    <DialogHeader className="text-left">
                      <DialogTitle className="text-lg sm:text-xl font-bold text-foreground leading-tight">
                        {selectedItem.title}
                      </DialogTitle>
                      <DialogDescription className="text-xs text-muted-foreground flex flex-wrap items-center gap-x-2 gap-y-1">
                        {selectedItem.year && <span>{selectedItem.year}</span>}
                        <span className="uppercase">{selectedItem.media_type}</span>
                        {formatDurationOrSeries(selectedItem) && (
                          <span>{formatDurationOrSeries(selectedItem)}</span>
                        )}
                        {selectedItem.release_date && (
                          <span>Release: {formatShortDate(selectedItem.release_date)}</span>
                        )}
                        {selectedItem.digital_release_date && (
                          <span className="text-emerald-400">
                            Digital: {formatShortDate(selectedItem.digital_release_date)}
                          </span>
                        )}
                      </DialogDescription>
                    </DialogHeader>
                    <div className="flex flex-wrap items-center gap-1.5 pt-0.5">
                      {selectedItem.cbfc_cert && (
                        <span
                          className={`px-2 py-0.5 rounded-md border text-[10px] font-bold ${cbfcBadgeClass(selectedItem.cbfc_cert)}`}
                        >
                          CBFC {selectedItem.cbfc_cert}
                        </span>
                      )}
                      {selectedItem.genres?.map((g) => (
                        <Badge key={g} variant="secondary" className="text-[10px] px-1.5 py-0 h-5">
                          {g}
                        </Badge>
                      ))}
                    </div>
                  </div>
                </div>
              </div>

              <div className="p-4 sm:p-5 space-y-5">
                {detailLoading && (
                  <div className="flex items-center gap-2 text-xs text-muted-foreground">
                    <Loader2 className="w-3.5 h-3.5 animate-spin text-primary" />
                    Loading full metadata, ratings, and cast…
                  </div>
                )}

                {detailError && (
                  <div className="rounded-lg border border-rose-500/35 bg-rose-500/10 px-3 py-2 text-xs text-rose-300">
                    {detailError}
                  </div>
                )}

                <div className="flex flex-wrap items-center justify-between gap-3">
                  <div className="flex flex-wrap items-center gap-1.5">
                    {selectedItem.cbfc_descriptors?.map((desc) => (
                      <span
                        key={desc}
                        className="px-2 py-0.5 rounded-md border border-border/60 bg-muted/50 text-[10px] text-muted-foreground"
                      >
                        {desc}
                      </span>
                    ))}
                  </div>
                  <Button
                    type="button"
                    size="sm"
                    variant={isSelectedInWatchlist ? 'secondary' : 'default'}
                    disabled={isSelectedBusy}
                    onClick={() => void handleToggleWatchlist(selectedItem)}
                    className={`gap-1.5 cursor-pointer ${
                      isSelectedInWatchlist
                        ? 'border border-emerald-500/40 bg-emerald-500/15 text-emerald-300 hover:bg-emerald-500/25'
                        : ''
                    }`}
                  >
                    {isSelectedBusy ? (
                      <Loader2 className="w-3.5 h-3.5 animate-spin" />
                    ) : isSelectedInWatchlist ? (
                      <BookmarkCheck className="w-3.5 h-3.5" />
                    ) : (
                      <Bookmark className="w-3.5 h-3.5" />
                    )}
                    <span>{isSelectedInWatchlist ? 'In Watchlist' : 'Add to Watchlist'}</span>
                  </Button>
                </div>

                {(selectedItem.in_cinemas || selectedItem.digital_release || selectedItem.physical_release) && (
                  <section className="space-y-1.5">
                    <h4 className="text-xs font-bold uppercase tracking-wider text-muted-foreground flex items-center gap-1.5">
                      <CalendarDays className="w-3.5 h-3.5 text-primary" />
                      Release Timeline
                    </h4>
                    <div className="grid grid-cols-1 sm:grid-cols-3 gap-2">
                      {[
                        { key: 'in_cinemas', label: 'In Cinemas', date: selectedItem.in_cinemas },
                        { key: 'digital_release', label: 'Digital / OTT', date: selectedItem.digital_release },
                        { key: 'physical_release', label: 'Physical', date: selectedItem.physical_release },
                      ].map((entry) => {
                        const isEffective =
                          Boolean(entry.date) &&
                          Boolean(selectedItem.effective_release_date) &&
                          entry.date === selectedItem.effective_release_date;
                        return (
                          <div
                            key={entry.key}
                            className={`rounded-xl border p-2.5 flex flex-col justify-between ${
                              isEffective
                                ? 'border-emerald-500/45 bg-emerald-500/10'
                                : 'border-border/60 bg-muted/35'
                            }`}
                          >
                            <div className="flex items-center justify-between gap-1.5">
                              <span className="text-[10px] font-medium text-muted-foreground">
                                {entry.label}
                              </span>
                              {isEffective && (
                                <span className="px-1.5 py-0.5 rounded bg-emerald-500/20 border border-emerald-500/40 text-emerald-300 text-[9px] font-semibold leading-none">
                                  Effective
                                </span>
                              )}
                            </div>
                            <span
                              className={`text-xs font-bold font-mono tabular-nums mt-1 ${
                                entry.date
                                  ? isEffective
                                    ? 'text-emerald-300'
                                    : 'text-foreground'
                                  : 'text-muted-foreground/50'
                              }`}
                            >
                              {entry.date ? formatShortDate(entry.date) : '—'}
                            </span>
                          </div>
                        );
                      })}
                    </div>
                  </section>
                )}

                <section className="space-y-1.5">
                  <h4 className="text-xs font-bold uppercase tracking-wider text-muted-foreground">
                    Synopsis
                  </h4>
                  <p className="text-xs sm:text-sm text-foreground/90 leading-relaxed">
                    {selectedItem.overview || 'No synopsis available yet.'}
                  </p>
                </section>

                <section className="space-y-2">
                  <h4 className="text-xs font-bold uppercase tracking-wider text-muted-foreground flex items-center gap-1.5">
                    <Star className="w-3.5 h-3.5 text-amber-400" />
                    Ratings Across 7 Platforms
                  </h4>
                  <div className="grid grid-cols-2 sm:grid-cols-4 gap-2">
                    {allSevenRatings(selectedItem.ratings).map((r) => (
                      <div
                        key={r.key}
                        className="rounded-xl border border-border/60 bg-muted/35 p-2.5 flex flex-col justify-between"
                      >
                        <span className="text-[10px] font-medium text-muted-foreground">
                          {r.label}
                        </span>
                        <span className={`text-sm font-bold font-mono mt-0.5 ${r.value ? r.accent : 'text-muted-foreground/50'}`}>
                          {r.value ?? '—'}
                        </span>
                        {r.sub && (
                          <span className="text-[9px] text-muted-foreground truncate mt-0.5">
                            {r.sub}
                          </span>
                        )}
                      </div>
                    ))}
                  </div>
                </section>

                <section className="space-y-2">
                  <h4 className="text-xs font-bold uppercase tracking-wider text-muted-foreground flex items-center gap-1.5">
                    <TvMinimalPlay className="w-3.5 h-3.5 text-emerald-400" />
                    OTT Availability ({DEFAULT_REGION})
                  </h4>
                  {selectedItem.is_on_ott && selectedItem.ott_providers?.length > 0 ? (
                    <div className="flex flex-wrap gap-2">
                      {selectedItem.ott_providers.map((p) => (
                        <div
                          key={`${p.name}-${p.kind}`}
                          className="inline-flex items-center gap-2 px-2.5 py-1.5 rounded-xl border border-emerald-500/30 bg-emerald-500/10"
                        >
                          {p.logo_url && (
                            <img
                              src={p.logo_url}
                              alt=""
                              aria-hidden="true"
                              className="w-5 h-5 rounded object-cover"
                              onError={(e) => {
                                e.currentTarget.style.display = 'none';
                              }}
                            />
                          )}
                          <div className="flex flex-col leading-tight">
                            <span className="text-xs font-semibold text-foreground">{p.name}</span>
                            <span className="text-[10px] text-emerald-300">
                              {formatProviderKind(p.kind)}
                            </span>
                          </div>
                        </div>
                      ))}
                    </div>
                  ) : (
                    <div className="rounded-xl border border-amber-500/30 bg-amber-500/10 px-3 py-2 text-xs text-amber-200 flex items-center gap-2">
                      <Clock className="w-4 h-4 shrink-0 text-amber-400" />
                      <span>
                        Not currently streaming on OTT in {DEFAULT_REGION}. Add it to your Watchlist to get notified when it arrives.
                      </span>
                    </div>
                  )}
                </section>

                {selectedItem.cast && selectedItem.cast.length > 0 && (
                  <section className="space-y-2">
                    <h4 className="text-xs font-bold uppercase tracking-wider text-muted-foreground flex items-center gap-1.5">
                      <Users className="w-3.5 h-3.5 text-sky-400" />
                      Cast
                    </h4>
                    <div className="grid grid-cols-2 sm:grid-cols-3 gap-2">
                      {selectedItem.cast.slice(0, 12).map((member) => (
                        <div
                          key={`${member.name}-${member.character ?? ''}`}
                          className="flex items-center gap-2 p-2 rounded-xl border border-border/50 bg-background/50 min-w-0"
                        >
                          <div className="w-8 h-8 rounded-full bg-muted border border-border/60 overflow-hidden shrink-0 flex items-center justify-center text-[10px] font-bold text-muted-foreground">
                            {member.profile_url ? (
                              <img
                                src={member.profile_url}
                                alt={member.name}
                                loading="lazy"
                                className="w-full h-full object-cover"
                                onError={(e) => {
                                  e.currentTarget.style.display = 'none';
                                }}
                              />
                            ) : (
                              member.name
                                .split(' ')
                                .slice(0, 2)
                                .map((s) => s[0])
                                .join('')
                                .toUpperCase()
                            )}
                          </div>
                          <div className="min-w-0 flex-1">
                            <p className="text-xs font-semibold text-foreground truncate">
                              {member.name}
                            </p>
                            {member.character && (
                              <p className="text-[10px] text-muted-foreground truncate">
                                {member.character}
                              </p>
                            )}
                          </div>
                        </div>
                      ))}
                    </div>
                  </section>
                )}

                <p className="text-[10px] text-muted-foreground pt-2 border-t border-border/40">
                  {attribution.tmdb} {attribution.justwatch}
                </p>
              </div>
            </>
          )}
        </DialogContent>
      </Dialog>
    </div>
  );
};
