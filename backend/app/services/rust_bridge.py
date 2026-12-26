import os
import math
import time
import base64
import logging
import asyncio
import subprocess
import secrets
from typing import Optional, Union, Dict, Any
from pathlib import Path
import httpx

from app.config import (
    ROOT_DIR,
    DATA_DIR,
    API_ID,
    SESSION_STRING,
    SESSION_STRING_2,
    RUST_MULTI_TENANT_ENABLED,
)

logger = logging.getLogger("rust_bridge")


class RustFloodWaitError(Exception):
    """Raised when rust_core returns HTTP 429 / FLOOD_WAIT so callers do not bypass cooldown via fallback."""
    def __init__(self, seconds: int, account_idx: Optional[int] = None):
        self.seconds = max(1, int(seconds))
        self.account_idx = account_idx
        super().__init__(f"FLOOD_WAIT_{self.seconds}")


class RustStreamCancelledError(Exception):
    """Raised when rust_core returns HTTP 409 Conflict (superseded by a newer seek generation)."""
    def __init__(self, detail: str = "Stream request superseded"):
        self.detail = detail
        super().__init__(detail)


def _default_rust_core_url() -> str:
    port = os.getenv("TG_RUST_CORE_PORT", "8099").strip() or "8099"
    return f"http://127.0.0.1:{port}"

def _get_or_create_auth_token() -> str:
    env_token = os.getenv("TG_RUST_CORE_AUTH_TOKEN", "").strip()
    if env_token:
        return env_token
    from app.config import DATA_DIR
    token_file = DATA_DIR / ".rust_core_token"
    try:
        content = token_file.read_text().strip()
        if content:
            os.environ["TG_RUST_CORE_AUTH_TOKEN"] = content
            return content
    except FileNotFoundError:
        pass
    except Exception as read_err:
        # fail loud if token file exists but isn't readable instead of silently rotating and breaking sidecar auth
        logger.warning(f"Failed to read {token_file}: {read_err}; refusing to silently rotate token")
        raise RuntimeError(f"Unable to read Rust core auth token at {token_file}: {read_err}") from read_err
    new_token = secrets.token_hex(32)
    try:
        token_file.parent.mkdir(parents=True, exist_ok=True)
        token_file.write_text(new_token)
        os.chmod(token_file, 0o600)
    except Exception as write_err:
        logger.warning(f"Failed to persist Rust core auth token to {token_file}: {write_err}")
    os.environ["TG_RUST_CORE_AUTH_TOKEN"] = new_token
    return new_token

_RUST_CORE_AUTH_TOKEN = _get_or_create_auth_token()

