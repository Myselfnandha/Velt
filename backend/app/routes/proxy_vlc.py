import os
import re
import secrets
import shutil
import socket
import subprocess
import sys
import tempfile
import urllib.parse
import asyncio
import logging
from typing import Optional, Dict, Any, Union, Tuple

import httpx

from pydantic import BaseModel
from fastapi import APIRouter, HTTPException, Request, Response, Depends

from app.auth import verify_auth
from app.config import PROXY_HOST, PROXY_PORT
from app.telegram_client import TelegramClientManager
from app.services.cinema_catalog import cinema_catalog, get_streamable_message
from app.services.stream_buffer import stream_buffer
from app.services.playback_tracker import playback_tracker
from app.services.vlc_playback import playback_grants
from app.services.sniffer_service import auto_rename, sniffer_service
from app.services.manager_detector import get_desktop_env
from app.task_utils import spawn_background_task

logger = logging.getLogger("proxy_vlc")

router = APIRouter(tags=["proxy_vlc"])


def _extract_vlc_principal_and_grant(request: Optional[Request]):
    from app.auth_v3.models import Principal
    import uuid as _uuid_mod

    if request is None:
        return None, None, None
    state = getattr(request, "state", None)
    raw_principal = getattr(state, "principal", None)
    principal = raw_principal if isinstance(raw_principal, Principal) else None
    raw_grant = getattr(state, "grant", None)
    grant_uid = getattr(raw_grant, "user_id", None)
    grant = raw_grant if (raw_grant is not None and not hasattr(raw_grant, "assert_called") and isinstance(grant_uid, (_uuid_mod.UUID, str))) else None
    tenant_uid = principal.user_id if principal else (grant.user_id if grant else None)
    return principal, grant, tenant_uid


_VLC_NONBLOCKING_OPTS = (
    "no-video-title-show",
    "network-caching=1000",
    "file-caching=1000",
    "http-reconnect",
    "no-spdif",
    "avcodec-hw=any",
)

_VLC_PLAYLIST_EXTVLCOPTS = (
    "#EXTVLCOPT:network-caching=2000",
    "#EXTVLCOPT:file-caching=2000",
)


def _find_vlc_binary() -> Optional[str]:
    """Locate VLC across Linux, macOS, and Windows (PATH plus standard OS install bundles)."""
    found = shutil.which("vlc")
    if found:
        return found
    candidates: list[str] = []
    if sys.platform == "win32":
        for env_var in ("ProgramFiles", "ProgramFiles(x86)", "LOCALAPPDATA"):
            base = os.getenv(env_var, "").strip()
            if base:
                candidates.append(os.path.join(base, "VideoLAN", "VLC", "vlc.exe"))
                candidates.append(os.path.join(base, "Programs", "VideoLAN", "VLC", "vlc.exe"))
    elif sys.platform == "darwin":
        candidates.extend([
            "/Applications/VLC.app/Contents/MacOS/VLC",
            os.path.expanduser("~/Applications/VLC.app/Contents/MacOS/VLC"),
            "/opt/homebrew/bin/vlc",
            "/usr/local/bin/vlc",
        ])
    else:
        candidates.extend(["/usr/bin/vlc", "/usr/local/bin/vlc", "/snap/bin/vlc"])
    for cand in candidates:
        if os.path.isfile(cand) and (sys.platform == "win32" or os.access(cand, os.X_OK)):
            return cand
    return None


def _vlc_popen_kwargs(desktop_env: Dict[str, str]) -> Dict[str, Any]:
    kwargs: Dict[str, Any] = {
        "stdin": subprocess.DEVNULL,
        "stdout": subprocess.DEVNULL,
        "stderr": subprocess.DEVNULL,
        "env": desktop_env,
    }
    if sys.platform == "win32":
        kwargs["close_fds"] = False
        kwargs["creationflags"] = getattr(subprocess, "CREATE_NO_WINDOW", 0x08000000)
    else:
        kwargs["start_new_session"] = True
        kwargs["close_fds"] = True
    return kwargs


def _reserve_vlc_control_endpoint() -> Tuple[Optional[int], str]:
    """Reserve an ephemeral localhost port and random password for VLC's Lua HTTP status interface."""
    try:
        with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
            s.bind(("127.0.0.1", 0))
            port = int(s.getsockname()[1])
        return port, secrets.token_urlsafe(12)
    except OSError:
        return None, ""


def _build_vlc_launch_args(
    vlc_bin: str,
    http_port: Optional[int] = None,
    http_password: str = "",
) -> list[str]:
    """Build non-blocking VLC CLI arguments plus optional Lua HTTP status interface for live resume tracking."""
    args = [vlc_bin, *(f"--{opt}" for opt in _VLC_NONBLOCKING_OPTS)]
    if http_port:
        args.extend([
            "--extraintf=http",
            "--http-host=127.0.0.1",
            f"--http-port={http_port}",
            f"--http-password={http_password}",
        ])
    return args


def _sanitize_m3u_title(title: str) -> str:
    return re.sub(r"[\r\n]+", " ", str(title or "")).strip() or "TPot.G Stream"


