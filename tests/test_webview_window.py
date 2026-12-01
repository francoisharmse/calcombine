from __future__ import annotations

import io
import os
import threading

import pytest

import webview_window as ww


class Exit:
    def __init__(self):
        self.codes = []
        self.done = threading.Event()

    def __call__(self, code):
        self.codes.append(code)
        self.done.set()


def test_lifeline_reader_lines_then_eof():
    urls, eof = [], []
    stream = io.StringIO("http://127.0.0.1:8765/#calendars\n\nhttps://evil.example/\nhttp://localhost:8765/help\n")
    ww.lifeline_reader(stream, urls.append, lambda: eof.append(True))
    assert urls == ["http://127.0.0.1:8765/#calendars", "http://localhost:8765/help"]
    assert eof == [True]


def test_lifeline_reader_survives_failing_handler():
    eof = []

    def bad(url):
        raise RuntimeError("window gone")

    ww.lifeline_reader(io.StringIO("http://127.0.0.1:1/\n"), bad, lambda: eof.append(True))
    assert eof == [True]


def test_closed_event_removes_pidfile_and_exits(fake_webview, isolated_data_dir):
    pidfile = isolated_data_dir / "webview.pid"
    ww.write_pidfile(pidfile)
    assert pidfile.read_text() == str(os.getpid())
    exit_fn = Exit()
    window = ww.run(fake_webview, "http://127.0.0.1:8765/", pidfile, exit_fn=exit_fn)
    assert fake_webview.started == 1
    assert window.kwargs["min_size"] == (720, 480)
    window.events.closed.set()  # the user closed the window
    assert exit_fn.codes == [0]
    assert not pidfile.exists()


def test_remove_pidfile_keeps_someone_elses(isolated_data_dir):
    pidfile = isolated_data_dir / "webview.pid"
    pidfile.write_text("999999")
    ww.remove_pidfile(pidfile)
    assert pidfile.exists()


def test_lifeline_urls_navigate_and_eof_closes(fake_webview, isolated_data_dir):
    pidfile = isolated_data_dir / "webview.pid"
    ww.write_pidfile(pidfile)
    exit_fn = Exit()
    r, w = os.pipe()
    lifeline = os.fdopen(r, "r")
    writer = os.fdopen(w, "w")
    window = ww.run(fake_webview, "http://127.0.0.1:8765/", pidfile, lifeline=lifeline, exit_fn=exit_fn,
                    grace=5)
    writer.write("http://127.0.0.1:8765/help\n")
    writer.flush()
    writer.close()  # the menu bar app quit
    assert exit_fn.done.wait(2)
    assert ("load_url", "http://127.0.0.1:8765/help") in window.calls
    assert window.calls.index(("load_url", "http://127.0.0.1:8765/help")) < window.calls.index(("show",))
    assert ("destroy",) in window.calls
    assert exit_fn.codes[0] == 0
    assert not pidfile.exists()


def test_eof_backstop_exits_when_destroy_hangs(fake_webview, isolated_data_dir):
    exit_fn = Exit()
    window_box = {}

    def hang():
        threading.Event().wait(5)

    orig = fake_webview.create_window

    def create(*a, **k):
        w = orig(*a, **k)
        w.destroy = hang
        window_box["w"] = w
        return w

    fake_webview.create_window = create
    try:
        ww.run(fake_webview, "http://127.0.0.1:1/", isolated_data_dir / "webview.pid",
               lifeline=io.StringIO(""), exit_fn=exit_fn, grace=0.05)
        assert exit_fn.done.wait(2)
    finally:
        fake_webview.create_window = orig


def test_single_instance_lock(isolated_data_dir):
    path = isolated_data_dir / "webview.lock"
    first = ww.acquire_single_instance(path)
    assert first is not None
    assert ww.acquire_single_instance(path, wait=0.05) is None
    first.close()
    second = ww.acquire_single_instance(path)
    assert second is not None
    second.close()


def test_parse_args():
    assert ww.parse_args(["--lifeline", "http://127.0.0.1:1/"]) == ("http://127.0.0.1:1/", True)
    assert ww.parse_args(["http://127.0.0.1:1/"]) == ("http://127.0.0.1:1/", False)
    assert ww.parse_args([]) == (None, False)


def test_main_without_url():
    assert ww.main([]) == 2


def test_main_second_window_focuses_existing(isolated_data_dir, monkeypatch):
    held = ww.acquire_single_instance(ww.lock_path())
    focused = []
    monkeypatch.setattr(ww, "_focus_running_window", lambda: focused.append(True))
    try:
        assert ww.main(["http://127.0.0.1:1/"]) == 0
    finally:
        held.close()
    assert focused == [True]


def test_main_runs_window_and_cleans_up(fake_webview, isolated_data_dir, monkeypatch):
    monkeypatch.setattr(ww, "_set_dock_icon", lambda: None)
    assert ww.main(["http://127.0.0.1:1/"]) == 0  # fake start() returns at once
    assert fake_webview.windows[0].url == "http://127.0.0.1:1/"
    assert not ww.pidfile_path().exists()
