#!/usr/bin/env python3
"""Compute the next SemVer release version from git tags and Conventional Commits."""

from __future__ import annotations

import re
import subprocess
import sys
from pathlib import Path
from typing import Iterable, Optional, Tuple

_SEMVER_RE = re.compile(r"^v?(\d+)\.(\d+)\.(\d+)$")
_VERSION_CODE_RE = re.compile(r"^v?(\d+)\.(\d+)\.(\d+)(?:-(?:beta|rc)\.(\d+))?$")
_MAJOR_RE = re.compile(r"(?:^[a-z0-9_-]+(?:\([^)]+\))?!:|BREAKING CHANGE\b|\[major\])", re.IGNORECASE | re.MULTILINE)
_MINOR_RE = re.compile(r"^feat(?:\([^)]+\))?:", re.IGNORECASE | re.MULTILINE)


def parse_semver(raw: str) -> Tuple[int, int, int]:
    m = _SEMVER_RE.match((raw or "").strip())
    if not m:
        raise ValueError(f"Invalid SemVer string: {raw!r}")
    return int(m.group(1)), int(m.group(2)), int(m.group(3))


def bump_semver(base: Tuple[int, int, int], commits: Iterable[str]) -> Tuple[int, int, int]:
    major, minor, patch = base
    saw_major = False
    saw_minor = False
    for msg in commits:
        if not msg:
            continue
        if _MAJOR_RE.search(msg):
            saw_major = True
            break
        if _MINOR_RE.search(msg):
            saw_minor = True
    if saw_major:
        return major + 1, 0, 0
    if saw_minor:
        return major, minor + 1, 0
    return major, minor, patch + 1


def _latest_v_tag(repo_root: Path) -> Optional[str]:
    try:
        out = subprocess.check_output(
            ["git", "tag", "-l", "v*", "--sort=-v:refname"],
            cwd=str(repo_root),
            stderr=subprocess.DEVNULL,
            text=True,
        )
        for line in out.splitlines():
            line = line.strip()
            if _SEMVER_RE.match(line):
                return line
    except Exception:
        pass
    return None


def _commits_since(repo_root: Path, base_tag: Optional[str]) -> list[str]:
    rev_range = f"{base_tag}..HEAD" if base_tag else "HEAD~1..HEAD"
    try:
        out = subprocess.check_output(
            ["git", "log", rev_range, "--format=%s%n%b%n---END---"],
            cwd=str(repo_root),
            stderr=subprocess.DEVNULL,
            text=True,
        )
        return [chunk.strip() for chunk in out.split("---END---") if chunk.strip()]
    except Exception:
        return []


def compute_version_code(ver: str) -> int:
    """Compute Android versionCode = major * 10000 + minor * 100 + beta."""
    m = _VERSION_CODE_RE.match((ver or "").strip())
    if not m:
        raise ValueError(f"Invalid version string for versionCode: {ver!r}")
    major = int(m.group(1))
    minor = int(m.group(2))
    beta = int(m.group(4)) if m.group(4) is not None else int(m.group(3))
    return major * 10000 + minor * 100 + beta


def compute_next_version(repo_root: Optional[Path] = None) -> Tuple[str, str]:
    root = repo_root or Path(__file__).resolve().parent.parent
    tag = _latest_v_tag(root)
    if tag:
        base = parse_semver(tag)
    else:
        ver_file = root / "VERSION"
        base = parse_semver(ver_file.read_text(encoding="utf-8")) if ver_file.exists() else (2, 8, 1)
    commits = _commits_since(root, tag)
    next_tuple = bump_semver(base, commits)
    ver = f"{next_tuple[0]}.{next_tuple[1]}.{next_tuple[2]}"
    return f"v{ver}", ver


if __name__ == "__main__":
    next_tag, next_ver = compute_next_version()
    if "--write" in sys.argv:
        (Path(__file__).resolve().parent.parent / "VERSION").write_text(f"{next_ver}\n", encoding="utf-8")
    print(f"tag={next_tag}")
    print(f"ver={next_ver}")
    print(f"version_code={compute_version_code(next_ver)}")