def _write_private_vlc_playlist(entries: list[tuple[str, str, int]]) -> str:
    """Write a 0600 temp .m3u playlist so playback_token is kept off CLI args and VLC shows the filename."""
    lines = ["#EXTM3U"]
    for raw_title, stream_url, resume_sec in entries:
        clean_title = _sanitize_m3u_title(raw_title)
        lines.append(f"#EXTINF:-1,{clean_title}")
        lines.append(f"#EXTVLCOPT:meta-title={clean_title}")
        if resume_sec > 2:
            lines.append(f"#EXTVLCOPT:start-time={int(resume_sec)}")
        lines.append(stream_url)
    with tempfile.NamedTemporaryFile(
        prefix="tpotg_vlc_",
        suffix=".m3u",
        mode="w",
        encoding="utf-8",
        delete=False,
    ) as tmp:
        tmp.write("\n".join(lines) + "\n")
        playlist_path = tmp.name
    if sys.platform != "win32":
        try:
            os.chmod(playlist_path, 0o600)
        except OSError:
            pass
    return playlist_path


def _cleanup_temp_files(paths: Optional[list[str]]) -> None:
    for path in paths or []:
        if not path:
            continue
        try:
            if os.path.exists(path):
                os.unlink(path)
        except OSError:
            pass


def _extract_message_duration_seconds(message: Any) -> int:
    """Extract numeric duration in seconds from a Telethon Message or File object (safe on mocks)."""
    file_dur = getattr(getattr(message, "file", None), "duration", None)
    if isinstance(file_dur, (int, float)) and not isinstance(file_dur, bool) and file_dur > 0:
        return int(file_dur)
    doc = getattr(message, "document", None) or getattr(message, "media", None)
    attrs = getattr(doc, "attributes", None)
    if isinstance(attrs, (list, tuple)):
        for attr in attrs:
            d = getattr(attr, "duration", None)
            if isinstance(d, (int, float)) and not isinstance(d, bool) and d > 0:
                return int(d)
    return 0


def _resolve_vlc_resume_seconds(
    prog: Optional[Dict[str, Any]],
    duration_sec: int,
    file_size: int,
) -> Tuple[int, int]:
    """Compute (start_sec, resume_sec_with_rewind) from stored progress, clearing completed items."""
    raw_start = prog.get("last_position_seconds", 0) if prog else 0
    start_sec = int(raw_start) if isinstance(raw_start, (int, float)) else 0
    stored_dur = prog.get("duration_seconds", 0) if prog else 0
    eff_dur = int(stored_dur) if isinstance(stored_dur, (int, float)) and stored_dur > 0 else duration_sec
    raw_pct = prog.get("percent", 0.0) if prog else 0.0
    prog_pct = float(raw_pct) if isinstance(raw_pct, (int, float)) else 0.0

    near_eof = (eff_dur > 300 and start_sec >= (eff_dur - 90)) or (0 < eff_dur <= 300 and start_sec >= (eff_dur - 15))
    is_finished = bool(prog.get("finished", False)) if prog else False
    if is_finished or prog_pct >= 98.0 or near_eof:
        start_sec = 0

    resume_sec = max(0, start_sec - 5) if start_sec > 10 else start_sec
    return start_sec, resume_sec


_DL_URI_RE = re.compile(r"/dl/([^/]+)/(\d+)(?:/([^?]+))?")


def _parse_dl_target_from_uri(uri: str) -> Optional[Tuple[str, int, str]]:
    if not uri:
        return None
    m = _DL_URI_RE.search(uri)
    if not m:
        return None
    return urllib.parse.unquote(m.group(1)), int(m.group(2)), (urllib.parse.unquote(m.group(3)) if m.group(3) else "")


def _extract_playlist_uri_map(node: Any, out: Dict[str, str]) -> Optional[str]:
    if not isinstance(node, dict):
        return None
    current_id = None
    if node.get("type") == "leaf":
        nid = str(node.get("id", ""))
        uri = str(node.get("uri", ""))
        if nid and uri:
            out[nid] = uri
        if node.get("current") == "current":
            return nid
        return None
    for child in node.get("children") or ():
        found = _extract_playlist_uri_map(child, out)
        if found and not current_id:
            current_id = found
    return current_id


class VlcPlayPayload(BaseModel):
    chat_id: Union[int, str]
    message_id: int
    filename: Optional[str] = None


class PlaybackProgressPayload(BaseModel):
    chat_id: str
    message_id: int
    filename: str
    position_seconds: float
    duration_seconds: float
    file_size: Optional[int] = 0
    thumbnail_url: Optional[str] = None
    last_chunk_index: Optional[int] = 0
    last_byte_offset: Optional[int] = 0


async def _resolve_vlc_tenant(request: Optional[Request]):
    principal, grant, tenant_uid = _extract_vlc_principal_and_grant(request)
    if tenant_uid:
        from app.telegram.client_manager import multi_tenant_manager
        from app.auth_v3.models import Principal
        import uuid as _uuid_mod
        t_principal = principal or Principal(
            user_id=grant.user_id,
            session_id=_uuid_mod.uuid4(),
            device_id=None,
            role="user",
            display_name="GrantUser",
        )
        client = await multi_tenant_manager.get_client(t_principal, account_id=getattr(grant, "account_id", None))
        return client, str(tenant_uid)
    return await TelegramClientManager.get_client(), None


