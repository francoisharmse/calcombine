#!/usr/bin/env python3
"""
macapp.py - build and install "CalWeave.app", a menu bar app that starts at login.

The app is a tiny native launcher (compiled here with clang) that runs this project's
uv-managed Python: .venv/bin/python menubar.py --with-server. Code and dependencies stay
managed by uv in the project folder; rebuild the app only if you move the folder.

macOS permissions (Calendars, Accessibility) belong to the app, because it is the
"responsible" process for the Python it starts.

    uv run calendar-agenda-app install     # build to ~/Applications, start now and at login
    uv run calendar-agenda-app build       # only (re)build the .app
    uv run calendar-agenda-app uninstall   # stop, remove login agent (add --remove-app to delete it)
    uv run calendar-agenda-app status
"""
from __future__ import annotations

import argparse
import os
import plistlib
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

PROJECT_DIR = Path(__file__).resolve().parent
APP_NAME = "CalWeave"
BUNDLE_ID = "local.calendar-agenda"
EXECUTABLE = "CalWeave"
APP_PATH = Path.home() / "Applications" / f"{APP_NAME}.app"
AGENT_LABEL = "local.calendar-agenda.app"
AGENT_PLIST = Path.home() / "Library" / "LaunchAgents" / f"{AGENT_LABEL}.plist"
OLD_AGENTS = ("local.calendar-agenda", "local.calendar-agenda.menubar")  # pre-app background jobs
LOG = Path.home() / "Library" / "Logs" / "calendar-agenda.log"

LAUNCHER_C = r"""
#include <errno.h>
#include <fcntl.h>
#include <limits.h>
#include <signal.h>
#include <spawn.h>
#include <stdio.h>
#include <stdlib.h>
#include <sys/wait.h>
#include <unistd.h>

extern char **environ;
static pid_t child = 0;
static void forward(int sig) { if (child > 0) kill(child, sig); }

int main(void) {
    const char *proj = PROJECT_DIR;
    const char *py = PYBIN;
    const char *script = MENUBAR;
    const char *cfg = CFGFILE;
    char log[PATH_MAX];
    const char *home = getenv("HOME");
    snprintf(log, sizeof log, "%s/Library/Logs/calendar-agenda.log", home ? home : "/tmp");

    posix_spawn_file_actions_t fa;
    posix_spawn_file_actions_init(&fa);
    posix_spawn_file_actions_addopen(&fa, 1, log, O_WRONLY | O_CREAT | O_APPEND, 0644);
    posix_spawn_file_actions_adddup2(&fa, 1, 2);

    if (access(py, X_OK) != 0) {
        FILE *f = fopen(log, "a");
        if (f) { fprintf(f, "[app] %s not found - run 'uv sync' in %s\n", py, proj); fclose(f); }
        return 78;
    }
    setenv("PYTHONUNBUFFERED", "1", 1);
    setenv("CALENDAR_AGENDA_APP", "1", 1);  /* permissions belong to the app, not to python */
    if (chdir(proj) != 0) return 1;
    signal(SIGTERM, forward);
    signal(SIGINT, forward);
    signal(SIGHUP, forward);

    char *args[] = {py, script, "--config", cfg, "--with-server", NULL};
    if (posix_spawn(&child, py, &fa, NULL, args, environ) != 0) return 1;
    int st;
    while (waitpid(child, &st, 0) < 0) {
        if (errno != EINTR) return 1;
    }
    return WIFEXITED(st) ? WEXITSTATUS(st) : 1;
}
"""


def _run(*cmd, **kw):
    return subprocess.run([str(c) for c in cmd], check=True, capture_output=True, text=True, **kw)


def _version() -> str:
    try:
        import tomllib
        return tomllib.loads((PROJECT_DIR / "pyproject.toml").read_text())["project"]["version"]
    except Exception:
        return "0.0.0"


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


def _c_literal(s: str) -> str:
    return '"' + s.replace("\\", "\\\\").replace('"', '\\"') + '"'


