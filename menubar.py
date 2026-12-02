#!/usr/bin/env python3
"""
menubar.py - optional macOS menu bar view of today's consolidated agenda (uses rumps).

The title shows the current/next appointment (⚠ when something overlaps, ◌ when a calendar's
data is stale); the menu lists today's blocks and opens the week-view dashboard.

    uv run calendar-agenda-menubar [--config config.yaml]
"""
from __future__ import annotations

import argparse
import datetime as dt
import fcntl
import os
import signal
import subprocess
import sys
import threading
import time
from pathlib import Path

import rumps

import calendar_agenda as ca


class AgendaApp(rumps.App):
    background_refresh = True  # tests switch this off to refresh synchronously

    def __init__(self, cfg_path: Path, with_server: bool = False):
        super().__init__("📅", quit_button=None)
        self.cfg_path = cfg_path
        self.cfg = ca.load_config(cfg_path)
        self.events: list[ca.Event] = []
        self.notices: list[str] = []
        self.error: str | None = None
        self.embedded_server = None
        self.windows = WINDOWS
        self._refreshing = threading.Lock()
        self._startup_code_path = os.path.realpath(ca.__file__)
        self._restarting = False
        if with_server:
            self.ensure_server()
            self.ask_accessibility()
            marker = ca.DATA_DIR / "open-on-start"
            if marker.exists():
                marker.unlink(missing_ok=True)
                call_on_main(lambda: self.open_dashboard(None))
        self.timer = rumps.Timer(self.refresh, max(60, self.cfg.refresh_minutes * 60))
        self.timer.start()
        self.title_timer = rumps.Timer(self._tick, 30)
        self.title_timer.start()
        self.refresh(None)

    def _maybe_restart_on_upgrade(self) -> bool:
        """Restart the launchd-managed app when brew upgrades the underlying package on disk."""
        if self._restarting or os.environ.get("CALENDAR_AGENDA_APP") != "1":
            return False
        current = os.path.realpath(ca.__file__)
        if current == self._startup_code_path or not os.path.exists(ca.__file__):
            return False
        try:
            import macapp
            if not macapp.agent_loaded():
                return False
            label = macapp.AGENT_LABEL
        except Exception:
            return False
        self._restarting = True
        print(f"[menubar] detected package upgrade ({self._startup_code_path} -> {current}); restarting",
              file=sys.stderr)
        subprocess.Popen(
            ["launchctl", "kickstart", "-k", f"gui/{os.getuid()}/{label}"],
            stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
            start_new_session=True,
        )
        return True

    def _tick(self, _sender=None):
        self.windows.reap()  # backstop: the watcher thread normally reaps a closed window at once
        self._maybe_restart_on_upgrade()
        self.update_title()

    def refresh(self, _sender, background: bool | None = None):
        """Load the agenda off the main thread (EventKit, ics downloads and browser reads can be
        slow) and apply the result on the main thread. A refresh already running is not doubled."""
        if not self._refreshing.acquire(blocking=False):
            return
        if not (self.background_refresh if background is None else background):
            self._refresh_work()
            return
        threading.Thread(target=self._refresh_work, daemon=True, name="menubar-refresh").start()

    def _refresh_work(self):
        try:
            try:
                cfg = ca.load_config(self.cfg_path)  # pick up changes made in the dashboard
                if not ca.server_running(cfg):  # the dashboard server refreshes on its own
                    ca.refresh_all(cfg)
                agenda = ca.get_agenda(cfg)
                result = (cfg, agenda.events, agenda.notices, None)
            except Exception as exc:  # keep the menu bar app alive
                result = (None, self.events, self.notices, str(exc))
        finally:
            self._refreshing.release()
        call_on_main(self._apply_refresh, result)

    def _apply_refresh(self, result):
        cfg, self.events, self.notices, self.error = result
        if cfg is not None:
            self.cfg = cfg
        self.rebuild_menu()
        self.update_title()

    def update_title(self):
        if self.error:
            self.title = "📅 !"
            return
        now = dt.datetime.now().astimezone()
        warn = ("⚠ " if any(e.overlap and e.end > now for e in self.events) else "") + ("◌ " if self.notices else "")
        current = [e for e in self.events if e.start <= now < e.end]
        upcoming = [e for e in self.events if e.start > now]
        if current:
            e = current[0]
            self.title = f"{warn}● {e.label} → {e.time_range(now.date()).split('-')[1]}"
        elif upcoming:
            self.title = f"{warn}{upcoming[0].start:%H:%M} {upcoming[0].label}"
        else:
            self.title = f"{warn}📅 free"

    def rebuild_menu(self):
        self.menu.clear()
        today = dt.date.today()
        items: list = [rumps.MenuItem(today.strftime("%A %d %B"))]
        if self.error:
            items.append(rumps.MenuItem(f"Error: {self.error[:80]}"))
        elif not self.events:
            items.append(rumps.MenuItem("No appointments today"))
        for e in self.events:
            items.append(rumps.MenuItem(
                f"{'⚠ ' if e.overlap else '    '}{e.time_range(today)}  {e.label}{' ?' if e.tentative else ''}"))
        for n in self.notices:
            items.append(rumps.MenuItem(f"◌ {n[:90]}"))
        items += [
            None,
            rumps.MenuItem("Refresh now", callback=self.refresh),
            rumps.MenuItem("Open week view", callback=self.open_dashboard),
            rumps.MenuItem("Calendars…", callback=lambda _: self.open_dashboard(None, "#calendars")),
            rumps.MenuItem("Help", callback=lambda _: self.open_dashboard(None, "help")),
            None,
            *self.login_item(),
            rumps.MenuItem("Quit", callback=self.quit_app),
        ]
        self.menu = items

    def ask_accessibility(self):
        """Web calendars need Accessibility: let macOS show its prompt (adds the app to the list)."""
        if not self.cfg.of_type("web"):
            return
        try:
            import outlook_web_reader as ow
            if not ow.is_trusted(prompt=False):
                ow.is_trusted(prompt=True)
        except Exception:
            pass

    def ensure_server(self):
        """Run the dashboard server inside this app unless one is already running."""
        if self.embedded_server is None and not ca.server_running(self.cfg):
            import server
            try:
                self.embedded_server = server.start_in_thread(self.cfg_path)
            except OSError as exc:
                print(f"[menubar] could not start the dashboard server: {exc}", file=sys.stderr)

    def open_dashboard(self, _sender, anchor: str = ""):
        self.ensure_server()
        self.windows.open(ca.dashboard_url(self.cfg) + anchor)

    def quit_app(self, _sender=None):
        """Close the dashboard window process first, then quit the menu bar app."""
        shutdown_windows(self.windows)
        rumps.quit_application()

    def login_item(self) -> list:
        try:
            import macapp
        except ImportError:
            return []
        if not macapp.APP_PATH.exists():
            return []
        item = rumps.MenuItem("Open at login", callback=self.toggle_login)
        item.state = 1 if macapp.agent_installed() else 0
        return [item]

    def toggle_login(self, sender):
        import macapp
        if macapp.agent_installed():
            macapp.disable_login_start()
        else:
            macapp.install_agent(start=False)  # takes effect at next login; this instance keeps running
        sender.state = 1 if macapp.agent_installed() else 0