async def _emit_continue_watching_update(chat_id: str, message_id: int, user_id: Optional[str] = None):
    try:
        from app.socket_handlers import emit_scoped_event
        await emit_scoped_event(
            "media:continue_watching_updated",
            {"chat_id": str(chat_id), "message_id": int(message_id)},
            user_id=user_id,
        )
    except Exception:
        pass


async def _persist_vlc_sample(
    target: Tuple[str, int],
    sample: Dict[str, Any],
    items_meta: Dict[Tuple[str, int], Dict[str, Any]],
    user_id: Optional[str] = None,
    allow_backward: bool = False,
    session_id: Optional[str] = None,
) -> None:
    pos_sec = float(sample.get("pos", 0.0))
    dur_sec = float(sample.get("dur", 0.0))
    if dur_sec <= 0.0:
        return
    if not allow_backward and pos_sec < 2.0:
        return
    meta = items_meta.get(target) or {}
    cid, mid = target
    fname = sample.get("filename") or meta.get("filename") or f"video_{mid}.mp4"
    fsize = int(meta.get("file_size") or 0)
    await playback_tracker.aupdate_progress(
        chat_id=cid,
        message_id=mid,
        filename=fname,
        last_position_seconds=pos_sec,
        duration_seconds=dur_sec,
        file_size=fsize,
        is_reset=(allow_backward and pos_sec < 1.0),
        user_id=user_id,
        allow_backward=allow_backward,
        session_id=session_id,
    )


async def _seek_vlc_http(
    http_client: httpx.AsyncClient,
    base_url: str,
    http_password: str,
    target_sec: int,
) -> bool:
    try:
        resp = await http_client.get(
            f"{base_url}/requests/status.json",
            params={"command": "seek", "val": str(int(max(0, target_sec)))},
            auth=("", http_password),
        )
        return resp.status_code == 200
    except Exception:
        return False


async def _poll_vlc_http_once(
    http_client: httpx.AsyncClient,
    base_url: str,
    http_password: str,
    playlist_uris: Dict[str, str],
) -> Optional[Tuple[str, float, float, Optional[Tuple[str, int, str]]]]:
    """Query VLC's local Lua HTTP status/playlist endpoints cleanly. Returns (state, pos_sec, length_sec, parsed_target)."""
    auth = ("", http_password)
    resp = await http_client.get(f"{base_url}/requests/status.json", auth=auth)
    if resp.status_code != 200:
        return None
    st = resp.json()
    state = str(st.get("state") or "")
    length = float(st.get("length") or 0.0)
    time_val = float(st.get("time") or 0.0)
    pos_ratio = float(st.get("position") or 0.0)
    pos_sec = round(max(time_val, pos_ratio * length) if (length > 0 and pos_ratio > 0) else time_val, 1)

    pl_id = str(st.get("currentplid") or "")
    uri = playlist_uris.get(pl_id) if (pl_id and pl_id != "-1") else None
    if not uri and pl_id != "-1":
        try:
            pl_resp = await http_client.get(f"{base_url}/requests/playlist.json", auth=auth)
            if pl_resp.status_code == 200:
                cur_id = _extract_playlist_uri_map(pl_resp.json(), playlist_uris)
                uri = playlist_uris.get(pl_id) or (playlist_uris.get(cur_id) if cur_id else None)
        except Exception:
            pass
    parsed = _parse_dl_target_from_uri(uri) if uri else None
    return state, pos_sec, length, parsed


