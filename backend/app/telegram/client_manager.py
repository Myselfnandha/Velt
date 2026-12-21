import os
import time
import uuid
import logging
import asyncio
from typing import Optional, Dict, List
from dataclasses import dataclass
from telethon import TelegramClient, functions
from telethon.sessions import StringSession
from telethon.errors import AuthKeyUnregisteredError, SessionRevokedError, UserDeactivatedError

from app.config import API_ID, API_HASH
from app.auth_v3.models import Principal
from app.db.session import get_sessionmaker
from app.db.models.telegram import TelegramAccount
from app.db.repositories.telegram_repo import TelegramAccountRepository
from app.db.repositories.audit_repo import AuditRepository
from app.telegram.session_vault import SessionVaultRepository

logger = logging.getLogger("multi_tenant_client_manager")

IDLE_DISCONNECT_SECONDS = int(os.getenv("TELEGRAM_IDLE_DISCONNECT_SECS", "180"))


class AccountNotLinkedError(Exception):
    """Raised when no active Telegram account is found for the user."""
    pass


class RelinkRequiredError(Exception):
    """Raised when Telegram credentials have expired or were revoked remotely."""
    pass


@dataclass
class ManagedClient:
    account_id: uuid.UUID
    owner_user_id: uuid.UUID
    client: TelegramClient
    role: str
    connected_at: float
    last_accessed_at: float


