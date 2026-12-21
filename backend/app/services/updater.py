"""GitHub release auto-update check and platform-aware installer service."""

from __future__ import annotations

import hashlib
import json
import logging
import os
import platform
import shlex
import shutil
import signal
import subprocess
import sys
import tarfile
import tempfile
import threading
import time
import zipfile
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional, Tuple, Union

import httpx

from app import config

logger = logging.getLogger("updater")

CACHE_TTL_SECONDS = 300.0
DOCKER_PULL_COMMAND = "docker pull ghcr.io/myselfnandha/tpot.g:latest && docker compose up -d"
INSTALL_MANIFEST_FILENAME = "install.json"
VALID_INSTALL_METHODS = frozenset({
    "deb",
    "appimage",
    "portable",
    "source_git",
    "windows_installer",
    "windows_portable",
    "macos_dmg",
    "docker",
})

_update_cache: Dict[str, Any] = {
    "timestamp": 0.0,
    "data": None,
    "key": None,
}
_pending_restart: Dict[str, Any] = {}

_ARCH_ALIASES: Dict[str, Tuple[str, ...]] = {
    "amd64": ("amd64", "x86_64", "x64"),
    "arm64": ("arm64", "aarch64"),
}


def _prefs_path() -> Path:
    return Path(config.DATA_DIR) / "update_preferences.json"


def get_update_preferences() -> Dict[str, bool]:
    """Reads persisted update channel preferences (default: major-only stable)."""
    p = _prefs_path()
    if p.exists():
        try:
            import json
            raw = json.loads(p.read_text(encoding="utf-8"))
            return {
                "include_minor": bool(raw.get("include_minor", False)),
                "include_beta": bool(raw.get("include_beta", False)),
            }
        except Exception:
            pass
    return {"include_minor": False, "include_beta": False}


def set_update_preferences(
    include_minor: Optional[bool] = None,
    include_beta: Optional[bool] = None,
) -> Dict[str, bool]:
    """Persists update channel preferences and clears cached release results."""
    import json
    prefs = get_update_preferences()
    if include_minor is not None:
        prefs["include_minor"] = bool(include_minor)
    if include_beta is not None:
        prefs["include_beta"] = bool(include_beta)
    p = _prefs_path()
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(json.dumps(prefs, indent=2), encoding="utf-8")
    clear_update_cache()
    return prefs


def clear_update_cache() -> None:
    """Clears the in-memory update check cache."""
    _update_cache["timestamp"] = 0.0
    _update_cache["data"] = None
    _update_cache["key"] = None


def set_pending_restart(metadata: Dict[str, Any]) -> None:
    """Stores staged restart/helper metadata for the restart endpoint."""
    _pending_restart.clear()
    _pending_restart.update(metadata)


def get_pending_restart() -> Dict[str, Any]:
    """Returns a copy of any staged restart/helper metadata."""
    return dict(_pending_restart)


def clear_pending_restart() -> None:
    """Clears staged restart/helper metadata."""
    _pending_restart.clear()


def parse_semver(tag: str) -> Tuple[Tuple[int, ...], int, Tuple[Tuple[int, Union[int, str]], ...]]:
    """Parses a semver tag (e.g. 'v1.2.3' or '1.2.3-beta.1') into a comparable tuple."""
    cleaned = str(tag or "").strip().lstrip("vV")
    cleaned = cleaned.split("+", 1)[0]
    if "-" in cleaned:
        core_str, pre_str = cleaned.split("-", 1)
    else:
        core_str, pre_str = cleaned, ""

    core_parts: List[int] = []
    for part in core_str.split("."):
        digits = "".join(ch for ch in part if ch.isdigit())
        core_parts.append(int(digits) if digits else 0)
    while len(core_parts) < 3:
        core_parts.append(0)

    if not pre_str:
        return (tuple(core_parts), 1, ())

    pre_parts: List[Tuple[int, Union[int, str]]] = []
    for token in pre_str.split("."):
        if token.isdigit():
            pre_parts.append((0, int(token)))
        else:
            pre_parts.append((1, token.lower()))
    return (tuple(core_parts), 0, tuple(pre_parts))


def is_newer_version(latest: str, current: str) -> bool:
    """Returns True if `latest` semver is strictly newer than `current`."""
    if not latest:
        return False
    return parse_semver(latest) > parse_semver(current)


def is_release_eligible(
    latest: str,
    current: str,
    is_prerelease: bool = False,
    include_minor: bool = False,
    include_beta: bool = False,
) -> bool:
    """Applies channel policy: major-only stable by default, optional minor and beta."""
    if not latest:
        return False
    l_core, l_stable_flag, _ = parse_semver(latest)
    c_core, _, _ = parse_semver(current)
    effective_prerelease = bool(is_prerelease or l_stable_flag == 0)
    if effective_prerelease and not include_beta:
        return False
    if not is_newer_version(latest, current):
        return False
    if not effective_prerelease and not include_minor:
        if (l_core[0] if l_core else 0) <= (c_core[0] if c_core else 0):
            return False
    return True


def is_docker() -> bool:
    """Returns True when running inside a Docker container."""
    return Path("/.dockerenv").exists()