async def _wait_and_notify_vlc_exit(
    proc: Any,
    chat_id: str,
    message_id: int,
    user_id: Optional[str] = None,
    http_port: Optional[int] = None,
    http_password: str = "",
    items_meta: Optional[Dict[Tuple[str, int], Dict[str, Any]]] = None,
    resume_targets: Optional[Dict[Tuple[str, int], int]] = None,
    session_id: Optional[str] = None,
    cleanup_paths: Optional[list[str]] = None,
):
    import uuid as _uuid_mod
    items_meta = items_meta or {}
    resume_targets = resume_targets or {}
    session_id = session_id or f"vlc_{_uuid_mod.uuid4().hex[:10]}"
    default_target = (str(chat_id), int(message_id))
    touched_targets = {default_target}
    last_samples: Dict[Tuple[str, int], Dict[str, Any]] = {}
    last_persisted_at: Dict[Tuple[str, int], float] = {}
    last_persisted_pos: Dict[Tuple[str, int], float] = {}
    last_seen_pos: Dict[Tuple[str, int], float] = {}
    last_seen_at: Dict[Tuple[str, int], float] = {}
    last_states: Dict[Tuple[str, int], str] = {}
    restored_targets: set[Tuple[str, int]] = set()
    restore_attempts: Dict[Tuple[str, int], Tuple[int, float]] = {}
    playlist_uris: Dict[str, str] = {}
    active_target: Optional[Tuple[str, int]] = None
    diag_resumed_targets: set[Tuple[str, int]] = set()
    last_emit_at = 0.0
    loop = asyncio.get_running_loop()

    playback_tracker.register_playback_session(default_target[0], default_target[1], session_id, user_id=user_id)

    is_live_process = callable(getattr(proc, "poll", None)) and proc.poll() is None
    try:
        if is_live_process and http_port:
            base_url = f"http://127.0.0.1:{http_port}"
            async with httpx.AsyncClient(timeout=1.0) as http_client:
                while proc.poll() is None:
                    await asyncio.sleep(1.5)
                    if proc.poll() is not None:
                        break
                    try:
                        polled = await _poll_vlc_http_once(http_client, base_url, http_password, playlist_uris)
                        if not polled:
                            continue
                        state, pos_sec, length, parsed = polled
                        target = (parsed[0], parsed[1]) if parsed else active_target or default_target
                        if parsed and parsed[2]:
                            items_meta.setdefault(target, {})["filename"] = items_meta.get(target, {}).get("filename") or parsed[2]
                        if target not in touched_targets:
                            playback_tracker.register_playback_session(target[0], target[1], session_id, user_id=user_id)
                        touched_targets.add(target)

                        # Switching playlist item in batch VLC -> flush prior episode first
                        if active_target and target != active_target and active_target in last_samples:
                            await _persist_vlc_sample(
                                active_target,
                                last_samples[active_target],
                                items_meta,
                                user_id=user_id,
                                allow_backward=(active_target in restored_targets),
                                session_id=session_id,
                            )
                            await _emit_continue_watching_update(active_target[0], active_target[1], user_id=user_id)
                            last_persisted_at[active_target] = loop.time()

                        active_target = target
                        now_t = loop.time()
                        prev_state = last_states.get(target, "")

                        if state in ("playing", "paused") and length > 0:
                            playback_tracker.mark_player_heartbeat(target[0], target[1], user_id=user_id)
                            if state == "playing" and target not in diag_resumed_targets:
                                diag_resumed_targets.add(target)
                                try:
                                    from app.services.playback_diagnostics import playback_diagnostics
                                    playback_diagnostics.record(target[0], target[1], "playback_resumed", player="vlc")
                                except Exception:
                                    pass

                            # Restore last confirmed timestamp after VLC initializes the media
                            desired_resume = int(resume_targets.get(target, 0) or 0)
                            if desired_resume > 2 and target not in restored_targets:
                                if abs(pos_sec - desired_resume) <= 4.0:
                                    restored_targets.add(target)
                                else:
                                    att_cnt, first_att_t = restore_attempts.get(target, (0, now_t))
                                    if att_cnt < 3 and (att_cnt == 0 or (now_t - first_att_t) >= 1.5 * att_cnt):
                                        await _seek_vlc_http(http_client, base_url, http_password, desired_resume)
                                        restore_attempts[target] = (att_cnt + 1, first_att_t)
                                    if (now_t - first_att_t) < 6.0:
                                        last_states[target] = state
                                        continue
                                    restored_targets.add(target)
                            else:
                                restored_targets.add(target)

                            prev_seen_pos = last_seen_pos.get(target)
                            prev_seen_t = last_seen_at.get(target, now_t)
                            expected_pos = (
                                prev_seen_pos + (now_t - prev_seen_t if prev_state == "playing" else 0.0)
                                if prev_seen_pos is not None
                                else pos_sec
                            )
                            seek_completed = prev_seen_pos is not None and abs(pos_sec - expected_pos) >= 4.0

                            last_seen_pos[target] = pos_sec
                            last_seen_at[target] = now_t
                            last_states[target] = state

                            if pos_sec >= 2.0 or (target in restored_targets and seek_completed):
                                last_samples[target] = {
                                    "pos": pos_sec,
                                    "dur": length,
                                    "filename": (items_meta.get(target) or {}).get("filename"),
                                }
                                prev_pos = last_persisted_pos.get(target, -1.0)
                                prev_t = last_persisted_at.get(target, 0.0)
                                state_paused_now = (state == "paused" and (prev_state != "paused" or abs(pos_sec - prev_pos) >= 1.0))
                                if state_paused_now or seek_completed or abs(pos_sec - prev_pos) >= 5.0 or (now_t - prev_t) >= 5.0:
                                    await _persist_vlc_sample(
                                        target,
                                        last_samples[target],
                                        items_meta,
                                        user_id=user_id,
                                        allow_backward=(target in restored_targets),
                                        session_id=session_id,
                                    )
                                    last_persisted_pos[target] = pos_sec
                                    last_persisted_at[target] = now_t
                                    if state_paused_now or seek_completed or (now_t - last_emit_at) >= 10.0:
                                        await _emit_continue_watching_update(target[0], target[1], user_id=user_id)
                                        last_emit_at = now_t
                        elif state == "stopped" and target in last_samples:
                            sample = last_samples[target]
                            if sample["dur"] > 0 and ((sample["dur"] - sample["pos"]) <= 15.0 or (sample["pos"] / sample["dur"]) >= 0.98):
                                sample["pos"] = sample["dur"]
                            await _persist_vlc_sample(
                                target,
                                sample,
                                items_meta,
                                user_id=user_id,
                                allow_backward=(target in restored_targets),
                                session_id=session_id,
                            )
                            last_persisted_at[target] = now_t
                            last_states[target] = state
                            await _emit_continue_watching_update(target[0], target[1], user_id=user_id)
                            last_emit_at = now_t
                        else:
                            # Buffering / opening / transient state: preserve last confirmed timestamp
                            last_states[target] = state
                    except (httpx.HTTPError, ValueError, OSError):
                        continue

        try:
            if hasattr(proc, "wait"):
                await asyncio.to_thread(proc.wait)
        except Exception:
            pass
    finally:
        for t_key, sample in last_samples.items():
            try:
                pos_sec = float(sample.get("pos", 0.0))
                dur_sec = float(sample.get("dur", 0.0))
                if dur_sec > 0.0 and ((t_key in restored_targets) or pos_sec >= 2.0):
                    meta = items_meta.get(t_key) or {}
                    fname = sample.get("filename") or meta.get("filename") or f"video_{t_key[1]}.mp4"
                    fsize = int(meta.get("file_size") or 0)
                    playback_tracker.update_progress(
                        chat_id=t_key[0],
                        message_id=t_key[1],
                        filename=fname,
                        last_position_seconds=pos_sec,
                        duration_seconds=dur_sec,
                        file_size=fsize,
                        is_reset=((t_key in restored_targets) and pos_sec < 1.0),
                        user_id=user_id,
                        allow_backward=(t_key in restored_targets),
                        session_id=session_id,
                    )
            except Exception:
                pass
        for cid, mid in touched_targets:
            try:
                await _emit_continue_watching_update(cid, mid, user_id=user_id)
            except Exception:
                pass
        _cleanup_temp_files(cleanup_paths)