class MultiTenantTelegramManager:
    """
    Manages Telegram MTProto connections scoped to individual tenant identities.
    Replaces global singleton client models with lazy-loaded, isolated connection pools.
    """

    def __init__(self, idle_timeout_seconds: int = IDLE_DISCONNECT_SECONDS):
        self.idle_timeout_seconds = idle_timeout_seconds
        # In-memory connection cache: {account_id: ManagedClient}
        self._active_clients: Dict[uuid.UUID, ManagedClient] = {}
        self._lock = asyncio.Lock()
        self._account_locks: Dict[uuid.UUID, asyncio.Lock] = {}
        self._idle_sweeper_task: Optional[asyncio.Task] = None

    async def start(self) -> None:
        """Starts background idle connection cleaner."""
        if self._idle_sweeper_task is None or self._idle_sweeper_task.done():
            self._idle_sweeper_task = asyncio.create_task(self._sweeper_loop())

    async def stop(self) -> None:
        """Disconnects all managed clients cleanly on server shutdown."""
        sweeper = self._idle_sweeper_task
        self._idle_sweeper_task = None
        if sweeper and not sweeper.done():
            sweeper.cancel()
            try:
                await asyncio.gather(sweeper, return_exceptions=True)
            except Exception:
                pass

        async with self._lock:
            for account_id, managed in list(self._active_clients.items()):
                try:
                    from app.services.telegram_sync import telegram_sync_service
                    await telegram_sync_service.detach_client(managed.client, clear_scope_state=False)
                except Exception:
                    pass
                try:
                    if managed.client.is_connected():
                        await managed.client.disconnect()
                except Exception as e:
                    logger.debug(f"Error disconnecting client {account_id}: {e}")
            self._active_clients.clear()
        logger.info("MultiTenantTelegramManager stopped and all clients disconnected.")

    async def _sweeper_loop(self) -> None:
        """Periodic loop disconnecting idle connections."""
        while True:
            try:
                await asyncio.sleep(30)
                await self.disconnect_idle_clients()
            except asyncio.CancelledError:
                break
            except Exception as e:
                logger.error(f"Error in idle connection sweeper: {e}")

    async def disconnect_idle_clients(self) -> int:
        """Disconnects clients that have exceeded the idle timeout."""
        now = time.time()
        disconnected_count = 0

        async with self._lock:
            for account_id, managed in list(self._active_clients.items()):
                if now - managed.last_accessed_at > self.idle_timeout_seconds:
                    logger.info(
                        f"Disconnecting idle Telegram client {account_id} "
                        f"(idle for {int(now - managed.last_accessed_at)}s)"
                    )
                    try:
                        from app.services.telegram_sync import telegram_sync_service
                        await telegram_sync_service.detach_client(managed.client, clear_scope_state=False)
                    except Exception:
                        pass
                    try:
                        if managed.client.is_connected():
                            await managed.client.disconnect()
                    except Exception as e:
                        logger.warning(f"Error while disconnecting idle client {account_id}: {e}")
                    self._active_clients.pop(account_id, None)
                    disconnected_count += 1

        return disconnected_count

    async def get_client(
        self,
        principal: Principal,
        account_id: Optional[uuid.UUID] = None
    ) -> TelegramClient:
        """
        Retrieves or lazily initializes an authorized Telethon client for the given tenant.
        Strictly enforces tenant ownership boundaries.
        """
        session_maker = get_sessionmaker()
        # Load account metadata & encrypted session outside network I/O to avoid holding DB connections open
        async with session_maker() as db_session:
            tg_repo = TelegramAccountRepository(db_session)
            vault_repo = SessionVaultRepository(db_session)

            # Resolve account
            account: Optional[TelegramAccount] = None
            if account_id:
                account = await tg_repo.get_scoped(account_id, principal.user_id)
            else:
                account = await tg_repo.get_primary_account(principal.user_id)

            if not account:
                raise AccountNotLinkedError(
                    f"No linked Telegram account found for user {principal.user_id}."
                )

            if account.status == "relink_required":
                raise RelinkRequiredError(
                    f"Telegram account {account.id} session is revoked or invalid. Relinking is required."
                )

            if account.status == "unlinked":
                raise AccountNotLinkedError(f"Telegram account {account.id} is unlinked.")

            all_user_accounts = await tg_repo.list_user_accounts(principal.user_id)
            eligible_sorted = sorted(
                [a for a in all_user_accounts if a.status in ("linked", "active")],
                key=lambda a: (0 if a.role == "primary" else 1, getattr(a, "created_at", 0) or 0, str(a.id)),
            )
            acc_idx = next((idx for idx, a in enumerate(eligible_sorted) if a.id == account.id), 0 if account.role == "primary" else 1)

            # Fast check under global map lock before loading vault session
            async with self._lock:
                managed = self._active_clients.get(account.id)
                if managed and managed.client.is_connected():
                    managed.last_accessed_at = time.time()
                    setattr(managed.client, "_tenant_user_id", str(principal.user_id))
                    setattr(managed.client, "_tenant_account_id", str(account.id))
                    setattr(managed.client, "_turbo_slot", acc_idx + 1)
                    return managed.client
                acc_lock = self._account_locks.setdefault(account.id, asyncio.Lock())

            session_str = await vault_repo.load_session(principal.user_id, account.id)

        async with acc_lock:
            async with self._lock:
                managed = self._active_clients.get(account.id)
            if managed is not None:
                if managed.client.is_connected():
                    managed.last_accessed_at = time.time()
                    setattr(managed.client, "_tenant_user_id", str(principal.user_id))
                    setattr(managed.client, "_tenant_account_id", str(account.id))
                    setattr(managed.client, "_turbo_slot", acc_idx + 1)
                    return managed.client
                # Run single-flight recovery outside the global _lock so other tenants aren't blocked
                from app.services.connection_recovery import (
                    connection_recovery_manager,
                    RecoveryScope,
                    RecoveryReason,
                    ConnectionState
                )
                scope = RecoveryScope(
                    tenant_id=str(principal.user_id),
                    account_id=str(account.id),
                    dc_id=getattr(managed.client.session, "dc_id", 5) or 5,
                    transport="telethon"
                )

                async def _reconnect_managed() -> bool:
                    await managed.client.connect()
                    return bool(managed.client.is_connected())

                st = await connection_recovery_manager.recover_connection(
                    scope=scope,
                    reason=RecoveryReason.SOCKET_RESET,
                    client=managed.client,
                    on_reconnect_coro=_reconnect_managed
                )
                if st == ConnectionState.CONNECTED and managed.client.is_connected():
                    managed.last_accessed_at = time.time()
                    return managed.client
                async with self._lock:
                    self._active_clients.pop(account.id, None)

            is_primary_role = (account.role == "primary")
            client = TelegramClient(
                StringSession(session_str),
                API_ID,
                API_HASH,
                device_model="TPot.G v3",
                system_version="Linux Multi-Tenant",
                app_version="3.0.0",
                receive_updates=is_primary_role,
                catch_up=is_primary_role,
            )
            setattr(client, "_tenant_user_id", str(principal.user_id))
            setattr(client, "_tenant_account_id", str(account.id))
            setattr(client, "_turbo_slot", acc_idx + 1)
            setattr(client, "_turbo_role", str(account.role or "primary"))
            setattr(client, "_download_only", not is_primary_role)
            if getattr(account, "telegram_user_id", None):
                setattr(client, "_cached_self_user_id", int(account.telegram_user_id))

            if is_primary_role:
                try:
                    from app.services.telegram_sync import telegram_sync_service
                    telegram_sync_service.attach_to_client(
                        client,
                        tenant_id=str(principal.user_id),
                        account_id=getattr(account, "telegram_user_id", None),
                        trigger_catch_up=False,
                    )
                except Exception as sy_err:
                    logger.debug(f"Pre-connect TelegramSync attach notice: {sy_err}")

            try:
                await client.connect()
                is_auth = await client.is_user_authorized()
                if not is_auth:
                    raise RelinkRequiredError("Telegram user authorization check failed.")
            except (AuthKeyUnregisteredError, SessionRevokedError, UserDeactivatedError, RelinkRequiredError) as e:
                if is_primary_role:
                    try:
                        from app.services.telegram_sync import telegram_sync_service
                        await telegram_sync_service.detach_client(client, clear_scope_state=False)
                    except Exception:
                        pass
                # Mark account as relink_required in a short-lived DB transaction
                logger.warning(f"Telegram authorization revoked for account {account.id}: {e}")
                async with session_maker() as err_db:
                    err_tg_repo = TelegramAccountRepository(err_db)
                    err_audit_repo = AuditRepository(err_db)
                    await err_tg_repo.update_status(account.id, principal.user_id, "relink_required")
                    await err_audit_repo.log_event(
                        event_type="telegram.auth_revoked",
                        user_id=principal.user_id,
                        telegram_account_id=account.id,
                        metadata={"reason": str(e)}
                    )
                    await err_db.commit()
                if client.is_connected():
                    await client.disconnect()
                raise RelinkRequiredError(
                    "Telegram session has expired or was revoked. Please relink your Telegram account."
                )

            now = time.time()
            managed = ManagedClient(
                account_id=account.id,
                owner_user_id=principal.user_id,
                client=client,
                role=account.role,
                connected_at=now,
                last_accessed_at=now
            )
            async with self._lock:
                self._active_clients[account.id] = managed

            if account.role == "primary":
                try:
                    from app.services.telegram_sync import telegram_sync_service
                    telegram_sync_service.attach_to_client(
                        client,
                        tenant_id=str(principal.user_id),
                        account_id=getattr(account, "telegram_user_id", None),
                        trigger_catch_up=True,
                    )
                except Exception as sy_err:
                    logger.debug(f"Post-auth TelegramSync attach notice: {sy_err}")
                try:
                    from app.services.series_tracker import series_tracker
                    series_tracker.attach_to_client(client, user_id=str(principal.user_id))
                except Exception as st_err:
                    logger.debug(f"SeriesTracker attach notice: {st_err}")

            try:
                from app.config import RUST_MULTI_TENANT_ENABLED
                if RUST_MULTI_TENANT_ENABLED:
                    from app.services.rust_bridge import rust_bridge
                    from app.task_utils import spawn_background_task
                    spawn_background_task(
                        rust_bridge.register_tenant_client(
                            user_id=str(principal.user_id),
                            tg_client=client,
                            account_idx=acc_idx,
                            dc_id=getattr(getattr(client, "session", None), "dc_id", 5) or 5,
                        ),
                        name=f"rust_reg_tenant_{principal.user_id}_{acc_idx}",
                        task_logger=logger,
                    )
            except Exception as rb_err:
                logger.debug(f"Rust tenant registration notice: {rb_err}")

            logger.info(f"Connected and cached Telegram client for account {account.id} (user {principal.user_id})")
            return client

    async def get_eligible_turbo_accounts(self, principal: Principal) -> List[TelegramAccount]:
        """
        Returns all verified secondary ('turbo') accounts belonging strictly to the requesting user.
        Guarantees tenant isolation for Multi-Turbo operations.
        """
        session_maker = get_sessionmaker()
        async with session_maker() as db_session:
            tg_repo = TelegramAccountRepository(db_session)
            accounts = await tg_repo.list_user_accounts(principal.user_id)
            return [
                a for a in accounts
                if a.role == "turbo" and a.status in ("linked", "active")
            ]

    async def revoke_telegram_account(
        self,
        principal: Principal,
        account_id: uuid.UUID
    ) -> bool:
        """
        Safely revokes remote Telegram authorization via MTProto auth.logOut,
        disconnects active client, purges vault encryption entry, and removes account record.
        """
        remote_revoked = False
        active_client = None

        # Disconnect active client if present and unregister from Sync & Rust core
        async with self._lock:
            if account_id in self._active_clients:
                managed = self._active_clients.pop(account_id)
                active_client = managed.client
        if active_client is not None:
            try:
                from app.services.telegram_sync import telegram_sync_service
                await telegram_sync_service.detach_client(active_client, clear_scope_state=True)
            except Exception:
                pass
        try:
            from app.config import RUST_MULTI_TENANT_ENABLED
            if RUST_MULTI_TENANT_ENABLED:
                from app.services.rust_bridge import rust_bridge
                slot = getattr(active_client, "_turbo_slot", None) if active_client is not None else None
                acc_idx = (slot - 1) if (isinstance(slot, int) and slot >= 1) else None
                await rust_bridge.unregister_session(account_idx=acc_idx, tenant_id=str(principal.user_id))
        except Exception:
            pass

        session_maker = get_sessionmaker()
        async with session_maker() as db_session:
            tg_repo = TelegramAccountRepository(db_session)
            vault_repo = SessionVaultRepository(db_session)
            audit_repo = AuditRepository(db_session)

            account = await tg_repo.get_scoped(account_id, principal.user_id)
            if not account:
                return False

            # Attempt remote authorization revocation with Telegram's servers
            try:
                if active_client and active_client.is_connected():
                    await active_client(functions.auth.LogOutRequest())
                    remote_revoked = True
                else:
                    try:
                        session_str = await vault_repo.load_session(principal.user_id, account_id)
                        temp_client = TelegramClient(
                            StringSession(session_str),
                            API_ID,
                            API_HASH,
                            device_model="TPot.G v3",
                            system_version="Linux Multi-Tenant",
                            app_version="3.0.0"
                        )
                        await temp_client.connect()
                        if await temp_client.is_user_authorized():
                            await temp_client(functions.auth.LogOutRequest())
                            remote_revoked = True
                        await temp_client.disconnect()
                    except Exception as inner_e:
                        logger.debug(f"Temporary client remote logout notice for account {account_id}: {inner_e}")
            except Exception as e:
                logger.warning(f"Remote Telegram session logout notice for account {account_id}: {e}")
            finally:
                if active_client:
                    try:
                        if active_client.is_connected():
                            await active_client.disconnect()
                    except Exception:
                        pass

            # Delete vault entry
            try:
                await vault_repo.delete_session(principal.user_id, account_id)
            except Exception as e:
                logger.warning(f"Vault session deletion notice: {e}")

            # Delete account record
            deleted = await tg_repo.delete_account(account_id, principal.user_id)
            if deleted:
                await audit_repo.log_event(
                    event_type="telegram.unlinked",
                    user_id=principal.user_id,
                    telegram_account_id=account_id,
                    metadata={
                        "telegram_user_id": account.telegram_user_id,
                        "remote_revoked": remote_revoked
                    }
                )
                await db_session.commit()
                return True

        return False

    async def set_primary_account(
        self,
        principal: Principal,
        account_id: uuid.UUID
    ) -> bool:
        session_maker = get_sessionmaker()
        async with session_maker() as db_session:
            tg_repo = TelegramAccountRepository(db_session)
            audit_repo = AuditRepository(db_session)
            success = await tg_repo.set_primary(account_id, principal.user_id)
            if success:
                # Detach cached primary/swapped clients for this tenant so next get_client rebinds Sync cleanly
                detached_clients = []
                async with self._lock:
                    for aid, managed in list(self._active_clients.items()):
                        if str(managed.owner_user_id) == str(principal.user_id):
                            detached_clients.append(managed.client)
                            self._active_clients.pop(aid, None)
                for dc in detached_clients:
                    try:
                        from app.services.telegram_sync import telegram_sync_service
                        await telegram_sync_service.detach_client(dc, clear_scope_state=False)
                    except Exception:
                        pass
                    try:
                        if dc.is_connected():
                            await dc.disconnect()
                    except Exception:
                        pass
                try:
                    from app.socket_handlers import emit_scoped_event
                    await emit_scoped_event(
                        "sync:account_changed",
                        {
                            "version": 2,
                            "tenant_id": str(principal.user_id),
                            "account_id": str(account_id),
                            "reason": "account_replaced",
                        },
                        user_id=str(principal.user_id),
                    )
                except Exception:
                    pass
                await audit_repo.log_event(
                    event_type="telegram.primary_swapped",
                    user_id=principal.user_id,
                    telegram_account_id=account_id
                )
                await db_session.commit()
            return success


# Global multi-tenant manager instance
multi_tenant_manager = MultiTenantTelegramManager()
