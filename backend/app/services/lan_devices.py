"""
Durable, individually scoped, revocable LAN device credentials.
LAN devices never receive the installation-wide host secret (API_AUTH_TOKEN).
"""
import hashlib
import hmac
import json
import os
import secrets
import tempfile
import threading
import time
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

_LOCK = threading.Lock()
DEFAULT_DEVICE_TTL_SECS = 30 * 24 * 3600


def _store_path() -> Path:
    from app.config import DATA_DIR
    return DATA_DIR / "lan_devices.json"


def _load_records() -> List[Dict[str, Any]]:
    path = _store_path()
    if not path.exists():
        return []
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
        return data if isinstance(data, list) else []
    except Exception:
        return []


def _save_records(records: List[Dict[str, Any]]) -> None:
    path = _store_path()
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp_name = tempfile.mkstemp(prefix=".lan_devices.", dir=str(path.parent))
    tmp_path = Path(tmp_name)
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            json.dump(records, f, indent=2)
        os.chmod(tmp_path, 0o600)
        os.replace(tmp_path, path)
    except Exception:
        tmp_path.unlink(missing_ok=True)
        raise


def _hash_token(raw_token: str) -> str:
    return hashlib.sha256(raw_token.encode("utf-8")).hexdigest()


def issue_device_token(
    label: str,
    ip: str,
    ttl_secs: float = DEFAULT_DEVICE_TTL_SECS,
) -> Tuple[str, Dict[str, Any]]:
    """Issues a unique, revocable LAN device token and persists its SHA-256 hash."""
    now = time.time()
    device_id = f"dev_{secrets.token_hex(6)}"
    raw_token = f"tvlan_{device_id}_{secrets.token_urlsafe(32)}"
    record = {
        "device_id": device_id,
        "token_hash": _hash_token(raw_token),
        "label": (label or "LAN Device")[:120],
        "ip": (ip or "unknown")[:64],
        "created_at": now,
        "expires_at": now + ttl_secs,
        "last_used_at": now,
        "revoked": False,
    }
    # keep revoked entries for a week for audit visibility before pruning them
    with _LOCK:
        records = [r for r in _load_records() if not r.get("revoked") or (now - r.get("created_at", 0)) < 7 * 86400]
        records.append(record)
        _save_records(records)
    public_meta = {k: v for k, v in record.items() if k != "token_hash"}
    return raw_token, public_meta


def verify_device_token(raw_token: str) -> Optional[Dict[str, Any]]:
    """Validates a LAN device token in constant time; returns public metadata or None."""
    if not raw_token or not raw_token.startswith("tvlan_"):
        return None
    candidate_hash = _hash_token(raw_token)
    now = time.time()
    with _LOCK:
        records = _load_records()
        for rec in records:
            stored_hash = str(rec.get("token_hash", ""))
            if stored_hash and hmac.compare_digest(candidate_hash, stored_hash):
                if rec.get("revoked") or float(rec.get("expires_at", 0)) <= now:
                    return None
                return {k: v for k, v in rec.items() if k != "token_hash"}
    return None


def list_devices() -> List[Dict[str, Any]]:
    """Lists all non-expired LAN device records without token hashes."""
    now = time.time()
    with _LOCK:
        records = _load_records()
        return [
            {k: v for k, v in rec.items() if k != "token_hash"}
            for rec in records
            if float(rec.get("expires_at", 0)) > now
        ]


def revoke_device(device_id: str) -> bool:
    """Revokes a paired LAN device by device_id."""
    with _LOCK:
        records = _load_records()
        updated = False
        for rec in records:
            if rec.get("device_id") == device_id:
                rec["revoked"] = True
                rec["revoked_at"] = time.time()
                updated = True
        if updated:
            _save_records(records)
        return updated