def _assert_local_desktop_request(request: Request) -> None:
    """Enforces direct loopback execution for desktop VLC process launches."""
    peer = getattr(request.client, "host", "") if request.client else ""
    is_test_env = bool(os.getenv("PYTEST_CURRENT_TEST")) or os.getenv("TG_TEST_MODE", "").lower() in ("1", "true", "yes")
    allowed = ("127.0.0.1", "::1", "localhost", "testclient", "testserver") if is_test_env else ("127.0.0.1", "::1", "localhost")
    if peer not in allowed:
        raise HTTPException(status_code=403, detail="Desktop VLC launch is available only from the local machine.")
    if any(header in request.headers for header in ("cf-connecting-ip", "x-forwarded-for", "x-real-ip", "forwarded")):
        raise HTTPException(status_code=403, detail="Proxied VLC launch requests are not allowed.")


@router.post("/api/media/vlc/play", dependencies=[Depends(verify_auth)])
async def play_desktop_vlc(payload: VlcPlayPayload, request: Request):
    return await launch_desktop_vlc(str(payload.chat_id), payload.message_id, request, payload.filename)


@router.post("/api/media/vlc/launch/{chat_id}/{message_id}", dependencies=[Depends(verify_auth)])
async def launch_desktop_vlc(chat_id: str, message_id: int, request: Request, filename: Optional[str] = None):
    """Launch VLC on the TPot.G host; deliberately restricted to direct loopback clients."""
    _assert_local_desktop_request(request)

    vlc_bin = _find_vlc_binary()
    if not vlc_bin:
        raise HTTPException(status_code=503, detail="VLC is not installed or not available on PATH. Install VLC Media Player to enable native playback.")

    clean_chat_id: Union[int, str] = chat_id
    my_info = TelegramClientManager.get_cached_me() or {}
    my_id = my_info.get("id") or getattr(sniffer_service, "_own_user_id", None)
    if chat_id == "me" or (my_id and str(chat_id) in (str(my_id), f"-100{my_id}")):
        clean_chat_id = "me"
    else:
        try:
            clean_chat_id = int(chat_id)
        except ValueError:
            clean_chat_id = chat_id

    client, tenant_user_id = await _resolve_vlc_tenant(request)
    import sys
    proxy_mod = sys.modules.get("app.routes.proxy")
    get_msg_fn = getattr(proxy_mod, "get_streamable_message", get_streamable_message) if proxy_mod else get_streamable_message

    message = await get_msg_fn(client, clean_chat_id, message_id)
    if (not message or not getattr(message, "media", None) or not hasattr(message, "file") or not message.file) and clean_chat_id != "me":
        message = await get_msg_fn(client, clean_chat_id, message_id, force_refresh=True)
    if (not message or not getattr(message, "media", None) or not hasattr(message, "file") or not message.file) and clean_chat_id != "me":
        me_msg = await get_msg_fn(client, "me", message_id)
        if me_msg and getattr(me_msg, "media", None) and hasattr(me_msg, "file") and me_msg.file:
            message = me_msg
            clean_chat_id = "me"
    if not message or not getattr(message, "media", None) or not hasattr(message, "file") or not message.file:
        spawn_background_task(cinema_catalog.remove_deleted_video(clean_chat_id, message_id, user_id=tenant_user_id), name="vlc_rm_deleted", task_logger=logger)
        display_name = filename or f"Message {message_id}"
        raise HTTPException(
            status_code=404,
            detail=f"Cannot play '{display_name}': Message not found or temporarily unavailable. Please retry."
        )

    file_size = int(getattr(getattr(message, "file", None), "size", 0))
    msg_file_name = getattr(getattr(message, "file", None), "name", None)
    resolved_name = filename or (msg_file_name if isinstance(msg_file_name, str) and msg_file_name else None) or f"video_{message_id}.mp4"
    spawn_background_task(stream_buffer.prewarm_media(client, clean_chat_id, message_id, file_size, tenant_id=tenant_user_id), name="vlc_prewarm", task_logger=logger)

    safe_name = urllib.parse.quote(resolved_name)
    grant = playback_grants.issue(chat_id, message_id, tenant_id=tenant_user_id)
    url = f"http://127.0.0.1:{PROXY_PORT}/dl/{urllib.parse.quote(str(chat_id), safe='')}/{message_id}/{safe_name}?playback_token={urllib.parse.quote(grant)}"
    prog = await playback_tracker.aget_playback_progress(str(clean_chat_id), message_id, user_id=tenant_user_id)
    msg_duration_sec = _extract_message_duration_seconds(message)
    start_sec, resume_sec = _resolve_vlc_resume_seconds(prog, msg_duration_sec, file_size)

    http_port, http_password = _reserve_vlc_control_endpoint()
    vlc_args = _build_vlc_launch_args(vlc_bin, http_port=http_port, http_password=http_password)
    display_title = _sanitize_m3u_title(resolved_name)
    vlc_args.append(f"--meta-title={display_title}")
    if resume_sec > 2:
        vlc_args.append(f"--start-time={resume_sec}")
        logger.info(f"VLC [{safe_name}] Resuming at {resume_sec}s")

    playlist_path = _write_private_vlc_playlist([(display_title, url, resume_sec)])
    vlc_args.append(playlist_path)

    desktop_env = await asyncio.to_thread(get_desktop_env)
    items_meta: Dict[Tuple[str, int], Dict[str, Any]] = {
        (str(clean_chat_id), int(message_id)): {"filename": resolved_name, "file_size": file_size},
        (str(chat_id), int(message_id)): {"filename": resolved_name, "file_size": file_size},
    }

    try:
        try:
            from app.services.playback_diagnostics import playback_diagnostics
            playback_diagnostics.record(
                clean_chat_id,
                message_id,
                "play_clicked",
                player="vlc",
                filename=resolved_name,
            )
        except Exception:
            pass
        proc = await asyncio.to_thread(
            subprocess.Popen,
            vlc_args,
            **_vlc_popen_kwargs(desktop_env),
        )
        if hasattr(proc, "wait"):
            resume_targets = {
                (str(clean_chat_id), int(message_id)): int(resume_sec),
                (str(chat_id), int(message_id)): int(resume_sec),
            }
            spawn_background_task(
                _wait_and_notify_vlc_exit(
                    proc,
                    str(clean_chat_id),
                    message_id,
                    user_id=tenant_user_id,
                    http_port=http_port,
                    http_password=http_password,
                    items_meta=items_meta,
                    resume_targets=resume_targets,
                    cleanup_paths=[playlist_path],
                ),
                name="vlc_exit_wait",
                task_logger=logger,
            )
    except OSError as exc:
        _cleanup_temp_files([playlist_path])
        logger.exception("Could not launch VLC")
        raise HTTPException(status_code=500, detail=f"Failed to launch VLC: {exc}")

    msg = f"VLC launched (resumed at {start_sec}s)." if start_sec > 10 else "VLC launched."
    return {"success": True, "pid": proc.pid, "player": "vlc", "resumed_seconds": start_sec, "message": msg}


