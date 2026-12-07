#!/bin/sh
set -eu

ROOT=${1:-}
[ -n "$ROOT" ] || { echo "usage: install.sh /path/to/autoposter-storage" >&2; exit 2; }
ROOT=$(cd "$ROOT" && pwd)
BIN=${AUTOPOSTER_BIN:-$(command -v autoposter || true)}
[ -n "$BIN" ] || { echo "autoposter is not installed" >&2; exit 2; }
LABEL=tools.autoposter.queue
PLIST="$HOME/Library/LaunchAgents/$LABEL.plist"
mkdir -p "$HOME/Library/LaunchAgents" "$ROOT/.autoposter"
sed -e "s|__BIN__|$BIN|g" -e "s|__ROOT__|$ROOT|g" -e "s|__LABEL__|$LABEL|g" \
  "$(dirname "$0")/template.plist" > "$PLIST"
launchctl bootout "gui/$(id -u)/$LABEL" 2>/dev/null || true
launchctl bootstrap "gui/$(id -u)" "$PLIST"
echo "installed $LABEL"