def _is_debian_like_linux() -> bool:
    """Returns True only on Debian/Ubuntu derivatives where .deb packages apply."""
    os_release = Path("/etc/os-release")
    if os_release.exists():
        try:
            text = os_release.read_text(encoding="utf-8", errors="ignore").lower()
            for line in text.splitlines():
                if line.startswith(("id=", "id_like=")):
                    val = line.split("=", 1)[1].strip().strip('"').strip("'")
                    tokens = set(val.replace(",", " ").split())
                    if tokens & {"debian", "ubuntu", "linuxmint", "pop", "raspbian"}:
                        return True
                    if line.startswith("id=") and val in {"arch", "manjaro", "endeavouros", "fedora", "rhel", "centos", "alpine", "opensuse", "nixos"}:
                        return False
        except OSError:
            pass
    return Path("/etc/debian_version").exists()


def _manifest_candidates() -> List[Path]:
    """Returns ordered candidate paths for install.json."""
    env_override = os.getenv("TPOTG_INSTALL_MANIFEST", "").strip()
    if env_override:
        return [Path(env_override).expanduser()]

    raw_candidates = [
        Path(sys.executable).resolve().parent / INSTALL_MANIFEST_FILENAME,
        Path(config.ROOT_DIR) / INSTALL_MANIFEST_FILENAME,
        Path(config.BACKEND_DIR) / INSTALL_MANIFEST_FILENAME,
    ]
    seen: set = set()
    unique: List[Path] = []
    for candidate in raw_candidates:
        if candidate not in seen:
            seen.add(candidate)
            unique.append(candidate)
    return unique


def read_install_manifest(manifest_path: Optional[Union[str, Path]] = None) -> Optional[Dict[str, Any]]:
    """Reads install.json manifest if present and valid."""
    candidates = [Path(manifest_path).expanduser()] if manifest_path is not None else _manifest_candidates()
    for path in candidates:
        if not path.is_file():
            continue
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, ValueError, TypeError) as exc:
            logger.warning("Ignoring invalid install manifest at %s: %s", path, exc)
            continue
        if not isinstance(data, dict):
            continue
        method = str(data.get("method") or "").strip().lower()
        if method in VALID_INSTALL_METHODS:
            normalized = dict(data)
            normalized["method"] = method
            normalized["manifest_path"] = str(path)
            return normalized
        logger.warning("Ignoring install manifest with unrecognized method %r at %s", data.get("method"), path)
    return None


def _is_source_git_checkout() -> bool:
    """Returns True when running from a git source checkout with `git` available."""
    return (Path(config.ROOT_DIR) / ".git").exists() and shutil.which("git") is not None


def detect_install_method(
    platform_name: Optional[str] = None,
    is_appimage: Optional[bool] = None,
    has_dpkg: Optional[bool] = None,
    in_docker: Optional[bool] = None,
    manifest_path: Optional[Union[str, Path]] = None,
) -> str:
    """Detects how the application is installed via install.json manifest with runtime fallback."""
    docker_env = is_docker() if in_docker is None else in_docker
    if docker_env:
        return "docker"

    manifest = read_install_manifest(manifest_path=manifest_path)
    if manifest is not None:
        return str(manifest["method"])

    plat = platform_name or detect_platform()
    if plat == "linux":
        running_appimage = bool(os.getenv("APPIMAGE")) if is_appimage is None else is_appimage
        if running_appimage:
            return "appimage"
        if is_appimage is not True and has_dpkg is not True and _is_source_git_checkout():
            return "source_git"
        if has_dpkg is True:
            return "deb"
        if has_dpkg is None and _is_debian_like_linux() and shutil.which("dpkg") is not None:
            return "deb"
        return "portable"
    if plat == "windows":
        if _is_source_git_checkout():
            return "source_git"
        if os.getenv("TPOTG_PORTABLE_DIR", "").strip():
            return "windows_portable"
        return "windows_installer"
    if plat == "darwin":
        if _is_source_git_checkout():
            return "source_git"
        return "macos_dmg"
    return "unknown"


def detect_platform() -> str:
    """Detects normalized runtime OS ('linux', 'windows', 'darwin')."""
    if sys.platform.startswith("linux"):
        return "linux"
    if sys.platform == "win32":
        return "windows"
    if sys.platform == "darwin":
        return "darwin"
    return platform.system().lower()


def detect_arch() -> str:
    """Detects normalized CPU architecture ('amd64', 'arm64', or raw machine)."""
    machine = platform.machine().lower()
    if machine in ("x86_64", "amd64"):
        return "amd64"
    if machine in ("aarch64", "arm64"):
        return "arm64"
    return machine


def _matches_arch(filename: str, arch: str) -> bool:
    lower_name = filename.lower()
    aliases = _ARCH_ALIASES.get(arch, (arch,))
    return any(alias in lower_name for alias in aliases)


def _find_matching_asset(
    assets: List[Dict[str, Any]],
    suffixes: Tuple[str, ...],
    arch: str,
) -> Optional[Dict[str, Any]]:
    for suffix in suffixes:
        candidates = [
            a for a in assets
            if str(a.get("name", "")).lower().endswith(suffix.lower())
        ]
        if not candidates:
            continue
        arch_matched = [a for a in candidates if _matches_arch(str(a.get("name", "")), arch)]
        chosen = arch_matched[0] if arch_matched else candidates[0]
        return {
            "name": chosen.get("name", ""),
            "url": chosen.get("browser_download_url", ""),
            "size": chosen.get("size", 0),
        }
    return None