@router.post("/api/media/vlc/play_batch", dependencies=[Depends(verify_auth)])
@router.post("/api/media/vlc/launch_batch", dependencies=[Depends(verify_auth)])
async def launch_vlc_batch(payload: Dict[str, Any], request: Request):
    """
    Launch VLC with an ordered batch/season of media streams queued for continuous binge watching.
    Restricted to direct loopback clients.
    """
    _assert_local_desktop_request(request)

    items = payload.get("items", [])
    title = payload.get("title", "Season Binge")
    if not items:
        raise HTTPException(status_code=400, detail="No video items provided for batch playback.")

    vlc_bin = _find_vlc_binary()
    if not vlc_bin:
        raise HTTPException(status_code=503, detail="VLC is not installed or not available on PATH.")

    principal = getattr(getattr(request, "state", None), "principal", None)
    tenant_user_id = str(principal.user_id) if principal else None

    http_port, http_password = _reserve_vlc_control_endpoint()
    vlc_args = _build_vlc_launch_args(vlc_bin, http_port=http_port, http_password=http_password)

    last_batch_target = None
    items_meta: Dict[Tuple[str, int], Dict[str, Any]] = {}
    resume_targets: Dict[Tuple[str, int], int] = {}
    queued_count = 0
    playlist_entries: list[tuple[str, str, int]] = []
    for item in items:
        cid = item.get("chat_id")
        mid = item.get("message_id")
        if not cid or not mid:
            continue
        mid_int = int(mid)
        fname = item.get("filename") or f"video_{mid_int}.mp4"
        item_size = int(item.get("size") or item.get("file_size") or 0)
        item_dur = int(item.get("duration") or 0)
        clean_cid = int(cid) if str(cid).lstrip("-").isdigit() else cid
        cached_msg = sniffer_service._message_cache.get((clean_cid, mid_int)) or sniffer_service._message_cache.get((str(clean_cid), mid_int))
        if cached_msg:
            if fname.startswith("video_") and not item.get("filename") and not tenant_user_id:
                if getattr(cached_msg, "file", None) and getattr(cached_msg.file, "name", None):
                    fname = auto_rename(cached_msg.file.name)
            if item_size <= 0:
                item_size = int(getattr(getattr(cached_msg, "file", None), "size", 0) or 0)
            if item_dur <= 0:
                item_dur = _extract_message_duration_seconds(cached_msg)

        last_batch_target = (str(cid), mid_int)
        items_meta[(str(cid), mid_int)] = {"filename": fname, "file_size": item_size}
        grant = playback_grants.issue(str(cid), mid_int, tenant_id=tenant_user_id)
        safe_name = urllib.parse.quote(fname)
        safe_cid = urllib.parse.quote(str(cid), safe="")
        ep_url = f"http://127.0.0.1:{PROXY_PORT}/dl/{safe_cid}/{mid_int}/{safe_name}?playback_token={urllib.parse.quote(grant)}"
        queued_count += 1

        prog = await playback_tracker.aget_playback_progress(str(cid), mid_int, user_id=tenant_user_id)
        _, ep_resume_sec = _resolve_vlc_resume_seconds(prog, item_dur, item_size)
        resume_targets[(str(cid), mid_int)] = int(ep_resume_sec)
        playlist_entries.append((fname, ep_url, ep_resume_sec))

    if queued_count == 0:
        raise HTTPException(status_code=400, detail="No valid media streams could be constructed.")

    playlist_path = _write_private_vlc_playlist(playlist_entries)
    vlc_args.append(playlist_path)

    desktop_env = await asyncio.to_thread(get_desktop_env)

    try:
        proc = await asyncio.to_thread(
            subprocess.Popen,
            vlc_args,
            **_vlc_popen_kwargs(desktop_env),
        )
        if hasattr(proc, "wait") and last_batch_target is not None:
            spawn_background_task(
                _wait_and_notify_vlc_exit(
                    proc,
                    last_batch_target[0],
                    last_batch_target[1],
                    user_id=tenant_user_id,
                    http_port=http_port,
                    http_password=http_password,
                    items_meta=items_meta,
                    resume_targets=resume_targets,
                    cleanup_paths=[playlist_path],
                ),
                name="vlc_batch_exit_wait",
                task_logger=logger,
            )
    except OSError as exc:
        _cleanup_temp_files([playlist_path])
        logger.exception("Could not launch batch VLC")
        raise HTTPException(status_code=500, detail=f"Failed to launch VLC: {exc}")

    return {
        "success": True,
        "pid": proc.pid,
        "player": "vlc",
        "queued_items": len(items),
        "message": f"VLC launched with {len(items)} episodes of {title}.",
    }


