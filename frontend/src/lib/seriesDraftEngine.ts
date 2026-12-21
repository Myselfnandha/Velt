/**
 * Web Series Draft Engine (Deep Module)
 *
 * Encapsulates the algorithmic detection, title canonicalization, multi-pattern
 * season/episode extraction, fuzzy show clustering, and multi-dimensional date
 * sorting of episodic Telegram video streams behind a clean, focused interface.
 */

import type { CinemaVideo } from '@/types';
import { cleanFileName, formatBytes, formatDuration, stripLeadingChannelSpam } from '@/lib/formatters';

/**
 * Format a Unix timestamp (seconds or milliseconds) or ISO string into a human-readable date.
 * Example: 1730764800 -> "Nov 5, 2026"
 */
export function formatMediaDate(dateVal?: number | string): string {
  if (!dateVal) return '';
  const num = typeof dateVal === 'string' ? Number(dateVal) : dateVal;
  let date: Date;

  if (!isNaN(num) && num > 0) {
    // If timestamp is in seconds (< 10^11), convert to milliseconds
    const ms = num < 10000000000 ? num * 1000 : num;
    date = new Date(ms);
  } else if (typeof dateVal === 'string') {
    date = new Date(dateVal);
  } else {
    return '';
  }

  if (isNaN(date.getTime())) return '';

  return new Intl.DateTimeFormat('en-US', {
    month: 'short',
    day: 'numeric',
    year: 'numeric',
  }).format(date);
}

/**
 * Normalizes date into a numeric Unix timestamp in seconds for consistent sorting.
 */
export function normalizeDateToSeconds(dateVal?: number | string): number {
  if (!dateVal) return 0;
  const num = typeof dateVal === 'string' ? Number(dateVal) : dateVal;
  if (!isNaN(num) && num > 0) {
    return num < 10000000000 ? num : Math.floor(num / 1000);
  }
  if (typeof dateVal === 'string') {
    const parsed = Date.parse(dateVal);
    if (!isNaN(parsed)) {
      return Math.floor(parsed / 1000);
    }
  }
  return 0;
}

export interface WebSeriesEpisode {
  video: CinemaVideo;
  canonicalTitle: string;
  seasonNumber: number;
  seasonLabel: string;
  episodeNumber: number;
  episodeLabel: string;
  displayTitle: string;
  releaseDate: number; // Unix timestamp in seconds
  formattedDate: string;
  durationFormatted: string;
  sizeFormatted: string;
}

export interface WebSeriesSeason {
  seasonNumber: number;
  seasonLabel: string;
  episodes: WebSeriesEpisode[];
  totalEpisodes: number;
  totalBytes: number;
  latestDate: number;
  earliestDate: number;
}

export interface WebSeriesDraft {
  id: string; // Lowercase slug / canonical key
  seriesTitle: string;
  totalSeasons: number;
  totalEpisodes: number;
  totalBytes: number;
  latestDate: number; // Timestamp of newest episode
  earliestDate: number; // Timestamp of oldest episode
  latestDateFormatted: string;
  leadThumbUrl?: string;
  seasons: WebSeriesSeason[]; // Sorted by seasonNumber ascending (Season 1, Season 2...)
  activeSeasonNumber: number; // Defaults to first season
}

export type SeriesSortOption = 'date-desc' | 'date-asc' | 'title-asc' | 'episodes-desc';
export type EpisodeSortOption = 'date-desc' | 'date-asc' | 'episode-asc' | 'episode-desc';

export interface DraftEngineOptions {
  seriesSortBy?: SeriesSortOption;
  episodeSortBy?: EpisodeSortOption;
  filterQuery?: string;
}

/**
 * Cleans raw filename or title text into a canonical web series name without
 * Telegram channel spam, release tags, years, or trailing volume/season noise.
 */