class RustBridge:
    def __init__(self, base_url: Optional[str] = None):
        resolved_url = base_url if base_url is not None else _default_rust_core_url()
        self.base_url = resolved_url.rstrip("/")
        self._process: Optional[subprocess.Popen] = None
        self._client: Optional[httpx.AsyncClient] = None
        self._lock = asyncio.Lock()
        self._binary_path: Optional[Path] = None
        self._consecutive_failures: int = 0
        self._circuit_broken_until: float = 0.0
        self._token_mismatch: bool = False
        self._account_circuits: Dict[tuple, float] = {}
        self._account_failures: Dict[tuple, int] = {}
        self._dc_circuits: Dict[tuple, float] = {}
        self._dc_failures: Dict[tuple, int] = {}
        self._authed_dcs: set[tuple[str, int, int]] = set()
        self._dc_auth_tasks: Dict[tuple[str, int, int], asyncio.Task] = {}
        self._log_file = None
        self._register_task: Optional[asyncio.Task] = None
        self.chunks_requested: int = 0
        self.chunks_completed: int = 0
        self.chunks_cancelled: int = 0
        self.chunks_timed_out: int = 0
        self.chunks_failed: int = 0
        self.bytes_delivered: int = 0
        self.python_fallback_chunks: int = 0
        self.last_latency_ms: float = 0.0
        self.total_latency_ms: float = 0.0

    @property
    def chunks_served(self) -> int:
        return self.chunks_completed

    @chunks_served.setter
    def chunks_served(self, val: int):
        self.chunks_completed = val

    def get_telemetry(self) -> Dict[str, Any]:
        avg_lat = (self.total_latency_ms / self.chunks_completed) if self.chunks_completed > 0 else 0.0
        return {
            "chunks_requested": self.chunks_requested,
            "chunks_completed": self.chunks_completed,
            "chunks_served": self.chunks_completed,
            "chunks_cancelled": self.chunks_cancelled,
            "chunks_timed_out": self.chunks_timed_out,
            "chunks_failed": self.chunks_failed,
            "bytes_delivered": self.bytes_delivered,
            "bytes_delivered_mb": round(self.bytes_delivered / (1024 * 1024), 2),
            "python_fallback_chunks": self.python_fallback_chunks,
            "avg_latency_ms": round(avg_lat, 1),
            "last_latency_ms": round(self.last_latency_ms, 1),
        }

    def get_telemetry_snapshot(self) -> Dict[str, Any]:
        """Returns a raw cumulative snapshot suitable for computing per-stream deltas via get_telemetry_delta()."""
        snap = self.get_telemetry()
        snap["total_latency_ms"] = self.total_latency_ms
        return snap

    def get_telemetry_delta(self, baseline: Dict[str, Any]) -> Dict[str, Any]:
        """Computes per-stream telemetry counters relative to a snapshot captured at stream start."""
        def _diff(key: str) -> int:
            return max(0, int(getattr(self, key, 0)) - int(baseline.get(key, 0)))

        d_req = _diff("chunks_requested")
        d_comp = _diff("chunks_completed")
        d_cancel = _diff("chunks_cancelled")
        d_timeout = _diff("chunks_timed_out")
        d_fail = _diff("chunks_failed")
        d_bytes = _diff("bytes_delivered")
        d_py_fb = _diff("python_fallback_chunks")
        if "total_latency_ms" in baseline:
            d_total_lat = max(0.0, self.total_latency_ms - float(baseline.get("total_latency_ms", 0.0)))
            avg_lat = (d_total_lat / d_comp) if d_comp > 0 else 0.0
        else:
            avg_lat = (self.total_latency_ms / self.chunks_completed) if self.chunks_completed > 0 else 0.0
        return {
            "chunks_requested": d_req,
            "chunks_completed": d_comp,
            "chunks_served": d_comp,
            "chunks_cancelled": d_cancel,
            "chunks_timed_out": d_timeout,
            "chunks_failed": d_fail,
            "bytes_delivered": d_bytes,
            "bytes_delivered_mb": round(d_bytes / (1024 * 1024), 2),
            "python_fallback_chunks": d_py_fb,
            "avg_latency_ms": round(avg_lat, 1),
            "last_latency_ms": round(self.last_latency_ms, 1),
        }

    def trip_circuit(self, cooldown_seconds: float = 30.0):
        self._circuit_broken_until = max(self._circuit_broken_until, time.monotonic() + cooldown_seconds)

    def reset_circuit(self):
        self._circuit_broken_until = 0.0
        self._consecutive_failures = 0
        self._token_mismatch = False
        self._account_circuits.clear()
        self._account_failures.clear()
        self._dc_circuits.clear()
        self._dc_failures.clear()

    def invalidate_dc_auth(self, dc_id: Optional[int] = None) -> None:
        """Clears cached DC auth entries (for a single DC or all DCs) and cancels matching in-flight auth tasks."""
        if dc_id is None:
            self._authed_dcs.clear()
            for task in list(self._dc_auth_tasks.values()):
                if not task.done():
                    task.cancel()
            self._dc_auth_tasks.clear()
        else:
            target = int(dc_id)
            self._authed_dcs = {k for k in self._authed_dcs if k[2] != target}
            for k in list(self._dc_auth_tasks.keys()):
                if k[2] == target:
                    task = self._dc_auth_tasks.pop(k, None)
                    if task and not task.done():
                        task.cancel()

    def on_network_reconnected(self) -> None:
        """Clears stale circuit, DC auth, and cached health state after a carrier blip or reconnect."""
        self.reset_circuit()
        self.invalidate_dc_auth()
        self._cached_healthy = False
        self._last_health_time = 0.0

    def _account_key(self, tenant_id: Optional[str], account_idx: Optional[int]) -> tuple:
        t = str(tenant_id).strip() if tenant_id and str(tenant_id).strip() not in ("", "None") else "default"
        return (t, int(account_idx) if account_idx is not None else -1)

    def _dc_circuit_key(self, tenant_id: Optional[str], account_idx: Optional[int], dc_id: int) -> tuple:
        t, acc = self._account_key(tenant_id, account_idx)
        return (t, acc, int(dc_id))

    def _trip_account_circuit(self, tenant_id: Optional[str], account_idx: Optional[int], cooldown_seconds: float):
        key = self._account_key(tenant_id, account_idx)
        self._account_circuits[key] = max(self._account_circuits.get(key, 0.0), time.monotonic() + cooldown_seconds)

    def _trip_dc_circuit(self, tenant_id: Optional[str], account_idx: Optional[int], dc_id: int, cooldown_seconds: float):
        key = self._dc_circuit_key(tenant_id, account_idx, dc_id)
        self._dc_circuits[key] = max(self._dc_circuits.get(key, 0.0), time.monotonic() + cooldown_seconds)

    def _is_account_circuit_open(self, tenant_id: Optional[str], account_idx: Optional[int]) -> bool:
        now = time.monotonic()
        if now < getattr(self, "_circuit_broken_until", 0.0):
            return True
        if account_idx is not None:
            key = self._account_key(tenant_id, account_idx)
            if now < self._account_circuits.get(key, 0.0):
                return True
        return False

    def _is_dc_circuit_open(self, tenant_id: Optional[str], account_idx: Optional[int], dc_id: int) -> bool:
        if self._is_account_circuit_open(tenant_id, account_idx):
            return True
        key = self._dc_circuit_key(tenant_id, account_idx, dc_id)
        return time.monotonic() < self._dc_circuits.get(key, 0.0)

    def _schedule_session_registration(self):
        if self._register_task and not self._register_task.done():
            return
        try:
            self._register_task = asyncio.create_task(self.ensure_sessions_registered())
            self._register_task.add_done_callback(lambda t: t.exception() if not t.cancelled() else None)
        except RuntimeError:
            pass

    def _get_client(self) -> httpx.AsyncClient:
        try:
            current_loop = asyncio.get_running_loop()
        except RuntimeError:
            current_loop = None

        if self._client is not None and not getattr(self._client, "is_closed", False):
            if getattr(self, "_client_loop", None) is None:
                self._client_loop = current_loop
            if self._client_loop == current_loop:
                return self._client
            old_client = self._client
            old_loop = getattr(self, "_client_loop", None)
            if old_loop and not old_loop.is_closed():
                try:
                    def _close_old():
                        t = old_loop.create_task(old_client.aclose())
                        t.add_done_callback(lambda done: done.exception() if not done.cancelled() else None)
                    old_loop.call_soon_threadsafe(_close_old)
                except Exception:
                    pass

        headers = {"Authorization": f"Bearer {_RUST_CORE_AUTH_TOKEN}"}
        self._client = httpx.AsyncClient(
            base_url=self.base_url,
            headers=headers,
            timeout=httpx.Timeout(45.0, connect=5.0),
            limits=httpx.Limits(max_keepalive_connections=128, max_connections=256, keepalive_expiry=30.0)
        )
        self._client_loop = current_loop
        return self._client

    def find_binary(self) -> Optional[Path]:
        import shutil
        import sys
        exe_name = "tg-rust-core.exe" if sys.platform == "win32" else "tg-rust-core"
        candidates = []
        if getattr(sys, "frozen", False):
            meipass = Path(getattr(sys, "_MEIPASS", Path(sys.executable).resolve().parent))
            exe_dir = Path(sys.executable).resolve().parent
            candidates.extend([
                exe_dir / exe_name,
                exe_dir / "rust_core" / "target" / "release" / exe_name,
                meipass / exe_name,
                meipass / "rust_core" / "target" / "release" / exe_name,
            ])
        candidates.extend([
            ROOT_DIR / "rust_core" / "target" / "release" / exe_name,
            ROOT_DIR / "rust_core" / "target" / "debug" / exe_name,
            Path("/usr/local/bin") / exe_name,
        ])
        which_bin = shutil.which(exe_name)
        if which_bin:
            candidates.append(Path(which_bin))
        for c in candidates:
            if c.exists() and (sys.platform == "win32" or os.access(c, os.X_OK)):
                return c
        return None

    async def is_healthy(self) -> bool:
        now = time.monotonic()
        if getattr(self, "_token_mismatch", False):
            return False
        if now < getattr(self, "_circuit_broken_until", 0.0):
            return False
        ttl = 10.0 if getattr(self, "_cached_healthy", False) else 2.0
        if (now - getattr(self, "_last_health_time", 0.0)) < ttl:
            return getattr(self, "_cached_healthy", False)
        try:
            health_client = httpx.AsyncClient(
                base_url=self.base_url,
                headers={"Authorization": f"Bearer {_RUST_CORE_AUTH_TOKEN}"},
                timeout=httpx.Timeout(2.0, connect=1.0),
                limits=httpx.Limits(max_connections=4),
            )
            resp = await health_client.get("/health", timeout=2.0)
            await health_client.aclose()
            if resp.status_code == 200:
                data = resp.json()
                active = data.get("active_accounts", 0)
                ok = data.get("status") == "ok" and active > 0
                if data.get("status") == "ok" and active == 0:
                    self._schedule_session_registration()
                self._cached_healthy = ok
                self._last_health_time = now
                return ok
        except Exception as e:
            logger.warning(f"RustBridge is_healthy() exception: {type(e).__name__}: {e}")
            self._cached_healthy = False
            self._last_health_time = now
            return False
        self._cached_healthy = False
        self._last_health_time = now
        return False

    async def _verify_auth_token(self) -> bool:
        """Checks whether a reachable daemon accepts our TG_RUST_CORE_AUTH_TOKEN."""
        try:
            client = self._get_client()
            resp = await client.get("/api/status", timeout=2.0)
            if resp.status_code == 401:
                self._token_mismatch = True
                self._cached_healthy = False
                self.trip_circuit(60.0)
                logger.warning(
                    "Existing tg-rust-core daemon on %s rejected auth token (HTTP 401); disabling Rust bridge.",
                    self.base_url,
                )
                return False
            if resp.status_code == 200:
                self._token_mismatch = False
                return True
        except Exception:
            pass
        return True

    async def get_status(self) -> Dict[str, Any]:
        try:
            client = self._get_client()
            resp = await client.get("/health", timeout=2.0)
            if resp.status_code == 200:
                return resp.json()
        except Exception as e:
            return {"status": "error", "error": str(e), "engine": "fallback"}
        return {"status": "unreachable", "engine": "fallback"}

    async def start_daemon(self, binary_path: Optional[str] = None) -> bool:
        async with self._lock:
            try:
                probe = await self._get_client().get("/health", timeout=1.5)
                if probe.status_code == 200:
                    if not await self._verify_auth_token():
                        return False
                    await self.ensure_sessions_registered()
                    return True
            except Exception:
                pass

            if self._process is not None and self._process.poll() is None:
                logger.warning("tg-rust-core process %s is still running; refusing duplicate spawn", self._process.pid)
                return False

            path = Path(binary_path) if binary_path else self.find_binary()
            if not path or not path.exists():
                logger.warning(f"tg-rust-core binary not found at {path}")
                return False

            self._binary_path = path
            try:
                env = os.environ.copy()
                env["TG_RUST_CORE_AUTH_TOKEN"] = _RUST_CORE_AUTH_TOKEN
                env["TG_RUST_CORE_PORT"] = os.getenv("TG_RUST_CORE_PORT", "8099").strip() or "8099"
                env["TG_DATA_DIR"] = str(DATA_DIR)
                env["DATA_DIR"] = str(DATA_DIR)
                log_path = DATA_DIR / "rust_core.log"
                log_path.parent.mkdir(parents=True, exist_ok=True)
                if log_path.exists() and log_path.stat().st_size > 10 * 1024 * 1024:
                    rotated = DATA_DIR / "rust_core.log.1"
                    try:
                        os.replace(log_path, rotated)
                    except OSError as rot_err:
                        logger.warning(f"Failed to rotate rust_core.log: {rot_err}")
                if self._log_file and not self._log_file.closed:
                    try:
                        self._log_file.close()
                    except Exception:
                        pass
                self._log_file = open(log_path, "a")

                popen_kwargs: Dict[str, Any] = {
                    "env": env,
                    "stdout": self._log_file,
                    "stderr": subprocess.STDOUT,
                }
                if os.name == "nt":
                    popen_kwargs["close_fds"] = False
                    popen_kwargs["creationflags"] = getattr(subprocess, "CREATE_NO_WINDOW", 0x08000000)
                else:
                    popen_kwargs["start_new_session"] = True
                    popen_kwargs["close_fds"] = True
                self._process = subprocess.Popen([str(path)], **popen_kwargs)
            except Exception as e:
                logger.error(f"Failed to spawn tg-rust-core: {e}")
                if self._log_file and not self._log_file.closed:
                    try:
                        self._log_file.close()
                    except Exception:
                        pass
                    self._log_file = None
                return False

            for _ in range(15):
                await asyncio.sleep(0.3)
                try:
                    probe = await self._get_client().get("/health", timeout=1.5)
                    if probe.status_code == 200:
                        if not await self._verify_auth_token():
                            await self._cleanup_failed_spawn()
                            return False
                        logger.info(f"tg-rust-core daemon online on {self.base_url}")
                        await self.ensure_sessions_registered()
                        return True
                except Exception:
                    pass

            await self._cleanup_failed_spawn()
            return False

    async def _cleanup_failed_spawn(self) -> None:
        if self._process:
            try:
                self._process.terminate()
                await asyncio.to_thread(self._process.wait, 2)
            except Exception:
                try:
                    self._process.kill()
                    await asyncio.to_thread(self._process.wait, 2)
                except Exception:
                    pass
            self._process = None
        if self._log_file and not self._log_file.closed:
            try:
                self._log_file.close()
            except Exception:
                pass
            self._log_file = None

    async def stop_daemon(self):
        async with self._lock:
            if self._client and not self._client.is_closed:
                await self._client.aclose()
                self._client = None

            if self._process:
                try:
                    self._process.terminate()
                    await asyncio.to_thread(self._process.wait, 3)
                except Exception:
                    try:
                        self._process.kill()
                        await asyncio.to_thread(self._process.wait, 2)
                    except Exception:
                        pass
                self._process = None
            if self._log_file and not self._log_file.closed:
                try:
                    self._log_file.close()
                except Exception:
                    pass
                self._log_file = None

    async def register_session(
        self,
        session_string: str,
        api_id: int,
        account_idx: Optional[int] = None,
        tenant_id: Optional[str] = None,
        dc_id: int = 5,
    ) -> bool:
        if not session_string or not api_id:
            return False
        import hashlib
        session_hash = hashlib.sha256(session_string.encode("utf-8")).hexdigest()[:16]
        if not hasattr(self, "_invalid_session_hashes"):
            self._invalid_session_hashes = set()
        if session_hash in self._invalid_session_hashes:
            logger.debug(f"Skipping registration for session {session_hash} on account {account_idx} (marked invalid/incompatible)")
            return False

        try:
            client = self._get_client()
            payload: Dict[str, Any] = {"session_string": session_string.strip(), "api_id": int(api_id)}
            if account_idx is not None:
                payload["account_idx"] = account_idx
            clean_tid = str(tenant_id).strip() if tenant_id and str(tenant_id).strip() not in ("", "default", "None") else None
            if clean_tid:
                payload["tenant_id"] = clean_tid
            try:
                from app.services.rate_governor import rate_governor
                tier_cap = float(getattr(rate_governor, "current_rate_limit_mbs", 0.0) or 0.0)
                if tier_cap >= 4.0:
                    payload["max_rate_mbs"] = tier_cap
            except Exception:
                pass
            resp = await client.post(
                "/api/session/register",
                json=payload,
                timeout=10.0
            )
            if resp.status_code == 200:
                self._token_mismatch = False
                return resp.json().get("success", False)
            elif resp.status_code == 401:
                self._token_mismatch = True
                self.trip_circuit(60.0)
                logger.warning("Rust session registration rejected (HTTP 401 auth token mismatch).")
                return False
            elif resp.status_code == 400:
                err_detail = resp.text
                logger.warning(
                    f"Rust session registration rejected with HTTP 400 on account {account_idx} "
                    f"(tenant={clean_tid or 'default'}, hash={session_hash}): {err_detail}. Disabling repeated registration retries."
                )
                self._invalid_session_hashes.add(session_hash)
                try:
                    from app.services.connection_recovery import connection_recovery_manager, RecoveryScope
                    scope = RecoveryScope(
                        tenant_id=clean_tid or "default",
                        account_id=f"acc_{account_idx if account_idx is not None else 0}",
                        dc_id=int(dc_id or 5),
                        transport="rust"
                    )
                    connection_recovery_manager.quarantine_session(scope, reason="Rust registration HTTP 400 format mismatch")
                except Exception:
                    pass
                return False
            else:
                logger.warning(f"Rust core rejected session registration (status {resp.status_code}): {resp.text}")
        except Exception as e:
            logger.debug(f"register_session error: {e}")
        return False

    async def unregister_session(
        self,
        account_idx: Optional[int] = None,
        tenant_id: Optional[str] = None,
    ) -> bool:
        try:
            client = self._get_client()
            payload: Dict[str, Any] = {}
            if account_idx is not None:
                payload["account_idx"] = int(account_idx)
            clean_tid = str(tenant_id).strip() if tenant_id and str(tenant_id).strip() not in ("", "default", "None") else None
            if clean_tid:
                payload["tenant_id"] = clean_tid
            resp = await client.post("/api/session/unregister", json=payload, timeout=5.0)
            return resp.status_code == 200 and bool(resp.json().get("success", False))
        except Exception as e:
            logger.debug(f"unregister_session notice: {e}")
            return False

    async def register_tenant_client(
        self,
        user_id: str,
        tg_client: Any,
        account_idx: int = 0,
        dc_id: int = 5,
    ) -> bool:
        if not RUST_MULTI_TENANT_ENABLED:
            return False
        if not API_ID or not tg_client or not hasattr(tg_client, "session"):
            return False
        try:
            from telethon.sessions import StringSession
            s_str = StringSession.save(tg_client.session)
            if not s_str:
                return False
            return await self.register_session(
                s_str,
                API_ID,
                account_idx=account_idx,
                tenant_id=str(user_id),
                dc_id=getattr(getattr(tg_client, "session", None), "dc_id", dc_id) or dc_id,
            )
        except Exception as e:
            logger.debug(f"register_tenant_client notice: {e}")
            return False

    async def ensure_sessions_registered(self) -> bool:
        if getattr(self, "_registering_sessions", False):
            return False
        self._registering_sessions = True
        try:
            reg_any = False
            s1 = (
                os.getenv("TG_SESSION_STRING", "").strip()
                or os.getenv("SESSION_STRING", "").strip()
                or SESSION_STRING
            )
            if not s1:
                try:
                    from app.telegram_client import TelegramClientManager
                    if await TelegramClientManager.is_authorized():
                        tg_client = await TelegramClientManager.get_client()
                        if tg_client and tg_client.is_connected() and hasattr(tg_client, "session"):
                            from telethon.sessions import StringSession
                            s1 = StringSession.save(tg_client.session)
                except Exception as e:
                    logger.debug(f"Could not extract StringSession from primary Telethon client: {e}")

            if s1 and API_ID:
                ok1 = await self.register_session(s1, API_ID, account_idx=0)
                reg_any = reg_any or ok1
                if ok1:
                    logger.info("Successfully registered primary Telegram session with Rust core")

            s2 = (
                os.getenv("TG_SESSION_STRING_2", "").strip()
                or os.getenv("SESSION_STRING_2", "").strip()
                or SESSION_STRING_2
            )
            if not s2:
                try:
                    from app.telegram_client import TelegramClientManager
                    if await TelegramClientManager.is_secondary_authorized():
                        tg_client2 = await TelegramClientManager.get_secondary_client()
                        if tg_client2 and tg_client2.is_connected() and hasattr(tg_client2, "session"):
                            from telethon.sessions import StringSession
                            s2 = StringSession.save(tg_client2.session)
                except Exception as e:
                    logger.debug(f"Could not extract StringSession from secondary Telethon client: {e}")

            if s2 and API_ID:
                ok2 = await self.register_session(s2, API_ID, account_idx=1)
                reg_any = reg_any or ok2
                if ok2:
                    logger.info("Successfully registered secondary Telegram session with Rust core")

            try:
                from app.telegram_client import TelegramClientManager
                from telethon.sessions import StringSession
                tg_client3 = await TelegramClientManager.get_extra_client(3)
                if tg_client3 and tg_client3.is_connected() and hasattr(tg_client3, "session") and API_ID:
                    s3 = StringSession.save(tg_client3.session)
                    if s3:
                        ok3 = await self.register_session(s3, API_ID, account_idx=2)
                        reg_any = reg_any or ok3
                        if ok3:
                            logger.info("Successfully registered Turbo slot #3 session with Rust core")
            except Exception as e:
                logger.debug(f"Could not extract StringSession from Turbo slot #3 client: {e}")

            if RUST_MULTI_TENANT_ENABLED and API_ID:
                try:
                    from app.telegram.client_manager import multi_tenant_manager
                    from telethon.sessions import StringSession
                    per_user_counters: Dict[str, int] = {}
                    for managed in list(getattr(multi_tenant_manager, "_active_clients", {}).values()):
                        mc = getattr(managed, "client", None)
                        uid = str(getattr(managed, "owner_user_id", "") or "").strip()
                        if not mc or not uid or not mc.is_connected() or not hasattr(mc, "session"):
                            continue
                        slot = getattr(mc, "_turbo_slot", None)
                        if isinstance(slot, int) and slot >= 1:
                            acc_idx = slot - 1
                        else:
                            acc_idx = per_user_counters.get(uid, 0 if getattr(managed, "role", "") == "primary" else 1)
                            per_user_counters[uid] = acc_idx + 1
                        s_v3 = StringSession.save(mc.session)
                        if s_v3:
                            ok_v3 = await self.register_session(
                                s_v3,
                                API_ID,
                                account_idx=acc_idx,
                                tenant_id=uid,
                                dc_id=getattr(mc.session, "dc_id", 5) or 5,
                            )
                            reg_any = reg_any or ok_v3
                except Exception as e:
                    logger.debug(f"Could not sync v3 tenant sessions with Rust core: {e}")

            return reg_any
        finally:
            self._registering_sessions = False

    async def stream_chunk(
        self,
        dc_id: int,
        doc_id: int,
        access_hash: int,
        file_reference: Union[bytes, str],
        offset: int,
        limit: int,
        priority: str = "high",
        account_idx: Optional[int] = None,
        tenant_id: Optional[str] = None,
        session_id: Optional[str] = None,
        generation: Optional[int] = None,
    ) -> Optional[bytes]:
        if self._is_dc_circuit_open(tenant_id, account_idx, dc_id):
            return None

        if isinstance(file_reference, (bytes, bytearray)):
            file_ref_b64 = base64.b64encode(file_reference).decode("ascii")
        else:
            file_ref_b64 = str(file_reference)

        payload: Dict[str, Any] = {
            "dc_id": dc_id,
            "doc_id": doc_id,
            "access_hash": access_hash,
            "file_reference_b64": file_ref_b64,
            "offset": offset,
            "limit": limit,
            "priority": priority
        }
        if account_idx is not None:
            payload["account_idx"] = account_idx
        if tenant_id and str(tenant_id).strip() not in ("", "default", "None"):
            payload["tenant_id"] = str(tenant_id).strip()
        if session_id:
            payload["session_id"] = str(session_id)
        if generation is not None:
            payload["generation"] = int(generation)

        self.chunks_requested += 1
        t0 = time.time()
        acc_key = self._account_key(tenant_id, account_idx)
        dc_key = self._dc_circuit_key(tenant_id, account_idx, dc_id)
        resp = None
        try:
            client = self._get_client()
            req_timeout = 30.0
            resp = await client.post("/api/stream/chunk", json=payload, timeout=req_timeout)
            if resp.status_code == 200:
                self._consecutive_failures = 0
                self._account_failures[acc_key] = 0
                self._dc_failures[dc_key] = 0
                data = resp.content
                duration_ms = (time.time() - t0) * 1000.0
                self.chunks_completed += 1
                self.bytes_delivered += len(data)
                self.last_latency_ms = duration_ms
                self.total_latency_ms += duration_ms
                return data
            if resp.status_code == 409:
                self.chunks_cancelled += 1
                raise RustStreamCancelledError(resp.text or "Stream request superseded")
            self.chunks_failed += 1
            err_text = resp.text
            if resp.status_code == 401:
                self._token_mismatch = True
                self._cached_healthy = False
                self.trip_circuit(30.0)
                logger.warning("Rust core HTTP 401 token mismatch on /api/stream/chunk; disabling Rust acceleration.")
                return None
            if "SESSION_REVOKED" in err_text or "AUTH_KEY_UNREGISTERED" in err_text:
                logger.warning(f"Rust core session revoked/unregistered on account {account_idx}. Tripping account circuit for 60s.")
                if account_idx is not None:
                    self._trip_account_circuit(tenant_id, account_idx, 60.0)
                else:
                    self.trip_circuit(60.0)
                return None
            if "FLOOD" in err_text or resp.status_code == 429:
                import re
                m = (
                    re.search(r"FLOOD_WAIT_(\d+)", err_text)
                    or re.search(r"Some\((\d+)\)", err_text)
                    or re.search(r"FLOOD.*?(\d+)", err_text)
                )
                secs = int(m.group(1)) if m else 3
                logger.info(f"Rust stream_chunk flood wait {secs}s on account {account_idx}")
                if account_idx is not None:
                    self._trip_account_circuit(tenant_id, account_idx, float(secs))
                else:
                    self.trip_circuit(float(secs))
                raise RustFloodWaitError(secs, account_idx=account_idx)
            if "FILE_REFERENCE_EXPIRED" in err_text:
                raise RuntimeError("FILE_REFERENCE_EXPIRED")
            now = time.monotonic()
            if "SenderPoolRunner was dropped" in err_text or "dropped during retry" in err_text:
                self.invalidate_dc_auth(dc_id=dc_id)
                self._schedule_session_registration()
            if resp.status_code == 404 or "No registered" in err_text or "not registered" in err_text:
                self._schedule_session_registration()
            elif resp.status_code in (500, 502, 503, 504):
                dc_fails = self._dc_failures.get(dc_key, 0) + 1
                self._dc_failures[dc_key] = dc_fails
                if dc_fails >= 3:
                    if now >= self._dc_circuits.get(dc_key, 0.0):
                        self._trip_dc_circuit(tenant_id, account_idx, dc_id, 3.0)
                        logger.warning(
                            f"Rust bridge DC circuit tripped for 3s (dc={dc_id}, account={account_idx}, tenant={acc_key[0]}) "
                            f"due to {dc_fails} consecutive errors ({resp.status_code})"
                        )
            logger.warning(f"Rust stream_chunk failed: {resp.status_code} {err_text}")
        except (RustFloodWaitError, RustStreamCancelledError):
            raise
        except asyncio.CancelledError:
            self.chunks_cancelled += 1
            raise
        except (httpx.TimeoutException, asyncio.TimeoutError):
            self.chunks_timed_out += 1
            now = time.monotonic()
            dc_fails = self._dc_failures.get(dc_key, 0) + 1
            self._dc_failures[dc_key] = dc_fails
            if dc_fails >= 3 and now >= self._dc_circuits.get(dc_key, 0.0):
                self._trip_dc_circuit(tenant_id, account_idx, dc_id, 3.0)
                logger.warning(
                    f"Rust bridge DC circuit tripped for 3s (dc={dc_id}, account={account_idx}, tenant={acc_key[0]}) "
                    f"due to {dc_fails} consecutive timeouts"
                )
            logger.warning("Rust stream_chunk timeout")
        except Exception as e:
            if resp is not None and resp.status_code == 409:
                self.chunks_cancelled += 1
                raise RustStreamCancelledError(getattr(resp, "text", None) or "Stream request superseded")
            self.chunks_failed += 1
            if "FILE_REFERENCE_EXPIRED" in str(e):
                raise
            now = time.monotonic()
            if isinstance(e, httpx.ConnectError):
                self._consecutive_failures = getattr(self, "_consecutive_failures", 0) + 1
                if self._consecutive_failures >= 3 and now >= getattr(self, "_circuit_broken_until", 0.0):
                    self.trip_circuit(3.0)
                    logger.warning(f"Rust bridge circuit tripped for 3s due to {self._consecutive_failures} consecutive failures ({type(e).__name__})")
                    self._schedule_session_registration()
            else:
                dc_fails = self._dc_failures.get(dc_key, 0) + 1
                self._dc_failures[dc_key] = dc_fails
                if dc_fails >= 3 and now >= self._dc_circuits.get(dc_key, 0.0):
                    self._trip_dc_circuit(tenant_id, account_idx, dc_id, 3.0)
                    logger.warning(
                        f"Rust bridge DC circuit tripped for 3s (dc={dc_id}, account={account_idx}, tenant={acc_key[0]}) "
                        f"due to {dc_fails} consecutive failures ({type(e).__name__})"
                    )
            logger.warning(f"Rust stream_chunk error: {type(e).__name__} ({e or 'timeout'})")
        return None

    def is_dc_authed(self, tenant_id: Optional[str], account_idx: Optional[int], dc_id: int) -> bool:
        t_key = str(tenant_id).strip() if tenant_id and str(tenant_id).strip() not in ("", "default", "None") else "default"
        return (t_key, int(account_idx or 0), int(dc_id)) in self._authed_dcs

    async def ensure_dc_authed(
        self,
        dc_id: int,
        account_idx: Optional[int] = None,
        tenant_id: Optional[str] = None,
        timeout: float = 30.0,
    ) -> bool:
        """
        Ensures the target DC is authenticated in rust_core via detached singleflight task.
        Safe against caller cancellation via asyncio.shield.
        """
        t_key = str(tenant_id).strip() if tenant_id and str(tenant_id).strip() not in ("", "default", "None") else "default"
        acc = int(account_idx or 0)
        key = (t_key, acc, int(dc_id))
        if key in self._authed_dcs:
            return True
        if self._is_dc_circuit_open(tenant_id, account_idx, dc_id):
            return False

        task = self._dc_auth_tasks.get(key)
        if task is None or task.done():
            async def _do_auth() -> bool:
                payload: Dict[str, Any] = {"dc_id": int(dc_id)}
                if account_idx is not None:
                    payload["account_idx"] = int(account_idx)
                if t_key != "default":
                    payload["tenant_id"] = t_key
                try:
                    client = self._get_client()
                    resp = await client.post("/api/stream/ensure_dc_authed", json=payload, timeout=timeout)
                    if resp.status_code == 200:
                        self._authed_dcs.add(key)
                        return True
                    err_text = resp.text
                    if resp.status_code == 429 or "FLOOD" in err_text:
                        import re
                        m = (
                            re.search(r"FLOOD_WAIT_(\d+)", err_text)
                            or re.search(r"Some\((\d+)\)", err_text)
                            or re.search(r"FLOOD.*?(\d+)", err_text)
                        )
                        secs = int(m.group(1)) if m else 3
                        if account_idx is not None:
                            self._trip_account_circuit(tenant_id, account_idx, float(secs))
                        raise RustFloodWaitError(secs, account_idx=account_idx)
                    logger.warning(f"Rust ensure_dc_authed failed for DC {dc_id}: {resp.status_code} {err_text}")
                    return False
                except RustFloodWaitError:
                    raise
                except Exception as e:
                    logger.debug(f"Rust ensure_dc_authed notice for DC {dc_id}: {e}")
                    return False
                finally:
                    self._dc_auth_tasks.pop(key, None)

            task = asyncio.create_task(_do_auth())
            self._dc_auth_tasks[key] = task

        return await asyncio.wait_for(asyncio.shield(task), timeout=timeout)

    async def cancel_session(
        self,
        session_id: str,
        min_generation: int,
        tenant_id: Optional[str] = None,
    ) -> bool:
        if not session_id or getattr(self, "_token_mismatch", False):
            return False
        if time.monotonic() < getattr(self, "_circuit_broken_until", 0.0):
            return False
        payload: Dict[str, Any] = {
            "session_id": str(session_id),
            "min_generation": int(min_generation),
        }
        if tenant_id and str(tenant_id).strip() not in ("", "default", "None"):
            payload["tenant_id"] = str(tenant_id).strip()
        try:
            client = self._get_client()
            resp = await client.post("/api/stream/cancel", json=payload, timeout=1.0)
            return resp.status_code == 200
        except Exception:
            return False

    async def prewarm(
        self,
        dc_id: int,
        doc_id: int,
        access_hash: int,
        file_reference: Union[bytes, str],
        file_size: int,
        tenant_id: Optional[str] = None,
        session_id: Optional[str] = None,
        generation: Optional[int] = None,
    ) -> bool:
        if self._token_mismatch:
            return False
        if isinstance(file_reference, (bytes, bytearray)):
            file_ref_b64 = base64.b64encode(file_reference).decode("ascii")
        else:
            file_ref_b64 = str(file_reference)

        payload: Dict[str, Any] = {
            "dc_id": dc_id,
            "doc_id": doc_id,
            "access_hash": access_hash,
            "file_reference_b64": file_ref_b64,
            "file_size": file_size
        }
        if tenant_id and str(tenant_id).strip() not in ("", "default", "None"):
            payload["tenant_id"] = str(tenant_id).strip()
        if session_id:
            payload["session_id"] = str(session_id)
        if generation is not None:
            payload["generation"] = int(generation)

        try:
            client = self._get_client()
            resp = await client.post("/api/stream/prewarm", json=payload, timeout=5.0)
            return resp.status_code in (200, 202)
        except Exception as e:
            logger.debug(f"prewarm error: {e}")
            return False

    async def upload_part(
        self,
        file_id: int,
        file_part: int,
        file_total_parts: int,
        chunk: bytes,
        account_idx: Optional[int] = None,
        tenant_id: Optional[str] = None,
        is_big: bool = True,
    ) -> bool:
        if self._is_account_circuit_open(tenant_id, account_idx):
            return False
        payload: Dict[str, Any] = {
            "file_id": file_id,
            "file_part": file_part,
            "file_total_parts": file_total_parts,
            "bytes_b64": base64.b64encode(chunk).decode("ascii"),
            "is_big": bool(is_big),
        }
        if account_idx is not None:
            payload["account_idx"] = account_idx
        if tenant_id and str(tenant_id).strip() not in ("", "default", "None"):
            payload["tenant_id"] = str(tenant_id).strip()

        try:
            client = self._get_client()
            resp = await client.post("/api/upload/part", json=payload, timeout=30.0)
            if resp.status_code == 200:
                return True
            if resp.status_code == 401:
                self._token_mismatch = True
                self.trip_circuit(30.0)
                return False
            if resp.status_code == 429 or "FLOOD" in resp.text:
                import re
                m = re.search(r"Some\((\d+)\)", resp.text) or re.search(r"FLOOD.*?(\d+)", resp.text)
                secs = int(m.group(1)) if m else 3
                if account_idx is not None:
                    self._trip_account_circuit(tenant_id, account_idx, float(secs))
                return False
            return False
        except Exception as e:
            logger.debug(f"upload_part error: {e}")
            return False

    async def report_flood(self, account_idx: int, seconds: Union[int, float], tenant_id: Optional[str] = None) -> bool:
        try:
            secs_f = float(seconds)
            if not math.isfinite(secs_f):
                logger.warning(f"Rust report_flood rejected non-finite seconds={seconds!r} for account {account_idx}")
                return False
            safe_account_idx = int(account_idx)
            safe_seconds = max(0, int(math.ceil(secs_f)))
            client = self._get_client()
            payload: Dict[str, Any] = {"account_idx": safe_account_idx, "seconds": safe_seconds}
            if tenant_id and str(tenant_id).strip() not in ("", "default", "None"):
                payload["tenant_id"] = str(tenant_id).strip()
            resp = await client.post(
                "/api/safety/report_flood",
                json=payload,
                timeout=3.0
            )
            if resp.status_code != 200:
                logger.warning(f"Rust report_flood failed: {resp.status_code} {resp.text}")
            return resp.status_code == 200
        except Exception as e:
            logger.warning(f"Rust report_flood error: {type(e).__name__}: {e}")
            return False

rust_bridge = RustBridge()
