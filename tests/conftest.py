"""Shared test setup: fake GUI modules and an isolated data directory.

rumps and webview are replaced by small fakes before any app module is imported, so no test
can start a Cocoa run loop, create a status item or open a window. AppKit is left alone (other
tests may need the real one); app code only imports it lazily and tests inject replacements.
"""
from __future__ import annotations

import sys
import types
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))


# ---------------------------------------------------------------- fake rumps
class _Emitter:
    def __init__(self):
        self.callbacks = []

    def register(self, fn):
        self.callbacks.append(fn)
        return fn

    def emit(self, *args):
        for fn in list(self.callbacks):
            fn(*args)


class FakeMenuItem:
    def __init__(self, title, callback=None):
        self.title = title
        self.callback = callback
        self.state = 0

    def __repr__(self):
        return f"MenuItem({self.title!r})"


class FakeTimer:
    def __init__(self, callback, interval):
        self.callback = callback
        self.interval = interval
        self.started = False

    def start(self):
        self.started = True

    def stop(self):
        self.started = False


class FakeApp:
    def __init__(self, name, quit_button=None, **_):
        self.title = name
        self._menu = []

    @property
    def menu(self):
        return self._menu

    @menu.setter
    def menu(self, items):
        self._menu.extend(items)

    def run(self, **_):
        raise AssertionError("tests must not start the rumps run loop")


class FakeNSAppDelegate:
    pass


def _make_fake_rumps():
    rumps = types.ModuleType("rumps")
    rumps.App = FakeApp
    rumps.MenuItem = FakeMenuItem
    rumps.Timer = FakeTimer
    rumps.quit_calls = []
    rumps.quit_application = lambda sender=None: rumps.quit_calls.append(sender)
    rumps.events = types.SimpleNamespace(before_quit=_Emitter())
    rumps.rumps = types.SimpleNamespace(NSApp=FakeNSAppDelegate)
    return rumps


# ---------------------------------------------------------------- fake webview
class FakeEvent:
    def __init__(self):
        self.handlers = []

    def __iadd__(self, fn):
        self.handlers.append(fn)
        return self

    def set(self, *args):
        for fn in list(self.handlers):
            fn(*args)


class FakeWindow:
    def __init__(self, title, url, **kwargs):
        self.title, self.url, self.kwargs = title, url, kwargs
        self.events = types.SimpleNamespace(closed=FakeEvent(), closing=FakeEvent())
        self.calls = []

    def load_url(self, url):
        self.calls.append(("load_url", url))
        self.url = url

    def show(self):
        self.calls.append(("show",))

    def restore(self):
        self.calls.append(("restore",))

    def destroy(self):
        self.calls.append(("destroy",))
        self.events.closed.set()


def _make_fake_webview():
    webview = types.ModuleType("webview")
    webview.windows = []
    webview.started = 0

    def create_window(title, url, **kwargs):
        w = FakeWindow(title, url, **kwargs)
        webview.windows.append(w)
        return w

    def start(*_, **__):
        webview.started += 1  # returns at once: no GUI loop

    webview.create_window = create_window
    webview.start = start
    return webview


sys.modules["rumps"] = _make_fake_rumps()
sys.modules["webview"] = _make_fake_webview()


@pytest.fixture
def fake_rumps():
    rumps = sys.modules["rumps"]
    rumps.quit_calls.clear()
    rumps.events.before_quit.callbacks.clear()
    return rumps


@pytest.fixture
def fake_webview():
    webview = sys.modules["webview"]
    webview.windows.clear()
    webview.started = 0
    return webview


@pytest.fixture(autouse=True)
def isolated_data_dir(tmp_path, monkeypatch):
    """Point the app's data directory (tokens, caches, pid and lock files) at a temp dir."""
    import calendar_agenda as ca
    data = tmp_path / "data"
    data.mkdir()
    monkeypatch.setattr(ca, "DATA_DIR", data)
    return data


@pytest.fixture(autouse=True)
def isolated_home(tmp_path, monkeypatch):
    """Safety net: no test may touch the real ~/Applications/CalWeave.app, LaunchAgent or log.
    HOME points at a temp dir (for Path.home() at call time) and macapp's import-time paths are
    redirected; a test's own fixtures can still override them."""
    home = tmp_path / "home"
    home.mkdir()
    monkeypatch.setenv("HOME", str(home))
    macapp = sys.modules.get("macapp")
    if macapp is None:
        try:
            import macapp
        except Exception:
            macapp = None
    if macapp is not None:
        for name, rel in (("APP_PATH", "Applications/CalWeave.app"),
                          ("AGENT_PLIST", "Library/LaunchAgents/local.calendar-agenda.app.plist"),
                          ("LOG", "Library/Logs/calendar-agenda.log")):
            if hasattr(macapp, name):
                monkeypatch.setattr(macapp, name, home / rel)
    return home
