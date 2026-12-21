export function formatBytes(bytes?: number, decimals = 2): string {
  if (!bytes || bytes <= 0 || isNaN(bytes)) return '0 B';
  const k = 1024;
  const dm = decimals < 0 ? 0 : decimals;
  const sizes = ['B', 'KB', 'MB', 'GB', 'TB'];
  const i = Math.floor(Math.log(bytes) / Math.log(k));
  const clampedIdx = Math.min(i, sizes.length - 1);
  return `${parseFloat((bytes / Math.pow(k, clampedIdx)).toFixed(dm))} ${sizes[clampedIdx]}`;
}

export function formatSpeed(bytesPerSec?: number): string {
  if (!bytesPerSec || bytesPerSec <= 0) return '0 KB/s';
  return `${formatBytes(bytesPerSec, 1)}/s`;
}

export function formatETA(seconds?: number): string {
  if (!seconds || seconds <= 0 || !isFinite(seconds)) return '--';
  const sec = Math.round(seconds);
  if (sec < 60) return `${sec}s`;
  const min = Math.floor(sec / 60);
  const remSec = sec % 60;
  if (min < 60) return `${min}m ${remSec}s`;
  const hrs = Math.floor(min / 60);
  const remMin = min % 60;
  return `${hrs}h ${remMin}m`;
}

export function formatDuration(seconds?: number): string {
  if (!seconds || seconds <= 0 || !isFinite(seconds)) return '0:00';
  const total = Math.floor(seconds);
  const hrs = Math.floor(total / 3600);
  const mins = Math.floor((total % 3600) / 60);
  const secs = total % 60;

  if (hrs > 0) {
    return `${hrs}:${mins.toString().padStart(2, '0')}:${secs.toString().padStart(2, '0')}`;
  }
  return `${mins}:${secs.toString().padStart(2, '0')}`;
}

export function getFileCategory(filename?: string): 'video' | 'audio' | 'photo' | 'archive' | 'document' {
  if (!filename) return 'document';
  const ext = filename.split('.').pop()?.toLowerCase() || '';
  if (['mp4', 'mkv', 'mov', 'avi', 'webm', 'flv', 'm4v', 'ts'].includes(ext)) return 'video';
  if (['mp3', 'wav', 'flac', 'aac', 'ogg', 'm4a', 'opus'].includes(ext)) return 'audio';
  if (['jpg', 'jpeg', 'png', 'webp', 'gif', 'bmp', 'svg'].includes(ext)) return 'photo';
  if (['zip', 'rar', '7z', 'tar', 'gz', 'iso'].includes(ext)) return 'archive';
  return 'document';
}

const CHANNEL_SPAM_PREFIX_RE =
  /^(?:(?:sk[\s._-]*linkz*(?:[\s._-]+(?:files?|office))?|vip[\s._-]*linkz+z?|only[\s._-]*hd[\s._-]*4[\s._-]*u?|sony[\s._-]*tamizh|gang[\s._-]*tamil(?:[\s._-]*hd)?|smile[\s._-]*upload|friday[\s._-]*universe|tamil[\s._-]*mob(?:[\s._-]*linkz+)?|pocket[\s._-]*tv|moviess?[\s._-]*bucket|rg[\s._-]*movies(?:[\s._-]*links?)?|adl[\s._-]*drama|gd[\s._-]*cs?|gmn(?:[\s._-]*links?)?|mc[\s._-]*series|(?:movie|film)[\s._-]*box(?:[\s._-]*studios?)?|trendy[\s._-]*movies(?:[\s._-]*hub)?|trending[\s._-]*tamizhaa?s?|movies?[\s._-]*tamizhaa?|(?:team[\s._-]+)?tamil[\s._-]*linkz+|team[\s._-]*hdt|csz[\s._-]*movies|mspx[\s._-]*movies|aha[\s._-]*linkz?|linkz+z?|flimshdofficial|cinemas[\s._-]*trend|prakytv|moviee?[\s._-]*man(?:[\s._-]*hd)?|hotp(?:[\s._-]*files?)?|tamizhan|1?tamilmv|tamilblasters|tamilhq|secl4u)(?:\b|(?=[A-Z]))[\s._:-]*)+/i;

export function stripLeadingChannelSpam(text: string): string {
  let out = text.replace(/^@[a-z0-9_]+\s*[-:|]?\s*/i, '');
  let prev = '';
  while (out !== prev) {
    prev = out;
    out = out
      .replace(CHANNEL_SPAM_PREFIX_RE, '')
      .replace(/^@[a-z0-9_]+\s*[-:|]?\s*/i, '')
      .replace(/^(?:files?|org)\b[\s._:-]+/i, '')
      .replace(/^[\s._:|/-]+/, '')
      .trimStart();
  }
  return out;
}

