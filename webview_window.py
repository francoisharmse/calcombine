#!/usr/bin/env python3
"""
webview_window.py - open the dashboard in a native window instead of a browser tab.

Started as a child process by the menu bar app (rumps already owns the main run loop,
so the window can't live in that process). One window per process.

    webview_window.py --lifeline URL   # started by the menu bar app (menubar.WindowManager)
    webview_window.py URL              # stand-alone

With --lifeline, stdin is a pipe from the menu bar app: each line is a URL to show in the
open window, and EOF (the app quit or died) closes the window and ends this process.
Closing the window always ends this process, which also ends its WebKit helper processes.
Without --lifeline, a second launch brings the open window to the front and exits.
"""
from __future__ import annotations

import fcntl
import os
import sys
import threading
import time
from pathlib import Path

import calendar_agenda as ca

EXIT_GRACE = 2.0  # seconds a closing window gets before the process exits anyway


def pidfile_path() -> Path:
    return ca.DATA_DIR / "webview.pid"


def lock_path() -> Path:
    return ca.DATA_DIR / "webview.lock"


def acquire_single_instance(path: Path, wait: float = 0.0):
    """Take the single-window lock; returns the open lock file, or None when another window
    holds it. wait: keep trying that long (a window that is closing still holds it briefly)."""
    path.parent.mkdir(parents=True, exist_ok=True)
    lock = open(path, "w")
    deadline = time.monotonic() + wait
    while True:
        try:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
            return lock
        except BlockingIOError:
            if time.monotonic() >= deadline:
                lock.close()
                return None
            time.sleep(0.1)


def is_dashboard_url(url: str) -> bool:
    """Only the local dashboard is ever loaded from the lifeline."""
    return url.startswith(("http://127.0.0.1:", "http://localhost:"))


def lifeline_reader(stream, on_url, on_eof) -> None:
    """Read URLs, one per line, until EOF; then call on_eof()."""
    try:
        for line in stream:
            url = line.strip()
            if url and is_dashboard_url(url):
                try:
                    on_url(url)
                except Exception as exc:
                    print(f"[webview] could not show {url}: {exc}", file=sys.stderr)
    except (OSError, ValueError):
        pass
    on_eof()


def write_pidfile(path: Path) -> None:
    ca.write_atomic(path, str(os.getpid()), mode=0o600)


def remove_pidfile(path: Path) -> None:
    """Remove the pid file, but only if it is still ours."""
    try:
        if path.read_text().strip() == str(os.getpid()):
            path.unlink()
    except (OSError, ValueError):
        pass


def show_url(window, url: str) -> None:
    window.load_url(url)
    for bring_to_front in ("restore", "show"):  # un-minimize, then make key and activate
        try:
            getattr(window, bring_to_front)()
        except Exception:
            pass


def run(webview, url: str, pidfile: Path, lifeline=None, exit_fn=os._exit, grace: float = EXIT_GRACE):
    """Create the window and run the GUI loop. Returns the window (for tests)."""
    window = webview.create_window("CalWeave", url, width=1180, height=780, min_size=(720, 480))

    def on_closed(*_):
        remove_pidfile(pidfile)
        exit_fn(0)  # don't idle in a run loop with no window: end now, WebKit helpers go with us

    window.events.closed += on_closed

    if lifeline is not None:
        def on_eof():
            backstop = threading.Timer(grace, exit_fn, args=(0,))
            backstop.daemon = True
            backstop.start()
            try:
                window.destroy()  # closed fires and exits; the timer covers a hung window
            except Exception:
                remove_pidfile(pidfile)
                exit_fn(0)

        threading.Thread(target=lifeline_reader, args=(lifeline, lambda u: show_url(window, u), on_eof),
                         daemon=True, name="lifeline").start()

    webview.start()
    return window


def parse_args(argv: list[str]) -> tuple[str | None, bool]:
    lifeline = "--lifeline" in argv
    urls = [a for a in argv if not a.startswith("--")]
    return (urls[0] if urls else None), lifeline


def main(argv: list[str] | None = None) -> int:
    url, use_lifeline = parse_args(sys.argv[1:] if argv is None else argv)
    if not url:
        return 2

    # one dashboard window: a stand-alone second launch focuses the existing one and exits
    lock = acquire_single_instance(lock_path(), wait=2.0 if use_lifeline else 0.0)
    if lock is None:
        _focus_running_window()
        return 0

    import webview

    pidfile = pidfile_path()
    write_pidfile(pidfile)
    try:
        _set_dock_icon()
        run(webview, url, pidfile, lifeline=sys.stdin if use_lifeline else None)
    finally:
        remove_pidfile(pidfile)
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
        pid = int(pidfile_path().read_text().strip())
        from AppKit import NSRunningApplication, NSApplicationActivateAllWindows
        app = NSRunningApplication.runningApplicationWithProcessIdentifier_(pid)
        if app is not None:
            app.activateWithOptions_(NSApplicationActivateAllWindows)
    except Exception:
        pass


if __name__ == "__main__":
    sys.exit(main())