export function cleanSeriesTitle(raw: string): string {
  const normalized = raw
    .replace(/\.[a-zA-Z0-9]{2,4}$/, '')
    .replace(/[([][^)\]]*[)\]]/g, ' ')
    .replace(/\b(?:19\d\d|20\d\d)\b/g, ' ')
    .replace(/(\b\d{3,4}p)(?=[a-z]{2,})/gi, '$1 ')
    .replace(/[._-]+/g, ' ')
    .replace(/\s+/g, ' ')
    .trim();

  const withoutSpam = stripLeadingChannelSpam(normalized);

  const cleaned = withoutSpam
    .replace(
      /\b(1080p|720p|480p|4k|2160p|bluray|web-?dl|webrip|remux|hdr\d*|uhd|ds4k|x264|x265|hevc|h\.?26[45]|ddp\d*|atmos|aac\d*|6ch|5\.1|nf|netflix|amzn|dsnp|jhs|max|mx\s*player|true|remastered|clean|predvd|combined|unrated|untouched|single(?:\s+part)?|org\s*audio|tamil|telugu|hindi|malayalam|kannada|english|multi|dual|audio|audios|sub|esubs?|msubs?|mkv|mp4|avi|webm|\d+(?:\.\d+)?\s*(?:gb|mb|kb))\b/gi,
      ' '
    )
    .replace(/\b(?:v|vol|volume)\s*\d+\s*$/i, ' ')
    .replace(/\b(?:s\d{1,2}|season\s*\d{1,2}|complete|part\s*0*\d+)\s*$/i, ' ')
    .replace(/\s+/g, ' ')
    .trim();

  return stripLeadingChannelSpam(cleaned).replace(/\s+/g, ' ').trim();
}

function toDisplayCaseIfAllLower(title: string): string {
  if (!title || /[A-Z]/.test(title)) return title;
  return title.replace(/\b[a-z]/g, (ch) => ch.toUpperCase());
}

/**
 * Builds a collision-safe grouping key so release variants of the same show merge
 * cleanly without unanchored substring matching swallowing distinct shows.
 */
function normalizeSeriesGroupKey(title: string): string {
  const tokens = title
    .toLowerCase()
    .replace(/&/g, ' and ')
    .replace(/[^a-z0-9\s]+/g, ' ')
    .trim()
    .split(/\s+/)
    .filter(Boolean);

  if (tokens.length >= 3) {
    const contentTokens = tokens.filter((t) => t !== 'and');
    if (contentTokens.length >= 2) {
      return contentTokens.join('');
    }
  }
  return tokens.join('');
}

function choosePreferredSeriesTitle(variants: string[]): string {
  const counts = new Map<string, number>();
  for (const v of variants) {
    const t = v.trim();
    if (t) counts.set(t, (counts.get(t) || 0) + 1);
  }
  const unique = Array.from(counts.keys());
  if (unique.length === 0) return 'Web Series';

  unique.sort((a, b) => {
    const aMixed = /[a-z]/.test(a) && /[A-Z]/.test(a) ? 1 : 0;
    const bMixed = /[a-z]/.test(b) && /[A-Z]/.test(b) ? 1 : 0;
    if (aMixed !== bMixed) return bMixed - aMixed;
    const freqDiff = (counts.get(b) || 0) - (counts.get(a) || 0);
    if (freqDiff !== 0) return freqDiff;
    return a.length - b.length;
  });

  return unique[0];
}

const TRAILER_OR_PROMO_RE = /\b(?:trailer|teaser|glimpse|promo|first[\s._-]*look|sneak[\s._-]*peek)\b/i;

function parseQualityScore(video: CinemaVideo): [number, number, number] {
  const text = `${video.resolution || ''} ${video.filename || ''} ${video.title || ''}`.toLowerCase();
  let res = Number(video.height || 0);
  if (/(?:^|[^a-z0-9])(?:2160p|4k|uhd|ds4k)(?:[^a-z0-9]|$)/.test(text)) res = Math.max(res, 2160);
  else if (/(?:^|[^a-z0-9])(?:1080p|fhd)(?:[^a-z0-9]|$)/.test(text)) res = Math.max(res, 1080);
  else if (/(?:^|[^a-z0-9])(?:720p|hd)(?:[^a-z0-9]|$)/.test(text)) res = Math.max(res, 720);
  else if (/(?:^|[^a-z0-9])(?:480p|sd)(?:[^a-z0-9]|$)/.test(text)) res = Math.max(res, 480);
  else if (/(?:^|[^a-z0-9])360p(?:[^a-z0-9]|$)/.test(text)) res = Math.max(res, 360);
  const size = Number(video.size || video.file_size || 0);
  const msgId = Number(video.message_id || 0);
  return [res, size, msgId];
}

