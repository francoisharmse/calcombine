from __future__ import annotations

import datetime as dt
import os
import signal
import subprocess
import sys
import textwrap
import time
from pathlib import Path

import pytest

import calendar_agenda as ca
import menubar

ROOT = Path(__file__).resolve().parent.parent


# ------------------------------------------------------------------ fakes
class FakePopen:
    """Records how it was started; keeps a readable copy of the lifeline (stdin)."""
    instances: list["FakePopen"] = []

    def __init__(self, argv, stdin=None, **kwargs):
        self.argv, self.kwargs = argv, kwargs
        self.pid = 40000 + len(FakePopen.instances)
        self.returncode = None
        self.calls = []
        self.wait_timeouts = 0  # how many wait() calls raise TimeoutExpired
        self.lifeline = os.fdopen(os.dup(stdin), "r") if isinstance(stdin, int) else None
        FakePopen.instances.append(self)

    def poll(self):
        return self.returncode

    def wait(self, timeout=None):
        self.calls.append(("wait", timeout))
        if self.returncode is None and self.wait_timeouts > 0:
            self.wait_timeouts -= 1
            raise subprocess.TimeoutExpired(self.argv, timeout)
        if self.returncode is None:
            self.returncode = 0
        return self.returncode

    def terminate(self):
        self.calls.append(("terminate",))

    def kill(self):
        self.calls.append(("kill",))


@pytest.fixture
def manager():
    FakePopen.instances = []
    opened = []
    m = menubar.WindowManager(helper=Path("/x/webview_window.py"), python="py", spawn=FakePopen,
                              fallback=opened.append, activate=lambda pid: None, watch=False)
    m.fallback_urls = opened
    yield m
    for p in FakePopen.instances:
        if p.lifeline:
            p.lifeline.close()
    m._drop()


# ------------------------------------------------------------------ WindowManager
def test_open_spawns_child_with_lifeline(manager):
    manager.open("http://127.0.0.1:8765/")
    (p,) = FakePopen.instances
    assert p.argv == ["py", "/x/webview_window.py", "--lifeline", "http://127.0.0.1:8765/"]
    assert p.kwargs["start_new_session"] is True and p.kwargs["close_fds"] is True
    assert manager.alive()


def test_second_open_navigates_instead_of_spawning(manager):
    manager.open("http://127.0.0.1:8765/")
    manager.open("http://127.0.0.1:8765/#calendars")
    manager.open("http://127.0.0.1:8765/help")
    assert len(FakePopen.instances) == 1
    p = FakePopen.instances[0]
    assert p.lifeline.readline() == "http://127.0.0.1:8765/#calendars\n"
    assert p.lifeline.readline() == "http://127.0.0.1:8765/help\n"


def test_open_after_child_exited_spawns_new(manager):
    manager.open("http://127.0.0.1:8765/")
    FakePopen.instances[0].returncode = 0
    manager.open("http://127.0.0.1:8765/help")
    assert len(FakePopen.instances) == 2
    assert FakePopen.instances[1].argv[-1] == "http://127.0.0.1:8765/help"


def test_broken_lifeline_respawns(manager):
    manager.open("http://127.0.0.1:8765/")
    FakePopen.instances[0].lifeline.close()  # the child's read end is gone: writes get EPIPE
    manager.open("http://127.0.0.1:8765/help")
    assert len(FakePopen.instances) == 2


def test_navigate_rejects_newlines(manager):
    manager.open("http://127.0.0.1:8765/")
    assert manager.navigate("http://127.0.0.1:8765/\nhttp://evil/") is False


def test_spawn_failure_falls_back_to_browser(manager):
    def boom(*a, **k):
        raise OSError("no python")
    manager.spawn = boom
    manager.open("http://127.0.0.1:8765/")
    assert manager.fallback_urls == ["http://127.0.0.1:8765/"]
    assert manager.proc is None


def test_reap_clears_dead_child(manager):
    manager.open("http://127.0.0.1:8765/")
    assert manager.reap() is False
    FakePopen.instances[0].returncode = 0
    assert manager.reap() is True
    assert manager.proc is None and manager._lifeline is None


