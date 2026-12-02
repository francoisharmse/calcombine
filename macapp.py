#!/usr/bin/env python3
"""
macapp.py - build and install "CalWeave.app", a menu bar app that starts at login.

The app is a tiny shell-script launcher that runs this project's Python:
<python> menubar.py --with-server. Code and dependencies stay where the package
was installed (uv venv, brew, pipx); rebuild the app only if that location moves.

macOS permissions (Calendars, Accessibility) belong to the app, because it is the
"responsible" process for the Python it starts.

    uv run calendar-agenda-app install     # build to ~/Applications, (re)start now and at login
    uv run calendar-agenda-app ensure      # like install, but leave a running, up-to-date app alone
    uv run calendar-agenda-app build       # only (re)build the .app

install and ensure are idempotent: an unchanged app bundle and login agent are not rewritten,
so running them again never changes the app's identity (cdhash) or its macOS permissions.
    uv run calendar-agenda-app uninstall   # stop, remove login agent (add --remove-app to delete it)
    uv run calendar-agenda-app status
"""
from __future__ import annotations

import argparse
import filecmp
import os
import plistlib
import shutil
import signal
import subprocess
import sys
import tempfile
from pathlib import Path

from outlook_web_reader import accessibility_settings_path

PROJECT_DIR = Path(__file__).resolve().parent
APP_NAME = "CalWeave"
BUNDLE_ID = "local.calendar-agenda"
EXECUTABLE = "CalWeave"
APP_PATH = Path.home() / "Applications" / f"{APP_NAME}.app"
AGENT_LABEL = "local.calendar-agenda.app"
AGENT_PLIST = Path.home() / "Library" / "LaunchAgents" / f"{AGENT_LABEL}.plist"
OLD_AGENTS = ("local.calendar-agenda", "local.calendar-agenda.menubar")  # pre-app background jobs
LOG = Path.home() / "Library" / "Logs" / "calendar-agenda.log"

# Self-contained uninstaller written next to the user's data at install time. `brew uninstall`
# deletes the calweave-app command itself, so anyone who removes the brew package first (before
# `calweave-app uninstall --remove-app`) can still cleanly stop the app, remove the login item
# and delete the .app with this script.
FALLBACK_UNINSTALLER = """#!/bin/bash
# uninstall-calweave.sh - stop CalWeave and remove its login agent, without needing the brew package.
#   uninstall-calweave.sh              keep ~/Applications/CalWeave.app
#   uninstall-calweave.sh --remove-app also delete the app
# Your config.yaml and cached calendar data in this folder are left alone.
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
"""


def write_fallback_uninstaller() -> Path:
    import calendar_agenda as ca
    ca.DATA_DIR.mkdir(parents=True, exist_ok=True)
    script = ca.DATA_DIR / "uninstall-calweave.sh"
    if not script.exists() or script.read_text() != FALLBACK_UNINSTALLER:
        script.write_text(FALLBACK_UNINSTALLER)
    script.chmod(0o755)
    return script

def _run(*cmd, **kw):
    return subprocess.run([str(c) for c in cmd], check=True, capture_output=True, text=True, **kw)


# Constant on purpose: Info.plist is sealed into the ad-hoc signature, so a version that
# follows the release (or depends on whether pyproject.toml sits next to this file, which
# it does in a checkout but not in a brew keg) would change the cdhash on every upgrade
# and make macOS forget the Calendar and Accessibility grants. The release version lives
# in pyproject.toml and the git tag; the bundle only changes when the launcher does.
# "0.0.0" is what every brew-built app already carries, so existing installs keep their cdhash.
BUNDLE_VERSION = "0.0.0"
BUNDLE_SHORT_VERSION = "0.0.0"