def select_asset(
    assets: List[Dict[str, Any]],
    platform_name: str,
    arch: str,
    is_appimage: Optional[bool] = None,
    has_dpkg: Optional[bool] = None,
    in_docker: Optional[bool] = None,
    install_method: Optional[str] = None,
) -> Tuple[Optional[Dict[str, Any]], Optional[str]]:
    """Selects the best matching release asset and SHA256SUMS.txt URL for the runtime."""
    sha256sums_url: Optional[str] = None
    for asset in assets:
        if str(asset.get("name", "")).lower() == "sha256sums.txt":
            sha256sums_url = asset.get("browser_download_url")
            break

    docker_env = is_docker() if in_docker is None else in_docker
    if docker_env or install_method in ("docker", "source_git"):
        return None, sha256sums_url

    if platform_name == "linux":
        if install_method == "appimage":
            suffixes: Tuple[str, ...] = (".appimage", ".deb", "-portable.tar.gz", ".tar.gz")
        elif install_method == "deb":
            suffixes = (".deb", "-portable.tar.gz", ".tar.gz")
        elif install_method == "portable":
            suffixes = ("-portable.tar.gz", ".tar.gz")
        else:
            running_appimage = bool(os.getenv("APPIMAGE")) if is_appimage is None else is_appimage
            if has_dpkg is not None:
                dpkg_available = has_dpkg
            else:
                dpkg_available = _is_debian_like_linux() and (shutil.which("dpkg") is not None)
            if running_appimage:
                suffixes = (".appimage", ".deb", "-portable.tar.gz", ".tar.gz")
            elif dpkg_available:
                suffixes = (".deb", "-portable.tar.gz", ".tar.gz")
            else:
                suffixes = ("-portable.tar.gz", ".tar.gz")
        return _find_matching_asset(assets, suffixes, arch), sha256sums_url

    if platform_name == "windows":
        if install_method == "windows_portable":
            suffixes = ("-portable.zip", ".zip")
        else:
            suffixes = ("-setup.exe", ".exe", "-portable.zip", ".zip")
        return _find_matching_asset(assets, suffixes, arch), sha256sums_url

    if platform_name == "darwin":
        return _find_matching_asset(assets, (".dmg",), arch), sha256sums_url

    return None, sha256sums_url


def parse_sha256sums(content: str, filename: str) -> Optional[str]:
    """Extracts the expected SHA256 hex digest for `filename` from SHA256SUMS.txt."""
    target = Path(filename).name
    for raw_line in content.splitlines():
        line = raw_line.strip()
        if not line or line.startswith("#"):
            continue
        parts = line.split(None, 1)
        if len(parts) != 2:
            continue
        digest, entry_name = parts
        entry_clean = Path(entry_name.lstrip("*").strip()).name
        if entry_clean == target:
            return digest.lower()
    return None


def compute_sha256(file_path: Path) -> str:
    """Computes the SHA256 hex digest of a file."""
    hasher = hashlib.sha256()
    with open(file_path, "rb") as f:
        while True:
            chunk = f.read(65536)
            if not chunk:
                break
            hasher.update(chunk)
    return hasher.hexdigest().lower()