/**
 * Deduplicate quality variants for playback/binge/playlist actions while keeping
 * one highest-quality release per (seasonNumber, episodeNumber). If activeVideo
 * matches an episode, keep activeVideo as the representative for that episode slot
 * so sequential Next/Previous navigation resolves its index cleanly.
 */
export function pickBestEpisodesPerNumber(
  episodes: WebSeriesEpisode[],
  activeVideo?: { chat_id: string | number; message_id: number } | null,
): WebSeriesEpisode[] {
  const bestByKey = new Map<string, WebSeriesEpisode>();
  const orderedKeys: string[] = [];

  for (const ep of episodes) {
    const key = `${ep.seasonNumber}:${ep.episodeNumber}`;
    const existing = bestByKey.get(key);
    if (!existing) {
      bestByKey.set(key, ep);
      orderedKeys.push(key);
      continue;
    }
    const isActive =
      activeVideo &&
      String(ep.video.chat_id) === String(activeVideo.chat_id) &&
      ep.video.message_id === activeVideo.message_id;
    const existingIsActive =
      activeVideo &&
      String(existing.video.chat_id) === String(activeVideo.chat_id) &&
      existing.video.message_id === activeVideo.message_id;

    if (isActive) {
      bestByKey.set(key, ep);
      continue;
    }
    if (existingIsActive) {
      continue;
    }
    const [rNew, sNew, mNew] = parseQualityScore(ep.video);
    const [rOld, sOld, mOld] = parseQualityScore(existing.video);
    if (rNew > rOld || (rNew === rOld && (sNew > sOld || (sNew === sOld && mNew > mOld)))) {
      bestByKey.set(key, ep);
    }
  }

  return orderedKeys.map((k) => bestByKey.get(k)!);
}

/**
 * Determines whether a cinema item represents a serialized show / episode
 * using filename patterns, explicit backend metadata, or source chat heuristics.
 */
export function isSeriesVideo(v: CinemaVideo, chatTitle?: string): boolean {
  if (TRAILER_OR_PROMO_RE.test(v.filename || '')) {
    return false;
  }
  const meta = extractSeriesMetadata(v.filename, chatTitle);
  if (meta.isSeries) return true;
  const fn = (v.filename || '').toLowerCase();
  if (/\b(s\d{1,2}|season\s*\d{1,2}|ep\s*\d{1,3}|episode\s*\d{1,3}|\d{1,2}x\d{2,3}|complete\s*season)\b/i.test(fn)) {
    return true;
  }
  const looksLikeSplitOrPartMovie = /\b(?:part\s*0*\d+|\d+\s+x2|single\s*part)\b/i.test(fn);
  if (!looksLikeSplitOrPartMovie && (v.is_series || Boolean(v.series_name || v.season || v.episode))) {
    return true;
  }
  if (chatTitle && /\b(series|episodes?|season|shows?)\b/i.test(chatTitle)) {
    return true;
  }
  return false;
}