def call_on_main(fn, *args) -> None:
    """Run fn on the main (AppKit) thread; directly when PyObjC isn't there (tests, other OS)."""
    try:
        from PyObjCTools import AppHelper
    except ImportError:
        fn(*args)
        return
    AppHelper.callAfter(fn, *args)


def _activate_process_when_ready(pid: int) -> None:
    def activate() -> None:
        try:
            from AppKit import (NSApplicationActivateAllWindows, NSApplicationActivateIgnoringOtherApps,
                                NSRunningApplication)
            options = NSApplicationActivateAllWindows | NSApplicationActivateIgnoringOtherApps
            for _ in range(10):
                app = NSRunningApplication.runningApplicationWithProcessIdentifier_(pid)
                if app is not None and app.activateWithOptions_(options):
                    return
                time.sleep(0.2)
        except Exception:
            pass

    threading.Thread(target=activate, daemon=True).start()


HELPER = Path(__file__).resolve().parent / "webview_window.py"


def _python() -> str:
    return os.environ.get("CALWEAVE_PYTHON") or sys.executable


def _open_in_browser(url: str) -> None:
    subprocess.run(["open", url], check=False)


class WindowManager:
    """Owns the dashboard window process (webview_window.py).

    The child gets the read end of a pipe as its stdin (the lifeline). This process keeps the
    write end open for as long as it lives: one URL per line navigates the open window, and EOF
    (written on close(), or by the kernel when this process dies for any reason, even SIGKILL)
    makes the window process exit, which also ends its WebKit helper processes.
    """

    def __init__(self, helper: Path = HELPER, python=_python, spawn=subprocess.Popen,
                 fallback=_open_in_browser, activate=_activate_process_when_ready, watch: bool = True):
        self.helper = helper
        self.python = python
        self.spawn = spawn
        self.fallback = fallback
        self.activate = activate
        self.watch = watch
        self.proc = None
        self._lifeline = None
        self._lock = threading.RLock()  # re-entrant: a SIGTERM handler may run while open() holds it

    def alive(self) -> bool:
        with self._lock:
            return self.proc is not None and self.proc.poll() is None

    def open(self, url: str) -> None:
        """Show url: navigate the open window, or start a window process."""
        with self._lock:
            self.reap()
            if self.proc is not None and self.navigate(url):
                self.activate(self.proc.pid)
                return
            self._drop()  # a child that no longer reads its lifeline is on its way out
            self._spawn(url)

    def navigate(self, url: str) -> bool:
        """Send url to the running window; False when there is none or it is gone."""
        with self._lock:
            if self._lifeline is None or "\n" in url or "\r" in url:
                return False
            try:
                self._lifeline.write(url + "\n")
                self._lifeline.flush()
                return True
            except (OSError, ValueError):  # BrokenPipeError: the window process has exited
                return False

    def _spawn(self, url: str) -> None:
        python = self.python() if callable(self.python) else self.python
        read_fd, write_fd = os.pipe()  # both ends are non-inheritable: only the child's stdin gets one
        try:
            proc = self.spawn([python, str(self.helper), "--lifeline", url],
                              stdin=read_fd, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                              start_new_session=True, close_fds=True)
        except OSError:
            os.close(write_fd)
            self.fallback(url)
            return
        finally:
            os.close(read_fd)
        self.proc = proc
        self._lifeline = os.fdopen(write_fd, "w", encoding="utf-8")
        if self.watch:
            threading.Thread(target=self._watch, args=(proc,), daemon=True, name="webview-reaper").start()
        self.activate(proc.pid)

    def _watch(self, proc) -> None:
        """Reap the child as soon as it exits (closing the window ends it), so no zombie stays."""
        try:
            proc.wait()
        except Exception:
            return
        with self._lock:
            if self.proc is proc:
                self._drop()

    def reap(self) -> bool:
        """Forget a child that has exited (poll() also reaps it). True when one was cleared."""
        with self._lock:
            if self.proc is not None and self.proc.poll() is not None:
                self._drop()
                return True
            return False

    def _drop(self) -> None:
        if self._lifeline is not None:
            try:
                self._lifeline.close()
            except OSError:
                pass
        self._lifeline = None
        self.proc = None

    def close(self, timeout: float = 2.0, grace: float = 0.5) -> None:
        """Close the window process: EOF on the lifeline, then SIGTERM, then SIGKILL; always reaped."""
        with self._lock:
            proc = self.proc
            self._drop()
            if proc is None or proc.poll() is not None:
                return
            for step in (None, proc.terminate, proc.kill):
                if step is not None:
                    try:
                        step()
                    except OSError:
                        return  # already gone
                try:
                    proc.wait(timeout=grace if step is None else timeout)
                    return
                except subprocess.TimeoutExpired:
                    continue


