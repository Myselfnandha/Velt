import os
import re
import gzip
import json
import logging
import asyncio
import urllib.parse
import urllib.request
from pathlib import Path
from typing import Optional, Dict, Any

from app.config import DATA_DIR, DOWNLOADS_DIR, TEMP_UPLOAD_DIR, DEFAULT_SUBTITLE_LANG

logger = logging.getLogger("subtitle_service")

SUBTITLES_DIR = DATA_DIR / "subtitles"
SUBTITLES_DIR.mkdir(parents=True, exist_ok=True)


class SubtitleService:
    def __init__(self):
        SUBTITLES_DIR.mkdir(parents=True, exist_ok=True)
        self._active_prefetches: Dict[str, asyncio.Task] = {}

    _CHANNEL_SPAM_RE = re.compile(
        r"^(?:@[a-z0-9_]+\s*[-:|]?\s*|"
        r"(?:vip\s*linkz+z?|sk\s*linkz*(?:\s+(?:files?|office))?|praky\s*tv|moviee?\s*man(?:\s*hd)?|"
        r"only\s*hd\s*4\s*u?|tamilhq|sony\s*tamizh|movies?\s*tamizhaa?|trending\s*tamizhaa?s?|"
        r"trendy\s*movies(?:\s*hub)?|gang\s*tamil(?:\s*hd)?|smile\s*upload|friday\s*universe|"
        r"tamil\s*mob(?:\s*linkz+)?|pocket\s*tv|moviess?\s*bucket|csz\s*movies|adl\s*drama|gd\s*cs?|rg\s*movies(?:\s*links?)?|"
        r"(?:team\s+)?tamil\s*linkz+|team\s*hdt|(?:movie|film)\s*box(?:\s*studios?)?|aha\s*linkz?|"
        r"hotp(?:\s*-\s*files?)?|gmn(?:\s*links?)?|mc\s*series|tamizhan|1?tamilmv|tamilblasters|secl4u|"
        r"linkz+z?|link|official)(?:\b|(?=[A-Z]))[\s:-]*|"
        r"(?:files?|org)\b[\s:-]+)",
        re.IGNORECASE,
    )

    def _clean_media_text(self, raw_text: str) -> str:
        clean_t = raw_text.strip()
        clean_t = re.sub(r"\b(19\d{2}|20\d{2})\b", " ", clean_t)
        clean_t = re.sub(r"[\(\)\[\]\{\}]", " ", clean_t)
        while True:
            stripped = self._CHANNEL_SPAM_RE.sub("", clean_t).lstrip(" -:|")
            if stripped == clean_t:
                break
            clean_t = stripped
        clean_t = re.sub(
            r"\b(720p|1080p|2160p|4k|bluray|web-?dl|webrip|x264|x265|hevc|aac\d*|dts|ddp\d*|atmos|hdrip|hdr\d*|uhd|ds4k|nf|netflix|amzn|dsnp|jhs|true|untouched|combined|remastered|clean|predvd|audios?|mkv|mp4|avi|webm|tamil|telugu|hindi|malayalam|kannada|english|org\s*audio|\d+(?:\.\d+)?\s*(?:gb|mb|kb))\b.*",
            "",
            clean_t,
            flags=re.IGNORECASE,
        ).strip()
        clean_t = re.sub(r"\b(?:v|vol|volume)\s*\d+\s*$", "", clean_t, flags=re.IGNORECASE).strip()
        clean_t = re.sub(r"\b(?:s\d{1,2}|season\s*\d{1,2}|complete|combined)\s*$", "", clean_t, flags=re.IGNORECASE).strip()
        clean_t = re.sub(r"\s+", " ", clean_t).strip()
        while True:
            stripped = self._CHANNEL_SPAM_RE.sub("", clean_t).lstrip(" -:|")
            if stripped == clean_t:
                break
            clean_t = stripped
        return clean_t

    def parse_media_title(self, filename: str) -> Dict[str, Any]:
        """
        Extracts cleaned title, year, season, and episode from raw media filename.
        e.g. 'Inception.2010.1080p.BluRay.x264.mkv' -> { 'title': 'Inception', 'year': 2010, 'is_series': False }
        e.g. 'Stranger.Things.S04E07.1080p.WEB-DL.mkv' -> { 'title': 'Stranger Things', 'season': 4, 'episode': 7, 'is_series': True }
        """
        clean = filename
        clean = os.path.splitext(clean)[0]
        clean = re.sub(r"[._]", " ", clean)
        clean = re.sub(r"\b(v\d{1,2})(s\d{1,2})", r"\1 \2", clean, flags=re.IGNORECASE)
        clean = re.sub(r"\b(s\d{1,2})(ep?\d{1,3})", r"\1 \2", clean, flags=re.IGNORECASE)
        # Separate glued numbers before language tags or year/season tokens (preserve ONLYHD4U, DS4K, H264)
        clean = re.sub(
            r"\b((?:19|20)\d{2}|(?:s\d{1,2}\s*)?ep?\d{1,3}|\d{3,4}p)(?=[a-z]{2,})",
            r"\1 ",
            clean,
            flags=re.IGNORECASE,
        ).strip()

        # Check for Series Season / Episode conventions (highest precedence)
        # 1) S01E02, S01 EP02, S01 EP 01 07, S01-EP02, S01.E02, S01E01-E04, S04 COMBINED EP 01 09
        # 2) Season 1 Episode 2, Season 1 Ep 2
        # 3) 01x02, 1x02 (tight notation without spaces so "1 x2" truncated x264 never false-matches)
        # 4) Season pack: S01 Complete, Season 1 Complete
        # 5) Standalone Episode: EP01, Episode 01 (exclude standalone movie "Part 1" / "part001")
        patterns = [
            # Pattern 1: S01E02, S01 EP02, S01 EP 01 07, S04 COMBINED EP 01 09
            r"(.*?)\b(?:[sS](\d{1,2}))\s*(?:[-._])?\s*(?:(?:combined|complete|full|pack|hdr\d*|uncut|unrated)\s+)?(?:[eE][pP]?\s*(\d{1,3})(?:\s*[-–_]\s*(\d{1,3})|\s+(\d{1,3}))?)\b(.*)",
            # Pattern 2: Season 1 Episode 2, Season 1 Ep 2
            r"(.*?)\b[sS]eason\s*(\d{1,2})\s*(?:[-._])?\s*(?:[eE]p(?:isode)?\s*(\d{1,3})(?:\s*[-–_]\s*(\d{1,3})|\s+(\d{1,3}))?)\b(.*)",
            # Pattern 3: 01x02, 1x02
            r"(.*?)\b(\d{1,2})[xX](\d{2,3})\b(.*)",
            # Pattern 4: Season Pack: S01 Complete, Season 1 Complete
            r"(.*?)\b(?:[sS](\d{1,2})|[sS]eason\s*(\d{1,2}))\s*(?:complete|full|pack)\b(.*)",
            # Pattern 5: Standalone Episode: EP01, EP 01, Episode 01
            r"(.*?)\b(?:ep|episode)\s*[:.\-_]?\s*(\d{1,3})(?:\s*[-–_]\s*(\d{1,3})|\s+(\d{1,3}))?\b(.*)",
        ]

        for idx, pattern in enumerate(patterns):
            series_match = re.search(pattern, clean, re.IGNORECASE)
            if series_match:
                raw_title = series_match.group(1).strip()
                trailing_text = series_match.group(series_match.lastindex).strip() if series_match.lastindex else ""
                s_num = 1
                e_num = 1

                if idx == 0:  # S01 EP02
                    s_num = int(series_match.group(2) or 1)
                    e_num = int(series_match.group(3) or 1)
                elif idx == 1:  # Season 1 Episode 2
                    s_num = int(series_match.group(2) or 1)
                    e_num = int(series_match.group(3) or 1)
                elif idx == 2:  # 01x02
                    s_num = int(series_match.group(2) or 1)
                    e_num = int(series_match.group(3) or 1)
                elif idx == 3:  # Season pack
                    s_num = int(series_match.group(2) or series_match.group(3) or 1)
                    e_num = 1
                elif idx == 4:  # Standalone EP / Episode
                    s_num = 1
                    e_num = int(series_match.group(2) or 1)

                clean_t = self._clean_media_text(raw_title)
                if not clean_t and trailing_text:
                    clean_t = self._clean_media_text(trailing_text)
                    if clean_t and clean_t.islower():
                        clean_t = clean_t.title()
                title = clean_t or raw_title

                return {
                    "title": title or raw_title,
                    "is_series": True,
                    "season": s_num,
                    "episode": e_num,
                    "year": None,
                    "query": f"{title} S{s_num:02d}E{e_num:02d}"
                }

        # Check for Movie Year (1900 - 2099)
        year_match = re.search(r"(.*?)\s*\(?((?:19|20)\d{2})\)?", clean)
        if year_match:
            raw_title = year_match.group(1).strip()
            year = int(year_match.group(2))
            title = re.sub(r"\b(720p|1080p|2160p|4k|bluray|web-dl|webrip|x264|x265|hevc|aac|dts|hdrip)\b.*", "", raw_title, flags=re.IGNORECASE).strip()
            return {
                "title": title or raw_title,
                "is_series": False,
                "season": None,
                "episode": None,
                "year": year,
                "query": f"{title} {year}"
            }

        # Generic title
        title = re.sub(r"\b(720p|1080p|2160p|4k|bluray|web-dl|webrip|x264|x265|hevc|aac|dts|hdrip)\b.*", "", clean, flags=re.IGNORECASE).strip()
        return {
            "title": title or clean,
            "is_series": False,
            "season": None,
            "episode": None,
            "year": None,
            "query": title or clean
        }

    def get_cached_subtitle_path(self, filename: str, lang: str = "eng") -> Path:
        """Returns local path for cached subtitle."""
        clean_base = re.sub(r"[^\w\-]", "_", Path(filename).stem)
        clean_lang = re.sub(r"[^\w\-]", "", lang) or "eng"
        return SUBTITLES_DIR / f"{clean_base}.{clean_lang}.srt"

    def get_cached_subtitle(self, filename: str, lang: str = "") -> Optional[Path]:
        """Instant (<0.1ms) check if subtitle is already cached on disk for requested or default languages."""
        target_langs = [re.sub(r"[^\w\-]", "", l.strip().lower()) for l in (lang or DEFAULT_SUBTITLE_LANG).split(",") if l.strip()]
        clean_base = re.sub(r"[^\w\-]", "_", Path(filename).stem)
        raw_base = Path(filename).stem

        for l in target_langs:
            for b in (clean_base, raw_base):
                p = SUBTITLES_DIR / f"{b}.{l}.srt"
                if p.exists() and p.stat().st_size > 10:
                    return p

        # Check any cached subtitle for this base filename
        for b in (clean_base, raw_base):
            for f in SUBTITLES_DIR.glob(f"{b}.*.srt"):
                if f.is_file() and f.stat().st_size > 10:
                    return f
        return None

    def convert_srt_to_vtt(self, srt_content: str) -> str:
        """Converts SRT timestamp syntax to standard WebVTT format for browser video playback."""
        # Replace SRT comma decimals with WebVTT dot decimals: 00:00:01,000 -> 00:00:01.000
        vtt_body = re.sub(r"(\d{2}:\d{2}:\d{2}),(\d{3})", r"\1.\2", srt_content)
        return f"WEBVTT\n\n{vtt_body.strip()}\n"

    def _resolve_safe_ffmpeg_input(self, raw_path: str) -> Optional[str]:
        """
        Validates media input passed to ffprobe/ffmpeg: accepts either local proxy
        /dl/ or /stream/ loopback HTTP URLs or local files confined under allowed dirs.
        """
        raw = str(raw_path or "").strip()
        if not raw or "\x00" in raw or raw.startswith("-"):
            return None
        lowered = raw.lower()
        if lowered.startswith(("http://", "https://")):
            parsed = urllib.parse.urlparse(raw)
            host = (parsed.hostname or "").strip().lower()
            if (
                host in ("127.0.0.1", "localhost", "::1")
                and parsed.path.startswith(("/dl/", "/stream/"))
                and not (parsed.username or parsed.password)
            ):
                return raw
            logger.warning(f"Rejected non-local subtitle probe URL: {raw}")
            return None
        if "://" in lowered or re.match(r"^[a-z][a-z0-9+.-]*:", lowered):
            return None
        try:
            candidate = Path(raw).resolve()
            if not candidate.is_file():
                return None
            from app.services.stream_cache import CACHE_DIR
            allowed_roots = (
                CACHE_DIR.resolve(),
                DOWNLOADS_DIR.resolve(),
                TEMP_UPLOAD_DIR.resolve(),
                DATA_DIR.resolve(),
            )
            if not any(candidate.is_relative_to(root) for root in allowed_roots):
                logger.warning(f"Rejected out-of-bounds local subtitle probe path: {raw}")
                return None
            return str(candidate)
        except Exception:
            return None

    async def extract_embedded_subtitles(self, stream_url: str, filename: str) -> Dict[str, Path]:
        """
        Uses ffprobe to detect embedded subtitle tracks (SSA/ASS/SRT/VTT) and extracts them via ffmpeg.
        Returns a dictionary of language -> extracted subtitle Path.
        """
        extracted = {}
        media_input = self._resolve_safe_ffmpeg_input(stream_url)
        if not media_input:
            return extracted
        clean_base = re.sub(r"[^\w\-]", "_", Path(filename).stem)
        probe_cmd = [
            "ffprobe",
            "-v", "error",
            "-select_streams", "s",
            "-show_entries", "stream=index,codec_name:stream_tags=language,title",
            "-of", "json",
            media_input
        ]

        try:
            proc = await asyncio.create_subprocess_exec(
                *probe_cmd,
                stdout=asyncio.subprocess.PIPE,
                stderr=asyncio.subprocess.DEVNULL
            )
            try:
                stdout_data, _ = await asyncio.wait_for(proc.communicate(), timeout=4.0)
            except asyncio.TimeoutError:
                try:
                    proc.kill()
                    await proc.wait()
                except Exception:
                    pass
                return extracted

            if not stdout_data:
                return extracted

            data = json.loads(stdout_data.decode("utf-8", errors="ignore"))
            streams = data.get("streams", [])
            for s_idx, s in enumerate(streams):
                raw_lang = s.get("tags", {}).get("language", f"sub{s_idx}").lower().strip()
                lang = re.sub(r"[^\w\-]", "", raw_lang) or f"sub{s_idx}"
                out_path = SUBTITLES_DIR / f"{clean_base}.{lang}.srt"
                if out_path.exists() and out_path.stat().st_size > 10:
                    extracted[lang] = out_path
                    continue

                extract_cmd = [
                    "ffmpeg",
                    "-y",
                    "-hide_banner",
                    "-loglevel", "error",
                    "-vn", "-an",
                    "-i", media_input,
                    "-map", f"0:s:{s_idx}",
                    "-c:s", "subrip",
                    str(out_path)
                ]
                try:
                    ext_proc = await asyncio.create_subprocess_exec(*extract_cmd)
                    try:
                        await asyncio.wait_for(ext_proc.wait(), timeout=6.0)
                    except asyncio.TimeoutError:
                        try:
                            ext_proc.kill()
                            await ext_proc.wait()
                        except Exception:
                            pass
                    if out_path.exists() and out_path.stat().st_size > 10:
                        extracted[lang] = out_path
                        logger.info(f"✅ Extracted embedded '{lang}' subtitle from stream: {out_path.name}")
                except Exception as ex_err:
                    logger.debug(f"Embedded subtitle extract error for stream {s_idx}: {ex_err}")
        except Exception as probe_err:
            logger.debug(f"Subtitle probe skipped for {filename}: {probe_err}")

        return extracted

    async def get_or_download_subtitle(self, filename: str, lang: str = "", stream_url: Optional[str] = None) -> Optional[Path]:
        """
        Dual-track hybrid subtitle pipeline:
        1. Checks instant local cache.
        2. Probes & extracts embedded container subtitle tracks if stream_url is provided.
        3. Queries OpenSubtitles mirror for missing subtitle languages.
        """
        cached = self.get_cached_subtitle(filename, lang)
        if cached:
            return cached

        # 1. Attempt embedded stream extraction only for local non-HTTP sources
        # Never run ffprobe over live MTProto proxy stream URLs as it steals connection bandwidth from VLC
        if stream_url and not (stream_url.startswith("http://") or stream_url.startswith("https://")):
            try:
                extracted = await self.extract_embedded_subtitles(stream_url, filename)
                if extracted:
                    target_langs = [l.strip().lower() for l in (lang or DEFAULT_SUBTITLE_LANG).split(",") if l.strip()]
                    for l in target_langs:
                        if l in extracted:
                            return extracted[l]
                    return next(iter(extracted.values()))
            except Exception as e:
                logger.debug(f"Embedded extraction notice for {filename}: {e}")

        # 2. OpenSubtitles API fallback
        meta = self.parse_media_title(filename)
        query = meta.get("query", filename)
        search_langs = [l.strip().lower() for l in (lang or DEFAULT_SUBTITLE_LANG).split(",") if l.strip()]
        logger.info(f"Searching subtitles for query: '{query}' ({search_langs})...")

        for l in search_langs:
            target_sub = self.get_cached_subtitle_path(filename, l)
            try:
                sub_path = await self._fetch_subtitle_async(query, target_sub, l)
                if sub_path and sub_path.exists():
                    logger.info(f"✅ Auto-fetched '{l}' subtitle successfully: {sub_path.name}")
                    return sub_path
            except Exception as e:
                logger.debug(f"OpenSubtitles search notice for '{query}' ({l}): {e}")

        return None

    async def _fetch_subtitle_async(self, query: str, target_file: Path, lang: str = "eng") -> Optional[Path]:
        """Asynchronously queries OpenSubtitles and downloads validated public subtitle files."""
        import httpx
        from app.security_utils import validate_public_http_url

        clean_query = urllib.parse.quote(query)
        url = f"https://rest.opensubtitles.org/search/query-{clean_query}/sublanguageid-{lang}"
        headers = {
            "User-Agent": "TGPowerSuite v3.4.0 (Mozilla/5.0)",
            "Accept": "application/json",
        }

        try:
            async with httpx.AsyncClient(timeout=6.0, follow_redirects=False) as http_client:
                resp = await http_client.get(url, headers=headers)
                if resp.status_code != 200:
                    return None
                data = resp.json()
                if not isinstance(data, list) or not data:
                    return None
                download_url = str(data[0].get("SubDownloadLink") or "").strip()
                if not download_url:
                    return None
                safe_dl_url = await validate_public_http_url(download_url)
                sub_res = await http_client.get(
                    safe_dl_url,
                    headers={"User-Agent": "TGPowerSuite v3.4.0"},
                )
                if sub_res.status_code != 200:
                    return None
                raw_bytes = sub_res.content[: 2 * 1024 * 1024]
                try:
                    srt_content = gzip.decompress(raw_bytes)
                except Exception:
                    srt_content = raw_bytes

                if srt_content and len(srt_content) > 50:
                    await asyncio.to_thread(target_file.write_bytes, srt_content)
                    return target_file
        except Exception as e:
            logger.debug(f"OpenSubtitles API lookup skipped: {e}")

        return None

    def trigger_prefetch(self, filename: str, stream_url: Optional[str] = None):
        """Non-blocking background prefetcher."""
        from app.task_utils import spawn_background_task

        done_keys = [k for k, t in self._active_prefetches.items() if t.done()]
        for k in done_keys:
            self._active_prefetches.pop(k, None)

        if filename in self._active_prefetches and not self._active_prefetches[filename].done():
            return
        task = spawn_background_task(
            self.get_or_download_subtitle(filename, stream_url=stream_url),
            name=f"subtitle_prefetch_{filename[:32]}",
            task_logger=logger,
        )
        if task is not None:
            self._active_prefetches[filename] = task


# Global singleton subtitle service
subtitle_service = SubtitleService()
