#!/usr/bin/env bash
set -euo pipefail

SERIAL=""
PKG="com.tgpowersuite.app"
ACTIVITY="${PKG}/.tv.ui.TvMainActivity"
DO_LAUNCH=1
WAIT_SECS=3

usage() {
  cat <<EOF
Usage: $(basename "$0") [-s <serial>] [--no-launch] [--wait <seconds>]
  -s <serial>       Target adb device serial (defaults to first non-emulator device, then first device)
  --no-launch       Skip launching ${PKG} and only report device/package capabilities
  --wait <seconds>  Seconds to wait after launch before sampling meminfo/logcat (default: ${WAIT_SECS})
  -h, --help        Show this help

Checks connected ADB device capabilities, codec highlights, installed ${PKG} metadata,
optional launch timing, memory footprint, and logcat crash/ANR signals without mutating
or wiping device data.
EOF
}

while [[ $# -gt 0 ]]; do
  case "$1" in
    -s)
      SERIAL="${2:-}"
      shift 2
      ;;
    --no-launch)
      DO_LAUNCH=0
      shift
      ;;
    --wait)
      WAIT_SECS="${2:-}"
      shift 2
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

if ! [[ "$WAIT_SECS" =~ ^[0-9]+$ ]]; then
  echo "ERROR: --wait must be a non-negative integer" >&2
  exit 2
fi

if ! command -v adb >/dev/null 2>&1; then
  echo "ERROR: adb not found in PATH" >&2
  exit 2
fi

if [[ -z "$SERIAL" ]]; then
  SERIAL="$(adb devices | awk 'NR>1 && $2=="device" && $1 !~ /^emulator-/ {print $1; exit}')"
fi
if [[ -z "$SERIAL" ]]; then
  SERIAL="$(adb devices | awk 'NR>1 && $2=="device" {print $1; exit}')"
fi
if [[ -z "$SERIAL" ]]; then
  echo "ERROR: No connected adb device found" >&2
  exit 2
fi

ADB=(adb -s "$SERIAL")

prop() {
  "${ADB[@]}" shell getprop "$1" 2>/dev/null | tr -d '\r'
}

section() {
  printf '\n=== %s ===\n' "$1"
}

echo "TPot.G Physical TV Validation (non-mutating)"
echo "Serial: ${SERIAL}"

section "Device Identity"
echo "Manufacturer : $(prop ro.product.manufacturer)"
echo "Brand        : $(prop ro.product.brand)"
echo "Model        : $(prop ro.product.model)"
echo "Device       : $(prop ro.product.device)"
echo "Android      : $(prop ro.build.version.release) (API $(prop ro.build.version.sdk))"
ABILIST="$(prop ro.product.cpu.abilist)"
if [[ -z "$ABILIST" ]]; then
  ABILIST="$(prop ro.product.cpu.abi)"
fi
echo "ABIs         : ${ABILIST}"
echo "Leanback     : $("${ADB[@]}" shell pm has-feature android.software.leanback 2>/dev/null | tr -d '\r' || echo unknown)"
echo "Television   : $("${ADB[@]}" shell pm has-feature android.hardware.type.television 2>/dev/null | tr -d '\r' || echo unknown)"

section "Display"
echo "$("${ADB[@]}" shell wm size 2>/dev/null | tr -d '\r' || echo 'wm size unavailable')"
echo "$("${ADB[@]}" shell wm density 2>/dev/null | tr -d '\r' || echo 'wm density unavailable')"

section "Memory & Storage"
"${ADB[@]}" shell "grep -E '^(MemTotal|MemAvailable|SwapTotal):' /proc/meminfo" 2>/dev/null | tr -d '\r' || echo "meminfo unavailable"
"${ADB[@]}" shell "df -h /data" 2>/dev/null | tr -d '\r' || echo "df /data unavailable"

section "Media Codec Highlights"
CODEC_OUT="$("${ADB[@]}" shell dumpsys media.codec 2>/dev/null | tr -d '\r' || true)"
if [[ -n "$CODEC_OUT" ]]; then
  printf '%s\n' "$CODEC_OUT" \
    | grep -iE '(avc|hevc|h264|h265|av1|av01|vp9|ac3|eac3|eac-3|opus|flac|aac)' \
    | head -n 40 || true
else
  echo "dumpsys media.codec unavailable"
fi

section "Installed Package (${PKG})"
PKG_DUMP="$("${ADB[@]}" shell dumpsys package "$PKG" 2>/dev/null | tr -d '\r' || true)"
if [[ -z "$PKG_DUMP" ]] || ! printf '%s\n' "$PKG_DUMP" | grep -q "Package \[${PKG}\]"; then
  echo "ERROR: ${PKG} is not installed on ${SERIAL}" >&2
  exit 1
fi
printf '%s\n' "$PKG_DUMP" \
  | grep -E '^\s*(versionCode|versionName|primaryCpuAbi|secondaryCpuAbi|firstInstallTime|lastUpdateTime|minSdk|targetSdk)=' \
  | head -n 12 || true

if [[ "$DO_LAUNCH" -eq 0 ]]; then
  echo ""
  echo "SKIP: --no-launch specified; skipping launch, memory, and logcat checks."
  exit 0
fi

section "Launch Check"
START_TS="$("${ADB[@]}" shell "date '+%m-%d %H:%M:%S.000'" 2>/dev/null | tr -d '\r' || true)"
"${ADB[@]}" shell am start -W -n "$ACTIVITY" 2>&1 | tr -d '\r'
sleep "$WAIT_SECS"

PID="$("${ADB[@]}" shell pidof "$PKG" 2>/dev/null | tr -d '\r' || true)"
echo "Running PID  : ${PID:-<not running>}"

section "Memory Footprint (${PKG})"
MEM_OUT="$("${ADB[@]}" shell dumpsys meminfo "$PKG" 2>/dev/null | tr -d '\r' || true)"
if [[ -n "$MEM_OUT" ]]; then
  printf '%s\n' "$MEM_OUT" \
    | grep -E '(Native Heap|Dalvik Heap|Graphics|TOTAL PSS|TOTAL RSS|TOTAL SWAP PSS|TOTAL:)' \
    | head -n 15 || true
else
  echo "dumpsys meminfo unavailable for ${PKG}"
fi

section "Logcat Crash / ANR Check"
if [[ -n "$START_TS" ]]; then
  LOGCAT_OUT="$("${ADB[@]}" logcat -d -T "$START_TS" 2>/dev/null | tr -d '\r' || true)"
else
  LOGCAT_OUT="$("${ADB[@]}" logcat -d -t 500 2>/dev/null | tr -d '\r' || true)"
fi

CRASH_HITS="$(printf '%s\n' "$LOGCAT_OUT" \
  | grep -E "(FATAL EXCEPTION|AndroidRuntime.*${PKG}|SIGSEGV|SIGABRT|ANR in ${PKG}|Process ${PKG}.*has died)" \
  | head -n 30 || true)"

STATUS=0
if [[ -z "$PID" ]]; then
  echo "FAIL: ${PKG} process is not running after launch." >&2
  STATUS=1
fi
if [[ -n "$CRASH_HITS" ]]; then
  echo "FAIL: Crash or ANR signals detected in logcat:" >&2
  printf '%s\n' "$CRASH_HITS" >&2
  STATUS=1
else
  echo "PASS: No crash or ANR signals detected since ${START_TS:-recent buffer}."
fi

exit "$STATUS"