async def check_for_update(
    force: bool = False,
    include_minor: Optional[bool] = None,
    include_beta: Optional[bool] = None,
) -> Dict[str, Any]:
    """Checks GitHub Releases for a newer version, using a 5-minute TTL cache."""
    prefs = get_update_preferences()
    eff_minor = prefs["include_minor"] if include_minor is None else bool(include_minor)
    eff_beta = prefs["include_beta"] if include_beta is None else bool(include_beta)
    cache_key = (eff_minor, eff_beta)

    now = time.monotonic()
    if (
        not force
        and _update_cache["data"] is not None
        and _update_cache.get("key") == cache_key
        and (now - _update_cache["timestamp"]) < CACHE_TTL_SECONDS
    ):
        return dict(_update_cache["data"])

    current_version = config.APP_VERSION
    platform_name = detect_platform()
    arch = detect_arch()
    docker_env = is_docker()
    api_url = (
        f"https://api.github.com/repos/{config.GITHUB_REPO}/releases?per_page=15"
        if eff_beta
        else f"https://api.github.com/repos/{config.GITHUB_REPO}/releases/latest"
    )

    headers = {
        "Accept": "application/vnd.github+json",
        "User-Agent": f"Velt-Updater/{current_version}",
    }

    async with httpx.AsyncClient(timeout=15.0, follow_redirects=True) as client:
        resp = await client.get(api_url, headers=headers)
        resp.raise_for_status()
        payload = resp.json()

    candidates: List[Dict[str, Any]] = []
    if isinstance(payload, list):
        candidates = [r for r in payload if isinstance(r, dict) and not r.get("draft")]
    elif isinstance(payload, dict) and not payload.get("draft"):
        candidates = [payload]

    chosen_release: Optional[Dict[str, Any]] = None
    best_observed: Optional[Dict[str, Any]] = None
    for rel in candidates:
        rel_tag = str(rel.get("tag_name") or "").strip()
        if not rel_tag:
            continue
        rel_ver = rel_tag.lstrip("vV")
        if best_observed is None or parse_semver(rel_ver) > parse_semver(str(best_observed.get("tag_name") or "").lstrip("vV")):
            best_observed = rel
        if is_release_eligible(
            rel_ver,
            current_version,
            is_prerelease=bool(rel.get("prerelease", False)),
            include_minor=eff_minor,
            include_beta=eff_beta,
        ):
            if chosen_release is None or parse_semver(rel_ver) > parse_semver(str(chosen_release.get("tag_name") or "").lstrip("vV")):
                chosen_release = rel

    release = chosen_release or best_observed or {}
    tag_name = str(release.get("tag_name") or "").strip()
    latest_version = tag_name.lstrip("vV")
    assets = release.get("assets") or []
    manifest = None if docker_env else read_install_manifest()
    install_method_source = "manifest" if manifest is not None else "detected"
    install_method = detect_install_method(platform_name, in_docker=docker_env)
    if install_method == "source_git":
        asset, sha256sums_url = None, None
        can_auto_install = True
    else:
        asset, sha256sums_url = select_asset(
            assets,
            platform_name,
            arch,
            in_docker=docker_env,
            install_method=install_method if manifest is not None else None,
        )
        asset_name_lower = str((asset or {}).get("name") or "").lower()
        if not docker_env and asset:
            if asset_name_lower.endswith(".tar.gz"):
                install_method = "portable"
            elif asset_name_lower.endswith(".zip"):
                install_method = "windows_portable" if platform_name == "windows" else "portable"

        can_auto_install = bool(
            not docker_env
            and asset
            and install_method != "unknown"
            and (
                install_method in ("appimage", "portable", "windows_installer", "windows_portable", "macos_dmg")
                or (install_method == "deb" and asset_name_lower.endswith(".deb"))
            )
        )

    result: Dict[str, Any] = {
        "current_version": current_version,
        "latest_version": latest_version,
        "tag_name": tag_name,
        "update_available": chosen_release is not None,
        "include_minor": eff_minor,
        "include_beta": eff_beta,
        "release_name": release.get("name") or tag_name,
        "release_notes": release.get("body") or "",
        "release_url": release.get("html_url") or "",
        "published_at": release.get("published_at") or "",
        "platform": platform_name,
        "arch": arch,
        "is_docker": docker_env,
        "install_method": install_method,
        "install_method_source": install_method_source,
        "can_auto_install": can_auto_install,
        "asset": asset,
        "sha256sums_url": sha256sums_url,
    }

    _update_cache["timestamp"] = now
    _update_cache["data"] = result
    _update_cache["key"] = cache_key
    return dict(result)


async def _download_file(client: httpx.AsyncClient, url: str, dest: Path) -> None:
    async with client.stream("GET", url) as resp:
        resp.raise_for_status()
        with open(dest, "wb") as f:
            async for chunk in resp.aiter_bytes(chunk_size=65536):
                f.write(chunk)


def build_relaunch_command() -> Optional[List[str]]:
    """Builds the command used to relaunch the current application after an update."""
    appimage = os.getenv("APPIMAGE", "").strip()
    if appimage:
        return [appimage, *sys.argv[1:]]
    if getattr(sys, "frozen", False):
        return [sys.executable, *sys.argv[1:]]
    if sys.executable and sys.argv:
        return [sys.executable, *sys.argv]
    return None


def _resolve_portable_target_dir() -> Optional[Path]:
    """Resolves the target directory for portable archive updates."""
    env_dir = os.getenv("TPOTG_PORTABLE_DIR", "").strip()
    if env_dir:
        return Path(env_dir).expanduser().resolve()
    if getattr(sys, "frozen", False):
        return Path(sys.executable).resolve().parent
    return None


def _is_within_directory(root: Path, target: Path) -> bool:
    """Returns True if `target` resolves inside `root`."""
    try:
        target.resolve().relative_to(root.resolve())
        return True
    except ValueError:
        return False


def _safe_extract_tar_gz(asset_path: Path, extract_dir: Path) -> Path:
    """Safely extracts a .tar.gz archive, blocking path traversal and escaping links."""
    extract_dir.mkdir(parents=True, exist_ok=True)
    with tarfile.open(asset_path, "r:gz") as tf:
        for member in tf.getmembers():
            member_path = extract_dir / member.name
            if not _is_within_directory(extract_dir, member_path):
                raise ValueError(f"Unsafe archive entry path: {member.name}")
            if member.issym() or member.islnk():
                link_target = (member_path.parent / member.linkname) if not os.path.isabs(member.linkname) else Path(member.linkname)
                if not _is_within_directory(extract_dir, link_target):
                    raise ValueError(f"Unsafe archive link target: {member.name} -> {member.linkname}")
        tf.extractall(extract_dir)
    return extract_dir


def _safe_extract_zip(asset_path: Path, extract_dir: Path) -> Path:
    """Safely extracts a .zip archive, blocking path traversal entries."""
    extract_dir.mkdir(parents=True, exist_ok=True)
    with zipfile.ZipFile(asset_path, "r") as zf:
        for info in zf.infolist():
            member_path = extract_dir / info.filename
            if not _is_within_directory(extract_dir, member_path):
                raise ValueError(f"Unsafe archive entry path: {info.filename}")
        zf.extractall(extract_dir)
    return extract_dir


