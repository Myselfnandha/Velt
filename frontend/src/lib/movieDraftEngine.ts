/**
 * Movie Draft Engine (Deep Module)
 *
 * Automatically detects movie franchises, sequels, sagas, and release year groupings
 * from Telegram video archives behind a clean, focused public interface.
 */

import type { CinemaVideo } from '@/types';
import { cleanFileName, formatBytes, formatDuration, stripLeadingChannelSpam } from '@/lib/formatters';
import { formatMediaDate, normalizeDateToSeconds, isSeriesVideo } from '@/lib/seriesDraftEngine';

export interface MovieDraftItem {
  video: CinemaVideo;
  cleanTitle: string;
  franchiseTitle: string;
  year?: number;
  partNumber?: number;
  resolution?: string;
  audio?: string;
  releaseDate: number; // Unix timestamp in seconds
  formattedDate: string;
  durationFormatted: string;
  sizeFormatted: string;
}

export interface MovieCollectionDraft {
  id: string; // Lowercase slug / canonical key
  collectionTitle: string;
  type: 'franchise' | 'year_group';
  totalMovies: number;
  totalBytes: number;
  latestDate: number; // Unix timestamp of newest movie post
  earliestDate: number;
  latestDateFormatted: string;
  latestYear?: number;
  earliestYear?: number;
  leadThumbUrl?: string;
  movies: MovieDraftItem[];
}

export type MovieSortOption = 'upload-year-desc' | 'upload-year-asc' | 'date-desc' | 'date-asc' | 'year-desc' | 'year-asc' | 'title-asc' | 'size-desc';

export interface MovieDraftOptions {
  sortBy?: MovieSortOption;
  filterQuery?: string;
  chatTitle?: string;
}

const GENERIC_SINGLE_FRANCHISE_ROOTS = new Set([
  'love',
  'king',
  'star',
  'life',
  'home',
  'time',
  'dark',
  'gold',
  'fire',
  'blue',
  'good',
  'best',
  'real',
  'last',
  'lost',
]);

function normalizeFranchiseTokens(title: string): string[] {
  return title
    .toLowerCase()
    .replace(/[^a-z0-9\s]+/g, ' ')
    .trim()
    .split(/\s+/)
    .filter(Boolean);
}

function isFranchiseTokenPrefixMatch(baseTokens: string[], candidateTokens: string[]): boolean {
  if (baseTokens.length === 0 || candidateTokens.length === 0) return false;
  if (baseTokens.length === candidateTokens.length) {
    return baseTokens.every((tok, idx) => candidateTokens[idx] === tok);
  }
  if (baseTokens.length > candidateTokens.length) return false;
  if (baseTokens.length === 1) {
    const root = baseTokens[0];
    if (root.length < 4 || GENERIC_SINGLE_FRANCHISE_ROOTS.has(root)) {
      return false;
    }
  }
  return baseTokens.every((tok, idx) => candidateTokens[idx] === tok);
}

/**
 * Extracts the canonical franchise root title, release year, and sequel part from a movie title.
 */
export function getMovieQualityScore(video: CinemaVideo): number {
  const fn = (video.filename || '').toLowerCase();
  const res = (video.resolution || '').toLowerCase();
  const sz = video.size || video.file_size || 0;
  let score = 0;
  if (fn.includes('2160p') || fn.includes('4k') || res.includes('4k')) {
    score += 50000;
  } else if (fn.includes('1440p') || fn.includes('2k') || res.includes('1440p')) {
    score += 40000;
  } else if (fn.includes('1080p') || res.includes('1080p')) {
    score += 30000;
  } else if (fn.includes('720p') || res.includes('720p')) {
    score += 20000;
  } else if (fn.includes('480p') || res.includes('480p')) {
    score += 10000;
  }
  if (fn.includes('bluray') || fn.includes('remux')) {
    score += 5000;
  } else if (fn.includes('web-dl') || fn.includes('webrip')) {
    score += 3000;
  } else if (fn.includes('hdrip')) {
    score += 2000;
  }
  score += sz / (1024 * 1024);
  return score;
}

