#!/bin/bash
# bootstrap.sh - install or update CalWeave with one line:
#
#   curl -fsSL https://raw.githubusercontent.com/francoisharmse/calweave/main/bootstrap.sh | bash
#
# Equivalent manual commands:
#   brew tap francoisharmse/calweave https://github.com/francoisharmse/calweave
#   brew install francoisharmse/calweave/calweave
#   calweave-app install
#
# Safe to run again: an existing tap, package or app is reused (the package is upgraded
# when a newer version exists) and the app is only rebuilt when its contents change, so
# macOS permissions granted to CalWeave are kept.
set -euo pipefail

TAP="francoisharmse/calweave"
TAP_URL="https://github.com/francoisharmse/calweave"
FORMULA="$TAP/calweave"
OLD_TAP="francoisharmse/tap"

say() { printf '==> %s\n' "$*"; }
die() { printf 'error: %s\n' "$*" >&2; exit 1; }

# Wrap everything in main() and invoke it at the end so `curl ... | bash` reads the
# entire script before running any command, preventing subprocesses (like `brew`)
# from consuming unread lines from stdin.
main() {
  [[ "$(uname -s)" == "Darwin" ]] || die "CalWeave runs on macOS only."

  export HOMEBREW_NO_ENV_HINTS=1

  local BREW
  BREW="$(command -v brew || true)"
  if [[ -z "$BREW" ]]; then
    for candidate in /opt/homebrew/bin/brew /usr/local/bin/brew; do
      [[ -x "$candidate" ]] && BREW="$candidate" && break
    done
  fi
  [[ -n "$BREW" ]] || die "Homebrew is required: see https://brew.sh, then run this again."

  # the formula used to live in francoisharmse/tap: two taps with the same formula name
  # confuse brew, so move an old install over first (the app and its permissions stay)
  if "$BREW" list --formula --full-name </dev/null 2>/dev/null | grep -qx "$OLD_TAP/calweave"; then
    say "Moving calweave from $OLD_TAP to $TAP"
    "$BREW" uninstall --formula "$OLD_TAP/calweave" </dev/null
  fi
  if "$BREW" tap </dev/null | grep -qx "$OLD_TAP" \
     && ! "$BREW" list --formula --full-name </dev/null 2>/dev/null | grep -q "^$OLD_TAP/"; then
    say "Removing the old tap $OLD_TAP (nothing installed from it any more)"
    "$BREW" untap "$OLD_TAP" </dev/null || true
  fi

  if ! "$BREW" tap </dev/null | grep -qx "$TAP"; then
    say "Adding tap $TAP"
    "$BREW" tap "$TAP" "$TAP_URL" </dev/null
  fi

  if "$BREW" list --formula --full-name </dev/null 2>/dev/null | grep -qx "$FORMULA"; then
    say "Updating $FORMULA"
    "$BREW" upgrade --formula "$FORMULA" </dev/null
  else
    say "Installing $FORMULA"
    "$BREW" install --formula "$FORMULA" </dev/null
  fi

  local APP_CMD
  APP_CMD="$("$BREW" --prefix </dev/null)/bin/calweave-app"
  [[ -x "$APP_CMD" ]] || APP_CMD="$(command -v calweave-app || true)"
  [[ -n "$APP_CMD" ]] || die "calweave-app not found after installing $FORMULA."

  local FIRST_INSTALL=0
  [[ -d "$HOME/Applications/CalWeave.app" ]] || FIRST_INSTALL=1

  say "Installing CalWeave.app"
  if [[ $FIRST_INSTALL -eq 1 ]]; then
    "$APP_CMD" install --open </dev/null
  else
    "$APP_CMD" install </dev/null
  fi

  if [[ ! -d "$HOME/Applications/CalWeave.app" ]]; then
    die "CalWeave.app was not created at $HOME/Applications/CalWeave.app."
  fi
  if ! launchctl print "gui/$(id -u)/local.calendar-agenda.app" </dev/null >/dev/null 2>&1; then
    die "CalWeave login agent did not load. Check ~/Library/Logs/calendar-agenda.log."
  fi

  cat <<'EOF'

CalWeave is in the menu bar. On first run macOS asks for these permissions for "CalWeave":
  Calendars      - for Apple Calendar calendars
  Accessibility  - for web (browser tab) calendars
                   (System Settings > Privacy & Security > Accessibility;
                    called "Device Control and Data Access" on macOS 27.0-27.2)
Open the week view from the menu bar, or run: calweave --open
EOF
}

main "$@"
