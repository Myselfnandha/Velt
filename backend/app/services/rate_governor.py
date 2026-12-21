"""
Adaptive FloodWait & Rate-Limit Governor for TPot.G.
Protects MTProto connections from rate limits, spreads burst chunks with micro-jitter,
and manages zero-loss automatic pause and resume during Telegram FloodWait cooldowns.
"""

import time
import math
import random
import logging
import asyncio
from contextlib import asynccontextmanager
from typing import Optional, Dict, Any

logger = logging.getLogger("rate_governor")


class RateGovernor:
    """
    Adaptive FloodWait & Rate-Limit Governor for TPot.G.
    Uses high-speed non-blocking Token Bucket pacing with AIMD congestion control.
    Protects MTProto connections from rate limits, eliminates serial lock contention across
    parallel streams (FDM/IDM/browsers), and auto-tunes throughput to the maximum
    safe ceiling Telegram servers allow.
    """
    def __init__(
        self,
        initial_rate: float = 16.0,
        burst_capacity: float = 8.0,
        min_rate: float = 4.0,
        max_rate: float = 30.0,
    ):
        self._lock = asyncio.Lock()
        self._fallback_lock = asyncio.Lock()
        self._last_fallback_time: float = 0.0
        self._cooldown_until: float = 0.0
        self._cooldown_reason: str = ""
        self._cooldown_event = asyncio.Event()
        self._cooldown_event.set()  # Set means NOT cooling down (allowed to proceed)
        self._release_task: Optional[asyncio.Task] = None

        # Token Bucket parameters
        self._capacity: float = burst_capacity
        self._tokens: float = burst_capacity
        self._rate: float = initial_rate  # Tokens (1MB chunks) per second
        self._min_rate: float = min_rate
        self._max_rate: float = max_rate
        self._target_time: float = time.monotonic()

        self._total_flood_events: int = 0
        self._last_flood_time: float = 0.0
        self._last_ramp_time: float = time.monotonic()
        self._client_cooldowns: Dict[int, float] = {}

    def configure_for_tier(
        self,
        is_premium: bool,
        secondary_premium: Optional[bool] = None,
        extra_premiums: Optional[list[bool]] = None,
    ):
        """Auto-tunes token bucket and AIMD limits based on up to 3 active account tiers."""
        extras_tuple = tuple(bool(p) for p in (extra_premiums or []))
        tier_state = (
            bool(is_premium),
            bool(secondary_premium) if secondary_premium is not None else None,
            extras_tuple,
        )
        if getattr(self, "_current_tier_state", None) == tier_state:
            return
        self._current_tier_state = tier_state

        active_tiers = [bool(is_premium)]
        if secondary_premium is not None:
            active_tiers.append(bool(secondary_premium))
        active_tiers.extend(extras_tuple)

        if len(active_tiers) > 1:
            # Multi-Account Turbo Pooling: aggregate per-account capacity (up to 3 accounts)
            self._rate = sum(32.0 if prem else 16.0 for prem in active_tiers)
            self._min_rate = sum(16.0 if prem else 4.0 for prem in active_tiers)
            self._max_rate = sum(64.0 if prem else 30.0 for prem in active_tiers)
            self._capacity = sum(16.0 if prem else 8.0 for prem in active_tiers)
            logger.info(
                f"⚡ RateGovernor: Configured for {len(active_tiers)}-Account Turbo "
                f"({self._min_rate:.1f}-{self._max_rate:.1f} MB/s ceiling, target: {self._rate:.1f} MB/s, burst cap: {self._capacity:.1f}MB)."
            )
        elif is_premium:
            self._rate = 32.0
            self._min_rate = 16.0
            self._max_rate = 64.0
            self._capacity = 16.0
            logger.info("⚡ RateGovernor: Configured for Telegram Premium tier (32-64 MB/s AIMD ceiling, 16MB burst).")
        else:
            self._rate = 16.0
            self._min_rate = 4.0
            self._max_rate = 30.0
            self._capacity = 8.0
            logger.info("🛡️ RateGovernor: Configured for Standard tier (4.0-30.0 MB/s AIMD ceiling, start: 16.0 MB/s, 8MB burst).")

    def is_client_cooling_down(self, client: Any) -> bool:
        """Returns True if the specific Telethon client instance is cooling down from a FloodWait."""
        if client is None:
            return self.is_cooling_down
        cid = id(client)
        until = self._client_cooldowns.get(cid, 0.0)
        now = time.monotonic()
        if until > 0:
            if now < until:
                return True
            self._client_cooldowns.pop(cid, None)
        return False

    @property
    def is_cooling_down(self) -> bool:
        mono = getattr(self, "_cooldown_until_mono", 0.0)
        if mono > 0 and time.monotonic() < mono:
            return True
        if self._cooldown_until > 1_000_000_000 and time.time() < self._cooldown_until:
            return True
        return False

    @property
    def cooldown_seconds_remaining(self) -> int:
        if not self.is_cooling_down:
            return 0
        mono = getattr(self, "_cooldown_until_mono", 0.0)
        if mono > 0 and time.monotonic() < mono:
            rem_mono = mono - time.monotonic()
            if rem_mono > 0:
                return max(0, math.ceil(rem_mono))
        if self._cooldown_until > 1_000_000_000:
            rem_wall = self._cooldown_until - time.time()
            return max(0, math.ceil(rem_wall))
        return 0

    @property
    def reason(self) -> str:
        return self._cooldown_reason if self.is_cooling_down else "Normal"

    def _prune_expired_client_cooldowns(self) -> None:
        now = time.monotonic()
        expired = [cid for cid, until in self._client_cooldowns.items() if now >= until]
        for cid in expired:
            self._client_cooldowns.pop(cid, None)

    async def stop(self) -> None:
        task = self._release_task
        self._release_task = None
        if task and not task.done():
            task.cancel()
            try:
                await asyncio.gather(task, return_exceptions=True)
            except Exception:
                pass
        self._cooldown_event.set()

    @property
    def current_rate_limit_mbs(self) -> float:
        return self._rate

    def reset(self):
        """Resets rate governor state, clearing cooldowns and refilling tokens to capacity."""
        self._tokens = self._capacity
        self._target_time = time.monotonic()
        self._cooldown_until = 0.0
        self._cooldown_until_mono = 0.0
        self._cooldown_reason = ""
        self._client_cooldowns.clear()
        self._cooldown_event.set()

    def report_flood_wait(
        self,
        seconds: int,
        reason: str = "Telegram MTProto FloodWait",
        client: Any = None,
        all_clients_in_pool: Optional[list] = None
    ):
        """
        Registers a FloodWait event. Immediately closes the gate,
        pausing all active workers cleanly until the cooldown expires.
        If multiple accounts are pooled and another account is healthy,
        isolates the cooldown to the affected account so active transfers continue.
        Applies Multiplicative Decrease (MD) to safely adapt to server limits.
        """
        now_mono = time.monotonic()
        now_wall = time.time()
        cooldown_sec = max(0.0, float(seconds))
        until_mono = now_mono + cooldown_sec
        until_wall = now_wall + cooldown_sec

        if client is not None:
            self._prune_expired_client_cooldowns()
            cid = id(client)
            self._client_cooldowns[cid] = max(self._client_cooldowns.get(cid, 0.0), until_mono)
            slot = getattr(client, "_turbo_slot", None)
            if isinstance(slot, int) and slot >= 1:
                acc_idx = slot - 1
            elif all_clients_in_pool and client in all_clients_in_pool:
                acc_idx = all_clients_in_pool.index(client)
            else:
                acc_idx = None
            if acc_idx is not None:
                try:
                    import uuid as _uuid_mod
                    from app.services.rust_bridge import rust_bridge
                    raw_t_uid = getattr(client, "_tenant_user_id", None)
                    t_uid = (
                        str(raw_t_uid).strip()
                        if isinstance(raw_t_uid, (str, _uuid_mod.UUID)) and str(raw_t_uid).strip() not in ("", "default", "None")
                        else None
                    )
                    from app.task_utils import spawn_background_task
                    spawn_background_task(
                        rust_bridge.report_flood(acc_idx, cooldown_sec, tenant_id=t_uid),
                        name=f"rust_report_flood_{acc_idx}",
                        task_logger=logger,
                    )
                except Exception:
                    pass
            if all_clients_in_pool and len(all_clients_in_pool) > 1:
                healthy_alternates = [c for c in all_clients_in_pool if c is not client and not self.is_client_cooling_down(c)]
                if healthy_alternates:
                    logger.warning(
                        f"⚠️ RateGovernor: Telegram FloodWait on client {cid} ({seconds}s). "
                        f"Pool contains {len(healthy_alternates)} healthy alternate account(s); continuing transfers without global pause."
                    )
                    return

        self._cooldown_until_mono = max(getattr(self, "_cooldown_until_mono", 0.0), until_mono)
        self._cooldown_until = max(self._cooldown_until, until_wall)
        self._cooldown_reason = reason
        self._cooldown_event.clear()

        # Cancel any previous release task so stale timers cannot prematurely reopen gate
        if self._release_task and not self._release_task.done():
            self._release_task.cancel()

        # Ensure single auto_release_gate loop is running to safely reopen gate across concurrent extensions
        try:
            loop = asyncio.get_running_loop()
            self._release_task = loop.create_task(self._auto_release_gate())
        except RuntimeError:
            pass

        # Debounce: if multiple workers hit FloodWait during the same burst, avoid double backoff
        if (now_mono - self._last_flood_time) < 1.5:
            return

        self._total_flood_events += 1
        self._last_flood_time = now_mono

        # Multiplicative decrease: halve target dispatch rate on FloodWait (AIMD)
        old_rate = self._rate
        self._rate = max(self._min_rate, self._rate * 0.5)
        self._tokens = 0.0
        self._target_time = time.monotonic() + cooldown_sec

        logger.warning(
            f"⚠️ RateGovernor: Telegram FloodWait triggered ({seconds}s)! "
            f"Pausing transfers for {cooldown_sec:.2f}s. Halving rate: {old_rate:.1f} -> {self._rate:.1f} MB/s. "
            f"Reason: {reason}"
        )

    def record_success(self, bytes_count: int = 0, step_mbs: float = 0.5) -> float:
        """Additive Increase (AI) on successful chunk transfer; gradually recovers up to _max_rate."""
        if self.is_cooling_down:
            return self._rate
        self._rate = min(self._max_rate, self._rate + step_mbs)
        self._last_ramp_time = time.monotonic()
        return self._rate

    async def _auto_release_gate(self):
        """
        Dynamically waits until all active cooldown periods have expired.
        Safely accommodates late FloodWait extensions from concurrent workers
        without dropping gate reopening.
        """
        try:
            while self.is_cooling_down:
                mono = getattr(self, "_cooldown_until_mono", 0.0)
                if mono > 0:
                    rem = max(0.01, mono - time.monotonic())
                else:
                    rem = max(0.01, self._cooldown_until - time.time())
                await asyncio.sleep(rem)
            if not self.is_cooling_down:
                self._cooldown_event.set()
                self._last_ramp_time = time.monotonic()
                logger.info("✅ RateGovernor: Cooldown expired. Gate reopened. Resuming active transfers seamlessly.")
        except asyncio.CancelledError:
            pass

    def client_cooldown_remaining(self, client: Any) -> int:
        """Returns the number of cooldown seconds remaining for a specific client or global gate."""
        if client is None:
            return self.cooldown_seconds_remaining
        cid = id(client)
        until = self._client_cooldowns.get(cid, 0.0)
        if until > 0:
            rem = until - time.monotonic()
            if rem > 0:
                return max(0, int(rem))
        return self.cooldown_seconds_remaining

    async def wait_if_cooling_down(self, client: Any = None):
        """Workers call this before executing MTProto requests to pause cleanly without busy-spinning."""
        if client is not None:
            while self.is_client_cooling_down(client):
                until = self._client_cooldowns.get(id(client), 0.0)
                rem = max(0.0, until - time.monotonic()) if until > 0 else max(0.0, self._cooldown_until - time.time())
                if rem <= 0:
                    break
                logger.debug(f"Worker waiting on client RateGovernor cooldown ({rem:.2f}s remaining, client={id(client)})...")
                if not self._cooldown_event.is_set():
                    try:
                        await asyncio.wait_for(self._cooldown_event.wait(), timeout=rem)
                    except asyncio.TimeoutError:
                        pass
                else:
                    # Per-client cooldown isolated from global gate: sleep exact remaining time
                    await asyncio.sleep(rem)
        while self.is_cooling_down:
            mono = getattr(self, "_cooldown_until_mono", 0.0)
            rem = max(0.0, mono - time.monotonic()) if mono > 0 else max(0.0, self._cooldown_until - time.time())
            if rem <= 0:
                break
            logger.debug(f"Worker waiting on RateGovernor gate ({rem:.2f}s remaining, global)...")
            try:
                await asyncio.wait_for(self._cooldown_event.wait(), timeout=rem)
            except asyncio.TimeoutError:
                pass
            if not self.is_cooling_down:
                break
        if not self.is_cooling_down and not self._cooldown_event.is_set():
            self._cooldown_event.set()

    async def acquire_chunk_slot(
        self,
        chunk_size_bytes: int = 1024 * 1024,
        is_emergency: bool = False,
        is_unlimited: bool = False,
        is_seek: bool = False,
        client: Any = None
    ):
        """
        Acquires a transmission slot.
        - Mandatory Cooldown Enforcement: FloodWait cooldown is ALWAYS enforced before ANY request,
          strictly including urgent seeks and emergency recovery requests.
        - Bounded High-Priority Token Reservation: Urgent seeks draw from a bounded overdraft allowance
          (-self._capacity), admitting legitimate seek keyframe chunks immediately (0ms delay) while
          deducting tokens so rapid repeated seeks cannot exceed account-level rate limits.
        """
        # PRIORITY 1: Mandatory Cooldown Enforcement
        was_cooling = self.is_client_cooling_down(client) if client else self.is_cooling_down
        await self.wait_if_cooling_down(client=client)
        if was_cooling:
            await asyncio.sleep(random.uniform(0.10, 0.35))

        if is_unlimited:
            return

        delay = 0.0
        tokens_needed = chunk_size_bytes / (1024 * 1024)
        
        async with self._lock:
            now = time.monotonic()

            # Additive increase: if running cleanly for >20s, gently probe higher
            if (now - self._last_flood_time > 30.0) and (now - self._last_ramp_time > 20.0):
                if self._rate < self._max_rate:
                    self._rate = min(self._max_rate, self._rate + 0.5)
                    self._last_ramp_time = now

            if now > self._target_time:
                elapsed = now - self._target_time
                self._tokens = min(self._capacity, self._tokens + elapsed * self._rate)
                self._target_time = now

            if is_seek:
                # Bounded high-priority reservation: allow deficit down to -self._capacity
                # Legitimate seeks admit with 0ms delay, but deduct tokens to protect account ceiling
                max_overdraft = -self._capacity
                if (self._tokens - tokens_needed) >= max_overdraft:
                    self._tokens -= tokens_needed
                    delay = 0.0
                else:
                    # Overdraft exhausted by rapid repeated seeks; bound delay to protect MTProto limit
                    self._tokens = max(-self._capacity - tokens_needed, self._tokens - tokens_needed)
                    chunk_interval = tokens_needed / self._rate
                    self._target_time = max(now, min(now + 0.5, (self._target_time if self._target_time > now else now) + chunk_interval))
                    raw_delay = self._target_time - now
                    delay = max(0.05, min(raw_delay, 0.5))
            elif is_emergency:
                # Emergency recovery chunk: bounded overdraft so debt stays finite
                self._tokens = max(-self._capacity, self._tokens - tokens_needed)
                delay = 0.0
            elif self._tokens >= tokens_needed:
                self._tokens -= tokens_needed
                delay = 0.0
            else:
                chunk_interval = tokens_needed / self._rate
                self._target_time = max(now, self._target_time) + chunk_interval
                raw_delay = self._target_time - now
                if raw_delay > 1.0:
                    delay = 0.8 + random.uniform(0.02, 0.15)
                else:
                    delay = max(0.0, raw_delay)

        if delay > 0:
            await asyncio.sleep(delay)

    @asynccontextmanager
    async def fallback_slot(self):
        """
        Coordinates sequential fallback requests during MTProto cooldown across all active streams/segments.
        Ensures only ONE MTProto request is in flight to Telegram at any time,
        paced with a 300ms interval (~3.3 MB/s safe baseline).
        Automatically releases so next segment can download without pausing download managers.
        """
        async with self._fallback_lock:
            now = time.monotonic()
            elapsed = now - self._last_fallback_time
            if elapsed < 0.30:
                await asyncio.sleep(0.30 - elapsed)
            try:
                yield
            finally:
                self._last_fallback_time = time.monotonic()

    def get_status(self) -> Dict[str, Any]:
        """Returns the current governor status for UI and monitoring."""
        cooling = self.is_cooling_down
        return {
            "is_cooling_down": cooling,
            "cooldown_seconds_remaining": self.cooldown_seconds_remaining if cooling else 0,
            "cooldown_until": self._cooldown_until if cooling else 0.0,
            "reason": self.reason,
            "current_rate_limit_mbs": round(self._rate, 1),
            "total_flood_events": self._total_flood_events,
            "last_flood_time": self._last_flood_time,
            "status_label": f"Fallback Normal Mode ({self.cooldown_seconds_remaining}s cooldown)" if cooling else f"Active & Protected ({self._rate:.0f} MB/s)"
        }


# Global singleton rate governor
rate_governor = RateGovernor()