export function extractSeriesMetadata(filename: string, channelName?: string): {
  isSeries: boolean;
  canonicalTitle: string;
  seasonNumber: number;
  seasonLabel: string;
  episodeNumber: number;
  episodeLabel: string;
  cleanTitle: string;
} {
  const baseName = filename.replace(/\.[a-zA-Z0-9]{2,4}$/, '');
  if (TRAILER_OR_PROMO_RE.test(baseName)) {
    return {
      isSeries: false,
      canonicalTitle: cleanFileName(filename) || baseName,
      seasonNumber: 1,
      seasonLabel: 'Season 1',
      episodeNumber: 1,
      episodeLabel: 'EP01',
      cleanTitle: cleanFileName(filename) || baseName,
    };
  }
  const normalizedBase = baseName
    .replace(/\((?:[^)]*?\b(s\d{1,2})[\s._-]*(ep?\d{1,3}(?:[\s-]+\d{1,3})?)\b[^)]*?)\)/gi, ' $1 $2 ')
    .replace(/s(\d{1,2})[\s._-]*e\((\d{1,3})\)/gi, 'S$1 E$2')
    .replace(/\b(v\d{1,2})(s\d{1,2})/gi, '$1 $2')
    .replace(/\b(s\d{1,2})(ep?\d{1,3})/gi, '$1 $2')
    .replace(/([a-zA-Z])(\b(?:19|20)\d{2}\b)/g, '$1 $2')
    .replace(/\b((?:19|20)\d{2}|s\d{1,2})([a-zA-Z]{2,})/g, '$1 $2');

  const seriesRegex =
    /^(.*?)(?:[\s._\-([]+)?(?:(s\d{1,2}|season\s*\d{1,2})(?:[\s._\-\])]+(?:combined|complete|full|pack|hdr\d*|uncut|unrated))?[\s._\-\])]*)(?:(e\d{1,3}(?:[\s-]+\d{1,3})?\b|ep\s*\d{1,3}(?:[\s-]+\d{1,3})?\b|episode\s*\d{1,3}(?:[\s-]+\d{1,3})?\b))(.*)$/i;
  let match = normalizedBase.match(seriesRegex);

  if (!match) {
    const secRegex = /\b[sS](\d{1,2})[\s._-]*(?:[eE][pP]?|\b)\s*(\d{1,3})\b(.*)$/i;
    const sec = normalizedBase.match(secRegex);
    if (sec) {
      match = [normalizedBase, normalizedBase.substring(0, sec.index), 'S' + sec[1], 'EP' + sec[2], sec[3] || ''];
    }
  }

  if (!match) {
    const completeRegex = /\b(?:(s\d{1,2}|season\s*\d{1,2}))[\s._-]*(?:complete|full|pack)\b(.*)$/i;
    const cMatch = normalizedBase.match(completeRegex);
    if (cMatch) {
      match = [normalizedBase, normalizedBase.substring(0, cMatch.index), cMatch[1], 'EP01', cMatch[2] || ''];
    }
  }

  if (match) {
    const rawTitle = (match[1] || '').trim();
    const trailingTitle = (match[4] || '').trim();
    let canonical = cleanSeriesTitle(rawTitle);

    if (!canonical && trailingTitle) {
      canonical = toDisplayCaseIfAllLower(cleanSeriesTitle(trailingTitle));
    }
    if (!canonical) {
      canonical = channelName ? cleanSeriesTitle(channelName.replace(/\b(channel|group|backup|official|index)\b/gi, '')) : 'Web Series';
    }
    if (!canonical) canonical = 'Web Series';

    const sSeason = (match[2] || 'S01').toUpperCase().replace(/\s+/g, ' ');
    const sEp = (match[3] || 'EP01').toUpperCase().replace(/\s+/g, ' ');
    const seasonNumber = parseInt(sSeason.replace(/\D/g, ''), 10) || 1;
    const seasonLabel = `Season ${seasonNumber}`;

    const episodeDigits = sEp.match(/\d{1,3}/);
    const episodeNumber = episodeDigits ? parseInt(episodeDigits[0], 10) : 1;
    const episodeLabel = `S${String(seasonNumber).padStart(2, '0')}E${String(episodeNumber).padStart(2, '0')}`;

    return {
      isSeries: true,
      canonicalTitle: canonical,
      seasonNumber,
      seasonLabel,
      episodeNumber,
      episodeLabel,
      cleanTitle: baseName,
    };
  }

  if (channelName && /\b(series|episodes?|season|shows?)\b/i.test(channelName)) {
    const epDigits = baseName.match(/\b\d{1,4}\b/);
    const epNum = epDigits ? parseInt(epDigits[0], 10) : 1;
    const chTitle = cleanSeriesTitle(channelName.replace(/\b(channel|group|backup|official|index)\b/gi, '')) || 'Web Series';
    return {
      isSeries: true,
      canonicalTitle: chTitle,
      seasonNumber: 1,
      seasonLabel: 'Season 1',
      episodeNumber: epNum,
      episodeLabel: `S01E${String(epNum).padStart(2, '0')}`,
      cleanTitle: baseName,
    };
  }

  return {
    isSeries: false,
    canonicalTitle: cleanFileName(filename) || baseName,
    seasonNumber: 1,
    seasonLabel: 'Season 1',
    episodeNumber: 1,
    episodeLabel: 'EP01',
    cleanTitle: cleanFileName(filename) || baseName,
  };
}

