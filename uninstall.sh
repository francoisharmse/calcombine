#!/bin/bash
# uninstall.sh - stop Calendar Agenda and remove its login/background agents.
#   ./uninstall.sh              keep ~/Applications/Calendar Agenda.app
#   ./uninstall.sh --remove-app also delete the app
# The project folder, config.yaml and cached data are left alone.
set -uo pipefail
for LABEL in local.calendar-agenda.app local.calendar-agenda local.calendar-agenda.menubar; do
  launchctl bootout "gui/$(id -u)/$LABEL" 2>/dev/null && echo "stopped $LABEL"
  rm -f "$HOME/Library/LaunchAgents/$LABEL.plist"
done
if [[ $# -gt 0 && "$1" == "--remove-app" ]]; then
  rm -rf "$HOME/Applications/Calendar Agenda.app" && echo "deleted ~/Applications/Calendar Agenda.app"
fi
echo "Done."