def _write_posix_portable_helper(
    script_path: Path,
    extract_dir: Path,
    target_dir: Path,
    relaunch_cmd: Optional[List[str]] = None,
) -> Path:
    """Writes a POSIX shell helper script to swap extracted portable files and relaunch."""
    lines = [
        "#!/bin/sh",
        "set -e",
        'WAIT_PID="${1:-}"',
        'if [ -n "$WAIT_PID" ]; then',
        '  i=0',
        '  while kill -0 "$WAIT_PID" 2>/dev/null && [ "$i" -lt 60 ]; do',
        '    sleep 0.5',
        '    i=$((i + 1))',
        '  done',
        "fi",
        f"mkdir -p {shlex.quote(str(target_dir))}",
        f"cp -rf {shlex.quote(str(extract_dir))}/. {shlex.quote(str(target_dir))}/",
    ]
    if relaunch_cmd:
        quoted_cmd = " ".join(shlex.quote(part) for part in relaunch_cmd)
        lines.append(f"nohup {quoted_cmd} >/dev/null 2>&1 &")
    script_path.write_text("\n".join(lines) + "\n", encoding="utf-8")
    os.chmod(script_path, 0o755)
    return script_path


def _write_windows_portable_helper(
    script_path: Path,
    extract_dir: Path,
    target_dir: Path,
    relaunch_cmd: Optional[List[str]] = None,
) -> Path:
    """Writes a Windows .cmd helper script to swap extracted portable files after exit and relaunch."""
    lines = [
        "@echo off",
        "setlocal",
        "set WAIT_PID=%~1",
        "if not \"%WAIT_PID%\"==\"\" (",
        "  for /l %%i in (1,1,60) do (",
        "    tasklist /FI \"PID eq %WAIT_PID%\" 2>NUL | find /I \"%WAIT_PID%\" >NUL",
        "    if errorlevel 1 goto copy_files",
        "    ping -n 2 127.0.0.1 >NUL",
        "  )",
        ")",
        ":copy_files",
        f'if not exist "{target_dir}" mkdir "{target_dir}"',
        f'robocopy "{extract_dir}" "{target_dir}" /E /IS /IT /NFL /NDL /NJH /NJS /NC /NS >NUL',
        "if errorlevel 8 exit /b %errorlevel%",
    ]
    if relaunch_cmd:
        quoted_cmd = " ".join(f'"{part}"' if " " in part else part for part in relaunch_cmd)
        lines.append(f'start "" {quoted_cmd}')
    script_path.write_text("\r\n".join(lines) + "\r\n", encoding="utf-8")
    return script_path


def _spawn_detached(cmd: List[str]) -> None:
    """Spawns a detached background process across Linux/macOS/Windows."""
    if sys.platform == "win32":
        flags = getattr(subprocess, "DETACHED_PROCESS", 0) | getattr(subprocess, "CREATE_NEW_PROCESS_GROUP", 0)
        subprocess.Popen(cmd, creationflags=flags, close_fds=True)
    else:
        subprocess.Popen(cmd, close_fds=True, start_new_session=True)


def _install_deb(asset_path: Path) -> Dict[str, Any]:
    has_display = bool(os.getenv("DISPLAY") or os.getenv("WAYLAND_DISPLAY"))
    commands: List[List[str]] = []
    if has_display and shutil.which("pkexec"):
        commands.append(["pkexec", "dpkg", "-i", str(asset_path)])
    if shutil.which("sudo"):
        commands.append(["sudo", "-n", "dpkg", "-i", str(asset_path)])

    for cmd in commands:
        try:
            proc = subprocess.run(cmd, capture_output=True, text=True, timeout=120)
            if proc.returncode == 0:
                relaunch_cmd = build_relaunch_command()
                set_pending_restart({
                    "method": "deb",
                    "path": str(asset_path),
                    "relaunch_cmd": relaunch_cmd,
                    "helper_script": None,
                })
                return {
                    "status": "installed",
                    "path": str(asset_path),
                    "restart_required": True,
                    "can_restart_now": bool(relaunch_cmd),
                    "relaunch_cmd": relaunch_cmd,
                    "helper_status": "ready" if relaunch_cmd else "manual",
                    "message": "Package installed successfully. Restart now or later to apply.",
                }
        except Exception as exc:
            logger.warning("Elevation command %s failed: %s", cmd[0], exc)

    manual_cmd = f"sudo dpkg -i {asset_path}"
    return {
        "status": "downloaded_only",
        "path": str(asset_path),
        "command": manual_cmd,
        "restart_required": False,
        "can_restart_now": False,
        "helper_status": "manual",
        "message": f"Update downloaded and verified. Run: {manual_cmd}",
    }


def _install_appimage(asset_path: Path) -> Dict[str, Any]:
    os.chmod(asset_path, 0o755)
    current_appimage = os.getenv("APPIMAGE", "").strip()
    if current_appimage:
        target = Path(current_appimage)
        tmp_target = target.with_name(f".{target.name}.new")
        shutil.copy2(asset_path, tmp_target)
        os.chmod(tmp_target, 0o755)
        os.replace(tmp_target, target)
        relaunch_cmd = build_relaunch_command()
        set_pending_restart({
            "method": "appimage",
            "path": str(target),
            "relaunch_cmd": relaunch_cmd,
            "helper_script": None,
        })
        return {
            "status": "installed",
            "path": str(target),
            "restart_required": True,
            "can_restart_now": bool(relaunch_cmd),
            "relaunch_cmd": relaunch_cmd,
            "helper_status": "ready" if relaunch_cmd else "manual",
            "message": "AppImage replaced atomically. Restart now or later to apply.",
        }
    return {
        "status": "downloaded_only",
        "path": str(asset_path),
        "restart_required": False,
        "can_restart_now": False,
        "helper_status": "manual",
        "message": f"AppImage downloaded and marked executable at {asset_path}",
    }