def test_close_graceful_eof_needs_no_signal(manager):
    manager.open("http://127.0.0.1:8765/")
    p = FakePopen.instances[0]
    manager.close()
    assert p.lifeline.read() == ""  # EOF reached the child
    assert ("terminate",) not in p.calls and ("kill",) not in p.calls
    assert manager.proc is None


def test_close_terminates_then_kills(manager):
    manager.open("http://127.0.0.1:8765/")
    p = FakePopen.instances[0]
    p.wait_timeouts = 2  # ignores EOF and SIGTERM
    manager.close(timeout=0.01, grace=0.01)
    assert [c[0] for c in p.calls] == ["wait", "terminate", "wait", "kill", "wait"]
    assert p.returncode == 0  # reaped


def test_close_without_child_is_noop(manager):
    manager.close()
    assert FakePopen.instances == []


def test_watcher_thread_reaps_on_exit():
    FakePopen.instances = []
    m = menubar.WindowManager(helper=Path("/x/w.py"), python="py", spawn=FakePopen,
                              activate=lambda pid: None, watch=True)
    m.open("http://127.0.0.1:8765/")  # FakePopen.wait() returns at once: the child "exits"
    deadline = time.monotonic() + 2
    while m.proc is not None and time.monotonic() < deadline:
        time.sleep(0.01)
    assert m.proc is None
    FakePopen.instances[0].lifeline.close()


# ------------------------------------------------------------------ orphans
def test_kill_orphan_signals_verified_webview(isolated_data_dir):
    pidfile = isolated_data_dir / "webview.pid"
    pidfile.write_text("4242")
    sent = []

    def kill(pid, sig):
        sent.append((pid, sig))
        if sig == 0:
            raise ProcessLookupError

    assert menubar.kill_orphan_window(pidfile, command=lambda pid: "/usr/bin/python3 /a/webview_window.py URL",
                                      kill=kill) is True
    assert sent == [(4242, signal.SIGTERM), (4242, 0)]


def test_kill_orphan_escalates_to_sigkill(isolated_data_dir):
    pidfile = isolated_data_dir / "webview.pid"
    pidfile.write_text("4242")
    sent = []
    menubar.kill_orphan_window(pidfile, command=lambda pid: "python webview_window.py",
                               kill=lambda pid, sig: sent.append(sig), timeout=0.05)
    assert sent[0] == signal.SIGTERM and sent[-1] == signal.SIGKILL


def test_kill_orphan_ignores_reused_pid(isolated_data_dir):
    pidfile = isolated_data_dir / "webview.pid"
    pidfile.write_text("4242")
    sent = []
    assert menubar.kill_orphan_window(pidfile, command=lambda pid: "/Applications/Safari.app/Safari",
                                      kill=lambda *a: sent.append(a)) is False
    assert sent == [] and not pidfile.exists()


def test_kill_orphan_skips_own_child_and_missing_file(isolated_data_dir):
    pidfile = isolated_data_dir / "webview.pid"
    assert menubar.kill_orphan_window(pidfile, kill=lambda *a: pytest.fail("no kill")) is False
    pidfile.write_text("4242")
    assert menubar.kill_orphan_window(pidfile, exclude=4242, command=lambda pid: "webview_window.py",
                                      kill=lambda *a: pytest.fail("no kill")) is False


def test_is_webview_process_never_matches_self():
    assert menubar.is_webview_process(os.getpid(), command=lambda pid: "webview_window.py") is False
    assert menubar.is_webview_process(1, command=lambda pid: "webview_window.py") is False


# ------------------------------------------------------------------ AgendaApp
def _ev(start, minutes, label, **kw):
    return ca.Event(start, start + dt.timedelta(minutes=minutes), label, "#000000", "k", **kw)


class FakeManager:
    def __init__(self):
        self.calls = []
        self.proc = None

    def open(self, url):
        self.calls.append(("open", url))

    def close(self):
        self.calls.append(("close",))

    def reap(self):
        self.calls.append(("reap",))


