#!/bin/bash
# install.sh - set up the uv environment and install CalWeave (no sudo needed).
#   ./install.sh            build ~/Applications/CalWeave.app (menu bar app + dashboard server),
#                           start it now and at every login
#   ./install.sh --no-app   instead: only the headless dashboard server as a launchd agent
set -euo pipefail

DIR="$(cd "$(dirname "$0")" && pwd)"
APP=1
while [[ $# -gt 0 ]]; do
  case "$1" in
    --no-app) APP=0 ;;
    *) echo "unknown option: $1" >&2; exit 1 ;;
  esac
  shift
done

echo "==> Python environment (uv sync)"
command -v uv >/dev/null || { echo "uv is required: brew install uv" >&2; exit 1; }
uv sync --project "$DIR" --frozen 2>/dev/null || uv sync --project "$DIR"
PY="$DIR/.venv/bin/python"

if [[ ! -f "$DIR/config.yaml" ]]; then
  cp "$DIR/config.example.yaml" "$DIR/config.yaml"
  echo "==> Created config.yaml - add your calendars in the dashboard (Calendars) or edit the file"
fi

if [[ $APP -eq 1 ]]; then
  echo "==> CalWeave.app"
  "$PY" "$DIR/macapp.py" install
  echo
  echo "Grant the permissions macOS asks for to 'CalWeave':"
  echo "  Calendars      - for Apple Calendar calendars"
  VERSION=$(sw_vers -productVersion)
  MAJOR=${VERSION%%.*}
  REST=${VERSION#*.}
  MINOR=${REST%%.*}
  PANE="Accessibility"
  if [[ $MAJOR -eq 27 && $MINOR -lt 3 ]]; then
    PANE="Device Control and Data Access"
  fi
  echo "  Accessibility  - for web (browser tab) calendars"
  echo "    (System Settings > Privacy & Security > $PANE; switch on CalWeave)"
  exit 0
fi

LABEL="local.calendar-agenda"
AGENTS="$HOME/Library/LaunchAgents"
LOGS="$HOME/Library/Logs"
mkdir -p "$AGENTS" "$LOGS"
echo "==> launchd dashboard server ($LABEL)"
cat > "$AGENTS/$LABEL.plist" <<EOF
<?xml version="1.0" encoding="UTF-8"?>
<!DOCTYPE plist PUBLIC "-//Apple//DTD PLIST 1.0//EN" "http://www.apple.com/DTDs/PropertyList-1.0.dtd">
<plist version="1.0">
<dict>
  <key>Label</key><string>$LABEL</string>
  <key>ProgramArguments</key>
  <array>
    <string>$PY</string>
    <string>$DIR/calendar_agenda.py</string>
    <string>--config</string>
    <string>$DIR/config.yaml</string>
    <string>--serve</string>
  </array>
  <key>WorkingDirectory</key><string>$DIR</string>
  <key>RunAtLoad</key><true/>
  <key>KeepAlive</key><true/>
  <key>ThrottleInterval</key><integer>30</integer>
  <key>ProcessType</key><string>Interactive</string>
  <key>LimitLoadToSessionType</key><string>Aqua</string>
  <key>StandardOutPath</key><string>$LOGS/calendar-agenda.log</string>
  <key>StandardErrorPath</key><string>$LOGS/calendar-agenda.log</string>
</dict>
</plist>
EOF
launchctl bootout "gui/$(id -u)/$LABEL" 2>/dev/null || true
launchctl bootstrap "gui/$(id -u)" "$AGENTS/$LABEL.plist"
REAL_PY="$("$PY" -c 'import os, sys; print(os.path.realpath(sys.executable))')"
echo "==> Running as $REAL_PY - give it Accessibility permission for web calendars."
echo "    Dashboard: http://127.0.0.1:8765   Log: $LOGS/calendar-agenda.log"