export function cleanFileName(name?: string): string {
  if (!name) return 'File';
  return parseMediaInfo(name).cleanTitle;
}

export interface ParsedMediaInfo {
  cleanTitle: string;
  year?: string;
  seasonEpisode?: string;
  season?: string;
  episode?: string;
  resolution?: string;
  audio?: string;
  rawName: string;
}

export function parseMediaInfo(filename?: string): ParsedMediaInfo {
  if (!filename) return { cleanTitle: 'Untitled Video', rawName: '' };

  // Strip file extension (and Telegram split .1 suffix) & separate glued digits before audio tags
  let working = filename
    .replace(/\.(mkv|mp4|mov|avi|webm|flv|m4v|ts)(?:\.\d+)?$/i, '')
    .replace(/(\.\d+)$/, '')
    .replace(/\b(19\d{2}|20\d{2})(?=[a-z])/gi, '$1 ')
    .replace(/(\b(?:ep?|s\d{1,2}\s*ep?)\s*\d{1,3})(tamil|hindi|telugu|malayalam|kannada|english)/gi, '$1 $2');

  // Strip leading Telegram channel / "files" prefixes while keeping genuine titles like "The X Files"
  working = stripLeadingChannelSpam(working);

  // Extract Resolution
  let resolution = '';
  const resMatch = working.match(/\b(2160p|4k(?:60fps)?|1080p|720p|480p|uhd|fhd|hd|hdr\d*)\b/i);
  if (resMatch) {
    resolution = resMatch[0].toUpperCase();
    working = working.replace(resMatch[0], ' ');
  }

  const SPLIT_SENTINEL = '\uE000';

  // Extract Year (19xx or 20xx) and mark split boundary so sequel numbers before year stay intact
  let year = '';
  const yearMatch = working.match(/(?:[([{])?\b(19\d{2}|20\d{2})\b(?:[)\]}])?/);
  if (yearMatch) {
    year = yearMatch[1] || yearMatch[0].replace(/[^\d]/g, '');
    working = working.replace(yearMatch[0], ` ${SPLIT_SENTINEL} `);
  }

  // Extract Season / Episode patterns (e.g. S01E09, S03 EP 45 46, S01.EP28, S02.EP65-68, S02-E04)
  let seasonEpisode = '';
  let season = '';
  let episode = '';
  const seMatch = working.match(/\b(s\d{1,2}(?:[\s._-]*(?:ep?|e|-)[\s._]*|[\s._]+)\d{1,3}(?:(?:[\s._]*[-–][\s._]*|\s+)(?:ep?)?[\s._]*\d{1,3})?)\b/i);
  if (seMatch) {
    seasonEpisode = seMatch[0].toUpperCase().replace(/[._\s]+/g, ' ').trim();
    const parts = seMatch[0].match(/s(\d{1,2})(?:[\s._-]*(?:ep?|e|-)[\s._]*|[\s._]+)(\d{1,3})(?:(?:[\s._]*[-–][\s._]*|\s+)(?:ep?)?[\s._]*(\d{1,3}))?/i);
    if (parts && parts[1] && parts[2]) {
      season = `S${parts[1].padStart(2, '0')}`;
      const ep1 = parts[2].padStart(2, '0');
      const ep2 = parts[3] ? parts[3].padStart(2, '0') : '';
      episode = ep2 ? `EP${ep1}-${ep2}` : `EP${ep1}`;
    }
    working = working.replace(seMatch[0], ` ${SPLIT_SENTINEL} `);
  } else {
    const epOnlyMatch = working.match(/\bep[\s._-]*(\d{1,3}(?:\s*[-–]\s*\d{1,3})?)\b/i);
    if (epOnlyMatch && epOnlyMatch[1]) {
      const [epStart, epEnd] = epOnlyMatch[1].match(/\d+/g) || [];
      if (epStart && epEnd) {
        episode = `EP${epStart.padStart(2, '0')}-${epEnd.padStart(2, '0')}`;
      } else if (epStart) {
        episode = `EP${epStart.padStart(2, '0')}`;
      }
      seasonEpisode = episode;
      working = working.replace(epOnlyMatch[0], ' ');
    }
  }

  // Strip explicit AUDIO/TAMDDP tail (e.g. AUDIO TAMDDP5 1 192K -> keeps clean episode name before AUDIO)
  working = working.replace(/\bAUDIO\b.*$/i, ' ');

  // Extract Audio / Language tags
  let audio = '';
  const audioMatch = working.match(/\b(tamil|hindi|telugu|malayalam|kannada|english|multi(?:\s*audio)?|dual(?:\s*audio)?)\b/i);
  if (audioMatch) {
    audio = audioMatch[0].toUpperCase();
    working = working.replace(audioMatch[0], ' ');
  }

  // Strip release/rip suffix markers (use live sentinel index to avoid stale offsets after replacements)
  const suffixBoundary = working.indexOf(SPLIT_SENTINEL);
  if (suffixBoundary >= 0) {
    const head = working.slice(0, suffixBoundary).replaceAll(SPLIT_SENTINEL, ' ');
    let tail = working.slice(suffixBoundary + 1).replaceAll(SPLIT_SENTINEL, ' ');
    tail = tail
      .replace(/\b\d+\s+\d+(?:\.\d+)?\s*(?:gb|mb|kbps|fps)\b/gi, ' ')
      .replace(/\bTRUE(?:\s+(?:WEB[-\s]?DL|WEBRip|DL|SDR|AVC?|HEVC|H|W|\d+))*\b/gi, ' ')
      .replace(/\b(?:Tami?|Telu?|Hind?|Mala?|Kann?|Engl?|AA|AV|AV1|SDR|DL|HC|BR\s*Rip|Org\s*Vers|IMAX|REMASTERED|Unrated|AMZN|NF|DSNP|DS4K|PreHD|PreDVD|YTS|6CH|COMBINED|Audio)\b/gi, ' ')
      .replace(/\b(?:x26[a-z0-9]*|x2|h\.?26[45]|hevc|(?:aac|ddp?|eac3|ac3|dts)\s*\d*(?:[\s.]+\d+)?|atmos|esub|dolby(?:\s*truehd)?|truehd|web[-\s]?dl|webrip|bdrip|hdrip|bluray|dvdrip)\b/gi, ' ')
      .replace(/\b(?:(?:5|7)[\s.]1|2[\s.]0)\b/g, ' ')
      .replace(/\b\d+(?:\.\d+)?\s*(?:gb|mb|kbps|fps|k)\b/gi, ' ')
      .replace(/\b(?:(?:1080|720|480|2160)\s*p?|10\s*bit|10b|8\s*bit)\b/gi, ' ');
    working = `${head} ${tail}`;
  } else {
    working = working.replaceAll(SPLIT_SENTINEL, ' ');
    working = working.replace(/\bTRUE(?:\s+(?:WEB[-\s]?DL|WEBRip|DL|SDR|AVC?|HEVC|W|\d+))+\b/g, ' ');
    working = working.replace(/\bTRUE\s*$/gi, ' ');
  }

  // Strip Telegram spam release channels and common rip/scene tags anywhere in working string
  const spamKeywords = [
    'SK\\s*Linkz?(?:\\s+files?)?',
    'VIP\\s*Linkz+Z?',
    'PrakyTV',
    'MovieeManHD',
    'ONLYHD4U',
    'MovieBox(?:\\s+Studios?)?',
    'Filmbox(?:\\s+Studios?)?',
    'TrendyMovies(?:\\s+Hub)?',
    'Trending\\s*Tamizhaas',
    'Movies\\s*Tamizhaa',
    'Team\\s*HDT',
    'Aha\\s*linkz?',
    'TamilHQ',
    'HQ',
    'HS\\s*\\d*',
    'TR',
    'HD',
    'AMZN',
    'PreHD',
    'PreDVD',
    'DS4K',
    'YTS',
    '6CH',
    'AV1',
    'WEB\\-DL',
    'WEBRip',
    'BDRip',
    'BR\\s*Rip',
    'HDRip',
    'BluRay',
    'x26[a-z0-9]*',
    'x2',
    'HEVC',
    'AAC',
    'DDP',
    'ATMOS',
    'ESub',
    'combined',
    '\\d+\\s+\\d+(?:\\.\\d+)?\\s*(?:gb|mb|kbps|fps)',
    '[0-9]+(?:\\.[0-9]+)?\\s*(?:gb|mb|kbps|fps)',
    'mkv',
    'mp4',
    'avi',
    'webm',
  ];

  for (const pattern of spamKeywords) {
    working = working.replace(new RegExp(`\\b${pattern}\\b`, 'gi'), ' ');
  }

  // Clean stray punctuation/brackets and trailing truncated 1-char release stubs
  working = working
    .replace(/[_.()[\]-]+/g, ' ')
    .replace(/\s+/g, ' ')
    .trim();

  working = stripLeadingChannelSpam(working)
    .replace(/^\b(?![vx]\b)[a-z]\b\s*/i, '')
    .replace(/\s*\b(?![vx]\b)[a-z]\b$/i, '')
    .trim();

  return {
    cleanTitle: working || filename.replace(/[_.]+/g, ' ').trim(),
    year,
    seasonEpisode,
    season: season || undefined,
    episode: episode || undefined,
    resolution,
    audio,
    rawName: filename,
  };
}

