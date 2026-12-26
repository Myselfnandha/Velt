#!/usr/bin/env bash
set -euo pipefail

ROOT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
WATCH_DIRS=(
  "$ROOT_DIR/app/src/tv"
  "$ROOT_DIR/tv-ui-shared"
  "$ROOT_DIR/app/src/main/java/com/tgpowersuite/app/tv"
)
SERIAL="${1:-emulator-5554}"

EXISTING_WATCH_DIRS=()
for d in "${WATCH_DIRS[@]}"; do
  if [[ -d "$d" ]]; then
    EXISTING_WATCH_DIRS+=("$d")
  fi
done

if [[ "${#EXISTING_WATCH_DIRS[@]}" -eq 0 ]]; then
  echo "ERROR: No watch directories found." >&2
  exit 1
fi

echo "Watching ${EXISTING_WATCH_DIRS[*]} for changes (target: $SERIAL)..."
echo "Press Ctrl+C to stop."

last_hash=""
while true; do
  curr_hash="$(find "${EXISTING_WATCH_DIRS[@]}" -type f \( -name '*.kt' -o -name '*.xml' \) -printf '%T@ %p\n' 2>/dev/null | sort | sha1sum | awk '{print $1}')"
  if [[ "$curr_hash" != "$last_hash" ]]; then
    if [[ -n "$last_hash" ]]; then
      echo "[$(date +%H:%M:%S)] Change detected — building & installing TV APK..."
      if (cd "$ROOT_DIR" && ./gradlew :app:installTvDebug -PTPOT_ABI=x86_64 --console=plain); then
        adb -s "$SERIAL" shell am force-stop com.tgpowersuite.app || true
        adb -s "$SERIAL" shell am start -n com.tgpowersuite.app/.tv.ui.TvMainActivity
        echo "[$(date +%H:%M:%S)] Relaunched on $SERIAL."
      else
        echo "[$(date +%H:%M:%S)] Build failed — waiting for next edit."
      fi
    fi
    last_hash="$curr_hash"
  fi
  sleep 1
done