def _install_portable_tar_gz(asset_path: Path) -> Dict[str, Any]:
    extract_dir = _safe_extract_tar_gz(asset_path, asset_path.parent / "extracted")
    target_dir = _resolve_portable_target_dir()
    if target_dir is not None:
        relaunch_cmd = build_relaunch_command()
        helper_path = _write_posix_portable_helper(
            asset_path.parent / "apply_update.sh",
            extract_dir=extract_dir,
            target_dir=target_dir,
            relaunch_cmd=relaunch_cmd,
        )
        set_pending_restart({
            "method": "portable",
            "path": str(target_dir),
            "extract_dir": str(extract_dir),
            "helper_script": str(helper_path),
            "relaunch_cmd": relaunch_cmd,
        })
        return {
            "status": "installed",
            "path": str(target_dir),
            "extract_dir": str(extract_dir),
            "helper_script": str(helper_path),
            "restart_required": True,
            "can_restart_now": True,
            "relaunch_cmd": relaunch_cmd,
            "helper_status": "staged",
            "message": f"Portable update staged for {target_dir}. Restart now or later to apply.",
        }

    return {
        "status": "installed",
        "path": str(extract_dir),
        "extract_dir": str(extract_dir),
        "restart_required": True,
        "can_restart_now": False,
        "relaunch_cmd": None,
        "helper_status": "manual",
        "message": f"Portable update downloaded, verified, and extracted to {extract_dir}.",
    }


def _install_portable_zip(asset_path: Path) -> Dict[str, Any]:
    extract_dir = _safe_extract_zip(asset_path, asset_path.parent / "extracted")
    target_dir = _resolve_portable_target_dir()
    if target_dir is not None:
        relaunch_cmd = build_relaunch_command()
        helper_path = _write_windows_portable_helper(
            asset_path.parent / "apply_update.cmd",
            extract_dir=extract_dir,
            target_dir=target_dir,
            relaunch_cmd=relaunch_cmd,
        )
        set_pending_restart({
            "method": "windows_portable",
            "path": str(target_dir),
            "extract_dir": str(extract_dir),
            "helper_script": str(helper_path),
            "relaunch_cmd": relaunch_cmd,
        })
        return {
            "status": "installed",
            "path": str(target_dir),
            "extract_dir": str(extract_dir),
            "helper_script": str(helper_path),
            "restart_required": True,
            "can_restart_now": True,
            "relaunch_cmd": relaunch_cmd,
            "helper_status": "staged",
            "message": f"Portable Windows update staged for {target_dir}. Restart now or later to apply.",
        }

    return {
        "status": "installed",
        "path": str(extract_dir),
        "extract_dir": str(extract_dir),
        "restart_required": True,
        "can_restart_now": False,
        "relaunch_cmd": None,
        "helper_status": "manual",
        "message": f"Portable archive downloaded, verified, and extracted to {extract_dir}.",
    }


def trigger_restart(
    delay_seconds: float = 0.5,
    exit_fn: Optional[Callable[[], None]] = None,
) -> Dict[str, Any]:
    """Triggers a clean stop and relaunch (or staged portable helper swap) to apply an update."""
    if is_docker():
        return {
            "status": "docker_manual",
            "restarting": False,
            "helper_status": "manual",
            "command": DOCKER_PULL_COMMAND,
            "message": f"Run: {DOCKER_PULL_COMMAND}",
        }

    pending = get_pending_restart()
    helper_script = pending.get("helper_script")
    pid = os.getpid()

    if helper_script and Path(helper_script).is_file():
        script_str = str(helper_script)
        if detect_platform() == "windows" or script_str.lower().endswith(".cmd"):
            cmd = ["cmd.exe", "/c", script_str, str(pid)]
        else:
            cmd = ["sh", script_str, str(pid)]
        _spawn_detached(cmd)
        helper_status = "launched"
    else:
        relaunch_cmd = pending.get("relaunch_cmd") or build_relaunch_command()
        if not relaunch_cmd:
            return {
                "status": "manual_restart_required",
                "restarting": False,
                "helper_status": "manual",
                "message": "Automatic relaunch is unavailable. Please restart the application manually.",
            }
        wait_secs = max(0.2, float(delay_seconds) + 0.5)
        relaunch_wrapper = [
            sys.executable,
            "-c",
            (
                "import time, subprocess, sys; "
                "time.sleep(float(sys.argv[1])); "
                "subprocess.Popen(sys.argv[2:], close_fds=True)"
            ),
            str(wait_secs),
            *relaunch_cmd,
        ]
        _spawn_detached(relaunch_wrapper)
        helper_status = "launched"

    clear_pending_restart()

    if exit_fn is not None:
        exit_fn()
    else:
        def _delayed_exit() -> None:
            time.sleep(max(0.1, float(delay_seconds)))
            try:
                os.kill(pid, signal.SIGTERM)
            except Exception as exc:
                logger.warning("Failed to send SIGTERM for restart: %s", exc)

        threading.Thread(target=_delayed_exit, daemon=True, name="updater-restart").start()

    return {
        "status": "restarting",
        "restarting": True,
        "helper_status": helper_status,
        "message": "Restarting application to apply update...",
    }


