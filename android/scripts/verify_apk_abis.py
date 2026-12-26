#!/usr/bin/env python3
"""Automated APK ABI & ELF native library validator for TPot.G Android APKs.

Checks every packaged `lib/<abi>/` directory inside an APK for:
  1. Required native libraries (`libtg_core.so`, `libmpv.so`, `libavcodec.so`).
  2. Matching ELF `e_machine` header for each ABI.
  3. JSON summary output when `--json <path>` is passed.

Exits non-zero if any packaged ABI is missing a required library or has an ELF mismatch.
"""

from __future__ import annotations

import argparse
import json
import struct
import sys
import zipfile
from collections import defaultdict
from pathlib import Path

REQUIRED_LIBS = ("libtg_core.so", "libmpv.so", "libavcodec.so")

EXPECTED_ELF_MACHINE = {
    "arm64-v8a": 183,
    "armeabi-v7a": 40,
    "x86_64": 62,
    "x86": 3,
}


def read_elf_machine(data: bytes) -> int | None:
    if len(data) < 20 or data[:4] != b"\x7fELF":
        return None
    ei_data = data[5]
    endian = "<" if ei_data == 1 else ">"
    return struct.unpack_from(f"{endian}H", data, 18)[0]


def validate_apk(apk_path: Path) -> dict:
    abis: dict[str, dict[str, object]] = defaultdict(lambda: {"libs": [], "missing": [], "elf_errors": []})
    with zipfile.ZipFile(apk_path, "r") as zf:
        for name in sorted(zf.namelist()):
            if not name.startswith("lib/") or not name.endswith(".so"):
                continue
            parts = name.split("/")
            if len(parts) != 3:
                continue
            _, abi, so_name = parts
            abis[abi]["libs"].append(so_name)  # type: ignore[union-attr]
            if so_name in REQUIRED_LIBS:
                header = zf.read(name)[:20]
                machine = read_elf_machine(header)
                expected = EXPECTED_ELF_MACHINE.get(abi)
                if expected is not None and machine != expected:
                    abis[abi]["elf_errors"].append(  # type: ignore[union-attr]
                        f"{so_name}: expected e_machine={expected}, got {machine}"
                    )

    errors: list[str] = []
    if not abis:
        errors.append("No native lib/<abi>/ directories found in APK")

    summary_abis: dict[str, dict[str, object]] = {}
    for abi in sorted(abis.keys()):
        libs = sorted(abis[abi]["libs"])  # type: ignore[arg-type]
        missing = [req for req in REQUIRED_LIBS if req not in libs]
        elf_errors = list(abis[abi]["elf_errors"])  # type: ignore[arg-type]
        summary_abis[abi] = {
            "lib_count": len(libs),
            "has_rust_core": "libtg_core.so" in libs,
            "missing_required": missing,
            "elf_errors": elf_errors,
        }
        if missing:
            errors.append(f"{abi}: missing required library/libraries: {', '.join(missing)}")
        for e in elf_errors:
            errors.append(f"{abi}: ELF mismatch: {e}")

    return {
        "apk": str(apk_path),
        "size_bytes": apk_path.stat().st_size,
        "valid": len(errors) == 0,
        "abis": summary_abis,
        "errors": errors,
    }


def main() -> int:
    parser = argparse.ArgumentParser(description="Validate APK ABIs and ELF native libraries.")
    parser.add_argument("apks", nargs="+", help="APK path(s) to validate")
    parser.add_argument("--json", dest="json_out", help="Optional path to write JSON report")
    args = parser.parse_args()

    results = [validate_apk(Path(p)) for p in args.apks]
    all_valid = all(r["valid"] for r in results)

    for r in results:
        status = "PASS" if r["valid"] else "FAIL"
        print(f"[{status}] {r['apk']} ({r['size_bytes'] / (1024 * 1024):.1f} MB)")
        for abi, info in r["abis"].items():
            mark = "OK" if not info["missing_required"] and not info["elf_errors"] else "MISSING/ERR"
            print(f"  - {abi}: {info['lib_count']} libs [{mark}] missing={info['missing_required']} elf_errors={info['elf_errors']}")
        for err in r["errors"]:
            print(f"  ERROR: {err}")

    if args.json_out:
        out_path = Path(args.json_out)
        out_path.parent.mkdir(parents=True, exist_ok=True)
        out_path.write_text(json.dumps(results, indent=2) + "\n", encoding="utf-8")

    return 0 if all_valid else 1


if __name__ == "__main__":
    raise SystemExit(main())
