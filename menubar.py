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
import subprocess
import sys
import threading
import time
from pathlib import Path

import rumps

import calendar_agenda as ca


class AgendaApp(rumps.App):
    def __init__(self, cfg_path: Path, with_server: bool = False):
        super().__init__("📅", quit_button=None)
        self.cfg_path = cfg_path
        self.cfg = ca.load_config(cfg_path)
        self.events: list[ca.Event] = []
        self.notices: list[str] = []
        self.error: str | None = None
        self.embedded_server = None
        if with_server:
            self.ensure_server()
            self.ask_accessibility()
        self.timer = rumps.Timer(self.refresh, max(60, self.cfg.refresh_minutes * 60))
        self.timer.start()
        self.title_timer = rumps.Timer(lambda _: self.update_title(), 30)
        self.title_timer.start()
        self.refresh(None)

    def refresh(self, _sender):
        try:
            self.cfg = ca.load_config(self.cfg_path)  # pick up changes made in the dashboard
            if not ca.server_running(self.cfg):  # the dashboard server refreshes on its own
                ca.refresh_all(self.cfg)
            agenda = ca.get_agenda(self.cfg)
            self.events, self.notices, self.error = agenda.events, agenda.notices, None
        except Exception as exc:  # keep the menu bar app alive
            self.error = str(exc)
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
            rumps.MenuItem("Quit", callback=lambda _: rumps.quit_application()),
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
        open_dashboard_window(ca.dashboard_url(self.cfg) + anchor)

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


def open_dashboard_window(url: str) -> None:
    """Open the dashboard in a native window (a browser tab if pywebview isn't available)."""
    helper = Path(__file__).resolve().parent / "webview_window.py"
    python = os.environ.get("CALWEAVE_PYTHON") or sys.executable
    try:
        process = subprocess.Popen([python, str(helper), url],
                                   stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                                   start_new_session=True)
        _activate_process_when_ready(process.pid)
    except OSError:
        subprocess.run(["open", url], check=False)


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
        open_dashboard_window(ca.dashboard_url(cfg))
        return 0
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
    AgendaApp(args.config, with_server=args.with_server).run()
    return 0


if __name__ == "__main__":
    sys.exit(main())