def make_icon(dest: Path) -> None:
    """Draw a simple agenda icon with AppKit and convert it to .icns."""
    from AppKit import (NSBezierPath, NSBitmapImageRep, NSCalibratedRGBColorSpace, NSColor,
                        NSGraphicsContext, NSMakeRect, NSPNGFileType)

    def color(hexs, a=1.0):
        h = hexs.lstrip("#")
        return NSColor.colorWithCalibratedRed_green_blue_alpha_(*(int(h[i:i + 2], 16) / 255 for i in (0, 2, 4)), a)

    def rrect(x, y, w, h, r, fill, stroke=None, width=0):
        p = NSBezierPath.bezierPathWithRoundedRect_xRadius_yRadius_(NSMakeRect(x, y, w, h), r, r)
        color(fill).setFill()
        p.fill()
        if stroke:
            color(stroke).setStroke()
            p.setLineWidth_(width)
            p.stroke()
        return p

    size = 1024
    rep = NSBitmapImageRep.alloc().initWithBitmapDataPlanes_pixelsWide_pixelsHigh_bitsPerSample_samplesPerPixel_hasAlpha_isPlanar_colorSpaceName_bytesPerRow_bitsPerPixel_(
        None, size, size, 8, 4, True, False, NSCalibratedRGBColorSpace, 0, 0)
    NSGraphicsContext.saveGraphicsState()
    NSGraphicsContext.setCurrentContext_(NSGraphicsContext.graphicsContextWithBitmapImageRep_(rep))
    body = rrect(100, 100, 824, 824, 185, "#232326")
    NSGraphicsContext.saveGraphicsState()
    body.addClip()
    color("#0a84ff").setFill()
    NSBezierPath.fillRect_(NSMakeRect(100, 760, 824, 164))           # header band
    for i in range(1, 5):                                              # hour lines
        color("#3a3a3c").setFill()
        NSBezierPath.fillRect_(NSMakeRect(150, 760 - i * 130, 724, 4))
    NSGraphicsContext.restoreGraphicsState()
    rrect(170, 560, 300, 150, 28, "#0078D4")                          # blue block
    rrect(500, 470, 330, 240, 28, "#D83B01", "#ff9f0a", 18)           # overlapping pair, amber outline
    rrect(170, 360, 300, 170, 28, "#D83B01", "#ff9f0a", 18)
    rrect(170, 170, 660, 140, 28, "#107C10")                          # green block
    for x in (300, 724):                                               # binder rings
        rrect(x - 22, 880, 44, 90, 22, "#f2f2f7")
    NSGraphicsContext.restoreGraphicsState()

    with tempfile.TemporaryDirectory() as tmp:
        master = Path(tmp) / "icon.png"
        master.write_bytes(bytes(rep.representationUsingType_properties_(NSPNGFileType, {})))
        iconset = Path(tmp) / "AppIcon.iconset"
        iconset.mkdir()
        for px in (16, 32, 128, 256, 512):
            for scale in (1, 2):
                out = iconset / (f"icon_{px}x{px}" + ("@2x" if scale == 2 else "") + ".png")
                _run("sips", "-z", px * scale, px * scale, master, "--out", out)
        _run("iconutil", "-c", "icns", iconset, "-o", dest)


def _stable_path(p: Path) -> Path:
    """Rewrite /opt/homebrew/Cellar/<keg>/<version>/... to the versionless /opt/homebrew/opt/<keg>/...
    symlink: launch.conf then never changes across brew upgrades, so the signed bundle's cdhash -
    and the user's TCC grants - survive upgrades."""
    parts = p.parts
    if "Cellar" in parts:
        i = parts.index("Cellar")
        if len(parts) > i + 2:
            opt = Path(*parts[:i]) / "opt" / parts[i + 1]
            candidate = opt.joinpath(*parts[i + 3:])
            if candidate.exists() or opt.exists():
                return candidate
    return p