@pytest.fixture
def app(monkeypatch, tmp_path, fake_rumps):
    cfg = ca.config_from_dict({"calendars": []}, tmp_path / "config.yaml")
    state = {"events": [], "notices": [], "error": None}

    def get_agenda(_cfg):
        if state["error"]:
            raise RuntimeError(state["error"])
        return ca.Agenda(dt.date.today(), 1, state["events"], state["notices"])

    monkeypatch.setattr(ca, "load_config", lambda path=None, require=True: cfg)
    monkeypatch.setattr(ca, "server_running", lambda c: True)
    monkeypatch.setattr(ca, "refresh_all", lambda c, allow_open=False: pytest.fail("server refreshes itself"))
    monkeypatch.setattr(ca, "get_agenda", get_agenda)
    monkeypatch.setattr(menubar, "call_on_main", lambda fn, *a: fn(*a))
    monkeypatch.setattr(menubar.AgendaApp, "background_refresh", False)
    monkeypatch.setattr(menubar.AgendaApp, "login_item", lambda self: [])
    fm = FakeManager()
    monkeypatch.setattr(menubar, "WINDOWS", fm)
    monkeypatch.setattr(menubar, "kill_orphan_window", lambda **kw: False)
    a = menubar.AgendaApp(tmp_path / "config.yaml")
    a.state = state
    return a


def _titles(app):
    return [i.title for i in app.menu if i is not None]


def test_title_free(app):
    assert app.title == "📅 free"
    assert "No appointments today" in _titles(app)


def test_title_current_upcoming_overlap_stale(app):
    now = dt.datetime.now().astimezone()
    a = _ev(now - dt.timedelta(minutes=10), 40, "Standup")
    app.state["events"] = ca.finalize([a])
    app.refresh(None)
    assert app.title.startswith("● Standup → ")
    b = _ev(now + dt.timedelta(minutes=0), 20, "Clash")
    app.state["events"] = ca.finalize([_ev(a.start, 40, "Standup"), b])
    app.state["notices"] = ["Web: stale"]
    app.refresh(None)
    assert app.title.startswith("⚠ ◌ ● ")
    titles = _titles(app)
    assert any(t.startswith("⚠ ") and "Clash" in t for t in titles)
    assert "◌ Web: stale" in titles


def test_title_upcoming(app):
    later = dt.datetime.now().astimezone() + dt.timedelta(hours=1)
    app.state["events"] = [_ev(later, 30, "Review")]
    app.refresh(None)
    assert app.title == f"{later:%H:%M} Review"


def test_refresh_error_keeps_app_alive(app):
    app.state["error"] = "boom"
    app.refresh(None)
    assert app.title == "📅 !"
    assert "Error: boom" in _titles(app)


def test_refresh_skipped_while_one_runs(app):
    assert app._refreshing.acquire(blocking=False)
    app.state["error"] = "boom"
    app.refresh(None)  # ignored: one already runs
    assert app.title != "📅 !"
    app._refreshing.release()


def test_background_refresh_runs_off_main_thread(app, monkeypatch):
    import threading
    seen = []
    monkeypatch.setattr(menubar, "call_on_main", lambda fn, *a: (seen.append(threading.current_thread()), fn(*a)))
    app.refresh(None, background=True)
    deadline = time.monotonic() + 2
    while not seen and time.monotonic() < deadline:
        time.sleep(0.01)
    assert seen and seen[0] is not threading.main_thread()


def test_menu_items_and_dashboard_anchors(app):
    items = {i.title: i for i in app.menu if i is not None}
    for label in ("Refresh now", "Open week view", "Calendars…", "Help", "Quit"):
        assert label in items
    items["Calendars…"].callback(None)
    items["Help"].callback(None)
    items["Open week view"].callback(None)
    url = ca.dashboard_url(app.cfg)
    assert app.windows.calls == [("open", url + "#calendars"), ("open", url + "help"), ("open", url)]


def test_quit_closes_window_before_quitting(app, fake_rumps, monkeypatch):
    order = []
    monkeypatch.setattr(app.windows, "close", lambda: order.append("close"))
    monkeypatch.setattr(fake_rumps, "quit_application", lambda sender=None: order.append("quit"))
    items = {i.title: i for i in app.menu if i is not None}
    items["Quit"].callback(None)
    assert order == ["close", "quit"]


def test_tick_reaps_and_updates_title(app):
    app._tick(None)
    assert ("reap",) in app.windows.calls