WINDOWS = WindowManager()


def _webview_pidfile() -> Path:
    return ca.DATA_DIR / "webview.pid"


def _process_command(pid: int) -> str:
    try:
        res = subprocess.run(["ps", "-o", "command=", "-p", str(pid)], capture_output=True, text=True, timeout=5)
    except (OSError, subprocess.SubprocessError):
        return ""
    return res.stdout.strip() if res.returncode == 0 else ""


def is_webview_process(pid: int, command=_process_command) -> bool:
    """PIDs get reused: only treat pid as ours when it really runs webview_window.py."""
    if pid <= 1 or pid == os.getpid():
        return False
    return "webview_window.py" in command(pid)


def kill_orphan_window(pidfile: Path | None = None, exclude: int | None = None, command=_process_command,
                       kill=os.kill, timeout: float = 2.0) -> bool:
    """Stop a window process this app doesn't own (left by an older instance or a second launch).
    Returns True when a process was signalled."""
    pidfile = pidfile or _webview_pidfile()
    try:
        pid = int(pidfile.read_text().strip())
    except (OSError, ValueError):
        return False
    if pid == exclude:
        return False
    if not is_webview_process(pid, command):
        pidfile.unlink(missing_ok=True)  # stale: the process is gone or the pid was reused
        return False
    try:
        kill(pid, signal.SIGTERM)
        deadline = time.monotonic() + timeout
        while time.monotonic() < deadline:
            time.sleep(0.05)
            kill(pid, 0)  # raises ProcessLookupError once it's gone
        kill(pid, signal.SIGKILL)
    except (ProcessLookupError, PermissionError):
        pass
    return True