def _assemble(app: Path, previous: Path | None = None) -> Path:
    """Write and ad-hoc sign the bundle at app (a scratch location). Deterministic: the same
    install always produces byte-identical files and therefore the same cdhash. previous is
    the installed bundle, whose icon is reused when the package ships none."""
    import calendar_agenda as ca
    macos, res = app / "Contents" / "MacOS", app / "Contents" / "Resources"
    macos.mkdir(parents=True)
    res.mkdir()
    # prebuilt universal binary: real Mach-O so TCC attributes permissions to
    # CalWeave, and identical everywhere so its cdhash - and the user's grants -
    # survive rebuilds and brew upgrades (paths live in launch.conf, not the binary)
    shutil.copy(PROJECT_DIR / "assets" / "launcher", macos / EXECUTABLE)
    (macos / EXECUTABLE).chmod(0o755)
    # the launcher embeds python in-process (dlopen libpython + Py_Initialize):
    # the running process IS the CalWeave binary, so the menu bar settings, tab
    # switcher and TCC all show "CalWeave" - no python3.x anywhere
    import sysconfig
    libpython = Path(sysconfig.get_config_var("LIBDIR")) / f"libpython{sysconfig.get_python_version()}.dylib"
    (res / "launch.conf").write_text("\n".join([
        str(_stable_path(libpython)), str(_stable_path(PROJECT_DIR / "menubar.py")),
        str(ca.DEFAULT_CONFIG), str(_stable_path(PROJECT_DIR)),
        str(_stable_path(Path(sysconfig.get_path("purelib")))),
        str(_stable_path(Path(sys.base_prefix))),
        str(_stable_path(Path(sys.executable))),  # for spawning helper processes (webview)
    ]) + "\n")
    icon = PROJECT_DIR / "assets" / "AppIcon.icns"
    old_icon = previous / "Contents" / "Resources" / "AppIcon.icns" if previous else None
    if icon.exists():
        shutil.copy(icon, res / "AppIcon.icns")
    elif old_icon is not None and old_icon.exists():
        # the drawn icon is not guaranteed to be byte-identical between runs; keep the
        # installed one so a re-install does not change the cdhash
        shutil.copy(old_icon, res / "AppIcon.icns")
    else:
        make_icon(res / "AppIcon.icns")
    usage = ("CalWeave reads only the start and end times of your events to show one "
             "combined agenda on this Mac. Nothing is changed or sent anywhere.")
    with open(app / "Contents" / "Info.plist", "wb") as f:
        plistlib.dump({
            "CFBundleName": APP_NAME,
            "CFBundleDisplayName": APP_NAME,
            "CFBundleIdentifier": BUNDLE_ID,
            "CFBundleExecutable": EXECUTABLE,
            "CFBundlePackageType": "APPL",
            "CFBundleShortVersionString": BUNDLE_SHORT_VERSION,
            "CFBundleVersion": BUNDLE_VERSION,
            "CFBundleIconFile": "AppIcon",
            "LSUIElement": True,  # menu bar only, no Dock icon
            "LSMinimumSystemVersion": "13.0",
            "LSApplicationCategoryType": "public.app-category.productivity",
            "NSHighResolutionCapable": True,
            "NSCalendarsFullAccessUsageDescription": usage,
            "NSCalendarsUsageDescription": usage,
        }, f)
    _run("codesign", "--force", "--sign", "-", "--timestamp=none", app)  # ad-hoc signature
    return app


def _same_tree(a: Path, b: Path) -> bool:
    """True if both directories hold the same files with the same bytes."""
    if not (a.is_dir() and b.is_dir()):
        return False
    files_a = sorted(p.relative_to(a) for p in a.rglob("*") if p.is_file())
    files_b = sorted(p.relative_to(b) for p in b.rglob("*") if p.is_file())
    return files_a == files_b and all(filecmp.cmp(a / f, b / f, shallow=False) for f in files_a)


def install_app(dest: Path | None = None) -> tuple[Path, bool]:
    """Build the bundle and put it at dest (default APP_PATH) unless an identical one is
    already there. Returns (dest, changed)."""
    dest = dest or APP_PATH
    with tempfile.TemporaryDirectory() as tmp:
        app = _assemble(Path(tmp) / f"{APP_NAME}.app", previous=dest)
        old = dest.parent / "Calendar Agenda.app"  # pre-rename name
        if old.exists() and old != dest:
            shutil.rmtree(old)
        if _same_tree(app, dest):
            return dest, False
        dest.parent.mkdir(parents=True, exist_ok=True)
        if dest.exists():
            shutil.rmtree(dest)
        shutil.move(str(app), str(dest))
    subprocess.run(["/System/Library/Frameworks/CoreServices.framework/Frameworks/LaunchServices.framework/"
                    "Support/lsregister", "-f", str(dest)], capture_output=True)
    return dest, True


def build(dest: Path | None = None) -> Path:
    return install_app(dest)[0]


def cdhash(app: Path | None = None) -> str | None:
    app = app or APP_PATH
    r = subprocess.run(["codesign", "-dvvv", str(app)], capture_output=True, text=True)
    return next((l.split("=", 1)[1] for l in r.stderr.splitlines() if l.startswith("CDHash=")), None)


def _uid() -> str:
    return str(os.getuid())