export function cleanCanonicalMovieTitle(filename: string): { displayTitle: string; groupKey: string; year?: number } {
  const spamKeywords = [
    'moviebox\\s*studios',
    'cszmovies',
    'trending\\s*tamizhaas',
    'sklink(?:\\s*files)?',
    'prakytv',
    'vip\\s*linkzz?',
    'onlyhd4u',
    'secl4u',
    'movieemanhd',
    'tamilhq',
    'tamilmv',
    'tamilblasters',
    'hq',
    'hs\\s*\\d*',
    'tr',
    'hd',
    'web\\-dl',
    'webrip',
    'bdrip',
    'hdrip',
    'bluray',
    'x264',
    'x265',
    'hevc',
    'aac\\d*',
    'ddp',
    'atmos',
    'esub',
    'combined',
    'true\\s*w',
    '[0-9]+(?:\\.[0-9]+)?\\s*(?:gb|mb)',
    'mkv',
    'mp4',
    'avi',
    'webm',
    'amzn',
    'ds4k',
    'v2',
    'nf',
    'hi',
    'imax',
    'prehd',
    'yts',
    'tam',
    'tel',
    'hin',
    'eng',
    'clean',
    'x26samar',
  ];

  let clean = stripLeadingChannelSpam(
    filename.replace(/\.(mkv|mp4|mov|avi|webm|flv|m4v|ts)$/i, '').replace(/_/g, ' ')
  );
  for (const sp of spamKeywords) {
    clean = clean.replace(new RegExp(`\\b@?${sp}\\b`, 'gi'), ' ');
  }
  clean = stripLeadingChannelSpam(clean.replace(/[~@#*➥➠🪫━`]+/gu, ' '));

  let year: number | undefined;
  const ym = clean.match(/(?:^|\D)(19\d{2}|20\d{2})(?:\D|$)/);
  if (ym) {
    year = parseInt(ym[1], 10);
  }

  let titlePart = ym && ym.index !== undefined ? clean.substring(0, ym.index) : clean;
  titlePart = titlePart.replace(/[()[\]\-_:.]+/g, ' ').replace(/\s+/g, ' ').trim();

  if (!titlePart || titlePart.length < 2) {
    titlePart = clean.replace(/[()[\]\-_:.]+/g, ' ').replace(/\s+/g, ' ').trim();
  }

  const words = titlePart.split(' ').filter(Boolean).map(w => w.charAt(0).toUpperCase() + w.slice(1).toLowerCase());
  titlePart = words.join(' ');

  const displayTitle = year ? `${titlePart} (${year})` : titlePart;
  const groupKey = `${titlePart.toLowerCase()}__${year || 'na'}`;
  return { displayTitle, groupKey, year };
}

export function extractMovieMetadata(filename: string): {
  cleanTitle: string;
  franchiseTitle: string;
  year?: number;
  partNumber?: number;
} {
  let year: number | undefined;
  const rawClean = filename.replace(/\.(mkv|mp4|mov|avi|webm|flv|m4v|ts)$/i, '').replace(/_/g, ' ');
  const yearMatch = rawClean.match(/(?:^|\D)(19\d{2}|20\d{2})(?:\D|$)/);
  if (yearMatch) {
    year = parseInt(yearMatch[1], 10);
  }

  const clean = cleanFileName(filename) || filename;

  let partNumber: number | undefined;
  const partMatch = clean.match(/\b(?:part|chapter|vol(?:ume)?|pt)\s*[:.\-_]?\s*(\d{1,2}|[ivx]+)\b/i);
  if (partMatch) {
    const rawVal = partMatch[1].toLowerCase();
    if (/^\d+$/.test(rawVal)) {
      partNumber = parseInt(rawVal, 10);
    } else {
      const romanMap: Record<string, number> = { i: 1, ii: 2, iii: 3, iv: 4, v: 5, vi: 6, vii: 7, viii: 8, ix: 9, x: 10 };
      partNumber = romanMap[rawVal] || 1;
    }
  }

  let working = clean
    .replace(/\b(19\d\d|20\d\d)\b/g, ' ')
    .replace(/\b(2160p|4k|1080p|720p|480p|uhd|fhd|hd|hdr|remux|bluray|web-dl|webrip|x264|x265|hevc|ddp|atmos|esub)\b/gi, ' ')
    .replace(/\b(?:part|chapter|vol(?:ume)?|pt)\s*[:.\-_]?\s*(\d{1,2}|[ivx]+)\b/gi, ' ')
    .replace(/[()[\]{}]/g, ' ')
    .replace(/^(?:org|com|net|tv|hd|link|linkzz|official|tamilmv|tamilblasters)\s+/i, '')
    .trim();

  let franchise = working;
  const colonIdx = working.indexOf(':');
  if (colonIdx > 2) {
    franchise = working.substring(0, colonIdx).trim();
  } else {
    const dashIdx = working.indexOf(' - ');
    if (dashIdx > 2) {
      franchise = working.substring(0, dashIdx).trim();
    }
  }

  const trailingNumMatch = franchise.match(/^(.*?)\s+(\d{1,2})$/);
  if (trailingNumMatch && trailingNumMatch[1].length >= 3) {
    const candidatePart = parseInt(trailingNumMatch[2], 10);
    if (candidatePart >= 1 && candidatePart <= 9) {
      franchise = trailingNumMatch[1].trim();
      if (!partNumber) {
        partNumber = candidatePart;
      }
    }
  }

  franchise = franchise.replace(/\s+/g, ' ').trim() || clean;

  return {
    cleanTitle: clean,
    franchiseTitle: franchise,
    year,
    partNumber,
  };
}

/**
 * Deep Module Main Entry:
 * Automatically drafts movie franchises, sagas, and year collections from standalone videos.
 */
export function draftMoviesByFranchiseAndYear(
  videos: CinemaVideo[],
  options?: MovieDraftOptions
): {
  movieTitleGroups: MovieCollectionDraft[];
  franchises: MovieCollectionDraft[];
  yearCollections: MovieCollectionDraft[];
  allMovieDrafts: MovieDraftItem[];
} {
  const sortBy = options?.sortBy || 'date-desc';
  const filterQuery = (options?.filterQuery || '').trim().toLowerCase();

  // 1. Filter out series and map to MovieDraftItems
  const movieItems: MovieDraftItem[] = [];

  videos.forEach((video) => {
    // Exclude series/episodes consistently with CinemaView heuristics
    if (isSeriesVideo(video, options?.chatTitle)) return;

    const meta = extractMovieMetadata(video.filename);
    const dateSec = normalizeDateToSeconds(video.date);

    movieItems.push({
      video,
      cleanTitle: meta.cleanTitle,
      franchiseTitle: meta.franchiseTitle,
      year: meta.year,
      partNumber: meta.partNumber,
      resolution: video.resolution,
      audio: undefined,
      releaseDate: dateSec,
      formattedDate: formatMediaDate(dateSec),
      durationFormatted: formatDuration(video.duration),
      sizeFormatted: formatBytes(video.size || video.file_size || 0),
    });
  });

  // 2. Cluster into Franchises (where 2 or more movies share the same franchise root title)
  const rawFranchiseMap = new Map<string, MovieDraftItem[]>();

  movieItems.forEach((item) => {
    const key = item.franchiseTitle.toLowerCase();
    if (!rawFranchiseMap.has(key)) {
      rawFranchiseMap.set(key, []);
    }
    rawFranchiseMap.get(key)!.push(item);
  });

  // Merge Franchises sharing strict leading token prefixes (e.g. "Avatar" & "Avatar The Way of Water")
  const mergedFranchiseMap = new Map<string, { title: string; tokens: string[]; items: MovieDraftItem[] }>();
  const franchiseEntries = Array.from(rawFranchiseMap.entries())
    .map(([key, items]) => ({ key, tokens: normalizeFranchiseTokens(key), items }))
    .sort((a, b) => a.tokens.length - b.tokens.length || a.key.length - b.key.length);

  franchiseEntries.forEach(({ key, tokens, items }) => {
    let merged = false;

    for (const [existingKey, existingData] of mergedFranchiseMap.entries()) {
      if (existingKey === key || isFranchiseTokenPrefixMatch(existingData.tokens, tokens)) {
        existingData.items.push(...items);
        merged = true;
        break;
      }
    }

    if (!merged) {
      mergedFranchiseMap.set(key, {
        title: items[0]?.franchiseTitle || key,
        tokens,
        items: [...items],
      });
    }
  });

  const franchises: MovieCollectionDraft[] = [];

  mergedFranchiseMap.forEach((fData, fKey) => {
    // A franchise requires 2 or more movies
    if (fData.items.length >= 2) {
      // Sort movies within franchise: by part number or release year or date
      fData.items.sort((a, b) => {
        if (a.partNumber && b.partNumber) return a.partNumber - b.partNumber;
        if (a.year && b.year) return a.year - b.year;
        return a.releaseDate - b.releaseDate;
      });

      const totalBytes = fData.items.reduce((acc, m) => acc + (m.video.size || m.video.file_size || 0), 0);
      const dates = fData.items.map((m) => m.releaseDate).filter((d) => d > 0);
      const years = fData.items.map((m) => m.year).filter((y): y is number => Boolean(y));
      const latestDate = dates.length > 0 ? Math.max(...dates) : 0;
      const earliestDate = dates.length > 0 ? Math.min(...dates) : 0;
      const firstItem = fData.items[0];
      const leadThumb =
        fData.items.find((m) => m.video.thumb_url)?.video.thumb_url ||
        (firstItem?.video
          ? `/stream/${encodeURIComponent(String(firstItem.video.chat_id))}/${firstItem.video.message_id}/thumb`
          : undefined);

      franchises.push({
        id: `franchise_${fKey}`,
        collectionTitle: `${fData.title} Franchise`,
        type: 'franchise',
        totalMovies: fData.items.length,
        totalBytes,
        latestDate,
        earliestDate,
        latestDateFormatted: formatMediaDate(latestDate),
        latestYear: years.length > 0 ? Math.max(...years) : undefined,
        earliestYear: years.length > 0 ? Math.min(...years) : undefined,
        leadThumbUrl: leadThumb,
        movies: fData.items,
      });
    }
  });

  // 3. Cluster Standalone Movies by Filename Release Year (falling back to Upload Year)
  const yearMap = new Map<string, MovieDraftItem[]>();

  movieItems.forEach((m) => {
    const uploadYr = m.releaseDate > 0 ? new Date(m.releaseDate * 1000).getFullYear() : undefined;
    const effectiveYr = m.year ?? uploadYr;
    const yrLabel = effectiveYr ? `${effectiveYr}` : 'Archive Collection';
    if (!yearMap.has(yrLabel)) {
      yearMap.set(yrLabel, []);
    }
    yearMap.get(yrLabel)!.push(m);
  });

  const yearCollections: MovieCollectionDraft[] = [];

  // Sort year keys descending (2026, 2025, 2024...)
  const sortedYearKeys = Array.from(yearMap.keys()).sort((a, b) => {
    const numA = parseInt(a, 10) || 0;
    const numB = parseInt(b, 10) || 0;
    return numB - numA;
  });

  sortedYearKeys.forEach((yKey) => {
    const items = yearMap.get(yKey) || [];
    items.sort((a, b) => b.releaseDate - a.releaseDate);

    const totalBytes = items.reduce((acc, m) => acc + (m.video.size || m.video.file_size || 0), 0);
    const dates = items.map((m) => m.releaseDate).filter((d) => d > 0);
    const latestDate = dates.length > 0 ? Math.max(...dates) : 0;
    const earliestDate = dates.length > 0 ? Math.min(...dates) : 0;
    const firstItem = items[0];
    const leadThumb =
      items.find((m) => m.video.thumb_url)?.video.thumb_url ||
      (firstItem?.video
        ? `/stream/${encodeURIComponent(String(firstItem.video.chat_id))}/${firstItem.video.message_id}/thumb`
        : undefined);

    yearCollections.push({
      id: `year_${yKey.toLowerCase().replace(/\s+/g, '_')}`,
      collectionTitle: yKey === 'Archive Collection' ? yKey : `${yKey} Movies`,
      type: 'year_group',
      totalMovies: items.length,
      totalBytes,
      latestDate,
      earliestDate,
      latestDateFormatted: formatMediaDate(latestDate),
      latestYear: parseInt(yKey, 10) || undefined,
      earliestYear: parseInt(yKey, 10) || undefined,
      leadThumbUrl: leadThumb,
      movies: items,
    });
  });

  const titleMap = new Map<string, MovieDraftItem[]>();
  movieItems.forEach((m) => {
    const parsed = cleanCanonicalMovieTitle(m.video.filename);
    const key = parsed.groupKey;
    if (!titleMap.has(key)) {
      titleMap.set(key, []);
    }
    titleMap.get(key)!.push(m);
  });

  const movieTitleGroups: MovieCollectionDraft[] = [];
  titleMap.forEach((items, tKey) => {
    items.sort((a, b) => {
      const qA = getMovieQualityScore(a.video);
      const qB = getMovieQualityScore(b.video);
      if (qB !== qA) return qB - qA;
      return b.releaseDate - a.releaseDate;
    });

    const lead = items[0];
    const parsed = cleanCanonicalMovieTitle(lead.video.filename);
    const totalBytes = items.reduce((acc, m) => acc + (m.video.size || m.video.file_size || 0), 0);
    const dates = items.map((m) => m.releaseDate).filter((d) => d > 0);
    const latestDate = dates.length > 0 ? Math.max(...dates) : 0;
    const earliestDate = dates.length > 0 ? Math.min(...dates) : 0;
    const leadThumb =
      items.find((m) => m.video.thumb_url)?.video.thumb_url ||
      (lead?.video
        ? `/stream/${encodeURIComponent(String(lead.video.chat_id))}/${lead.video.message_id}/thumb`
        : undefined);

    movieTitleGroups.push({
      id: `movie_${tKey.replace(/[^a-z0-9]/g, '_')}`,
      collectionTitle: parsed.displayTitle,
      type: 'franchise',
      totalMovies: items.length,
      totalBytes,
      latestDate,
      earliestDate,
      latestDateFormatted: formatMediaDate(latestDate),
      latestYear: lead.year,
      earliestYear: lead.year,
      leadThumbUrl: leadThumb,
      movies: items,
    });
  });

  const getUploadYear = (tsSec: number) => (tsSec > 0 ? new Date(tsSec * 1000).getFullYear() : 0);

  const sortCollectionFn = (a: MovieCollectionDraft, b: MovieCollectionDraft) => {
    if (sortBy === 'upload-year-desc') {
      if (a.type === 'year_group' && b.type === 'year_group') {
        return (b.latestYear || getUploadYear(b.latestDate)) - (a.latestYear || getUploadYear(a.latestDate)) || b.latestDate - a.latestDate;
      }
      return getUploadYear(b.latestDate) - getUploadYear(a.latestDate) || b.latestDate - a.latestDate;
    }
    if (sortBy === 'upload-year-asc') {
      if (a.type === 'year_group' && b.type === 'year_group') {
        return (a.latestYear || getUploadYear(a.latestDate) || 9999) - (b.latestYear || getUploadYear(b.latestDate) || 9999) || a.latestDate - b.latestDate;
      }
      return (getUploadYear(a.latestDate) || 9999) - (getUploadYear(b.latestDate) || 9999) || a.latestDate - b.latestDate;
    }
    if (sortBy === 'date-desc') return b.latestDate - a.latestDate;
    if (sortBy === 'date-asc') return a.latestDate - b.latestDate;
    if (sortBy === 'year-desc') return (b.latestYear || 0) - (a.latestYear || 0) || b.latestDate - a.latestDate;
    if (sortBy === 'year-asc') return (a.latestYear || 9999) - (b.latestYear || 9999) || a.latestDate - b.latestDate;
    if (sortBy === 'title-asc') return a.collectionTitle.localeCompare(b.collectionTitle);
    if (sortBy === 'size-desc') return b.totalBytes - a.totalBytes;
    return 0;
  };

  franchises.sort(sortCollectionFn);
  yearCollections.sort(sortCollectionFn);
  movieTitleGroups.sort(sortCollectionFn);

  let filteredFranchises = franchises;
  let filteredYearCollections = yearCollections;
  let filteredMovieTitles = movieTitleGroups;

  if (filterQuery) {
    filteredFranchises = franchises.filter((f) =>
      f.collectionTitle.toLowerCase().includes(filterQuery) ||
      f.movies.some((m) => m.cleanTitle.toLowerCase().includes(filterQuery))
    );
    filteredYearCollections = yearCollections.filter((y) =>
      y.collectionTitle.toLowerCase().includes(filterQuery) ||
      y.movies.some((m) => m.cleanTitle.toLowerCase().includes(filterQuery))
    );
    filteredMovieTitles = movieTitleGroups.filter((g) =>
      g.collectionTitle.toLowerCase().includes(filterQuery) ||
      g.movies.some((m) => m.cleanTitle.toLowerCase().includes(filterQuery))
    );
  }

  return {
    movieTitleGroups: filteredMovieTitles,
    franchises: filteredFranchises,
    yearCollections: filteredYearCollections,
    allMovieDrafts: movieItems,
  };
}
