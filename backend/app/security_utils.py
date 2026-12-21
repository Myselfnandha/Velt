"""
Shared security validation utilities for SSRF protection and safe path resolution.
"""

from __future__ import annotations

import asyncio
import ipaddress
import os
import re
import socket
from pathlib import Path
from typing import Any, Optional, Union
from urllib.parse import urlparse


def canonical_chat_id(chat_id: Union[str, int]) -> str:
    """Normalizes Telegram chat IDs cleanly by stripping -100/- peer prefixes without mutating embedded '100' digits."""
    s = str(chat_id).strip()
    if s.startswith("-100") and len(s) > 4 and s[4:].isdigit() and not s[4:].startswith("0"):
        return s[4:]
    if s.startswith("-") and len(s) > 1 and s[1:].isdigit() and not s[1:].startswith("0"):
        return s[1:]
    return s


def extract_client_ip(request: Any) -> str:
    """Extracts client IP safely; honors forwarded headers only when TRUST_PROXY_HEADERS is enabled."""
    if os.getenv("TRUST_PROXY_HEADERS", "").lower() in ("1", "true", "yes"):
        headers = getattr(request, "headers", None) or {}
        for header in ("cf-connecting-ip", "x-real-ip", "x-forwarded-for"):
            val = headers.get(header)
            if val:
                return str(val).split(",")[0].strip()
    client = getattr(request, "client", None)
    return getattr(client, "host", "unknown") if client else "unknown"


_BLOCKED_HOSTNAMES = {
    "localhost",
    "localhost.localdomain",
    "ip6-localhost",
    "ip6-loopback",
    "metadata.google.internal",
    "metadata",
}


def sanitize_safe_id(val: Any, fallback: str = "default") -> str:
    """Restricts identifiers used in filenames or cache keys to safe ASCII characters."""
    s = str(val).strip() if val is not None else ""
    cleaned = re.sub(r"[^a-zA-Z0-9_-]", "_", s)
    return cleaned or fallback


def sanitize_safe_filename(name: Optional[str], fallback: str = "file.bin") -> str:
    """Extracts a safe single-segment filename without directory traversal or control characters."""
    raw = str(name or "").replace("\x00", "").strip()
    # Normalize both POSIX and Windows separators before taking basename
    raw = raw.replace("\\", "/")
    base = os.path.basename(raw).strip()
    # Disallow hidden dotfiles traversal or relative markers
    base = base.lstrip(".")
    base = re.sub(r'[^a-zA-Z0-9._()\s-]', "_", base).strip()
    if not base or base in (".", ".."):
        return fallback
    return base


def safe_resolve_under(base_dir: Path, *parts: str) -> Path:
    """Resolves a path under base_dir and rejects directory escapes."""
    resolved_base = base_dir.resolve()
    target = (resolved_base / Path(*parts)).resolve()
    if not target.is_relative_to(resolved_base):
        raise ValueError(f"Path traversal rejected outside {resolved_base}")
    return target


def _is_public_ip_address(addr_str: str) -> bool:
    """Returns True only if the parsed IP is globally routable (not private/loopback/link-local/reserved)."""
    try:
        ip_obj = ipaddress.ip_address(addr_str.split("%", 1)[0])
    except ValueError:
        return False

    if isinstance(ip_obj, ipaddress.IPv6Address) and ip_obj.ipv4_mapped is not None:
        ip_obj = ip_obj.ipv4_mapped

    return bool(
        ip_obj.is_global
        and not ip_obj.is_private
        and not ip_obj.is_loopback
        and not ip_obj.is_link_local
        and not ip_obj.is_multicast
        and not ip_obj.is_reserved
        and not ip_obj.is_unspecified
    )


async def validate_public_http_url(url: str) -> str:
    """
    Validates that a URL uses http/https and resolves strictly to public IP addresses.
    Rejects loopback, RFC1918 private, link-local / cloud metadata, and unresolvable hosts.
    """
    raw = str(url or "").strip()
    parsed = urlparse(raw)
    if parsed.scheme.lower() not in ("http", "https"):
        raise ValueError("Only http:// and https:// URLs are permitted.")
    if not parsed.netloc or not parsed.hostname:
        raise ValueError("URL must contain a valid hostname.")
    if parsed.username or parsed.password:
        raise ValueError("Embedded credentials in URLs are not permitted.")

    hostname = parsed.hostname.strip().lower().rstrip(".")
    if (
        not hostname
        or hostname in _BLOCKED_HOSTNAMES
        or hostname.endswith((".localhost", ".local", ".internal", ".arpa"))
    ):
        raise ValueError(f"Blocked internal or restricted hostname: {hostname}")

    # Direct IP literal check
    try:
        ip_literal = ipaddress.ip_address(hostname)
        if not _is_public_ip_address(str(ip_literal)):
            raise ValueError(f"Blocked non-public target IP address: {hostname}")
        return raw
    except ValueError as exc:
        # Distinguish "not an IP literal" from "explicitly blocked IP"
        if "Blocked non-public" in str(exc):
            raise

    port = parsed.port or (443 if parsed.scheme.lower() == "https" else 80)
    try:
        infos = await asyncio.to_thread(socket.getaddrinfo, hostname, port, 0, socket.SOCK_STREAM)
    except socket.gaierror as e:
        raise ValueError(f"Could not resolve target hostname '{hostname}': {e}")

    if not infos:
        raise ValueError(f"No network addresses resolved for '{hostname}'")

    for info in infos:
        sockaddr = info[4]
        resolved_ip = sockaddr[0] if sockaddr else ""
        if not _is_public_ip_address(resolved_ip):
            raise ValueError(f"Host '{hostname}' resolves to non-public address '{resolved_ip}'")

    return raw
