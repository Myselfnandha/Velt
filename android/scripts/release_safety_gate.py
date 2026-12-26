#!/usr/bin/env python3
"""Release Safety Gate for TPot.G Android APKs.

Validates a release APK before publication without exposing signing credentials:
  1. Rejects unsigned / debug-signed APKs.
  2. Verifies signing certificate SHA-256 against the expected production fingerprint
     (when --expected-cert-sha256 is provided or EXPECTED_CERT_SHA256 env var is set).
  3. Verifies application ID (package name) matches expected value.
  4. Verifies versionCode strictly exceeds the highest published versionCode.
  5. Validates all supported ABIs and ELF architectures via verify_apk_abis.py.
  6. Validates OTA asset selection rules (universal vs split APK naming).

Exit code 0 = PASS, 1 = FAIL.
"""

from __future__ import annotations

import argparse
import json
import os
import re
import shutil
import subprocess
import sys
from pathlib import Path
from typing import Dict, List, Optional, Tuple


DEFAULT_APPLICATION_ID = "com.tgpowersuite.app"
DEFAULT_EXPECTED_CERT_SHA256 = (
    "50fb4df9d4abcb8dba270c812b2f49cd44486b23be8d9d4d68d5aa51e1316d7b"
)
REQUIRED_ABIS = ("arm64-v8a", "armeabi-v7a", "x86", "x86_64")
EXPECTED_OTA_ASSET_RE = re.compile(
    r"^TPot\.G-(?P<ver>\d+\.\d+\.\d+)-android-(?P<flavor>tv|phone)-(?P<abi>universal|arm64-v8a|armeabi-v7a|x86|x86_64)\.apk$"
)


def find_build_tool(name: str) -> Optional[str]:
    direct = shutil.which(name)
    if direct:
        return direct
    sdk_root = os.environ.get("ANDROID_SDK_ROOT") or os.environ.get("ANDROID_HOME")
    if not sdk_root:
        home_sdk = Path.home() / "Android" / "Sdk"
        if home_sdk.exists():
            sdk_root = str(home_sdk)
    if not sdk_root:
        return None
    bt_dir = Path(sdk_root) / "build-tools"
    if not bt_dir.exists():
        return None
    versions = sorted(bt_dir.iterdir(), reverse=True)
    for ver in versions:
        candidate = ver / name
        if candidate.exists() and os.access(candidate, os.X_OK):
            return str(candidate)
    return None


def run_cmd(cmd: List[str]) -> Tuple[int, str, str]:
    proc = subprocess.run(cmd, capture_output=True, text=True, check=False)
    return proc.returncode, proc.stdout, proc.stderr


def check_filename(apk_path: Path, ota_name: Optional[str]) -> Tuple[bool, str]:
    name = ota_name or apk_path.name
    if name.endswith("-unsigned.apk"):
        return False, f"Refusing unsigned APK filename: {name}"
    if ota_name:
        m = EXPECTED_OTA_ASSET_RE.match(name)
        if not m:
            return (
                False,
                f"OTA asset filename does not match expected pattern: {name}",
            )
    return True, f"filename_ok:{name}"


def verify_signature(
    apksigner: str, apk_path: Path, expected_sha256: Optional[str]
) -> Tuple[bool, Dict[str, object]]:
    code, out, err = run_cmd([apksigner, "verify", "--print-certs", str(apk_path)])
    if code != 0:
        return False, {"error": f"apksigner verify failed: {(err or out).strip()}"}

    sha_match = re.search(
        r"certificate SHA-256 digest:\s*([0-9a-fA-F:]{64,95})", out
    )
    dn_match = re.search(r"certificate DN:\s*(.+)", out)
    if not sha_match:
        return False, {"error": "Could not parse certificate SHA-256 from apksigner"}

    actual_sha = sha_match.group(1).replace(":", "").lower()
    dn = dn_match.group(1).strip() if dn_match else "unknown"

    if "Android Debug" in dn:
        return False, {
            "actual_sha256": actual_sha,
            "dn": dn,
            "error": "Refusing debug-signed APK for release",
        }

    result: Dict[str, object] = {"actual_sha256": actual_sha, "dn": dn}
    if expected_sha256:
        norm_expected = expected_sha256.replace(":", "").strip().lower()
        result["expected_sha256"] = norm_expected
        if actual_sha != norm_expected:
            result["error"] = (
                f"Certificate SHA-256 mismatch: actual={actual_sha[:16]}... "
                f"expected={norm_expected[:16]}..."
            )
            return False, result
    return True, result


