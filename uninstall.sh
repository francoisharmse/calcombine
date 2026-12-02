#!/bin/bash
# uninstall.sh - stop CalWeave and remove its login/background agents.
#   ./uninstall.sh              keep ~/Applications/CalWeave.app
#   ./uninstall.sh --remove-app also delete the app
# The project folder, config.yaml and cached data are left alone.
set -uo pipefail
for LABEL in local.calendar-agenda.app local.calendar-agenda local.calendar-agenda.menubar; do
  launchctl bootout "gui/$(id -u)/$LABEL" 2>/dev/null && echo "stopped $LABEL"
  rm -f "$HOME/Library/LaunchAgents/$LABEL.plist"
done

# the dashboard window runs as its own process, outside the launchd job
PIDFILE="$HOME/Library/Application Support/CalendarAgenda/webview.pid"
if [[ -f "$PIDFILE" ]]; then
  PID="$(tr -dc '0-9' < "$PIDFILE")"
  if [[ -n "$PID" ]] && ps -p "$PID" -o command= 2>/dev/null | grep -q webview_window; then
    kill "$PID" 2>/dev/null && echo "closed the dashboard window"
  fi
  rm -f "$PIDFILE"
fi

if [[ $# -gt 0 && "$1" == "--remove-app" ]]; then
  for APP in "$HOME/Applications/CalWeave.app" "$HOME/Applications/Calendar Agenda.app"; do
    if [[ -d "$APP" ]]; then
      rm -rf "$APP" && echo "deleted $APP"
    fi
  done
fi
echo "Done."
if command -v brew >/dev/null 2>&1 && brew list --formula --full-name 2>/dev/null | grep -q '/calweave$'; then
  echo "CalWeave is also installed with brew; remove it with:"
  echo "  brew uninstall francoisharmse/calweave/calweave && brew untap francoisharmse/calweave"
fi