def _bootout(label: str) -> None:
    subprocess.run(["launchctl", "bootout", f"gui/{_uid()}/{label}"], capture_output=True)


def agent_installed() -> bool:
    return AGENT_PLIST.exists()


def agent_plist(app: Path | None = None) -> dict:
    """Start the app at login (and now); restart it if it crashes, not when you Quit it."""
    app = app or APP_PATH
    return {
        "Label": AGENT_LABEL,
        "ProgramArguments": [str(app / "Contents" / "MacOS" / EXECUTABLE)],
        "AssociatedBundleIdentifiers": [BUNDLE_ID],  # shows as "CalWeave" in Login Items
        "RunAtLoad": True,
        "KeepAlive": {"SuccessfulExit": False},
        "ThrottleInterval": 30,
        "ProcessType": "Interactive",
        "LimitLoadToSessionType": "Aqua",
    }


def _write_agent_plist(app: Path) -> bool:
    """Write the login agent plist; returns False if it was already identical."""
    data = plistlib.dumps(agent_plist(app))
    if AGENT_PLIST.exists() and AGENT_PLIST.read_bytes() == data:
        return False
    AGENT_PLIST.parent.mkdir(parents=True, exist_ok=True)
    AGENT_PLIST.write_bytes(data)
    return True


def agent_loaded() -> bool:
    r = subprocess.run(["launchctl", "print", f"gui/{_uid()}/{AGENT_LABEL}"], capture_output=True, text=True)
    return r.returncode == 0


def install_agent(app: Path | None = None, start: bool = True) -> None:
    """Write the login agent and, with start, (re)load it so the app runs now."""
    _write_agent_plist(app)
    if start:  # without start the running instance (maybe this very process) is left alone
        _bootout(AGENT_LABEL)
        _run("launchctl", "bootstrap", f"gui/{_uid()}", AGENT_PLIST)


def ensure_agent(app: Path | None = None, restart: bool = False, app_changed: bool = False) -> str:
    """Make sure the login agent exists and the app runs, touching as little as possible.
    Returns what was done: "loaded", "restarted" or "unchanged"."""
    plist_changed = _write_agent_plist(app)
    if agent_loaded() and not plist_changed and not app_changed:
        if restart:
            _run("launchctl", "kickstart", "-k", f"gui/{_uid()}/{AGENT_LABEL}")
            return "restarted"
        return "unchanged"
    _bootout(AGENT_LABEL)
    _run("launchctl", "bootstrap", f"gui/{_uid()}", AGENT_PLIST)
    return "loaded"


def _webview_pidfile() -> Path:
    import calendar_agenda as ca
    return ca.DATA_DIR / "webview.pid"


def stop_webview(pidfile: Path | None = None) -> bool:
    """Stop a running dashboard window process (it lives outside the launchd job). Only signals
    the PID from webview.pid if that process really is webview_window.py: PIDs get reused."""
    pidfile = pidfile or _webview_pidfile()
    try:
        pid = int(pidfile.read_text().strip())
    except (OSError, ValueError):
        return False
    r = subprocess.run(["ps", "-p", str(pid), "-o", "command="], capture_output=True, text=True)
    stopped = False
    if r.returncode == 0 and "webview_window" in r.stdout:
        try:
            os.kill(pid, signal.SIGTERM)
            stopped = True
        except ProcessLookupError:
            pass
    pidfile.unlink(missing_ok=True)
    return stopped


def remove_agent(stop: bool = True) -> None:
    if stop:
        _bootout(AGENT_LABEL)
    AGENT_PLIST.unlink(missing_ok=True)


def disable_login_start() -> None:
    """Keep the app running now, but don't start it at the next login."""
    AGENT_PLIST.unlink(missing_ok=True)


def remove_old_agents() -> list[str]:
    removed = []
    for label in OLD_AGENTS:
        plist = AGENT_PLIST.parent / f"{label}.plist"
        _bootout(label)
        if plist.exists():
            plist.unlink()
            removed.append(label)
    return removed


def status() -> str:
    r = subprocess.run(["launchctl", "print", f"gui/{_uid()}/{AGENT_LABEL}"], capture_output=True, text=True)
    state = next((l.strip() for l in r.stdout.splitlines() if l.strip().startswith("state =")), "not loaded")
    return (f"app:        {APP_PATH} ({'installed' if APP_PATH.exists() else 'missing'})\n"
            f"login item: {'yes' if agent_installed() else 'no'} ({AGENT_PLIST})\n"
            f"agent:      {state}\n"
            f"log:        {LOG}")


