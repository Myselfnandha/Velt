#!/usr/bin/env bash
set -euo pipefail

SERIAL=""
LAUNCH=0
PKG="com.tgpowersuite.app"

usage() {
  cat <<EOF
Usage: $(basename "$0") [-s <serial>] [--launch]
  -s <serial>  Target adb device serial (defaults to first emulator-* or connected device)
  --launch     Launch ${PKG} via LEANBACK_LAUNCHER before testing
  -h, --help   Show this help
EOF
}

while [[ $# -gt 0 ]]; do
  case "$1" in
    -s)
      SERIAL="${2:-}"
      shift 2
      ;;
    --launch)
      LAUNCH=1
      shift
      ;;
    -h|--help)
      usage
      exit 0
      ;;
    *)
      echo "Unknown argument: $1" >&2
      usage >&2
      exit 2
      ;;
  esac
done

if ! command -v adb >/dev/null 2>&1; then
  echo "ERROR: adb not found in PATH" >&2
  exit 2
fi

if [[ -z "$SERIAL" ]]; then
  SERIAL="$(adb devices | awk '/^emulator-[0-9]+[[:space:]]+device$/ {print $1; exit}')"
fi
if [[ -z "$SERIAL" ]]; then
  SERIAL="$(adb devices | awk 'NR>1 && $2=="device" {print $1; exit}')"
fi
if [[ -z "$SERIAL" ]]; then
  echo "ERROR: No connected adb device found" >&2
  exit 2
fi

ADB=(adb -s "$SERIAL")
TMPDIR="$(mktemp -d -t tv_dpad_smoke.XXXXXX)"
cleanup() {
  rm -rf "$TMPDIR"
}
trap cleanup EXIT

md5_of() {
  if command -v md5sum >/dev/null 2>&1; then
    md5sum "$1" | awk '{print $1}'
  elif command -v md5 >/dev/null 2>&1; then
    md5 -q "$1"
  else
    python3 -c 'import hashlib,sys; print(hashlib.md5(open(sys.argv[1],"rb").read()).hexdigest())' "$1"
  fi
}

dump_focused() {
  local xml_file="$1"
  "${ADB[@]}" shell uiautomator dump /sdcard/tv_dpad_smoke.xml >/dev/null 2>&1 || true
  "${ADB[@]}" pull /sdcard/tv_dpad_smoke.xml "$xml_file" >/dev/null 2>&1 || true
  "${ADB[@]}" shell rm -f /sdcard/tv_dpad_smoke.xml >/dev/null 2>&1 || true
  if [[ -f "$xml_file" ]]; then
    python3 - "$xml_file" <<'PY'
import sys, xml.etree.ElementTree as ET
try:
    root = ET.parse(sys.argv[1]).getroot()
except Exception as e:
    print(f"focused: (xml parse error: {e})")
    sys.exit(0)
hits = []
for n in root.iter("node"):
    if n.attrib.get("focused") == "true":
        label = n.attrib.get("text") or n.attrib.get("content-desc") or n.attrib.get("resource-id") or n.attrib.get("class")
        hits.append(f"{label} @ {n.attrib.get('bounds')}")
if hits:
    print("focused:", "; ".join(hits))
else:
    print("focused: (none)")
PY
  else
    echo "focused: (uiautomator dump unavailable)"
  fi
}

capture() {
  local name="$1"
  local png="$TMPDIR/${name}.png"
  "${ADB[@]}" exec-out screencap -p > "$png"
  local sum
  sum="$(md5_of "$png")"
  echo "[$name] md5=$sum"
  echo "$sum" > "$TMPDIR/${name}.md5"
}

echo "Device: $SERIAL"
if [[ "$LAUNCH" -eq 1 ]]; then
  echo "Launching $PKG (LEANBACK_LAUNCHER)..."
  "${ADB[@]}" shell monkey -p "$PKG" -c android.intent.category.LEANBACK_LAUNCHER 1 >/dev/null 2>&1 || true
  sleep 3
fi

capture "baseline"
dump_focused "$TMPDIR/baseline.xml"

echo "Sending KEYCODE_DPAD_RIGHT..."
"${ADB[@]}" shell input keyevent KEYCODE_DPAD_RIGHT
sleep 0.6
capture "dpad_right"
dump_focused "$TMPDIR/dpad_right.xml"

echo "Sending KEYCODE_DPAD_DOWN..."
"${ADB[@]}" shell input keyevent KEYCODE_DPAD_DOWN
sleep 0.6
capture "dpad_down"
dump_focused "$TMPDIR/dpad_down.xml"

BASE_MD5="$(cat "$TMPDIR/baseline.md5")"
RIGHT_MD5="$(cat "$TMPDIR/dpad_right.md5")"
DOWN_MD5="$(cat "$TMPDIR/dpad_down.md5")"

FAILED=0
if [[ "$BASE_MD5" == "$RIGHT_MD5" ]]; then
  echo "FAIL: KEYCODE_DPAD_RIGHT produced no screen change (md5=$RIGHT_MD5)." >&2
  FAILED=1
fi
if [[ "$RIGHT_MD5" == "$DOWN_MD5" ]]; then
  echo "FAIL: KEYCODE_DPAD_DOWN produced no screen change (md5=$DOWN_MD5)." >&2
  FAILED=1
fi

if [[ "$FAILED" -eq 0 ]]; then
  echo "PASS: All tested D-pad keys produced visible screen changes."
  exit 0
fi

exit 1