def inspect_badging(
    aapt2: str, apk_path: Path, expected_app_id: str, min_version_code: Optional[int]
) -> Tuple[bool, Dict[str, object]]:
    code, out, err = run_cmd([aapt2, "dump", "badging", str(apk_path)])
    if code != 0:
        return False, {"error": f"aapt2 dump badging failed: {(err or out).strip()}"}

    pkg_match = re.search(
        r"package:\s+name='([^']+)'\s+versionCode='(\d+)'\s+versionName='([^']+)'",
        out,
    )
    if not pkg_match:
        return False, {"error": "Could not parse package metadata from aapt2"}

    app_id = pkg_match.group(1)
    version_code = int(pkg_match.group(2))
    version_name = pkg_match.group(3)
    debuggable = "application-debuggable" in out

    info: Dict[str, object] = {
        "application_id": app_id,
        "version_code": version_code,
        "version_name": version_name,
        "debuggable": debuggable,
    }
    errors: List[str] = []
    if app_id != expected_app_id:
        errors.append(
            f"applicationId mismatch: actual={app_id} expected={expected_app_id}"
        )
    if debuggable:
        errors.append("Refusing debuggable APK for release")
    if min_version_code is not None and version_code <= min_version_code:
        errors.append(
            f"versionCode regression: actual={version_code} must be > published={min_version_code}"
        )
    if errors:
        info["errors"] = errors
        return False, info
    return True, info


def verify_abis(apk_path: Path) -> Tuple[bool, Dict[str, object]]:
    script = Path(__file__).with_name("verify_apk_abis.py")
    if not script.exists():
        return False, {"error": f"Missing ABI validator script: {script}"}
    code, out, err = run_cmd([sys.executable, str(script), str(apk_path)])
    if code != 0:
        return False, {"error": (err or out).strip()[:1000]}
    return True, {"output": out.strip()[:500]}


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("apk", type=Path, help="Path to release APK")
    parser.add_argument(
        "--expected-app-id",
        default=os.environ.get("EXPECTED_APP_ID", DEFAULT_APPLICATION_ID),
    )
    parser.add_argument(
        "--expected-cert-sha256",
        default=os.environ.get("EXPECTED_CERT_SHA256", DEFAULT_EXPECTED_CERT_SHA256),
        help="Expected production cert SHA-256 (empty string skips pinning)",
    )
    parser.add_argument(
        "--published-version-code",
        type=int,
        default=None,
        help="Highest published versionCode; APK versionCode must be strictly greater",
    )
    parser.add_argument(
        "--ota-asset-name",
        default=None,
        help="Expected OTA release asset filename to validate naming convention",
    )
    parser.add_argument(
        "--skip-cert-pin",
        action="store_true",
        help="Skip SHA-256 certificate pinning (still rejects unsigned/debug APKs)",
    )
    parser.add_argument("--json", action="store_true", help="Print JSON summary")
    args = parser.parse_args()

    apk_path: Path = args.apk.resolve()
    checks: Dict[str, object] = {}
    failed: List[str] = []

    if not apk_path.exists() or apk_path.stat().st_size == 0:
        print(f"FAIL: APK missing or empty: {apk_path}", file=sys.stderr)
        return 1

    apksigner = find_build_tool("apksigner")
    aapt2 = find_build_tool("aapt2")
    if not apksigner or not aapt2:
        print(
            f"FAIL: Missing Android build-tools (apksigner={apksigner}, aapt2={aapt2})",
            file=sys.stderr,
        )
        return 1

    ok_name, name_info = check_filename(apk_path, args.ota_asset_name)
    checks["filename"] = {"ok": ok_name, "detail": name_info}
    if not ok_name:
        failed.append("filename")

    expected_sha = None if args.skip_cert_pin else (args.expected_cert_sha256 or None)
    ok_sig, sig_info = verify_signature(apksigner, apk_path, expected_sha)
    checks["signature"] = {"ok": ok_sig, **sig_info}
    if not ok_sig:
        failed.append("signature")

    ok_meta, meta_info = inspect_badging(
        aapt2, apk_path, args.expected_app_id, args.published_version_code
    )
    checks["metadata"] = {"ok": ok_meta, **meta_info}
    if not ok_meta:
        failed.append("metadata")

    ok_abi, abi_info = verify_abis(apk_path)
    checks["abis"] = {"ok": ok_abi, **abi_info}
    if not ok_abi:
        failed.append("abis")

    summary = {
        "apk": str(apk_path),
        "size_bytes": apk_path.stat().st_size,
        "status": "PASS" if not failed else "FAIL",
        "failed_checks": failed,
        "checks": checks,
    }

    if args.json:
        print(json.dumps(summary, indent=2))
    else:
        print(f"Release Safety Gate: {summary['status']} ({apk_path.name})")
        for k, v in checks.items():
            mark = "OK" if v.get("ok") else "FAIL"
            print(f"  [{mark}] {k}: {json.dumps(v)}")

    return 0 if not failed else 1


if __name__ == "__main__":
    raise SystemExit(main())