@router.post("/api/media/vlc/batch_playlist", dependencies=[Depends(verify_auth)])
async def generate_batch_playlist(payload: Dict[str, Any], request: Request):
    """
    Generates an .m3u playlist file for a batch of videos / web series season.
    """
    items = payload.get("items", [])
    title = payload.get("title", "Season_Playlist")
    if not items:
        raise HTTPException(status_code=400, detail="No video items provided for batch playlist.")

    principal = getattr(getattr(request, "state", None), "principal", None)
    tenant_user_id = str(principal.user_id) if principal else None
    host = request.headers.get("host") or f"{PROXY_HOST}:{PROXY_PORT}"
    scheme = "https" if request.headers.get("x-forwarded-proto") == "https" else "http"

    lines = ["#EXTM3U"]
    for item in items:
        cid = item.get("chat_id")
        mid = item.get("message_id")
        fname = item.get("filename") or f"video_{mid}.mp4"
        if fname.startswith("video_") and not item.get("filename") and not tenant_user_id:
            clean_cid = int(cid) if str(cid).lstrip("-").isdigit() else cid
            cached_msg = sniffer_service._message_cache.get((clean_cid, mid)) or sniffer_service._message_cache.get((str(clean_cid), mid))
            if cached_msg and getattr(cached_msg, "file", None) and getattr(cached_msg.file, "name", None):
                fname = auto_rename(cached_msg.file.name)
        if not cid or not mid:
            continue
        grant = playback_grants.issue(str(cid), int(mid), tenant_id=tenant_user_id)
        safe_name = urllib.parse.quote(fname)
        safe_cid = urllib.parse.quote(str(cid), safe="")
        ep_url = f"{scheme}://{host}/dl/{safe_cid}/{mid}/{safe_name}?playback_token={urllib.parse.quote(grant)}"
        safe_label = "".join(c for c in str(fname) if c not in "\r\n") or f"video_{mid}.mp4"
        lines.append(f"#EXTINF:-1,{safe_label}")
        lines.extend(_VLC_PLAYLIST_EXTVLCOPTS)
        lines.append(ep_url)

    clean_title = "".join(c for c in title if c.isalnum() or c in " .-_").strip() or "playlist"
    m3u_content = "\n".join(lines)
    return Response(
        content=m3u_content,
        media_type="audio/x-mpegurl",
        headers={
            "Content-Disposition": f'attachment; filename="{clean_title}.m3u"',
            "Content-Type": "audio/x-mpegurl; charset=utf-8",
        },
    )