def shutdown_windows(manager: WindowManager | None = None) -> None:
    """Quit path (Quit item, Cmd-Q, logout, SIGTERM): close our window and any orphan."""
    manager = manager or WINDOWS
    own = manager.proc.pid if manager.proc is not None else None
    try:
        manager.close()
    finally:
        kill_orphan_window(exclude=own)


def open_dashboard_window(url: str) -> None:
    """Open the dashboard in this app's native window (a browser tab if pywebview isn't available)."""
    WINDOWS.open(url)


def open_standalone_window(url: str) -> None:
    """For a second launch that exits right away: a window without a lifeline, which the running
    instance stops on Quit through the pid file."""
    try:
        process = subprocess.Popen([_python(), str(HELPER), url], stdin=subprocess.DEVNULL,
                                   stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                                   start_new_session=True)
        _activate_process_when_ready(process.pid)
    except OSError:
        _open_in_browser(url)


def install_quit_handlers(app: "AgendaApp", signal_fn=None) -> None:
    """Make Cmd-Q, logout and launchd's SIGTERM (bootout) take the same path as the Quit item.
    Even without these, the lifeline closes the window when this process is killed."""
    rumps.events.before_quit.register(lambda *_: shutdown_windows(app.windows))

    def on_sigterm(*_):
        app.quit_app()

    if signal_fn is None:
        try:  # Python signal handlers don't run while the Cocoa run loop idles; a mach port does
            from PyObjCTools import MachSignals
            signal_fn = MachSignals.signal
        except Exception:
            signal_fn = signal.signal
    signal_fn(signal.SIGTERM, on_sigterm)


def main() -> int:
    p = argparse.ArgumentParser(description="Menu bar agenda")
    p.add_argument("--config", type=Path, default=ca.DEFAULT_CONFIG)
    p.add_argument("--with-server", action="store_true", help="also run the dashboard server in this process")
    args = p.parse_args()

    # one instance only: a second launch just opens the week view
    ca.DATA_DIR.mkdir(parents=True, exist_ok=True)
    lock = open(ca.DATA_DIR / "menubar.lock", "w")
    try:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except BlockingIOError:
        cfg = ca.load_config(args.config)
        open_standalone_window(ca.dashboard_url(cfg))  # this process exits now: no lifeline
        return 0
    kill_orphan_window()  # a window left by an earlier instance has no lifeline to this one
    try:  # menu bar only: no Dock icon
        from AppKit import NSApplication, NSApplicationActivationPolicyAccessory
        NSApplication.sharedApplication().setActivationPolicy_(NSApplicationActivationPolicyAccessory)
    except Exception:
        pass

    # LaunchServices never re-runs the executable when a running app's icon is clicked;
    # it only sends a reopen event. Handle it so clicking CalWeave opens the dashboard.
    cfg = ca.load_config(args.config)
    dashboard_url = ca.dashboard_url(cfg)

    class ReopenNSApp(rumps.rumps.NSApp):
        def applicationShouldHandleReopen_hasVisibleWindows_(self, _sender, _has_windows):
            open_dashboard_window(dashboard_url)
            return True

    rumps.rumps.NSApp = ReopenNSApp
    app = AgendaApp(args.config, with_server=args.with_server)
    install_quit_handlers(app)
    app.run()
    return 0


if __name__ == "__main__":
    sys.exit(main())
