import asyncio
import time
import uuid
import logging
from typing import Optional, Union, AsyncGenerator, Any, Dict, Tuple, Set
from telethon import utils, errors
from telethon.tl.functions.upload import GetFileRequest

import app.config as app_config
from app.telegram_client import sender_pool
from app.services.rate_governor import rate_governor
from app.services.stream_buffer import stream_buffer, StreamSlidingBuffer
from app.services.stream_cache import stream_cache_service

logger = logging.getLogger("stream_engine")

FILE_REF_ERRORS = (
    getattr(errors, "FileReferenceExpiredError", Exception),
    getattr(errors, "FileReferenceInvalidError", Exception),
    getattr(errors, "MediaEmptyError", Exception)
)


class RustOnlyPlaybackError(RuntimeError):
    """Raised when a VLC/media-player request cannot be served by Rust core (no Telethon fallback)."""


class SeekEpisode:
    def __init__(self, episode_id: str, chat_id: str, message_id: int):
        self.episode_id = episode_id
        self.chat_id = chat_id
        self.message_id = message_id
        self.candidate_windows: Set[int] = set()
        self.latest_target: int = 0
        self.created_at: float = time.time()
        self.last_activity: float = time.time()
        self.request_count: int = 0
        self.active_subscribers: Set[str] = set()

    def is_expired(self, ttl: float = 30.0) -> bool:
        return (time.time() - self.last_activity) > ttl

    def add_target(self, offset: int, window_size: int = 1024 * 1024):
        self.last_activity = time.time()
        self.request_count += 1
        self.latest_target = offset
        w_start = (offset // window_size) * window_size
        windows = [
            max(0, w_start - window_size),
            w_start,
            w_start + window_size,
            w_start + 2 * window_size,
            w_start + 3 * window_size
        ]
        for w in windows:
            self.candidate_windows.add(w)
        if len(self.candidate_windows) > 16:
            sorted_by_dist = sorted(
                list(self.candidate_windows),
                key=lambda w: abs(w - self.latest_target)
            )
            self.candidate_windows = set(sorted_by_dist[:16])
        stream_buffer.retain_chunks(
            self.chat_id, self.message_id, list(self.candidate_windows), ttl=30.0, tenant_id=getattr(self, "tenant_id", None)
        )


class SeekEpisodeManager:
    def __init__(self):
        self._episodes: Dict[Tuple[str, str, int], SeekEpisode] = {}

    def observe(self, chat_id: Union[str, int], message_id: int, offset: int, window_size: int = 1024 * 1024, tenant_id: str = "default") -> SeekEpisode:
        # evict expired/oldest episodes so long-running servers don't leak seek state
        if len(self._episodes) > 256:
            expired_keys = [k for k, v in self._episodes.items() if v.is_expired(ttl=30.0)]
            for k in expired_keys:
                self._episodes.pop(k, None)
            if len(self._episodes) > 512:
                oldest = sorted(self._episodes.items(), key=lambda item: item[1].last_activity)
                for k, _ in oldest[: len(self._episodes) - 256]:
                    self._episodes.pop(k, None)
        norm_cid = StreamSlidingBuffer._canonical_cid(chat_id)
        t_str = str(tenant_id or "default")
        key = (t_str, norm_cid, int(message_id))
        ep = self._episodes.get(key)
        if ep is None or ep.is_expired(ttl=30.0):
            ep_id = f"ep_{uuid.uuid4().hex[:8]}"
            ep = SeekEpisode(ep_id, norm_cid, int(message_id))
            ep.tenant_id = t_str
            self._episodes[key] = ep
        ep.add_target(offset, window_size)
        return ep

    def get_episode(self, chat_id: Union[str, int], message_id: int, tenant_id: str = "default") -> Optional[SeekEpisode]:
        norm_cid = StreamSlidingBuffer._canonical_cid(chat_id)
        return self._episodes.get((str(tenant_id or "default"), norm_cid, int(message_id)))

    def is_candidate_window(self, chat_id: Union[str, int], message_id: int, offset: int, window_size: int = 1024 * 1024, tenant_id: str = "default") -> bool:
        norm_cid = StreamSlidingBuffer._canonical_cid(chat_id)
        ep = self._episodes.get((str(tenant_id or "default"), norm_cid, int(message_id)))
        if not ep or ep.is_expired(ttl=30.0):
            return False
        w_start = (offset // window_size) * window_size
        return w_start in ep.candidate_windows


class ChunkTimingMetrics:
    """Accurate monotonic-clock stage timing telemetry for chunk pipeline."""
    def __init__(
        self,
        t_admission: float = 0.0,
        t_queue_start: float = 0.0,
        t_queue_wait_ms: float = 0.0,
        t_rate_wait_ms: float = 0.0,
        t_lease_wait_ms: float = 0.0,
        t_wire_ms: float = 0.0,
        t_rust_wire_ms: float = 0.0,
        t_py_wire_ms: float = 0.0,
        t_fallback_ms: float = 0.0,
        t_first_yield_ms: float = 0.0,
        source: str = "wire"
    ):
        self.t_admission = t_admission
        self.t_queue_start = t_queue_start
        self.t_queue_wait_ms = t_queue_wait_ms
        self.t_rate_wait_ms = t_rate_wait_ms
        self.t_lease_wait_ms = t_lease_wait_ms
        self.t_wire_ms = t_wire_ms
        self.t_rust_wire_ms = t_rust_wire_ms
        self.t_py_wire_ms = t_py_wire_ms
        self.t_fallback_ms = t_fallback_ms
        self.t_first_yield_ms = t_first_yield_ms
        self.source = source


class ChunkTask:
    def __init__(self, key: Tuple[Any, ...], generation: int = 0, is_urgent: bool = False, metrics: Optional[ChunkTimingMetrics] = None):
        self.key = key
        self.generation = generation
        self.is_urgent = is_urgent
        self.future: asyncio.Future = asyncio.get_running_loop().create_future()
        self.subscribers: Set[str] = set()
        self.priority: int = 0 if is_urgent else 4
        self.created_at: float = time.time()
        self.wire_task: Optional[asyncio.Task] = None
        self.completed: bool = False
        self.metrics: ChunkTimingMetrics = metrics or ChunkTimingMetrics(t_queue_start=time.monotonic())

    @property
    def t_queue(self) -> float:
        return self.metrics.t_queue_wait_ms

    @t_queue.setter
    def t_queue(self, val: float):
        self.metrics.t_queue_wait_ms = val

    @property
    def t_rate(self) -> float:
        return self.metrics.t_rate_wait_ms

    @t_rate.setter
    def t_rate(self, val: float):
        self.metrics.t_rate_wait_ms = val

    @property
    def t_wire(self) -> float:
        return self.metrics.t_wire_ms

    @t_wire.setter
    def t_wire(self, val: float):
        self.metrics.t_wire_ms = val

    @property
    def source(self) -> str:
        return self.metrics.source

    @source.setter
    def source(self, val: str):
        self.metrics.source = val


class StreamEngine:
    def __init__(self):
        self._in_flight_chunks: Dict[Tuple[Any, ...], asyncio.Future] = {}
        self._chunk_task_registry: Dict[Tuple[Any, ...], ChunkTask] = {}
        self.seek_episode_manager = SeekEpisodeManager()
        self._chunk_lock: Optional[asyncio.Lock] = None
        self._mtproto_sem: Optional[asyncio.Semaphore] = None
        self._active_stream_wire_tasks: Dict[Tuple[Any, ...], Set[asyncio.Task]] = {}
        self._active_stop_events: Dict[Tuple[Any, ...], Set[asyncio.Event]] = {}
        self._seek_generations: Dict[Tuple[str, str, str, int, str], int] = {}
        self._active_read_positions: Dict[Tuple[str, str, str, int, str], int] = {}
        self._retained_cleanup_tasks: Set[asyncio.Task] = set()
        self._generation_stop_events: Dict[Tuple[Tuple[str, str, str, int, str], int], asyncio.Event] = {}
        self._rust_session_epoch: str = f"e{int(time.time() * 1000) % 10**12:x}_{uuid.uuid4().hex[:6]}"
        self._rust_media_epochs: Dict[Tuple[str, str, str, int, str], int] = {}
        self._worker_loc_cache: Dict[Tuple[Any, ...], Tuple[Any, float]] = {}
        self._worker_latency_ewma: Dict[int, float] = {}
        self._file_dc_cache: Dict[Tuple[Any, ...], Tuple[int, float]] = {}

    def _get_cached_dc_id(self, media_key: Tuple[Any, ...], doc_id: Optional[int] = None) -> Optional[int]:
        now_mono = time.monotonic()
        for key in (media_key, ("doc", int(doc_id)) if doc_id else None):
            if key is None:
                continue
            entry = self._file_dc_cache.get(key)
            if entry is not None:
                cached_dc, expires_at = entry
                if expires_at > now_mono and isinstance(cached_dc, int) and cached_dc > 0:
                    return cached_dc
                self._file_dc_cache.pop(key, None)
        return None

    def _set_cached_dc_id(
        self,
        media_key: Tuple[Any, ...],
        dc_id: Optional[int],
        doc_id: Optional[int] = None,
        ttl: float = 3600.0,
    ) -> None:
        if not dc_id:
            return
        try:
            dc_int = int(dc_id)
        except (TypeError, ValueError):
            return
        if dc_int <= 0:
            return
        now_mono = time.monotonic()
        if len(self._file_dc_cache) > 4096:
            self._file_dc_cache = {k: v for k, v in self._file_dc_cache.items() if v[1] > now_mono}
        expires_at = now_mono + max(1.0, float(ttl))
        self._file_dc_cache[media_key] = (dc_int, expires_at)
        if doc_id:
            self._file_dc_cache[("doc", int(doc_id))] = (dc_int, expires_at)

    def _get_chunk_lock(self) -> asyncio.Lock:
        if self._chunk_lock is None:
            self._chunk_lock = asyncio.Lock()
        return self._chunk_lock

    def _get_mtproto_sem(self) -> asyncio.Semaphore:
        if self._mtproto_sem is None:
            self._mtproto_sem = asyncio.Semaphore(16)
        return self._mtproto_sem

    async def try_join_inflight_slice(
        self,
        chat_id: Union[str, int],
        message_id: int,
        aligned_offset: int,
        start: int,
        length: int,
        tenant_id: str = "default",
    ) -> Optional[bytes]:
        """Coalesces a bounded probe onto a matching live in-flight ChunkTask if already fetching."""
        norm_cid = StreamSlidingBuffer._canonical_cid(chat_id)
        mid = int(message_id)
        t_str = str(tenant_id or "default")
        matching_fut = None
        async with self._get_chunk_lock():
            for ckey, task_obj in self._chunk_task_registry.items():
                if (
                    len(ckey) >= 5
                    and ckey[0] == norm_cid
                    and int(ckey[1]) == mid
                    and int(ckey[2]) == int(aligned_offset)
                    and str(ckey[4]) == t_str
                    and not task_obj.future.done()
                    and (time.time() - getattr(task_obj, "created_at", 0.0)) <= 4.0
                ):
                    matching_fut = task_obj.future
                    break
        if matching_fut is None:
            return None
        try:
            res = await asyncio.wait_for(asyncio.shield(matching_fut), timeout=5.0)
            data = res[0] if (isinstance(res, tuple) and len(res) == 2) else res
            if isinstance(data, (bytes, bytearray)):
                rel = start - aligned_offset
                if rel >= 0 and (rel + length) <= len(data):
                    return bytes(data[rel:rel + length])
        except Exception:
            return None
        return None

    def _scope_key(
        self,
        chat_id: Union[str, int],
        message_id: int,
        tenant_id: str = "default",
        account_id: str = "default",
        session_id: str = "default"
    ) -> Tuple[str, str, str, int, str]:
        norm_cid = StreamSlidingBuffer._canonical_cid(chat_id)
        return (str(tenant_id), str(account_id), norm_cid, int(message_id), str(session_id))

    def _rust_session_id(
        self,
        session_id: str,
        chat_id: Union[str, int],
        message_id: int,
        tenant_id: str = "default",
        account_id: str = "default",
    ) -> str:
        """Build a Rust-scoped session id isolated by process epoch, media identity, and abort epoch.

        Prevents 409 Conflict storms when:
        - Python restarts while tg-rust-core stays alive (Python gen resets to 0/1)
        - A player switches files/messages while reusing the same playback session_id
        - abort_message_stream() resets local Python _seek_generations for a media item
        """
        key = self._scope_key(chat_id, message_id, tenant_id, account_id, session_id)
        norm_cid = key[2]
        media_epoch = self._rust_media_epochs.get(key, 0)
        base = f"{session_id}:{self._rust_session_epoch}:{norm_cid}:{int(message_id)}"
        if media_epoch > 0:
            return f"{base}:r{media_epoch}"
        return base

    def get_seek_generation(
        self,
        chat_id: Union[str, int],
        message_id: int,
        tenant_id: str = "default",
        account_id: str = "default",
        session_id: str = "default"
    ) -> int:
        key = self._scope_key(chat_id, message_id, tenant_id, account_id, session_id)
        return self._seek_generations.get(key, 0)

    def advance_seek_generation(
        self,
        chat_id: Union[str, int],
        message_id: int,
        new_offset: int,
        chunk_size: int = 512 * 1024,
        tenant_id: str = "default",
        account_id: str = "default",
        session_id: str = "default"
    ) -> int:
        norm_cid = StreamSlidingBuffer._canonical_cid(chat_id)
        t_uid = None if str(tenant_id or "default") in ("default", "None", "") else str(tenant_id)
        key = self._scope_key(chat_id, message_id, tenant_id, account_id, session_id)
        prev_gen = self._seek_generations.get(key, 0)
        gen = prev_gen + 1
        self._seek_generations[key] = gen
        self.seek_episode_manager.observe(norm_cid, int(message_id), new_offset, chunk_size, tenant_id=str(tenant_id or "default"))

        if len(self._seek_generations) > 1024:
            drop_keys = [k for k in list(self._seek_generations.keys())[:256] if k != key]
            for dk in drop_keys:
                self._seek_generations.pop(dk, None)
                self._active_read_positions.pop(dk, None)
            for gkey in [gk for gk in list(self._generation_stop_events.keys()) if gk[0] in drop_keys]:
                self._generation_stop_events.pop(gkey, None)

        if prev_gen > 0:
            old_gen_ev = self._generation_stop_events.pop((key, prev_gen), None)
            if old_gen_ev:
                old_gen_ev.set()

        for ckey, task in list(self._chunk_task_registry.items()):
            if (
                len(ckey) >= 3
                and ckey[0] == norm_cid
                and ckey[1] == int(message_id)
                and (len(ckey) < 4 or ckey[3] == str(session_id))
                and (len(ckey) < 5 or ckey[4] == str(tenant_id))
            ):
                if getattr(task, "generation", 0) < gen and not task.completed:
                    c_offset = ckey[2]
                    if not stream_buffer.is_chunk_retained(norm_cid, int(message_id), c_offset, tenant_id=t_uid):
                        if task.wire_task and not task.wire_task.done():
                            task.wire_task.cancel()
                            self._retained_cleanup_tasks.add(task.wire_task)
                            task.wire_task.add_done_callback(lambda t: self._retained_cleanup_tasks.discard(t))
                        if not task.future.done():
                            task.future.cancel()

        prev_offset = self._active_read_positions.get(key)
        if prev_offset is not None and prev_offset != new_offset:
            retained_offsets = [
                max(0, prev_offset - chunk_size * 2),
                max(0, prev_offset - chunk_size),
                prev_offset,
            ]
            stream_buffer.retain_chunks(norm_cid, int(message_id), retained_offsets, ttl=30.0, tenant_id=t_uid)

        self._active_read_positions[key] = new_offset
        try:
            if t_uid is None or app_config.RUST_MULTI_TENANT_ENABLED:
                loop = asyncio.get_running_loop()
                from app.services.rust_bridge import rust_bridge
                rust_sess_id = self._rust_session_id(
                    str(session_id), chat_id, message_id, tenant_id=tenant_id, account_id=account_id
                )
                t_cancel = loop.create_task(rust_bridge.cancel_session(rust_sess_id, gen, tenant_id=t_uid))
                t_cancel.add_done_callback(lambda t: t.exception() if not t.cancelled() else None)
        except Exception:
            pass
        return gen

    def abort_message_stream(self, chat_id: Union[str, int], message_id: int, cancel_retained: bool = True, tenant_id: Optional[str] = None):
        s_cid = str(chat_id).strip()
        norm_cid = StreamSlidingBuffer._canonical_cid(s_cid)
        candidate_cids = {s_cid, norm_cid, f"-100{norm_cid}", f"-{norm_cid}"}
        t_uid = None if str(tenant_id or "default") in ("", "default", "None") else str(tenant_id)
        t_scope = str(tenant_id or "default") if t_uid is not None else None

        for mk, stop_events in list(self._active_stop_events.items()):
            mk_tid = mk[0] if len(mk) == 3 else None
            mk_cid = mk[-2]
            mk_mid = mk[-1]
            if str(mk_cid) in candidate_cids and mk_mid == int(message_id) and (t_uid is None or mk_tid in (t_uid, None)):
                self._active_stop_events.pop(mk, None)
                for ev in stop_events:
                    ev.set()
        for mk, wire_tasks in list(self._active_stream_wire_tasks.items()):
            mk_tid = mk[0] if len(mk) == 3 else None
            mk_cid = mk[-2]
            mk_mid = mk[-1]
            if str(mk_cid) in candidate_cids and mk_mid == int(message_id) and (t_uid is None or mk_tid in (t_uid, None)):
                self._active_stream_wire_tasks.pop(mk, None)
                for task in wire_tasks:
                    if not task.done():
                        task_off = getattr(task, "_chunk_offset", None)
                        if cancel_retained or task_off is None or not stream_buffer.is_chunk_retained(mk_cid, int(message_id), task_off, tenant_id=t_uid):
                            task.cancel()

        for skey in [
            k for k in list(self._seek_generations.keys())
            if str(k[2]) in candidate_cids and int(k[3]) == int(message_id) and (t_scope is None or k[0] == t_scope)
        ]:
            self._seek_generations.pop(skey, None)
            self._active_read_positions.pop(skey, None)
            self._rust_media_epochs[skey] = self._rust_media_epochs.get(skey, 0) + 1
            for gkey in [gk for gk in list(self._generation_stop_events.keys()) if gk[0] == skey]:
                ev = self._generation_stop_events.pop(gkey, None)
                if ev:
                    ev.set()

        matching_keys = [
            k for k in list(self._in_flight_chunks.keys())
            if str(k[0]) in candidate_cids
            and k[1] == int(message_id)
            and (t_uid is None or len(k) < 5 or k[4] == t_uid)
        ]
        for k in matching_keys:
            c_offset = k[2] if len(k) > 2 else 0
            if cancel_retained or not stream_buffer.is_chunk_retained(str(k[0]), int(message_id), c_offset, tenant_id=t_uid):
                fut = self._in_flight_chunks.pop(k, None)
                if fut and not fut.done():
                    fut.cancel()
                ct = self._chunk_task_registry.pop(k, None)
                if ct and not ct.future.done():
                    ct.future.cancel()

    async def stream_media(
        self,
        client: Any,
        chat_id: Union[int, str],
        message_id: int,
        start: int,
        length: int,
        file_size: int = 0,
        is_media_player: bool = False,
        clean_name: str = "media",
        cached_prefix: Optional[bytes] = None,
        message: Optional[Any] = None,
        get_fresh_message_fn: Optional[Any] = None,
        external_stop_event: Optional[asyncio.Event] = None,
        request_id: Optional[str] = None,
        seek_generation: Optional[int] = None,
        tenant_id: str = "default",
        account_id: str = "default",
        session_id: str = "default",
        t_admission: Optional[float] = None
    ) -> AsyncGenerator[bytes, None]:
        t0 = time.time()
        t_admission = t_admission or time.monotonic()
        bytes_sent = 0
        try:
            from app.services.rust_bridge import rust_bridge as _rb_init
            _wire_start = _rb_init.get_telemetry() if hasattr(_rb_init, "get_telemetry") else {}
        except Exception:
            _wire_start = {}
        _wire_start_rust = int(_wire_start.get("chunks_served", 0) or 0)
        _wire_start_rust_mb = float(_wire_start.get("bytes_delivered_mb", 0.0) or 0.0)
        _wire_start_py_fb = int(_wire_start.get("python_fallback_chunks", 0) or 0)
        first_chunk_sent = False
        effective_start = start
        orig_cid = str(chat_id).lstrip("-").replace("100", "", 1)
        orig_mid = int(message_id)
        norm_cid = orig_cid
        t_uid = None if str(tenant_id or "default") in ("default", "None", "") else str(tenant_id)
        media_key = (norm_cid, orig_mid) if t_uid is None else (t_uid, norm_cid, orig_mid)
        scope_key = self._scope_key(chat_id, orig_mid, tenant_id, account_id, session_id)
        stream_wire_tasks = set()

        if seek_generation is None:
            seek_generation = self.get_seek_generation(
                chat_id, orig_mid, tenant_id=tenant_id, account_id=account_id, session_id=session_id
            )
            if seek_generation == 0 and start > 0:
                seek_generation = self.advance_seek_generation(
                    chat_id, orig_mid, start, tenant_id=tenant_id, account_id=account_id, session_id=session_id
                )

        rust_session_id = self._rust_session_id(
            str(session_id), chat_id, orig_mid, tenant_id=tenant_id, account_id=account_id
        )

        gen_stop_event = self._generation_stop_events.setdefault((scope_key, seek_generation), asyncio.Event())

        if not request_id:
            request_id = f"req_{uuid.uuid4().hex[:8]}"

        if media_key not in self._active_stream_wire_tasks:
            self._active_stream_wire_tasks[media_key] = set()
        if media_key not in self._active_stop_events:
            self._active_stop_events[media_key] = set()
        if external_stop_event:
            self._active_stop_events[media_key].add(external_stop_event)

        if (external_stop_event and external_stop_event.is_set()) or gen_stop_event.is_set():
            logger.debug(f"STREAM [{clean_name}] Aborted stream before start (superseded by seek, gen {seek_generation})")
            return

        prefix_delivered = False
        if cached_prefix and len(cached_prefix) >= length:
            logger.info(f"STREAM [{clean_name}] Complete (RAM prefix only): {length:,}B delivered in {time.time() - t0:.3f}s (0ms TTFB)")
            yield cached_prefix[:length]
            return

        if cached_prefix:
            first_chunk_sent = True
            prefix_delivered = True
            logger.info(f"STREAM [{clean_name}] RAM prefix hit: {len(cached_prefix):,}B delivered in {time.time() - t0:.3f}s (0ms TTFB)")
            yield cached_prefix
            bytes_sent += len(cached_prefix)

        cached_prefix_len = len(cached_prefix) if cached_prefix else 0
        effective_start = start + cached_prefix_len
        remaining_length = length - cached_prefix_len

        is_seek_stream = (start > 0)
        if length <= 256 * 1024 or (file_size > 0 and effective_start >= (file_size - 4 * 1024 * 1024)):
            chunk_size = 128 * 1024
        elif is_media_player and is_seek_stream:
            chunk_size = 512 * 1024
        else:
            chunk_size = 512 * 1024

        episode = self.seek_episode_manager.observe(norm_cid, orig_mid, effective_start, chunk_size, tenant_id=str(tenant_id or "default"))
        episode.active_subscribers.add(request_id)

        aligned_offset = (effective_start // chunk_size) * chunk_size
        discard_front = effective_start - aligned_offset
        total_chunks = (remaining_length + discard_front + chunk_size - 1) // chunk_size

        from app.telegram_client import TelegramClientManager
        if t_uid is None:
            relay_id = TelegramClientManager.get_relay_channel_id()
            if relay_id and str(chat_id) != str(relay_id) and get_fresh_message_fn:
                cid_str_relay = str(chat_id)
                relay_key = (cid_str_relay, int(message_id))
                relayed_mid = TelegramClientManager._relay_message_map.get(relay_key)
                restricted_until = getattr(TelegramClientManager, "_relay_restricted_chats", {}).get(cid_str_relay, 0.0)
                if relayed_mid:
                    try:
                        relay_msg = await get_fresh_message_fn(client, relay_id, relayed_mid)
                        if relay_msg and hasattr(relay_msg, "media") and relay_msg.media:
                            message = relay_msg
                            chat_id = relay_id
                            message_id = relayed_mid
                            norm_cid = str(chat_id).lstrip("-").replace("100", "", 1)
                            media_key = (norm_cid, int(message_id)) if t_uid is None else (t_uid, norm_cid, int(message_id))
                    except Exception as rfe:
                        logger.debug(f"Streaming relay switch notice: {rfe}")
                elif restricted_until > time.monotonic():
                    pass
                elif is_media_player and (is_seek_stream or prefix_delivered):
                    async def _bg_relay_forward(c_id=chat_id, m_id=message_id):
                        try:
                            await TelegramClientManager.forward_to_relay_channel(c_id, m_id)
                        except Exception:
                            pass
                    from app.task_utils import spawn_background_task
                    spawn_background_task(
                        _bg_relay_forward(),
                        name=f"relay_fwd_{chat_id}_{message_id}",
                        task_logger=logger,
                        registry=self._retained_cleanup_tasks,
                    )
                else:
                    try:
                        relayed_mid = await TelegramClientManager.forward_to_relay_channel(chat_id, message_id)
                        if relayed_mid:
                            relay_msg = await get_fresh_message_fn(client, relay_id, relayed_mid)
                            if relay_msg and hasattr(relay_msg, "media") and relay_msg.media:
                                message = relay_msg
                                chat_id = relay_id
                                message_id = relayed_mid
                                norm_cid = str(chat_id).lstrip("-").replace("100", "", 1)
                                media_key = (norm_cid, int(message_id)) if t_uid is None else (t_uid, norm_cid, int(message_id))
                    except Exception as rfe:
                        logger.debug(f"Streaming relay switch notice: {rfe}")

        try:
            file_info = utils._get_file_info(message.media) if (message and hasattr(message, "media")) else None
        except Exception:
            file_info = None
        file_loc = getattr(file_info, "location", None)
        dc_id = getattr(file_info, "dc_id", None) or getattr(getattr(client, "session", None), "dc_id", 5)

        active_clients = []
        if t_uid is not None:
            try:
                import uuid as _uuid_mod
                from app.telegram.turbo_pool import turbo_pool_manager
                pool = await turbo_pool_manager.get_pool(_uuid_mod.UUID(t_uid))
                active_clients = [w.client for w in pool.workers.values() if getattr(w, "client", None)]
            except Exception:
                active_clients = []
        else:
            try:
                active_clients = await TelegramClientManager.get_active_streaming_clients()
            except Exception:
                active_clients = []
        if not active_clients or (client and client not in active_clients):
            active_clients = [client] if client else (active_clients or [client])

        worker_file_locs = {id(client): file_loc}
        from app.services.peer_identity import get_cached_account_id
        acct_id = get_cached_account_id(client)
        is_saved_messages = str(chat_id).lower() == "me" or (
            acct_id is not None and str(chat_id) == str(acct_id)
        )

        if not is_saved_messages and len(active_clients) > 1 and get_fresh_message_fn:
            now_mono = time.monotonic()
            if len(self._worker_loc_cache) > 4096:
                self._worker_loc_cache = {k: v for k, v in self._worker_loc_cache.items() if v[1] > now_mono}
            valid_active_clients = [client]
            uncached_sec_clients = []
            fn_id = id(get_fresh_message_fn)
            for sec_client in active_clients:
                if sec_client is client:
                    continue
                sec_uid = get_cached_account_id(sec_client) or getattr(sec_client, "_turbo_slot", None) or id(sec_client)
                wcache_key = (sec_uid, str(chat_id), int(message_id), fn_id)
                cached_entry = self._worker_loc_cache.get(wcache_key)
                if cached_entry and cached_entry[1] > now_mono:
                    cached_loc = cached_entry[0]
                    if cached_loc is not False:
                        worker_file_locs[id(sec_client)] = cached_loc
                        valid_active_clients.append(sec_client)
                else:
                    uncached_sec_clients.append((sec_client, wcache_key))

            async def _resolve_one_secondary(sec_c, wk_key):
                try:
                    sec_msg = await get_fresh_message_fn(sec_c, chat_id, message_id)
                    if sec_msg and hasattr(sec_msg, "media") and sec_msg.media:
                        sec_info = utils._get_file_info(sec_msg.media)
                        sec_loc = getattr(sec_info, "location", None)
                        if sec_loc:
                            self._worker_loc_cache[wk_key] = (sec_loc, time.monotonic() + 600.0)
                            worker_file_locs[id(sec_c)] = sec_loc
                            if sec_c not in active_clients:
                                active_clients.append(sec_c)
                            logger.info(f"STREAM [{clean_name}] Secondary account synchronized for pooled streaming on DC {dc_id}.")
                            return sec_c
                except Exception as sec_e:
                    err_cls = type(sec_e).__name__
                    if err_cls in ("ChannelPrivateError", "ChatAdminRequiredError", "ChatForbiddenError", "UserNotParticipantError"):
                        self._worker_loc_cache[wk_key] = (False, time.monotonic() + 900.0)
                    logger.info(
                        f"STREAM [{clean_name}] Secondary account cannot access channel {chat_id} ({err_cls}); "
                        f"streaming via primary account only."
                    )
                return None

            active_clients = valid_active_clients
            if uncached_sec_clients:
                if is_media_player and (is_seek_stream or prefix_delivered):
                    async def _bg_sync_secondaries():
                        await asyncio.gather(*(_resolve_one_secondary(sc, wk) for sc, wk in uncached_sec_clients), return_exceptions=True)
                    from app.task_utils import spawn_background_task
                    spawn_background_task(
                        _bg_sync_secondaries(),
                        name=f"sec_sync_{chat_id}_{message_id}",
                        task_logger=logger,
                        registry=self._retained_cleanup_tasks,
                    )
                else:
                    await asyncio.gather(*(_resolve_one_secondary(sc, wk) for sc, wk in uncached_sec_clients), return_exceptions=True)
        elif is_saved_messages:
            active_clients = [client]

        logger.info(
            f"STREAM [{clean_name}] Starting range: offset={effective_start:,}, "
            f"length={remaining_length:,}B ({remaining_length / (1024*1024):.2f}MB), "
            f"chunk_size={chunk_size // 1024}KB, total_chunks={total_chunks}, DC={dc_id}, "
            f"active_accounts={len(active_clients)}"
        )

        queue: asyncio.Queue = asyncio.Queue(maxsize=32 if is_media_player else 64)
        stop_event = external_stop_event or asyncio.Event()
        if media_key in self._active_stop_events:
            self._active_stop_events[media_key].add(stop_event)

        def _drop_worker_client(bad_client: Any) -> None:
            nonlocal active_clients
            if bad_client is client or len(active_clients) <= 1:
                return
            remaining = [c for c in active_clients if c is not bad_client]
            active_clients = remaining if remaining else [client]

        async def _download_chunk_from_mtproto(
            target_offset: int,
            target_size: int,
            worker_client: Any,
            is_emergency: bool,
            is_head_chunk: bool = False,
            task_obj: Optional[ChunkTask] = None
        ) -> bytes:
            nonlocal file_loc, message, active_clients
            if (stop_event.is_set() or gen_stop_event.is_set()) and not is_head_chunk:
                is_cand = self.seek_episode_manager.is_candidate_window(norm_cid, message_id, target_offset, target_size, tenant_id=str(tenant_id or "default"))
                is_retained = stream_buffer.is_chunk_retained(norm_cid, message_id, target_offset, tenant_id=t_uid)
                if not is_cand and not is_retained:
                    raise asyncio.CancelledError("Stream aborted by seek")
            cached_data = stream_buffer.get_slice(norm_cid, message_id, target_offset, target_size, tenant_id=t_uid)
            if not cached_data and (orig_cid, orig_mid) != (norm_cid, message_id):
                cached_data = stream_buffer.get_slice(orig_cid, orig_mid, target_offset, target_size, tenant_id=t_uid)
            if cached_data and len(cached_data) == target_size:
                if task_obj:
                    task_obj.source = "RAM"
                return cached_data
            disk_data = stream_cache_service.get_slice(norm_cid, message_id, target_offset, target_size, user_id=t_uid)
            if not disk_data and (orig_cid, orig_mid) != (norm_cid, message_id):
                disk_data = stream_cache_service.get_slice(orig_cid, orig_mid, target_offset, target_size, user_id=t_uid)
            if disk_data and len(disk_data) == target_size:
                if task_obj:
                    task_obj.source = "Disk"
                stream_buffer.push(norm_cid, message_id, target_offset, disk_data, tenant_id=t_uid)
                if (orig_cid, orig_mid) != (norm_cid, message_id):
                    stream_buffer.push(orig_cid, orig_mid, target_offset, disk_data, tenant_id=t_uid)
                if file_size > 0 and target_offset >= (file_size - 4 * 1024 * 1024):
                    stream_buffer.push_tail(norm_cid, message_id, target_offset, disk_data, tenant_id=t_uid)
                return disk_data

            target_loc = worker_file_locs.get(id(worker_client), file_loc)

            doc_id = getattr(target_loc, "id", None)
            access_hash = getattr(target_loc, "access_hash", None)
            file_ref = getattr(target_loc, "file_reference", None)

            from app.services.rust_bridge import rust_bridge, RustStreamCancelledError
            rust_allowed = (t_uid is None) or bool(app_config.RUST_MULTI_TENANT_ENABLED)
            rust_healthy = bool(rust_allowed and doc_id and access_hash and file_ref and await rust_bridge.is_healthy())

            t_rate_start = time.monotonic()
            is_urgent_seek = is_head_chunk and is_media_player
            if rust_healthy:
                if rate_governor.is_client_cooling_down(worker_client):
                    await rate_governor.wait_if_cooling_down(client=worker_client)
            else:
                await rate_governor.acquire_chunk_slot(
                    target_size,
                    is_emergency=(is_emergency or is_urgent_seek),
                    is_unlimited=not is_media_player,
                    is_seek=is_urgent_seek,
                    client=worker_client
                )
            t_rate_ms = (time.monotonic() - t_rate_start) * 1000.0
            if task_obj:
                task_obj.t_rate = t_rate_ms
                if hasattr(task_obj, "metrics"):
                    task_obj.metrics.t_rate_wait_ms = t_rate_ms

            last_rust_err: Optional[str] = None
            if rust_allowed and doc_id and access_hash and file_ref:
                def _client_account_idx(c, fallback: int = 0) -> int:
                    slot = getattr(c, "_turbo_slot", None)
                    if isinstance(slot, int) and slot >= 1:
                        return slot - 1
                    return fallback

                def _push_chunk_to_caches(chunk_bytes: bytes) -> None:
                    stream_buffer.push(norm_cid, message_id, target_offset, chunk_bytes, tenant_id=t_uid)
                    stream_cache_service.put_slice_async(norm_cid, message_id, target_offset, chunk_bytes, user_id=t_uid)
                    if (orig_cid, orig_mid) != (norm_cid, message_id):
                        stream_buffer.push(orig_cid, orig_mid, target_offset, chunk_bytes, tenant_id=t_uid)
                        stream_cache_service.put_slice_async(orig_cid, orig_mid, target_offset, chunk_bytes, user_id=t_uid)
                    if file_size > 0 and target_offset >= (file_size - 4 * 1024 * 1024):
                        stream_buffer.push_tail(norm_cid, message_id, target_offset, chunk_bytes, tenant_id=t_uid)

                rust_timeout = 8.0 if is_head_chunk else (15.0 if is_media_player else 28.0)
                rust_total_budget = 10.0 if is_head_chunk else (18.0 if is_media_player else 32.0)
                rust_budget_deadline = time.monotonic() + rust_total_budget
                worker_pos = active_clients.index(worker_client) if worker_client in active_clients else 0
                rust_candidates = [worker_client]
                if len(active_clients) > 1 and not is_saved_messages:
                    for step in range(1, len(active_clients)):
                        alt_pos = (worker_pos + step) % len(active_clients)
                        alt_c = active_clients[alt_pos]
                        if alt_c not in rust_candidates and not rate_governor.is_client_cooling_down(alt_c):
                            rust_candidates.append(alt_c)

                last_rust_err: Optional[str] = None
                for cand_client in rust_candidates:
                    cand_loc = worker_file_locs.get(id(cand_client), target_loc if cand_client is worker_client else None)
                    if not cand_loc:
                        continue
                    cand_doc_id = getattr(cand_loc, "id", None)
                    cand_access_hash = getattr(cand_loc, "access_hash", None)
                    cand_file_ref = getattr(cand_loc, "file_reference", None)
                    if not (cand_doc_id and cand_access_hash and cand_file_ref):
                        continue
                    cand_pos = active_clients.index(cand_client) if cand_client in active_clients else 0
                    cand_idx = _client_account_idx(cand_client, cand_pos) if id(cand_client) in worker_file_locs else 0

                    for rust_attempt in range(2):
                        remaining_budget = rust_budget_deadline - time.monotonic()
                        if remaining_budget <= 0.5:
                            last_rust_err = f"total Rust budget exhausted ({rust_total_budget:.0f}s)"
                            break
                        t_wire_start = time.monotonic()
                        try:
                            if not (rust_healthy or await rust_bridge.is_healthy()):
                                last_rust_err = "rust_bridge unhealthy"
                                break
                            if rust_bridge._is_account_circuit_open(t_uid, cand_idx):
                                last_rust_err = f"account {cand_idx} circuit open"
                                break
                            if dc_id and not rust_bridge.is_dc_authed(t_uid, cand_idx, dc_id):
                                auth_ok = await rust_bridge.ensure_dc_authed(
                                    dc_id=int(dc_id),
                                    account_idx=cand_idx,
                                    tenant_id=t_uid,
                                    timeout=30.0,
                                )
                                if not auth_ok:
                                    last_rust_err = f"DC {dc_id} auth failed on account {cand_idx}"
                                    break
                                rust_budget_deadline = time.monotonic() + rust_total_budget
                                remaining_budget = rust_budget_deadline - time.monotonic()
                                t_wire_start = time.monotonic()
                            rust_data = await asyncio.wait_for(
                                rust_bridge.stream_chunk(
                                    dc_id=dc_id,
                                    doc_id=cand_doc_id,
                                    access_hash=cand_access_hash,
                                    file_reference=cand_file_ref,
                                    offset=target_offset,
                                    limit=target_size,
                                    priority="high" if (is_emergency or is_head_chunk) else "bulk",
                                    account_idx=cand_idx,
                                    tenant_id=t_uid,
                                    session_id=rust_session_id,
                                    generation=seek_generation,
                                ),
                                timeout=min(rust_timeout, remaining_budget),
                            )
                            if rust_data and len(rust_data) > 0:
                                t_wire_ms = (time.monotonic() - t_wire_start) * 1000.0
                                prev_ema = self._worker_latency_ewma.get(id(cand_client), t_wire_ms)
                                self._worker_latency_ewma[id(cand_client)] = (0.3 * t_wire_ms) + (0.7 * prev_ema)
                                if task_obj:
                                    task_obj.source = "Rust"
                                    task_obj.t_wire = t_wire_ms
                                    if hasattr(task_obj, "metrics"):
                                        task_obj.metrics.source = "Rust"
                                        task_obj.metrics.t_rust_wire_ms = t_wire_ms
                                        task_obj.metrics.t_wire_ms = t_wire_ms
                                _push_chunk_to_caches(rust_data)
                                return rust_data
                            last_rust_err = f"empty/None on account {cand_idx}"
                            if rust_attempt == 0:
                                await asyncio.sleep(0.2)
                                continue
                            break
                        except asyncio.CancelledError:
                            if (stop_event.is_set() or gen_stop_event.is_set()) and not is_head_chunk:
                                raise
                            raise
                        except RustStreamCancelledError as r_err:
                            logger.debug(
                                f"STREAM [{clean_name}] Aborting superseded chunk at {target_offset:,} "
                                f"(Rust 409 Conflict, gen={seek_generation}): {r_err}"
                            )
                            raise asyncio.CancelledError(f"Stream chunk superseded by newer seek: {r_err}")
                        except Exception as r_err:
                            t_rust_fail_ms = (time.monotonic() - t_wire_start) * 1000.0
                            if task_obj and hasattr(task_obj, "metrics"):
                                task_obj.metrics.t_fallback_ms += t_rust_fail_ms
                            err_s = str(r_err) or type(r_err).__name__
                            last_rust_err = f"account {cand_idx}: {err_s}"
                            if "FILE_REFERENCE_EXPIRED" in err_s and rust_attempt == 0 and get_fresh_message_fn:
                                logger.info(f"STREAM [{clean_name}] Rust reported FILE_REFERENCE_EXPIRED at {target_offset:,}. Refreshing...")
                                refreshed = await get_fresh_message_fn(cand_client, chat_id, message_id, force_refresh=True)
                                if refreshed and hasattr(refreshed, "media"):
                                    ref_info = utils._get_file_info(refreshed.media)
                                    if ref_info and hasattr(ref_info, "location"):
                                        if cand_client is client:
                                            message = refreshed
                                            file_loc = ref_info.location
                                        worker_file_locs[id(cand_client)] = ref_info.location
                                        cand_loc = ref_info.location
                                        if cand_client is worker_client:
                                            target_loc = ref_info.location
                                        cand_doc_id = getattr(cand_loc, "id", None)
                                        cand_access_hash = getattr(cand_loc, "access_hash", None)
                                        cand_file_ref = getattr(cand_loc, "file_reference", None)
                                        continue
                            elif "SESSION_REVOKED" in err_s or "AUTH_KEY_UNREGISTERED" in err_s:
                                rust_bridge._trip_account_circuit(t_uid, cand_idx, 60.0)
                            break

                if last_rust_err:
                    logger.info(
                        f"STREAM [{clean_name}] Rust chunk fallback at {target_offset:,} "
                        f"(tried {len(rust_candidates)} account(s)): {last_rust_err}"
                    )

            if is_media_player:
                reason = last_rust_err or ("rust core disabled for tenant" if not rust_allowed else "rust core unavailable")
                raise RustOnlyPlaybackError(
                    f"Rust-only VLC playback failed (no Telethon fallback): {reason}"
                )

            from app.services.rust_bridge import rust_bridge
            rust_bridge.python_fallback_chunks += 1
            req = GetFileRequest(target_loc, offset=target_offset, limit=target_size)

            file_ref_attempts = 0
            for attempt in range(6):
                if (stop_event.is_set() or gen_stop_event.is_set()) and not is_head_chunk and not stream_buffer.is_chunk_retained(norm_cid, message_id, target_offset, tenant_id=t_uid):
                    raise asyncio.CancelledError("Stream aborted by seek")
                try:
                    c_t0 = time.time()
                    t_lease_start = time.monotonic()
                    if (stop_event.is_set() or gen_stop_event.is_set()) and not is_head_chunk and not stream_buffer.is_chunk_retained(norm_cid, message_id, target_offset, tenant_id=t_uid):
                        raise asyncio.CancelledError("Stream aborted by seek")
                    chunk_timeout = 10.0 if is_head_chunk else (16.0 if is_media_player else 25.0)
                    async with self._get_mtproto_sem():
                        async with sender_pool.borrow(worker_client, dc_id, priority=(is_media_player or is_emergency or is_head_chunk)) as s:
                            t_lease_ms = (time.monotonic() - t_lease_start) * 1000.0
                            t_wire_start = time.monotonic()
                            res = await asyncio.wait_for(
                                worker_client._call(s, req, flood_sleep_threshold=0),
                                timeout=chunk_timeout
                            )
                            t_wire_ms = (time.monotonic() - t_wire_start) * 1000.0
                    c_dt = max(0.001, time.time() - c_t0)
                    if hasattr(res, "bytes"):
                        data = res.bytes
                    elif isinstance(res, (bytes, bytearray)):
                        data = bytes(res)
                    else:
                        data = b""

                    if task_obj:
                        task_obj.source = "PyTelethon"
                        task_obj.t_wire = t_wire_ms
                        if hasattr(task_obj, "metrics"):
                            task_obj.metrics.source = "PyTelethon"
                            task_obj.metrics.t_lease_wait_ms = t_lease_ms
                            task_obj.metrics.t_py_wire_ms = t_wire_ms
                            task_obj.metrics.t_wire_ms = t_wire_ms

                    stream_buffer.push(norm_cid, message_id, target_offset, data, tenant_id=t_uid)
                    stream_cache_service.put_slice_async(norm_cid, message_id, target_offset, data, user_id=t_uid)
                    if (orig_cid, orig_mid) != (norm_cid, message_id):
                        stream_buffer.push(orig_cid, orig_mid, target_offset, data, tenant_id=t_uid)
                        stream_cache_service.put_slice_async(orig_cid, orig_mid, target_offset, data, user_id=t_uid)
                    if file_size > 0 and target_offset >= (file_size - 4 * 1024 * 1024):
                        stream_buffer.push_tail(norm_cid, message_id, target_offset, data, tenant_id=t_uid)

                    c_speed = (len(data) / (1024 * 1024)) / c_dt
                    logger.info(
                        f"STREAM [{clean_name}] Chunk at {target_offset:,}: "
                        f"{len(data):,}B in {c_dt:.2f}s ({c_speed:.1f} MB/s) from DC {dc_id} (Telethon fallback)"
                    )
                    return data

                except (getattr(errors, "ChannelPrivateError", Exception),
                        getattr(errors, "ChatAdminRequiredError", Exception),
                        getattr(errors, "ChatForbiddenError", Exception),
                        getattr(errors, "UserNotParticipantError", Exception)) as priv_err:
                    logger.info(
                        f"STREAM [{clean_name}] Worker client cannot access private channel ({type(priv_err).__name__}). "
                        f"Falling back chunk to primary client immediately."
                    )
                    bad_worker = worker_client
                    worker_client = client
                    target_loc = file_loc
                    req = GetFileRequest(target_loc, offset=target_offset, limit=target_size)
                    _drop_worker_client(bad_worker)
                    continue

                except (asyncio.TimeoutError, ConnectionError, BrokenPipeError, OSError, RuntimeError) as conn_err:
                    err_str = f"{type(conn_err).__name__}: {conn_err}" if str(conn_err) else type(conn_err).__name__
                    logger.warning(f"STREAM [{clean_name}] Network/socket glitch on DC {dc_id} (attempt {attempt+1}/6): {err_str}")

                    if "Unable to establish MTProto connection" in err_str:
                        if len(active_clients) > 1:
                            alternate_clients = [c for c in active_clients if c is not worker_client and not rate_governor.is_client_cooling_down(c)]
                            if alternate_clients:
                                logger.info(f"STREAM [{clean_name}] Rotating from failed worker to alternate client on DC {dc_id}")
                                worker_client = alternate_clients[0]
                                target_loc = worker_file_locs.get(id(worker_client), file_loc)
                                req = GetFileRequest(target_loc, offset=target_offset, limit=target_size)
                                continue

                    from app.services.connection_recovery import (
                        connection_recovery_manager,
                        RecoveryScope,
                        RecoveryReason,
                        ConnectionState,
                    )
                    from app.services.peer_identity import get_cached_account_id
                    scope = RecoveryScope(
                        tenant_id=str(tenant_id),
                        account_id=str(account_id or get_cached_account_id(worker_client) or getattr(worker_client, "_turbo_slot", None) or "default"),
                        dc_id=dc_id,
                        transport="telethon"
                    )
                    recovery_reason = RecoveryReason.TIMEOUT if isinstance(conn_err, asyncio.TimeoutError) else RecoveryReason.SOCKET_RESET
                    rec_state = await connection_recovery_manager.recover_connection(
                        scope=scope,
                        reason=recovery_reason,
                        client=worker_client,
                    )
                    if rec_state == ConnectionState.AUTH_REQUIRED:
                        raise RuntimeError(f"Telegram session revoked on DC {dc_id}")
                    if rec_state == ConnectionState.COOLDOWN:
                        if stop_event.is_set() or gen_stop_event.is_set():
                            raise asyncio.CancelledError("Stream aborted")
                        continue

                    if stop_event.is_set() or gen_stop_event.is_set():
                        raise asyncio.CancelledError("Stream aborted")
                    backoff = min(2.0, 0.2 * (1.5 ** attempt))
                    await asyncio.sleep(backoff)
                    continue

                except errors.FloodWaitError as fwe:
                    wait_time = max(1, int(fwe.seconds))
                    rate_governor.report_flood_wait(
                        wait_time,
                        f"FloodWait DC {dc_id}",
                        client=worker_client,
                        all_clients_in_pool=active_clients
                    )
                    logger.warning(f"STREAM [{clean_name}] FloodWait {wait_time}s on DC {dc_id}...")
                    alternate_clients = [c for c in active_clients if c is not worker_client and not rate_governor.is_client_cooling_down(c)]
                    if alternate_clients:
                        worker_client = alternate_clients[0]
                        target_loc = worker_file_locs.get(id(worker_client), file_loc)
                        doc_id = getattr(target_loc, "id", None)
                        access_hash = getattr(target_loc, "access_hash", None)
                        file_ref = getattr(target_loc, "file_reference", None)
                        req = GetFileRequest(target_loc, offset=target_offset, limit=target_size)
                        logger.info(f"STREAM [{clean_name}] Switched chunk to healthy alternate client.")
                        continue
                    if stop_event.is_set() or gen_stop_event.is_set():
                        raise asyncio.CancelledError("Stream aborted")
                    await asyncio.sleep(wait_time + 0.5)
                    continue

                except FILE_REF_ERRORS:
                    file_ref_attempts += 1
                    logger.info(f"STREAM [{clean_name}] File ref expired on chunk at {target_offset:,} (refresh {file_ref_attempts}/2)...")
                    if file_ref_attempts > 2:
                        if worker_client is not client:
                            logger.warning(
                                f"STREAM [{clean_name}] Worker client encountered file ref mismatch. "
                                f"Falling back chunk to primary client immediately."
                            )
                            bad_worker = worker_client
                            worker_client = client
                            target_loc = file_loc
                            req = GetFileRequest(target_loc, offset=target_offset, limit=target_size)
                            _drop_worker_client(bad_worker)
                            continue
                        raise RuntimeError(f"File ref refresh limit exceeded for chunk at {target_offset:,}")
                    if get_fresh_message_fn:
                        refreshed = await get_fresh_message_fn(worker_client, chat_id, message_id, force_refresh=True)
                        if refreshed and hasattr(refreshed, "media"):
                            ref_info = utils._get_file_info(refreshed.media)
                            if ref_info and hasattr(ref_info, "location"):
                                if worker_client is client:
                                    message = refreshed
                                    file_loc = ref_info.location
                                worker_file_locs[id(worker_client)] = ref_info.location
                                target_loc = ref_info.location
                                req = GetFileRequest(target_loc, offset=target_offset, limit=target_size)
                    if stop_event.is_set() or gen_stop_event.is_set():
                        raise asyncio.CancelledError("Stream aborted")
                    await asyncio.sleep(0.3)
                    continue

                except Exception as fe:
                    fe_s = str(fe)
                    if len(active_clients) > 1 and ("cooldown" in fe_s or "Unable to establish MTProto connection" in fe_s):
                        alternate_clients = [c for c in active_clients if c is not worker_client and not rate_governor.is_client_cooling_down(c)]
                        if alternate_clients:
                            logger.info(f"STREAM [{clean_name}] Rotating from failed worker to alternate client on DC {dc_id}")
                            worker_client = alternate_clients[0]
                            target_loc = worker_file_locs.get(id(worker_client), file_loc)
                            req = GetFileRequest(target_loc, offset=target_offset, limit=target_size)
                            continue
                    if worker_client is not client:
                        logger.warning(
                            f"STREAM [{clean_name}] Secondary worker client failed on chunk: {fe}. "
                            f"Falling back chunk to primary client immediately."
                        )
                        worker_client = client
                        target_loc = file_loc
                        req = GetFileRequest(target_loc, offset=target_offset, limit=target_size)
                        continue
                    err_str = f"{type(fe).__name__}: {fe}" if str(fe) else type(fe).__name__
                    if attempt >= 5:
                        logger.warning(f"STREAM [{clean_name}] Chunk at {target_offset:,} failed (attempt {attempt+1}): {err_str}")
                        raise
                    else:
                        logger.debug(f"STREAM [{clean_name}] Chunk at {target_offset:,} retry {attempt+1}: {err_str}")
                    if stop_event.is_set() or gen_stop_event.is_set():
                        raise asyncio.CancelledError("Stream aborted")
                    await asyncio.sleep(0.4)

            raise RuntimeError(f"STREAM [{clean_name}] Chunk at {target_offset:,} failed after 6 attempts")

        async def fetch_one_chunk(c_idx: int, worker_client: Any = None, is_emergency: bool = False):
            nonlocal file_loc, message, active_clients
            if worker_client is None:
                worker_client = client
            if stop_event.is_set() or gen_stop_event.is_set():
                is_cand = self.seek_episode_manager.is_candidate_window(norm_cid, message_id, aligned_offset + (c_idx * chunk_size), chunk_size, tenant_id=str(tenant_id or "default"))
                is_retained = stream_buffer.is_chunk_retained(norm_cid, message_id, aligned_offset + (c_idx * chunk_size), tenant_id=t_uid)
                if not is_cand and not is_retained:
                    raise asyncio.CancelledError()
            c_offset = aligned_offset + (c_idx * chunk_size)

            cached_data = stream_buffer.get_slice(norm_cid, message_id, c_offset, chunk_size, tenant_id=t_uid)
            if not cached_data and (orig_cid, orig_mid) != (norm_cid, message_id):
                cached_data = stream_buffer.get_slice(orig_cid, orig_mid, c_offset, chunk_size, tenant_id=t_uid)
            if cached_data and len(cached_data) == chunk_size:
                logger.info(f"STREAM [{clean_name}] Chunk {c_idx+1}/{total_chunks} at {c_offset:,}: RAM buffer hit (0ms)")
                return c_idx, cached_data, ChunkTimingMetrics(t_admission=t_admission, source="RAM")
            disk_data = stream_cache_service.get_slice(norm_cid, message_id, c_offset, chunk_size, user_id=t_uid)
            if not disk_data and (orig_cid, orig_mid) != (norm_cid, message_id):
                disk_data = stream_cache_service.get_slice(orig_cid, orig_mid, c_offset, chunk_size, user_id=t_uid)
            if disk_data and len(disk_data) == chunk_size:
                stream_buffer.push(norm_cid, message_id, c_offset, disk_data, tenant_id=t_uid)
                if (orig_cid, orig_mid) != (norm_cid, message_id):
                    stream_buffer.push(orig_cid, orig_mid, c_offset, disk_data, tenant_id=t_uid)
                logger.info(f"STREAM [{clean_name}] Chunk {c_idx+1}/{total_chunks} at {c_offset:,}: Disk buffer hit (0ms)")
                return c_idx, disk_data, ChunkTimingMetrics(t_admission=t_admission, source="Disk")

            chunk_key = (norm_cid, int(message_id), c_offset, str(session_id), str(tenant_id or "default"), str(account_id or "default"))
            lock = self._get_chunk_lock()
            async with lock:
                task_obj = self._chunk_task_registry.get(chunk_key)
                superseded_task = None
                if task_obj is not None and not task_obj.future.done():
                    task_age = time.time() - getattr(task_obj, "created_at", 0.0)
                    is_old_gen = getattr(task_obj, "generation", 0) < seek_generation
                    is_wedged = task_age > 1.2
                    if (c_idx == 0 and is_wedged) or (is_old_gen and not task_obj.subscribers):
                        superseded_task = task_obj
                        task_obj = None

                if task_obj is None or task_obj.future.done():
                    if superseded_task is not None:
                        old_wt = getattr(superseded_task, "wire_task", None)
                        if old_wt and not old_wt.done() and not superseded_task.subscribers:
                            old_wt.cancel()
                            self._retained_cleanup_tasks.add(old_wt)
                            old_wt.add_done_callback(self._retained_cleanup_tasks.discard)
                        if not superseded_task.future.done() and not superseded_task.subscribers:
                            superseded_task.future.cancel()
                    task_metrics = ChunkTimingMetrics(t_admission=t_admission, t_queue_start=time.monotonic())
                    task_obj = ChunkTask(chunk_key, generation=seek_generation, is_urgent=(c_idx == 0), metrics=task_metrics)
                    task_obj.subscribers.add(request_id)
                    task_obj.priority = 0 if c_idx == 0 else (1 if is_emergency else 3)
                    self._chunk_task_registry[chunk_key] = task_obj
                    self._in_flight_chunks[chunk_key] = task_obj.future
                    is_lead = True
                else:
                    task_obj.subscribers.add(request_id)
                    if c_idx == 0:
                        task_obj.priority = 0
                        task_obj.is_urgent = True
                        task_obj.generation = seek_generation
                    elif is_emergency and task_obj.priority > 1:
                        task_obj.priority = 1
                    is_lead = False
                wire_fut = task_obj.future

            if is_lead:
                async def _background_wire_runner():
                    try:
                        if (stop_event.is_set() or gen_stop_event.is_set()) and c_idx > 0:
                            is_cand = self.seek_episode_manager.is_candidate_window(norm_cid, message_id, c_offset, chunk_size, tenant_id=str(tenant_id or "default"))
                            is_retained = stream_buffer.is_chunk_retained(norm_cid, message_id, c_offset, tenant_id=t_uid)
                            if not is_cand and not is_retained:
                                if not wire_fut.done():
                                    wire_fut.cancel()
                                return
                        task_obj.metrics.t_queue_wait_ms = (time.monotonic() - task_obj.metrics.t_queue_start) * 1000.0
                        data = await _download_chunk_from_mtproto(
                            c_offset, chunk_size, worker_client, is_emergency, is_head_chunk=(c_idx == 0), task_obj=task_obj
                        )
                        task_obj.completed = True
                        if not wire_fut.done():
                            wire_fut.set_result((data, task_obj.metrics))
                    except (asyncio.CancelledError, BaseException) as e:
                        if not wire_fut.done():
                            if isinstance(e, asyncio.CancelledError):
                                wire_fut.cancel()
                            else:
                                wire_fut.set_exception(e)
                    finally:
                        async with lock:
                            if self._chunk_task_registry.get(chunk_key) is task_obj:
                                self._chunk_task_registry.pop(chunk_key, None)
                            if self._in_flight_chunks.get(chunk_key) is wire_fut:
                                self._in_flight_chunks.pop(chunk_key, None)

                wt = asyncio.create_task(_background_wire_runner())
                wt._chunk_idx = c_idx
                wt._chunk_offset = c_offset
                task_obj.wire_task = wt
                stream_wire_tasks.add(wt)
                if media_key in self._active_stream_wire_tasks:
                    self._active_stream_wire_tasks[media_key].add(wt)
                wt.add_done_callback(stream_wire_tasks.discard)
                wt.add_done_callback(lambda t: self._active_stream_wire_tasks.get(media_key, set()).discard(t))
            else:
                logger.info(
                    f"STREAM [{clean_name}] Chunk {c_idx+1}/{total_chunks} at {c_offset:,}: "
                    f"Joined in-flight wire download (request={request_id}, episode={episode.episode_id}, subscribers={len(task_obj.subscribers)})"
                )

            try:
                if c_idx == 0:
                    res = await asyncio.shield(wire_fut)
                else:
                    res = await asyncio.wait_for(asyncio.shield(wire_fut) if is_lead else wire_fut, timeout=25.0)
                if isinstance(res, tuple) and len(res) == 2:
                    data, metrics = res
                else:
                    data = res
                    metrics = getattr(task_obj, "metrics", ChunkTimingMetrics(t_admission=t_admission))
                return c_idx, data, metrics
            except asyncio.CancelledError:
                task_obj.subscribers.discard(request_id)
                if not task_obj.subscribers:
                    is_retained = stream_buffer.is_chunk_retained(norm_cid, message_id, c_offset, tenant_id=t_uid)
                    is_stale = (self.get_seek_generation(norm_cid, message_id, tenant_id=tenant_id, account_id=account_id, session_id=session_id) > getattr(task_obj, "generation", 0))
                    is_head = getattr(task_obj, "priority", 3) == 0
                    if gen_stop_event.is_set() or is_stale or not (is_retained and is_head):
                        if task_obj.wire_task and not task_obj.wire_task.done():
                            task_obj.wire_task.cancel()
                            self._retained_cleanup_tasks.add(task_obj.wire_task)
                            task_obj.wire_task.add_done_callback(lambda t: self._retained_cleanup_tasks.discard(t))
                        if not wire_fut.done():
                            wire_fut.cancel()
                    else:
                        logger.debug(
                            f"STREAM [{clean_name}] Soft-cancelling reader {request_id} on chunk at {c_offset:,}: "
                            f"Wire task preserved for episode {episode.episode_id}"
                        )
                raise
            except Exception as fut_err:
                if stop_event.is_set() or gen_stop_event.is_set():
                    is_cand = self.seek_episode_manager.is_candidate_window(norm_cid, message_id, c_offset, chunk_size, tenant_id=str(tenant_id or "default"))
                    is_retained = stream_buffer.is_chunk_retained(norm_cid, message_id, c_offset, tenant_id=t_uid)
                    if not is_cand and not is_retained:
                        raise
                cached_data = stream_buffer.get_slice(norm_cid, message_id, c_offset, chunk_size, tenant_id=t_uid)
                if cached_data and len(cached_data) == chunk_size:
                    return c_idx, cached_data, ChunkTimingMetrics(t_admission=t_admission, source="RAM")
                disk_data = stream_cache_service.get_slice(norm_cid, message_id, c_offset, chunk_size, user_id=t_uid)
                if disk_data and len(disk_data) == chunk_size:
                    stream_buffer.push(norm_cid, message_id, c_offset, disk_data, tenant_id=t_uid)
                    return c_idx, disk_data, ChunkTimingMetrics(t_admission=t_admission, source="Disk")
                task_obj.subscribers.discard(request_id)
                if is_lead and task_obj.wire_task and not task_obj.wire_task.done():
                    task_obj.wire_task.cancel()
                    self._retained_cleanup_tasks.add(task_obj.wire_task)
                    task_obj.wire_task.add_done_callback(lambda t: self._retained_cleanup_tasks.discard(t))
                    if not wire_fut.done():
                        wire_fut.cancel()
                if not is_lead and not wire_fut.done():
                    res = await asyncio.wait_for(wire_fut, timeout=20.0)
                    if isinstance(res, tuple) and len(res) == 2:
                        return c_idx, res[0], res[1]
                    return c_idx, res, getattr(task_obj, "metrics", ChunkTimingMetrics(t_admission=t_admission))
                raise fut_err

        last_progress_log = time.time()
        last_interval_time = last_progress_log
        last_interval_bytes = 0
        delivered_chunks = 0
        shared_stream_stats = {"player_mb_s": 0.5}

        if file_size > 6 * 1024 * 1024 and remaining_length > 0 and start == 0:
            async def _prefetch_dual_anchors():
                try:
                    await asyncio.sleep(0.5)
                    if stop_event.is_set():
                        return
                    anchor_sz = 512 * 1024
                    head_anchor = stream_buffer.get_slice(norm_cid, message_id, 0, anchor_sz, tenant_id=t_uid) or stream_cache_service.get_slice(norm_cid, message_id, 0, anchor_sz, user_id=t_uid)
                    tail_offset = max(0, (file_size // anchor_sz - 1) * anchor_sz)
                    tail_anchor = stream_buffer.get_slice(norm_cid, message_id, tail_offset, anchor_sz, tenant_id=t_uid) or stream_cache_service.get_slice(norm_cid, message_id, tail_offset, anchor_sz, user_id=t_uid)
                    anchor_client = active_clients[-1] if len(active_clients) > 1 else active_clients[0]
                    if not head_anchor and not stop_event.is_set():
                        h_data = await _download_chunk_from_mtproto(0, anchor_sz, anchor_client, is_emergency=False, is_head_chunk=True)
                        if h_data:
                            stream_buffer.push(norm_cid, message_id, 0, h_data, tenant_id=t_uid)
                            stream_cache_service.put_slice_async(norm_cid, message_id, 0, h_data, user_id=t_uid)
                    if not tail_anchor and not stop_event.is_set():
                        sz = min(anchor_sz, file_size - tail_offset)
                        if sz > 0:
                            t_data = await _download_chunk_from_mtproto(tail_offset, sz, anchor_client, is_emergency=False, is_head_chunk=True)
                            if t_data:
                                stream_buffer.push(norm_cid, message_id, tail_offset, t_data, tenant_id=t_uid)
                                stream_buffer.push_tail(norm_cid, message_id, tail_offset, t_data, tenant_id=t_uid)
                                stream_cache_service.put_slice_async(norm_cid, message_id, tail_offset, t_data, user_id=t_uid)
                except Exception as e:
                    logger.debug(f"Dual-anchor prefetch notice: {e}")

            dual_anchor_task = asyncio.create_task(_prefetch_dual_anchors())
            stream_wire_tasks.add(dual_anchor_task)
            dual_anchor_task.add_done_callback(stream_wire_tasks.discard)

        producer_task = None
        if remaining_length > 0 and total_chunks > 0:
            async def pipelined_chunk_producer():
                from collections import defaultdict
                chunk_retries = defaultdict(int)
                client_active_chunks = defaultdict(int)
                client_latencies = {}
                in_flight_clients = {}

                is_premium_rate = rate_governor.current_rate_limit_mbs > 15.0
                acct_count = max(1, len(active_clients))
                if is_media_player:
                    max_in_flight = min(24, max(6, 6 * acct_count))
                    max_lookahead = max(24, max_in_flight * 3)
                else:
                    max_in_flight = min(24, max(8, 6 * acct_count))
                    max_lookahead = max(32, max_in_flight * 4)

                in_flight = {}
                next_to_fetch = 0
                next_to_deliver = 0
                buffered = {}
                head_hedged = False
                head_primary_cid = None
                wire_speed_mb_s = 5.0
                wire_bytes_window = 0
                last_wire_calc_time = time.time()

                async def _put_chunk(item):
                    """Puts chunk into queue without blocking forever if consumer exits or stop_event is set."""
                    while not stop_event.is_set():
                        try:
                            queue.put_nowait(item)
                            return True
                        except asyncio.QueueFull:
                            try:
                                await asyncio.wait_for(stop_event.wait(), timeout=0.04)
                                return False
                            except asyncio.TimeoutError:
                                continue
                    return False

                try:
                    while next_to_deliver < total_chunks and not stop_event.is_set() and not gen_stop_event.is_set():
                        if self.get_seek_generation(norm_cid, orig_mid, tenant_id=tenant_id, account_id=account_id, session_id=session_id) > seek_generation:
                            logger.debug(f"STREAM [{clean_name}] Pipelined producer superseded (gen {seek_generation} < active)")
                            break

                        while next_to_deliver in buffered and not stop_event.is_set():
                            chunk_item = buffered.pop(next_to_deliver)
                            if not await _put_chunk(chunk_item):
                                break
                            next_to_deliver += 1

                        if next_to_deliver >= total_chunks:
                            break

                        runway = queue.qsize() + len(buffered)
                        healthy_now = [c for c in active_clients if not rate_governor.is_client_cooling_down(c)]
                        if not healthy_now:
                            healthy_now = active_clients
                        healthy_cnt = max(1, len(healthy_now))
                        dyn_max_in_flight = min(24, max(max_in_flight if not is_media_player else 6, 6 * healthy_cnt))

                        if is_media_player:
                            ewma_vals = [
                                self._worker_latency_ewma[id(c)] / 1000.0
                                for c in healthy_now
                                if id(c) in self._worker_latency_ewma
                            ]
                            avg_lat = (
                                (sum(ewma_vals) / len(ewma_vals))
                                if ewma_vals
                                else ((sum(client_latencies.values()) / len(client_latencies)) if client_latencies else 0.35)
                            )
                            if next_to_deliver == 0:
                                allowed_in_flight = 1 if healthy_cnt == 1 else min(2, healthy_cnt)
                            elif next_to_deliver <= 2:
                                allowed_in_flight = min(dyn_max_in_flight, max(2, 2 * healthy_cnt))
                            elif runway >= 16:
                                allowed_in_flight = 2
                                if runway >= 20:
                                    await asyncio.sleep(0.02)
                            else:
                                rtt_scale = max(1.0, min(2.0, avg_lat / 0.30))
                                target_depth = int(round(healthy_cnt * (3.5 if is_premium_rate else 3.0) * rtt_scale))
                                allowed_in_flight = max(3, min(dyn_max_in_flight, target_depth))
                        else:
                            if next_to_deliver == 0:
                                allowed_in_flight = 1 if healthy_cnt == 1 else min(2, healthy_cnt)
                            elif runway >= max_lookahead - 4:
                                allowed_in_flight = 3
                            else:
                                allowed_in_flight = dyn_max_in_flight

                        while (
                            len(in_flight) < allowed_in_flight
                            and (queue.qsize() + len(in_flight) + len(buffered)) < max_lookahead
                            and next_to_fetch < total_chunks
                            and not stop_event.is_set()
                            and not gen_stop_event.is_set()
                            and self.get_seek_generation(norm_cid, orig_mid, tenant_id=tenant_id, account_id=account_id, session_id=session_id) <= seek_generation
                        ):
                            healthy_clients = [c for c in active_clients if not rate_governor.is_client_cooling_down(c)]
                            if not healthy_clients:
                                healthy_clients = active_clients

                            if next_to_fetch == next_to_deliver:
                                assigned_client = min(
                                    healthy_clients,
                                    key=lambda c: (
                                        client_active_chunks[id(c)],
                                        self._worker_latency_ewma.get(id(c), client_latencies.get(id(c), 0.0)),
                                    )
                                )
                                if next_to_fetch == 0:
                                    head_primary_cid = id(assigned_client)
                            else:
                                if len(healthy_clients) > 1:
                                    target_candidate = healthy_clients[next_to_fetch % len(healthy_clients)]
                                    if client_active_chunks[id(target_candidate)] == 0:
                                        assigned_client = target_candidate
                                    else:
                                        assigned_client = min(
                                            healthy_clients,
                                            key=lambda c: (
                                                client_active_chunks[id(c)],
                                                self._worker_latency_ewma.get(id(c), client_latencies.get(id(c), 0.0)),
                                            )
                                        )
                                else:
                                    assigned_client = healthy_clients[0]

                            client_active_chunks[id(assigned_client)] += 1
                            is_emergency = (
                                (is_media_player and next_to_fetch == next_to_deliver and queue.qsize() == 0)
                                or (not is_media_player and next_to_fetch == 0)
                            )
                            t = asyncio.create_task(fetch_one_chunk(next_to_fetch, assigned_client, is_emergency=is_emergency))
                            in_flight[t] = next_to_fetch
                            in_flight_clients[t] = (id(assigned_client), time.time())
                            next_to_fetch += 1

                        if in_flight:
                            if (
                                is_media_player
                                and next_to_deliver == 0
                                and not head_hedged
                                and 0 not in buffered
                                and any(idx == 0 for idx in in_flight.values())
                            ):
                                hedge_wait_s = 0.35
                            else:
                                hedge_wait_s = None
                            done, _ = await asyncio.wait(
                                list(in_flight.keys()),
                                timeout=hedge_wait_s,
                                return_when=asyncio.FIRST_COMPLETED,
                            )
                            if not done and hedge_wait_s is not None and 0 not in buffered:
                                head_hedged = True
                                healthy_after_wait = [c for c in active_clients if not rate_governor.is_client_cooling_down(c)]
                                if not healthy_after_wait:
                                    healthy_after_wait = active_clients
                                alt_candidates = [c for c in healthy_after_wait if id(c) != head_primary_cid]
                                if alt_candidates:
                                    alt_client = min(
                                        alt_candidates,
                                        key=lambda c: (
                                            client_active_chunks[id(c)],
                                            self._worker_latency_ewma.get(id(c), client_latencies.get(id(c), 0.0)),
                                        )
                                    )
                                    client_active_chunks[id(alt_client)] += 1

                                    async def _hedged_head_fetch(hc=alt_client, hw_s=hedge_wait_s):
                                        hedge_metrics = ChunkTimingMetrics(t_admission=t_admission, source="Rust")
                                        hedge_holder = type("_HedgeTask", (), {"metrics": hedge_metrics, "source": "Rust", "t_wire": 0.0, "t_rate": 0.0})()
                                        h_data = await _download_chunk_from_mtproto(
                                            aligned_offset, chunk_size, hc, is_emergency=True, is_head_chunk=True, task_obj=hedge_holder
                                        )
                                        return 0, h_data, hedge_metrics

                                    ht = asyncio.create_task(_hedged_head_fetch())
                                    in_flight[ht] = 0
                                    in_flight_clients[ht] = (id(alt_client), time.time())
                                    logger.info(
                                        f"STREAM [{clean_name}] Hedging slow Chunk 0 onto alternate account after {int(hedge_wait_s * 1000)}ms"
                                    )
                                continue

                            for d in done:
                                c_idx = in_flight.pop(d, None)
                                client_info = in_flight_clients.pop(d, None)
                                if client_info:
                                    cid, t_start = client_info
                                    client_active_chunks[cid] = max(0, client_active_chunks[cid] - 1)
                                    duration = max(0.001, time.time() - t_start)
                                    old_lat = client_latencies.get(cid, duration)
                                    client_latencies[cid] = 0.7 * old_lat + 0.3 * duration

                                try:
                                    res = d.result()
                                    if res is None:
                                        raise RuntimeError(f"fetch_one_chunk({c_idx}) returned None")
                                    _, data, metrics = res
                                    if c_idx not in buffered:
                                        buffered[c_idx] = (data, metrics)
                                        wire_bytes_window += len(data)
                                    if c_idx == 0:
                                        for dup_t, dup_idx in list(in_flight.items()):
                                            if dup_idx == 0 and not dup_t.done():
                                                dup_t.cancel()
                                                in_flight.pop(dup_t, None)
                                                d_info = in_flight_clients.pop(dup_t, None)
                                                if d_info:
                                                    client_active_chunks[d_info[0]] = max(0, client_active_chunks[d_info[0]] - 1)
                                    now_w = time.time()
                                    w_elapsed = now_w - last_wire_calc_time
                                    if w_elapsed >= 2.0:
                                        measured_speed = (wire_bytes_window / (1024 * 1024)) / w_elapsed
                                        wire_speed_mb_s = 0.6 * wire_speed_mb_s + 0.4 * measured_speed
                                        wire_bytes_window = 0
                                        last_wire_calc_time = now_w
                                except asyncio.CancelledError:
                                    if c_idx in buffered or stop_event.is_set():
                                        continue
                                    cached_data = stream_buffer.get_slice(norm_cid, message_id, aligned_offset + (c_idx * chunk_size), chunk_size, tenant_id=t_uid)
                                    if not cached_data or len(cached_data) != chunk_size:
                                        cached_data = stream_cache_service.get_slice(norm_cid, message_id, aligned_offset + (c_idx * chunk_size), chunk_size, user_id=t_uid)
                                    if cached_data and len(cached_data) == chunk_size:
                                        buffered[c_idx] = (cached_data, ChunkTimingMetrics(t_admission=t_admission, source="RAM"))
                                        continue
                                    chunk_retries[c_idx] += 1
                                    if chunk_retries[c_idx] >= 6:
                                        stop_event.set()
                                        break
                                    await asyncio.sleep(0.1)
                                    healthy_clients = [c for c in active_clients if not rate_governor.is_client_cooling_down(c)]
                                    retry_client = min(healthy_clients, key=lambda c: client_active_chunks[id(c)]) if healthy_clients else client
                                    client_active_chunks[id(retry_client)] += 1
                                    t = asyncio.create_task(fetch_one_chunk(c_idx, retry_client, is_emergency=True))
                                    in_flight[t] = c_idx
                                    in_flight_clients[t] = (id(retry_client), time.time())
                                except RustOnlyPlaybackError as r_err:
                                    logger.error(
                                        f"STREAM [{clean_name}] Chunk {c_idx} fail-closed for Rust-only VLC playback: {r_err}. Terminating stream."
                                    )
                                    stop_event.set()
                                    await queue.put(r_err)
                                    break
                                except Exception as e:
                                    if c_idx in buffered:
                                        continue
                                    chunk_retries[c_idx] += 1
                                    if chunk_retries[c_idx] >= 6:
                                        logger.error(
                                            f"STREAM [{clean_name}] Chunk {c_idx} permanently failed after {chunk_retries[c_idx]} retries: {e}. Terminating stream."
                                        )
                                        stop_event.set()
                                        await queue.put(e)
                                        break
                                    logger.warning(f"STREAM [{clean_name}] Chunk {c_idx} failed (attempt {chunk_retries[c_idx]}/6): {type(e).__name__} ({e or 'timeout'}). Retrying...")
                                    if not stop_event.is_set():
                                        await asyncio.sleep(0.1)
                                        healthy_clients = [c for c in active_clients if not rate_governor.is_client_cooling_down(c)]
                                        retry_client = min(healthy_clients, key=lambda c: client_active_chunks[id(c)]) if healthy_clients else client
                                        client_active_chunks[id(retry_client)] += 1
                                        t = asyncio.create_task(fetch_one_chunk(c_idx, retry_client, is_emergency=True))
                                        in_flight[t] = c_idx
                                        in_flight_clients[t] = (id(retry_client), time.time())
                        else:
                            if next_to_fetch >= total_chunks:
                                if next_to_deliver not in buffered:
                                    break
                            else:
                                if next_to_deliver in buffered:
                                    continue
                                await asyncio.sleep(0.05)

                    if not stop_event.is_set():
                        await _put_chunk(None)
                except asyncio.CancelledError:
                    logger.debug(f"STREAM [{clean_name}] Pipelined producer cancelled")
                except Exception as e:
                    logger.debug(f"STREAM [{clean_name}] Producer notice: {e}")
                finally:
                    if in_flight:
                        for t in list(in_flight.keys()):
                            if not t.done():
                                t.cancel()
                    in_flight_clients.clear()
                    client_active_chunks.clear()
                    try:
                        queue.put_nowait(None)
                    except Exception:
                        pass

            producer_task = asyncio.create_task(pipelined_chunk_producer())

        if cached_prefix and not prefix_delivered:
            first_chunk_sent = True
            logger.info(f"STREAM [{clean_name}] RAM prefix hit: {len(cached_prefix):,}B delivered in {time.time() - t0:.3f}s (0ms TTFB)")
            yield cached_prefix
            bytes_sent += len(cached_prefix)

        try:
            feed_pos = aligned_offset
            while bytes_sent < length:
                if (stop_event.is_set() or gen_stop_event.is_set()) and queue.empty():
                    raise ConnectionResetError(f"Stream aborted by stop event: sent {bytes_sent}/{length} bytes")
                queue_item = await queue.get()
                if isinstance(queue_item, Exception):
                    raise queue_item
                if queue_item is None:
                    if bytes_sent < length:
                        logger.debug(f"STREAM [{clean_name}] Pipeline stopped early: sent {bytes_sent:,}/{length:,} bytes")
                        raise ConnectionResetError(f"Stream aborted before full length: sent {bytes_sent}/{length} bytes")
                    break

                if isinstance(queue_item, tuple) and len(queue_item) == 2:
                    chunk, metrics = queue_item
                else:
                    chunk = queue_item
                    metrics = ChunkTimingMetrics(t_admission=t_admission)

                if not first_chunk_sent:
                    first_chunk_sent = True
                    t_first_yield_ms = (time.monotonic() - t_admission) * 1000.0
                    metrics.t_first_yield_ms = t_first_yield_ms
                    logger.info(
                        f"STREAM [{clean_name}] Seek target chunk 1/{total_chunks} ({len(chunk):,}B) delivered in {t_first_yield_ms/1000.0:.3f}s (TTFB) "
                        f"[queue={metrics.t_queue_wait_ms:.1f}ms, rate={metrics.t_rate_wait_ms:.1f}ms, lease={metrics.t_lease_wait_ms:.1f}ms, "
                        f"wire={metrics.t_wire_ms:.1f}ms (Rust={metrics.t_rust_wire_ms:.1f}ms/Py={metrics.t_py_wire_ms:.1f}ms), "
                        f"fb={metrics.t_fallback_ms:.1f}ms, src={metrics.source}, gen={seek_generation}]"
                    )

                feed_pos += len(chunk)

                if discard_front > 0:
                    if len(chunk) <= discard_front:
                        discard_front -= len(chunk)
                        continue
                    chunk = chunk[discard_front:]
                    discard_front = 0

                remaining = length - bytes_sent
                if len(chunk) > remaining:
                    chunk = chunk[:remaining]

                yield chunk
                bytes_sent += len(chunk)
                delivered_chunks += 1

                now = time.time()
                if (now - last_progress_log) >= 5.0 and bytes_sent > 0:
                    last_progress_log = now
                    elapsed = max(0.01, now - t0)
                    playback_speed = (bytes_sent / (1024 * 1024)) / elapsed
                    interval_elapsed = max(0.01, now - last_interval_time)
                    interval_bytes = bytes_sent - last_interval_bytes
                    window_player_speed = (interval_bytes / (1024 * 1024)) / interval_elapsed
                    last_interval_time = now
                    last_interval_bytes = bytes_sent
                    shared_stream_stats["player_mb_s"] = max(0.1, 0.5 * shared_stream_stats["player_mb_s"] + 0.5 * max(window_player_speed, playback_speed))
                    pct = (bytes_sent * 100.0 / length) if length > 0 else 0
                    q_len = queue.qsize()
                    buffered_mb = (q_len * chunk_size) / (1024 * 1024)
                    from app.services.rust_bridge import rust_bridge
                    wire_telemetry = rust_bridge.get_telemetry()
                    wire_rust_total = int(wire_telemetry.get("chunks_served", 0) or 0)
                    wire_rust_mb_total = float(wire_telemetry.get("bytes_delivered_mb", 0.0) or 0.0)
                    wire_py_fb_total = int(wire_telemetry.get("python_fallback_chunks", 0) or 0)
                    wire_avg_ms = wire_telemetry.get("avg_latency_ms", 0.0)
                    d_rust = max(0, wire_rust_total - _wire_start_rust)
                    d_rust_mb = max(0.0, wire_rust_mb_total - _wire_start_rust_mb)
                    d_py_fb = max(0, wire_py_fb_total - _wire_start_py_fb)
                    logger.info(
                        f"STREAM [{clean_name}] Progress: {bytes_sent:,}/{length:,}B ({pct:.1f}%) "
                        f"| Player: {window_player_speed:.2f} MB/s (cum {playback_speed:.2f} MB/s) "
                        f"| Buffer: ~{buffered_mb:.1f}MB ({q_len} chunks) | Del: {delivered_chunks} "
                        f"| StreamWire(delta): Rust=+{d_rust} (+{d_rust_mb:.2f}MB) / PyFallback=+{d_py_fb} "
                        f"| GlobalWire(proc): Rust={wire_rust_total} ({wire_rust_mb_total:.2f}MB, avg {wire_avg_ms}ms) "
                        f"/ PyFallback={wire_py_fb_total}"
                    )

            elapsed = max(0.01, time.time() - t0)
            avg_speed = (bytes_sent / (1024 * 1024)) / elapsed
            logger.info(
                f"STREAM [{clean_name}] Complete: sent {bytes_sent:,}/{length:,}B "
                f"in {elapsed:.2f}s ({avg_speed:.2f} MB/s)"
            )

        except (ConnectionResetError, BrokenPipeError):
            elapsed = max(0.01, time.time() - t0)
            logger.info(
                f"STREAM [{clean_name}] Client seek/disconnect at byte {start + bytes_sent:,} "
                f"(delivered {bytes_sent:,}/{length:,}B in {elapsed:.2f}s)"
            )
            raise
        except asyncio.CancelledError:
            elapsed = max(0.01, time.time() - t0)
            logger.info(
                f"STREAM [{clean_name}] Stream cancelled at byte {start + bytes_sent:,} "
                f"(delivered {bytes_sent:,}/{length:,}B in {elapsed:.2f}s)"
            )
            raise
        finally:
            episode.active_subscribers.discard(request_id)
            stop_event.set()
            if media_key in self._active_stop_events:
                self._active_stop_events[media_key].discard(stop_event)
                if not self._active_stop_events[media_key]:
                    self._active_stop_events.pop(media_key, None)
            if producer_task and not producer_task.done():
                producer_task.cancel()
                try:
                    await asyncio.wait_for(asyncio.shield(producer_task), timeout=0.1)
                except (asyncio.TimeoutError, asyncio.CancelledError, Exception):
                    pass
                if not producer_task.done():
                    self._retained_cleanup_tasks.add(producer_task)
                    def _cleanup_done(t):
                        self._retained_cleanup_tasks.discard(t)
                        if not t.cancelled():
                            exc = t.exception()
                            if exc:
                                logger.debug(f"STREAM [{clean_name}] Supervised producer ended with: {exc}")
                    producer_task.add_done_callback(_cleanup_done)
                elif not producer_task.cancelled():
                    p_exc = producer_task.exception()
                    if p_exc:
                        logger.debug(f"STREAM [{clean_name}] Producer task error: {p_exc}")
            is_superseded = gen_stop_event.is_set() or (
                self.get_seek_generation(norm_cid, orig_mid, tenant_id=tenant_id, account_id=account_id, session_id=session_id) > seek_generation
            )
            for wt in list(stream_wire_tasks):
                if not wt.done():
                    task_off = getattr(wt, "_chunk_offset", None)
                    is_retained = stream_buffer.is_chunk_retained(norm_cid, message_id, task_off, tenant_id=t_uid) if task_off is not None else False
                    if is_superseded or getattr(wt, "_chunk_idx", 1) > 0 or not is_retained:
                        wt.cancel()
            if media_key in self._active_stream_wire_tasks:
                for wt in list(stream_wire_tasks):
                    self._active_stream_wire_tasks[media_key].discard(wt)
                if not self._active_stream_wire_tasks[media_key]:
                    self._active_stream_wire_tasks.pop(media_key, None)
                    self._active_stop_events.pop(media_key, None)

    async def shutdown(self):
        """Cleanly aborts and cancels all in-flight streaming tasks and clears runtime state."""
        for media_key in list(self._active_stream_wire_tasks.keys()):
            mk_tid = media_key[0] if len(media_key) == 3 else None
            norm_cid, orig_mid = media_key[-2], media_key[-1]
            self.abort_message_stream(norm_cid, orig_mid, cancel_retained=True, tenant_id=mk_tid)
        for t in list(self._retained_cleanup_tasks):
            if not t.done():
                t.cancel()
        self._retained_cleanup_tasks.clear()
        self._active_stream_wire_tasks.clear()
        self._active_stop_events.clear()
        self._seek_generations.clear()
        self._active_read_positions.clear()
        self._generation_stop_events.clear()
        self._in_flight_chunks.clear()
        self._chunk_task_registry.clear()


stream_engine = StreamEngine()
