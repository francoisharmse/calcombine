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
if [[ $# -gt 0 && "$1" == "--remove-app" ]]; then
  for APP in "$HOME/Applications/CalWeave.app" "$HOME/Applications/Calendar Agenda.app"; do
    rm -rf "$APP" && echo "deleted $APP"
  done
fi
echo "Done."