/**
 * Deep Module Main Entry:
 * Automatically drafts, organizes, and classifies web series by Season from an array of channel videos.
 */
export function draftWebSeriesBySeason(
  videos: CinemaVideo[],
  options?: DraftEngineOptions
): {
  drafts: WebSeriesDraft[];
  standaloneVideos: CinemaVideo[];
} {
  const seriesSortBy = options?.seriesSortBy || 'date-desc';
  const episodeSortBy = options?.episodeSortBy || 'episode-asc';
  const filterQuery = (options?.filterQuery || '').trim().toLowerCase();

  const rawShowsMap = new Map<string, { titleVariants: string[]; episodes: WebSeriesEpisode[] }>();
  const standaloneVideos: CinemaVideo[] = [];

  videos.forEach((video) => {
    const meta = extractSeriesMetadata(video.filename);
    const dateSec = normalizeDateToSeconds(video.date);
    const looksLikeSplitOrPartMovie =
      !meta.isSeries &&
      /\b(?:part\s*0*\d+|\d+\s+x2|single\s*part)\b/i.test(video.filename) &&
      !/\b(?:s\d{1,2}|season\s*\d{1,2}|ep\s*\d{1,3}|episode\s*\d{1,3}|\d{1,2}x\d{2,3})\b/i.test(video.filename);
    const isTrailerOrPromo = TRAILER_OR_PROMO_RE.test(video.filename || '');
    const isSeries = !isTrailerOrPromo && (meta.isSeries || (!looksLikeSplitOrPartMovie && Boolean(video.is_series || video.series_name || video.season || video.episode)));

    if (isSeries) {
      const canonicalTitle = meta.isSeries
        ? meta.canonicalTitle
        : (cleanSeriesTitle(video.series_name || '') || cleanSeriesTitle(video.filename) || 'Web Series');
      const key = normalizeSeriesGroupKey(canonicalTitle) || canonicalTitle.toLowerCase();
      if (!rawShowsMap.has(key)) {
        rawShowsMap.set(key, {
          titleVariants: [],
          episodes: [],
        });
      }

      const showEntry = rawShowsMap.get(key)!;
      showEntry.titleVariants.push(canonicalTitle);

      const seasonNum = meta.seasonNumber || video.season || 1;
      const epNum = meta.episodeNumber || video.episode || 1;

      const ep: WebSeriesEpisode = {
        video: {
          ...video,
          series_name: canonicalTitle,
          season: seasonNum,
          episode: epNum,
        },
        canonicalTitle,
        seasonNumber: seasonNum,
        seasonLabel: `Season ${seasonNum}`,
        episodeNumber: epNum,
        episodeLabel: `S${String(seasonNum).padStart(2, '0')}E${String(epNum).padStart(2, '0')}`,
        displayTitle: meta.cleanTitle || video.filename,
        releaseDate: dateSec,
        formattedDate: formatMediaDate(dateSec),
        durationFormatted: formatDuration(video.duration),
        sizeFormatted: formatBytes(video.size || video.file_size || 0),
      };

      showEntry.episodes.push(ep);
    } else {
      standaloneVideos.push(video);
    }
  });

  const mergedShowsMap = new Map<string, { canonicalTitle: string; episodes: WebSeriesEpisode[] }>();
  rawShowsMap.forEach((showData, showKey) => {
    const preferredTitle = choosePreferredSeriesTitle(showData.titleVariants);
    mergedShowsMap.set(showKey, {
      canonicalTitle: preferredTitle,
      episodes: showData.episodes.map((ep) => ({
        ...ep,
        canonicalTitle: preferredTitle,
        video: { ...ep.video, series_name: preferredTitle },
      })),
    });
  });

  // Construct WebSeriesDraft objects
  const drafts: WebSeriesDraft[] = [];

  mergedShowsMap.forEach((show, showKey) => {
    if (show.episodes.length > 0) {
      const seasonMap = new Map<number, WebSeriesEpisode[]>();

      show.episodes.forEach((ep) => {
        if (!seasonMap.has(ep.seasonNumber)) {
          seasonMap.set(ep.seasonNumber, []);
        }
        seasonMap.get(ep.seasonNumber)!.push(ep);
      });

      // Sort episodes inside each season based on episodeSortBy
      const seasons: WebSeriesSeason[] = [];
      let seriesLatestDate = 0;
      let seriesEarliestDate = Number.MAX_SAFE_INTEGER;
      let seriesTotalBytes = 0;

      const sortedSeasonNumbers = Array.from(seasonMap.keys()).sort((a, b) => a - b);

      sortedSeasonNumbers.forEach((sNum) => {
        const eps = seasonMap.get(sNum) || [];

        eps.sort((a, b) => {
          if (episodeSortBy === 'date-desc') return b.releaseDate - a.releaseDate;
          if (episodeSortBy === 'date-asc') return a.releaseDate - b.releaseDate;
          if (episodeSortBy === 'episode-desc') return b.episodeNumber - a.episodeNumber;
          return a.episodeNumber - b.episodeNumber; // Default: episode-asc (1 -> N)
        });

        const seasonBytes = eps.reduce((sum, e) => sum + (e.video.size || e.video.file_size || 0), 0);
        const seasonDates = eps.map((e) => e.releaseDate).filter((d) => d > 0);
        const sLatest = seasonDates.length > 0 ? Math.max(...seasonDates) : 0;
        const sEarliest = seasonDates.length > 0 ? Math.min(...seasonDates) : 0;

        if (sLatest > seriesLatestDate) seriesLatestDate = sLatest;
        if (sEarliest > 0 && sEarliest < seriesEarliestDate) seriesEarliestDate = sEarliest;
        seriesTotalBytes += seasonBytes;

        seasons.push({
          seasonNumber: sNum,
          seasonLabel: `Season ${sNum}`,
          episodes: eps,
          totalEpisodes: eps.length,
          totalBytes: seasonBytes,
          latestDate: sLatest,
          earliestDate: sEarliest,
        });
      });

      if (seriesEarliestDate === Number.MAX_SAFE_INTEGER) seriesEarliestDate = 0;

      const firstEp = show.episodes[0];
      const leadThumb =
        show.episodes.find((e) => e.video.thumb_url)?.video.thumb_url ||
        (firstEp?.video
          ? `/stream/${encodeURIComponent(String(firstEp.video.chat_id))}/${firstEp.video.message_id}/thumb`
          : undefined);

      drafts.push({
        id: showKey,
        seriesTitle: show.canonicalTitle,
        totalSeasons: seasons.length,
        totalEpisodes: show.episodes.length,
        totalBytes: seriesTotalBytes,
        latestDate: seriesLatestDate,
        earliestDate: seriesEarliestDate,
        latestDateFormatted: formatMediaDate(seriesLatestDate),
        leadThumbUrl: leadThumb,
        seasons,
        activeSeasonNumber: seasons[0]?.seasonNumber || 1,
      });
    } else {
      // Single solitary episode without siblings treats as standalone
      standaloneVideos.push(...show.episodes.map((e) => e.video));
    }
  });

  // Apply search filtering on drafts if query is provided
  let filteredDrafts = drafts;
  if (filterQuery) {
    filteredDrafts = drafts.filter((d) =>
      d.seriesTitle.toLowerCase().includes(filterQuery) ||
      d.seasons.some((s) => s.episodes.some((e) => e.displayTitle.toLowerCase().includes(filterQuery)))
    );
  }

  // Sort Drafts based on seriesSortBy
  filteredDrafts.sort((a, b) => {
    if (seriesSortBy === 'date-desc') return b.latestDate - a.latestDate;
    if (seriesSortBy === 'date-asc') return a.latestDate - b.latestDate;
    if (seriesSortBy === 'title-asc') return a.seriesTitle.localeCompare(b.seriesTitle);
    if (seriesSortBy === 'episodes-desc') return b.totalEpisodes - a.totalEpisodes;
    return 0;
  });

  return {
    drafts: filteredDrafts,
    standaloneVideos,
  };
}