def _request_open_on_start() -> Path:
    import calendar_agenda as ca
    marker = ca.DATA_DIR / "open-on-start"
    ca.DATA_DIR.mkdir(parents=True, exist_ok=True)
    marker.write_text("1", encoding="utf-8")
    return marker


def _open_running_app(app: Path) -> None:
    import calendar_agenda as ca
    cfg = ca.load_config(require=False)
    if not (cfg and ca.wait_for_server(cfg)):
        return
    r = subprocess.run(["open", str(app)], capture_output=True)
    if r.returncode != 0:
        subprocess.run(["open", ca.dashboard_url(cfg)], check=False)


def main() -> int:
    p = argparse.ArgumentParser(description=f"Build/install {APP_NAME}.app")
    sub = p.add_subparsers(dest="cmd", required=True)
    sub.add_parser("build", help="(re)build the .app in ~/Applications")
    ins = sub.add_parser("install", help="build if needed, (re)start now and start at every login")
    ins.add_argument("--open", action="store_true", help="open the dashboard window once the app is ready")
    ens = sub.add_parser("ensure", help="like install, but leave an up-to-date running app alone")
    ens.add_argument("--open", action="store_true", help="open the dashboard window once the app is ready")
    u = sub.add_parser("uninstall", help="stop and remove the login agent")
    u.add_argument("--remove-app", action="store_true", help="also delete the .app")
    sub.add_parser("status")
    args = p.parse_args()

    if args.cmd == "build":
        print(f"Built {build()}")
    elif args.cmd in ("install", "ensure"):
        write_fallback_uninstaller()
        before = cdhash() if APP_PATH.exists() else None
        app, changed = install_app()
        print(f"Built {app}" if changed else f"{app} is up to date")
        if changed and before and before != cdhash(app):
            # an ad-hoc signed app gets a new identity when it changes; macOS would keep
            # rejecting the old Accessibility grant, so clear it and let macOS ask again
            subprocess.run(["tccutil", "reset", "Accessibility", BUNDLE_ID], capture_output=True)
            print(f"The app changed: grant CalWeave access again in {accessibility_settings_path()} when macOS asks.")
        for label in remove_old_agents():
            print(f"Removed old background job {label} (the app replaces it)")
        will_start = args.cmd == "install" or changed or not agent_loaded()
        marker = _request_open_on_start() if (args.open and will_start) else None
        done = ensure_agent(app, restart=args.cmd == "install", app_changed=changed)
        print({"loaded": f"Started {APP_NAME}", "restarted": f"Restarted {APP_NAME}",
               "unchanged": f"{APP_NAME} is already running"}[done]
              + "; it will start at every login. Look for it in the menu bar.")
        print("On first run macOS asks for Calendar access and Accessibility for 'CalWeave' "
              f"({accessibility_settings_path()}).")
        if args.open:
            if done == "unchanged":
                if marker is not None:
                    marker.unlink(missing_ok=True)
                _open_running_app(app)
            else:
                import calendar_agenda as ca
                cfg = ca.load_config(require=False)
                if cfg:
                    ca.wait_for_server(cfg)
    elif args.cmd == "uninstall":
        remove_agent()
        print("Stopped and removed the login agent.")
        if stop_webview():
            print("Closed the dashboard window.")
        if args.remove_app and APP_PATH.exists():
            shutil.rmtree(APP_PATH)
            print(f"Deleted {APP_PATH}")
        brew = shutil.which("brew") or next((c for c in ("/opt/homebrew/bin/brew", "/usr/local/bin/brew") if os.path.exists(c)), None)
        if brew:
            r = subprocess.run([brew, "list", "--formula", "--full-name"], capture_output=True, text=True)
            if r.returncode == 0 and any(l.endswith("/calweave") for l in r.stdout.splitlines()):
                print("To also remove the brew package and tap:")
                print("  brew uninstall francoisharmse/calweave/calweave && brew untap francoisharmse/calweave")
    else:
        print(status())
    return 0


if __name__ == "__main__":
    sys.exit(main())