def _install_source_git() -> Dict[str, Any]:
    """Updates a git source checkout via `git pull --ff-only` and refreshes changed lockfiles."""
    repo_root = Path(config.ROOT_DIR)
    try:
        status_proc = subprocess.run(
            ["git", "status", "--porcelain"],
            cwd=str(repo_root),
            capture_output=True,
            text=True,
            timeout=30,
        )
    except Exception as exc:
        return {
            "status": "error",
            "install_method": "source_git",
            "restart_required": False,
            "can_restart_now": False,
            "message": f"Failed to inspect git working tree: {exc}",
        }

    if status_proc.returncode != 0:
        err = (status_proc.stderr or status_proc.stdout or "").strip()
        return {
            "status": "error",
            "install_method": "source_git",
            "restart_required": False,
            "can_restart_now": False,
            "message": f"git status failed: {err}",
        }

    if (status_proc.stdout or "").strip():
        return {
            "status": "dirty_working_tree",
            "install_method": "source_git",
            "restart_required": False,
            "can_restart_now": False,
            "message": "Working tree has uncommitted changes. Commit or stash them before updating.",
        }

    try:
        before_proc = subprocess.run(
            ["git", "rev-parse", "HEAD"],
            cwd=str(repo_root),
            capture_output=True,
            text=True,
            timeout=15,
        )
        before = (before_proc.stdout or "").strip() if before_proc.returncode == 0 else ""

        pull_proc = subprocess.run(
            ["git", "pull", "--ff-only"],
            cwd=str(repo_root),
            capture_output=True,
            text=True,
            timeout=180,
        )
        if pull_proc.returncode != 0:
            err = (pull_proc.stderr or pull_proc.stdout or "").strip()
            return {
                "status": "error",
                "install_method": "source_git",
                "restart_required": False,
                "can_restart_now": False,
                "message": f"git pull --ff-only failed: {err}",
            }

        after_proc = subprocess.run(
            ["git", "rev-parse", "HEAD"],
            cwd=str(repo_root),
            capture_output=True,
            text=True,
            timeout=15,
        )
        after = (after_proc.stdout or "").strip() if after_proc.returncode == 0 else ""
    except Exception as exc:
        return {
            "status": "error",
            "install_method": "source_git",
            "restart_required": False,
            "can_restart_now": False,
            "message": f"Git update failed: {exc}",
        }

    updated_commits = bool(before and after and before != after)
    dep_notes: List[str] = []
    if updated_commits:
        try:
            diff_proc = subprocess.run(
                ["git", "diff", "--name-only", before, after],
                cwd=str(repo_root),
                capture_output=True,
                text=True,
                timeout=30,
            )
            changed_files = {
                line.strip().replace("\\", "/")
                for line in (diff_proc.stdout or "").splitlines()
                if line.strip()
            } if diff_proc.returncode == 0 else set()
        except Exception as exc:
            logger.warning("Failed to inspect git diff after pull: %s", exc)
            changed_files = set()

        req_file = repo_root / "backend" / "requirements.txt"
        if "backend/requirements.txt" in changed_files and req_file.is_file():
            try:
                pip_proc = subprocess.run(
                    [sys.executable, "-m", "pip", "install", "-r", str(req_file)],
                    cwd=str(repo_root),
                    capture_output=True,
                    text=True,
                    timeout=300,
                )
                if pip_proc.returncode == 0:
                    dep_notes.append("Python dependencies updated.")
                else:
                    dep_notes.append("Python dependency update failed (run pip install manually).")
            except Exception as exc:
                dep_notes.append(f"Python dependency update failed: {exc}")

        frontend_dir = repo_root / "frontend"
        if (
            ("frontend/package-lock.json" in changed_files or "frontend/package.json" in changed_files)
            and frontend_dir.is_dir()
            and shutil.which("npm") is not None
        ):
            try:
                npm_proc = subprocess.run(
                    ["npm", "ci"],
                    cwd=str(frontend_dir),
                    capture_output=True,
                    text=True,
                    timeout=300,
                )
                if npm_proc.returncode != 0:
                    npm_proc = subprocess.run(
                        ["npm", "install"],
                        cwd=str(frontend_dir),
                        capture_output=True,
                        text=True,
                        timeout=300,
                    )
                if npm_proc.returncode == 0:
                    dep_notes.append("Frontend dependencies updated.")
                else:
                    dep_notes.append("Frontend dependency update failed (run npm install manually).")
            except Exception as exc:
                dep_notes.append(f"Frontend dependency update failed: {exc}")

    relaunch_cmd = build_relaunch_command()
    set_pending_restart({
        "method": "source_git",
        "path": str(repo_root),
        "relaunch_cmd": relaunch_cmd,
        "helper_script": None,
    })

    base_msg = (
        "Git source checkout updated via fast-forward pull."
        if updated_commits
        else "Git source checkout is already up to date with tracking branch."
    )
    if dep_notes:
        base_msg = f"{base_msg} {' '.join(dep_notes)}"
    return {
        "status": "installed",
        "install_method": "source_git",
        "restart_required": True,
        "can_restart_now": bool(relaunch_cmd),
        "relaunch_cmd": relaunch_cmd,
        "helper_status": "source_git",
        "updated_commits": updated_commits,
        "message": f"{base_msg} Restart now or later to apply.",
    }