def build(dest: Path = APP_PATH) -> Path:
    import calendar_agenda as ca
    py = Path(sys.executable).resolve()  # .venv/bin/python or the brew virtualenv's python
    if shutil.which("clang") is None:
        raise SystemExit("clang not found - install the Command Line Tools: xcode-select --install")
    with tempfile.TemporaryDirectory() as tmp:
        app = Path(tmp) / f"{APP_NAME}.app"
        macos, res = app / "Contents" / "MacOS", app / "Contents" / "Resources"
        macos.mkdir(parents=True)
        res.mkdir()
        src = Path(tmp) / "launcher.c"
        src.write_text(LAUNCHER_C)
        _run("clang", "-O2", "-Wall", "-mmacosx-version-min=13.0",
             f"-DPROJECT_DIR={_c_literal(str(PROJECT_DIR))}",
             f"-DPYBIN={_c_literal(str(py))}",
             f"-DMENUBAR={_c_literal(str(PROJECT_DIR / 'menubar.py'))}",
             f"-DCFGFILE={_c_literal(str(ca.DEFAULT_CONFIG))}",
             "-o", macos / EXECUTABLE, src)
        icon = PROJECT_DIR / "assets" / "AppIcon.icns"
        if icon.exists():
            shutil.copy(icon, res / "AppIcon.icns")
        else:
            make_icon(res / "AppIcon.icns")
        version = _version()
        usage = ("CalWeave reads only the start and end times of your events to show one "
                 "combined agenda on this Mac. Nothing is changed or sent anywhere.")
        with open(app / "Contents" / "Info.plist", "wb") as f:
            plistlib.dump({
                "CFBundleName": APP_NAME,
                "CFBundleDisplayName": APP_NAME,
                "CFBundleIdentifier": BUNDLE_ID,
                "CFBundleExecutable": EXECUTABLE,
                "CFBundlePackageType": "APPL",
                "CFBundleShortVersionString": version,
                "CFBundleVersion": version,
                "CFBundleIconFile": "AppIcon",
                "LSUIElement": True,  # menu bar only, no Dock icon
                "LSMinimumSystemVersion": "13.0",
                "LSApplicationCategoryType": "public.app-category.productivity",
                "NSHighResolutionCapable": True,
                "NSCalendarsFullAccessUsageDescription": usage,
                "NSCalendarsUsageDescription": usage,
            }, f)
        _run("codesign", "--force", "--sign", "-", "--timestamp=none", app)  # ad-hoc signature
        dest.parent.mkdir(parents=True, exist_ok=True)
        if dest.exists():
            shutil.rmtree(dest)
        old = dest.parent / "Calendar Agenda.app"  # pre-rename name
        if old.exists() and old != dest:
            shutil.rmtree(old)
        shutil.move(str(app), str(dest))
    subprocess.run(["/System/Library/Frameworks/CoreServices.framework/Frameworks/LaunchServices.framework/"
                    "Support/lsregister", "-f", str(dest)], capture_output=True)
    return dest


def cdhash(app: Path = APP_PATH) -> str | None:
    r = subprocess.run(["codesign", "-dvvv", str(app)], capture_output=True, text=True)
    return next((l.split("=", 1)[1] for l in r.stderr.splitlines() if l.startswith("CDHash=")), None)


def _uid() -> str:
    return str(os.getuid())


def _bootout(label: str) -> None:
    subprocess.run(["launchctl", "bootout", f"gui/{_uid()}/{label}"], capture_output=True)


def agent_installed() -> bool:
    return AGENT_PLIST.exists()


def install_agent(app: Path = APP_PATH, start: bool = True) -> None:
    """Start the app at login (and now); restart it if it crashes, not when you Quit it."""
    AGENT_PLIST.parent.mkdir(parents=True, exist_ok=True)
    with open(AGENT_PLIST, "wb") as f:
        plistlib.dump({
            "Label": AGENT_LABEL,
            "ProgramArguments": [str(app / "Contents" / "MacOS" / EXECUTABLE)],
            "AssociatedBundleIdentifiers": [BUNDLE_ID],  # shows as "CalWeave" in Login Items
            "RunAtLoad": True,
            "KeepAlive": {"SuccessfulExit": False},
            "ThrottleInterval": 30,
            "ProcessType": "Interactive",
            "LimitLoadToSessionType": "Aqua",
        }, f)
    _bootout(AGENT_LABEL)
    if start:
        _run("launchctl", "bootstrap", f"gui/{_uid()}", AGENT_PLIST)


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


def main() -> int:
    p = argparse.ArgumentParser(description=f"Build/install {APP_NAME}.app")
    sub = p.add_subparsers(dest="cmd", required=True)
    sub.add_parser("build", help="(re)build the .app in ~/Applications")
    sub.add_parser("install", help="build, start now and at every login")
    u = sub.add_parser("uninstall", help="stop and remove the login agent")
    u.add_argument("--remove-app", action="store_true", help="also delete the .app")
    sub.add_parser("status")
    args = p.parse_args()

    if args.cmd == "build":
        print(f"Built {build()}")
    elif args.cmd == "install":
        before = cdhash()
        app = build()
        print(f"Built {app}")
        if before and before != cdhash(app):
            # an ad-hoc signed app gets a new identity when it changes; macOS would keep
            # rejecting the old Accessibility grant, so clear it and let macOS ask again
            subprocess.run(["tccutil", "reset", "Accessibility", BUNDLE_ID], capture_output=True)
            print("The app changed: switch Accessibility on again for CalWeave when macOS asks.")
        for label in remove_old_agents():
            print(f"Removed old background job {label} (the app replaces it)")
        install_agent(app)
        print(f"Started {APP_NAME}; it will start at every login. Look for it in the menu bar.")
        print("On first run macOS asks for Calendar access and Accessibility for 'CalWeave'.")
    elif args.cmd == "uninstall":
        remove_agent()
        print("Stopped and removed the login agent.")
        if args.remove_app and APP_PATH.exists():
            shutil.rmtree(APP_PATH)
            print(f"Deleted {APP_PATH}")
    else:
        print(status())
    return 0


if __name__ == "__main__":
    sys.exit(main())