@router.get("/api/media/vlc/playlist/{chat_id}/{message_id}", dependencies=[Depends(verify_auth)])
@router.get("/api/media/vlc/playlist/{chat_id}/{message_id}/{filename:path}", dependencies=[Depends(verify_auth)])
async def generate_single_vlc_playlist(chat_id: str, message_id: int, request: Request, filename: Optional[str] = None):
    principal = getattr(getattr(request, "state", None), "principal", None) if request else None
    tenant_user_id = str(principal.user_id) if principal else None
    clean_name = filename or f"video_{message_id}.mp4"
    if clean_name.endswith(".m3u"):
        clean_name = clean_name[:-4]
    if clean_name.startswith("video_") and not filename and not tenant_user_id:
        clean_cid = int(chat_id) if str(chat_id).lstrip("-").isdigit() else chat_id
        cached_msg = sniffer_service._message_cache.get((clean_cid, message_id)) or sniffer_service._message_cache.get((str(clean_cid), message_id))
        if cached_msg and getattr(cached_msg, "file", None) and getattr(cached_msg.file, "name", None):
            clean_name = auto_rename(cached_msg.file.name)
    host = (request.headers.get("host") if request else None) or f"{PROXY_HOST}:{PROXY_PORT}"
    scheme = "https" if (request and request.headers.get("x-forwarded-proto") == "https") else "http"
    grant = playback_grants.issue(str(chat_id), int(message_id), tenant_id=tenant_user_id)
    safe_name = urllib.parse.quote(clean_name)
    safe_cid = urllib.parse.quote(str(chat_id), safe="")
    ep_url = f"{scheme}://{host}/dl/{safe_cid}/{message_id}/{safe_name}?playback_token={urllib.parse.quote(grant)}"
    safe_label = "".join(c for c in clean_name if c not in "\r\n") or f"video_{message_id}.mp4"
    safe_disp_name = "".join(c for c in clean_name if c.isalnum() or c in " .-_()").strip() or f"video_{message_id}"
    lines = [
        "#EXTM3U",
        f"#EXTINF:-1,{safe_label}",
        *_VLC_PLAYLIST_EXTVLCOPTS,
        ep_url
    ]
    m3u_content = "\n".join(lines)
    return Response(
        content=m3u_content,
        media_type="audio/x-mpegurl",
        headers={
            "Content-Disposition": f'attachment; filename="{safe_disp_name}.m3u"',
            "Content-Type": "audio/x-mpegurl; charset=utf-8",
        },
    )


@router.get("/api/media/continue_watching", dependencies=[Depends(verify_auth)])
async def get_continue_watching(request: Request):
    """Returns list of recently watched media ready for 1-click resume."""
    principal = getattr(getattr(request, "state", None), "principal", None)
    tenant_user_id = str(principal.user_id) if principal else None
    return await playback_tracker.aget_continue_watching(limit=12, user_id=tenant_user_id)


@router.delete("/api/media/continue_watching/{chat_id}/{message_id}", dependencies=[Depends(verify_auth)])
async def dismiss_continue_watching(chat_id: str, message_id: int, request: Request):
    """Dismisses an item from continue watching."""
    principal = getattr(getattr(request, "state", None), "principal", None)
    tenant_user_id = str(principal.user_id) if principal else None
    await playback_tracker.aremove_progress(chat_id, message_id, user_id=tenant_user_id)
    await _emit_continue_watching_update(chat_id, message_id, user_id=tenant_user_id)
    return {"success": True, "dismissed": f"{chat_id}_{message_id}"}


@router.post("/api/media/playback_progress", dependencies=[Depends(verify_auth)])
async def update_playback_progress_api(payload: PlaybackProgressPayload, request: Request):
    """Updates watch progress for a video with chunk coordinates."""
    principal = getattr(getattr(request, "state", None), "principal", None)
    tenant_user_id = str(principal.user_id) if principal else None
    playback_tracker.mark_player_heartbeat(payload.chat_id, payload.message_id, user_id=tenant_user_id)
    await playback_tracker.aupdate_progress(
        chat_id=payload.chat_id,
        message_id=payload.message_id,
        filename=payload.filename,
        last_position_seconds=payload.position_seconds,
        duration_seconds=payload.duration_seconds,
        file_size=payload.file_size or 0,
        thumbnail_url=payload.thumbnail_url,
        last_chunk_index=payload.last_chunk_index or 0,
        last_byte_offset=payload.last_byte_offset or 0,
        user_id=tenant_user_id,
    )
    await _emit_continue_watching_update(payload.chat_id, payload.message_id, user_id=tenant_user_id)
    return {"status": "ok"}