def test_quit_handlers_cover_cmd_q_and_sigterm(app, fake_rumps, monkeypatch):
    installed = {}
    menubar.install_quit_handlers(app, signal_fn=lambda sig, fn: installed.setdefault(sig, fn))
    fake_rumps.events.before_quit.emit()  # NSApp applicationWillTerminate_ (Cmd-Q, logout)
    assert app.windows.calls[-1] == ("close",)
    app.windows.calls.clear()
    installed[signal.SIGTERM](signal.SIGTERM, None)  # launchctl bootout
    assert app.windows.calls == [("close",)]
    assert fake_rumps.quit_calls == [None]


# ------------------------------------------------------------------ real processes
CHILD = textwrap.dedent("""
    import os, sys
    sys.path.insert(0, {root!r})
    from webview_window import lifeline_reader
    out = open(os.environ["LIFELINE_OUT"], "a", buffering=1)
    out.write("start " + sys.argv[-1] + "\\n")
    lifeline_reader(sys.stdin, lambda u: out.write("url " + u + "\\n"),
                    lambda: (out.write("eof\\n"), sys.exit(0)))
""")


def _wait_for(pred, timeout=3.0):
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        if pred():
            return True
        time.sleep(0.02)
    return False


@pytest.fixture
def child_script(tmp_path, monkeypatch):
    script = tmp_path / "child.py"
    script.write_text(CHILD.format(root=str(ROOT)))
    out = tmp_path / "out.txt"
    out.touch()
    monkeypatch.setenv("LIFELINE_OUT", str(out))
    return script, out


def test_real_lifeline_navigate_and_close(child_script):
    script, out = child_script
    m = menubar.WindowManager(helper=script, python=sys.executable, activate=lambda pid: None)
    m.open("http://127.0.0.1:1/")
    proc = m.proc
    m.open("http://127.0.0.1:1/#calendars")
    assert _wait_for(lambda: "url http://127.0.0.1:1/#calendars" in out.read_text())
    t0 = time.monotonic()
    m.close()
    assert time.monotonic() - t0 < 2
    assert proc.returncode == 0  # left on EOF, no signal needed
    assert out.read_text().splitlines()[-1] == "eof"


def test_real_lifeline_child_follows_killed_parent(child_script, tmp_path):
    """SIGKILL of the menu bar app (crash, launchd giving up) still ends the window process."""
    script, out = child_script
    parent = tmp_path / "parent.py"
    parent.write_text(textwrap.dedent(f"""
        import sys, time, types
        sys.path.insert(0, {str(ROOT)!r})
        fake = types.ModuleType("rumps"); fake.App = object
        sys.modules["rumps"] = fake
        import menubar
        m = menubar.WindowManager(helper={str(script)!r}, python=sys.executable,
                                  activate=lambda pid: None, watch=False)
        m.open("http://127.0.0.1:1/")
        print(m.proc.pid, flush=True)
        time.sleep(60)
    """))
    p = subprocess.Popen([sys.executable, str(parent)], stdout=subprocess.PIPE, text=True)
    try:
        child_pid = int(p.stdout.readline())
        assert _wait_for(lambda: "start" in out.read_text())
        p.kill()
        p.wait()

        def gone():
            try:
                os.kill(child_pid, 0)
            except ProcessLookupError:
                return True
            return False

        assert _wait_for(lambda: "eof" in out.read_text(), timeout=2)
        assert _wait_for(gone, timeout=2)
    finally:
        if p.poll() is None:
            p.kill()


def test_maybe_restart_on_upgrade(app, monkeypatch):
    import macapp
    monkeypatch.setenv("CALENDAR_AGENDA_APP", "1")
    monkeypatch.setattr(macapp, "agent_loaded", lambda: True)
    app._startup_code_path = "/opt/homebrew/Cellar/calweave/0.0.14/calendar_agenda.py"
    monkeypatch.setattr(menubar.os.path, "realpath", lambda p: "/opt/homebrew/Cellar/calweave/0.0.15/calendar_agenda.py")
    monkeypatch.setattr(menubar.os.path, "exists", lambda p: True)
    launched = []
    monkeypatch.setattr(menubar.subprocess, "Popen", lambda cmd, **kw: launched.append(cmd))

    assert app._maybe_restart_on_upgrade() is True
    assert launched == [["launchctl", "kickstart", "-k", f"gui/{os.getuid()}/{macapp.AGENT_LABEL}"]]
    # second tick does not re-trigger while restarting
    assert app._maybe_restart_on_upgrade() is False
    assert len(launched) == 1
