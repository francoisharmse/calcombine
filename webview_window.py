#!/usr/bin/env python3
"""
webview_window.py - open the dashboard in a native window instead of a browser tab.

Started as a child process by the menu bar app (rumps already owns the main run loop,
so the window can't live in that process). One window per process; if a window is
already open, the new process brings it to the front and exits.
"""
from __future__ import annotations

import fcntl
import os
import sys
from pathlib import Path

import webview

import calendar_agenda as ca

PIDFILE = ca.DATA_DIR / "webview.pid"


def main() -> int:
    url = sys.argv[1] if len(sys.argv) > 1 else None
    if not url:
        return 2

    # one dashboard window: a second launch focuses the existing one and exits
    ca.DATA_DIR.mkdir(parents=True, exist_ok=True)
    lock = open(ca.DATA_DIR / "webview.lock", "w")
    try:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except BlockingIOError:
        _focus_running_window()
        return 0

    PIDFILE.write_text(str(os.getpid()))
    try:
        _set_dock_icon()
        webview.create_window("CalWeave", url, width=1180, height=780, min_size=(720, 480))
        webview.start()
    finally:
        PIDFILE.unlink(missing_ok=True)
    return 0


def _set_dock_icon() -> None:
    """This is a bare python process, so give its Dock icon the app icon (best-effort)."""
    candidates = [
        Path(__file__).resolve().parent / "assets" / "AppIcon.icns",
        Path.home() / "Applications" / "CalWeave.app" / "Contents" / "Resources" / "AppIcon.icns",
    ]
    try:
        from AppKit import NSApplication, NSImage
        for icns in candidates:
            img = NSImage.alloc().initWithContentsOfFile_(str(icns))
            if img is not None:
                NSApplication.sharedApplication().setApplicationIconImage_(img)
                return
    except Exception:
        pass


def _focus_running_window() -> None:
    """Bring the running window process to the front (best-effort)."""
    try:
        pid = int(PIDFILE.read_text().strip())
        from AppKit import NSRunningApplication, NSApplicationActivateAllWindows
        app = NSRunningApplication.runningApplicationWithProcessIdentifier_(pid)
        if app is not None:
            app.activateWithOptions_(NSApplicationActivateAllWindows)
    except Exception:
        pass


if __name__ == "__main__":
    sys.exit(main())
