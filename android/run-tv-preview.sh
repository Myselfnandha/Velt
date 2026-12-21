#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "$0")"

echo "Starting TPot.G TV Live Preview with JetBrains Compose Hot Reload (--auto)..."
echo "Any save in tv-ui-shared/ or tv-preview/ hot-swaps inside the running window without restarting!"
exec ./gradlew :tv-preview:runHot --auto -PmainClass=com.tgpowersuite.tv.preview.TvPreviewMainKt --console=plain