async def install_update() -> Dict[str, Any]:
    """Downloads, verifies SHA256, and triggers platform-appropriate update installation."""
    if is_docker():
        return {
            "status": "docker_manual",
            "current_version": config.APP_VERSION,
            "message": f"Run: {DOCKER_PULL_COMMAND}",
            "command": DOCKER_PULL_COMMAND,
        }

    info = await check_for_update(force=True)
    if not info.get("update_available"):
        return {
            "status": "up_to_date",
            "current_version": config.APP_VERSION,
            "latest_version": info.get("latest_version"),
            "message": "Already running the latest version.",
        }

    if info.get("install_method") == "source_git":
        return _install_source_git()

    asset = info.get("asset")
    if not asset or not asset.get("url"):
        return {
            "status": "no_asset",
            "current_version": config.APP_VERSION,
            "latest_version": info.get("latest_version"),
            "message": f"No compatible release asset found for {info['platform']}/{info['arch']}.",
        }

    asset_url = str(asset["url"])
    from urllib.parse import urlparse
    parsed_asset_url = urlparse(asset_url)
    if parsed_asset_url.scheme != "https":
        raise ValueError(f"Refusing non-HTTPS update asset URL: {asset_url}")

    tmp_dir = Path(tempfile.mkdtemp(prefix="tpotg_update_"))
    asset_name = Path(str(asset["name"])).name
    asset_path = tmp_dir / asset_name

    headers = {"User-Agent": f"Velt-Updater/{config.APP_VERSION}"}
    try:
        async with httpx.AsyncClient(timeout=120.0, follow_redirects=True, headers=headers) as client:
            await _download_file(client, asset_url, asset_path)

            sha256sums_url = info.get("sha256sums_url")
            if not sha256sums_url:
                raise ValueError(
                    f"Missing SHA256SUMS.txt for {asset_name}; refusing unverified update installation."
                )
            if urlparse(str(sha256sums_url)).scheme != "https":
                raise ValueError(f"Refusing non-HTTPS checksum URL: {sha256sums_url}")
            sums_resp = await client.get(sha256sums_url)
            sums_resp.raise_for_status()
            expected_hash = parse_sha256sums(sums_resp.text, asset_name)
            actual_hash = compute_sha256(asset_path)
            if not expected_hash or actual_hash != expected_hash:
                raise ValueError(
                    f"SHA256 verification failed for {asset_name}: "
                    f"expected {expected_hash or '<missing>'}, got {actual_hash}"
                )
    except Exception:
        shutil.rmtree(tmp_dir, ignore_errors=True)
        raise

    lower_name = asset_name.lower()
    plat = info["platform"]

    if plat == "linux":
        if lower_name.endswith(".deb"):
            return _install_deb(asset_path)
        if lower_name.endswith(".appimage"):
            return _install_appimage(asset_path)
        if lower_name.endswith(".tar.gz"):
            return _install_portable_tar_gz(asset_path)
        return {
            "status": "downloaded_only",
            "path": str(asset_path),
            "command": f"tar -xzf {asset_path}",
            "message": f"Portable archive downloaded and verified at {asset_path}",
        }

    if plat == "windows":
        if lower_name.endswith(".exe"):
            flags = getattr(subprocess, "DETACHED_PROCESS", 0) | getattr(subprocess, "CREATE_NEW_PROCESS_GROUP", 0)
            subprocess.Popen([str(asset_path), "/SILENT"], creationflags=flags, close_fds=True)
            relaunch_cmd = build_relaunch_command()
            set_pending_restart({
                "method": "windows_installer",
                "path": str(asset_path),
                "relaunch_cmd": relaunch_cmd,
                "helper_script": None,
            })
            return {
                "status": "installing",
                "path": str(asset_path),
                "restart_required": True,
                "can_restart_now": bool(relaunch_cmd),
                "relaunch_cmd": relaunch_cmd,
                "helper_status": "launched",
                "message": "Windows installer launched silently. Restart now or later to complete.",
            }
        if lower_name.endswith(".zip"):
            return _install_portable_zip(asset_path)
        return {
            "status": "downloaded_only",
            "path": str(asset_path),
            "restart_required": False,
            "can_restart_now": False,
            "helper_status": "manual",
            "message": f"Portable archive downloaded and verified at {asset_path}",
        }

    if plat == "darwin":
        subprocess.Popen(["open", str(asset_path)], close_fds=True, start_new_session=True)
        return {
            "status": "installing",
            "path": str(asset_path),
            "restart_required": False,
            "can_restart_now": False,
            "helper_status": "manual",
            "message": "Opened macOS disk image. Drag the app to Applications to complete the update.",
        }

    return {
        "status": "downloaded_only",
        "path": str(asset_path),
        "restart_required": False,
        "can_restart_now": False,
        "helper_status": "manual",
        "message": f"Update downloaded to {asset_path}",
    }
