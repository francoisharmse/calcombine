from __future__ import annotations

import json
import socket
import threading
import urllib.error
import urllib.request

import pytest

import calendar_agenda as ca
import server


@pytest.fixture
def srv(tmp_path, monkeypatch):
    cfg_path = tmp_path / "config.yaml"
    cfg_path.write_text("calendars: []\nport: 8765\n")
    calls = {"build": [], "refresh": []}

    def build_agenda(cfg, start, days):
        calls["build"].append((start, days))
        return ca.Agenda(start, days, [])

    def refresh_all(cfg, allow_open=False):
        calls["refresh"].append(allow_open)
        return [{"label": "x", "ok": True}]

    monkeypatch.setattr(ca, "build_agenda", build_agenda)
    monkeypatch.setattr(ca, "refresh_all", refresh_all)
    s = server.AgendaServer(cfg_path, 0)
    t = threading.Thread(target=s.serve_forever, kwargs={"poll_interval": 0.02}, daemon=True)
    t.start()
    s.calls = calls
    s.base = f"http://127.0.0.1:{s.port}"
    yield s
    s.shutdown()
    s.server_close()


def req(s, path, method="GET", body=None, token=True, headers=None):
    h = {"X-Agenda-Token": s.token} if token else {}
    h.update(headers or {})
    data = json.dumps(body).encode() if body is not None else None
    r = urllib.request.Request(s.base + path, data=data, method=method, headers=h)
    try:
        with urllib.request.urlopen(r, timeout=5) as resp:
            return resp.status, resp.read()
    except urllib.error.HTTPError as exc:
        return exc.code, exc.read()


def raw(s, request: bytes) -> bytes:
    with socket.create_connection(("127.0.0.1", s.port), timeout=5) as c:
        c.sendall(request)
        chunks = []
        while True:
            b = c.recv(65536)
            if not b:
                break
            chunks.append(b)
    return b"".join(chunks)


def test_port_zero_reads_back_real_port(srv):
    assert srv.port > 0


def test_healthz(srv):
    assert req(srv, "/healthz", token=False) == (200, b"calendar-agenda")


def test_bad_host_rejected(srv):
    resp = raw(srv, b"GET /healthz HTTP/1.1\r\nHost: evil.example\r\nConnection: close\r\n\r\n")
    assert resp.startswith(b"HTTP/1.0 403")


def test_dashboard_embeds_token(srv):
    code, body = req(srv, "/", token=False)
    assert code == 200 and srv.token.encode() in body


@pytest.mark.parametrize("token", [False, "wrong"])
def test_api_needs_token(srv, token):
    headers = {"X-Agenda-Token": token} if token else {}
    code, body = req(srv, "/api/config", token=False, headers=headers)
    assert code == 403


def test_not_found(srv):
    assert req(srv, "/nope")[0] == 404
    assert req(srv, "/api/nope", method="POST", body={})[0] == 404


@pytest.mark.parametrize("days,expected", [("0", 1), ("7", 7), ("999", 42)])
def test_week_days_clamped(srv, days, expected):
    code, body = req(srv, f"/api/week?start=2026-11-30&days={days}")
    assert code == 200
    assert srv.calls["build"][-1][1] == expected
    assert json.loads(body)["settings"]["day_start_hour"] == 8


def test_refresh(srv):
    code, body = req(srv, "/api/refresh", method="POST", body={"open_missing": True})
    assert code == 200 and srv.calls["refresh"] == [True]
    assert srv.last_refresh["results"] == [{"label": "x", "ok": True}]


def _post_with_length(srv, length: str) -> bytes:
    return raw(srv, (f"POST /api/refresh HTTP/1.1\r\nHost: 127.0.0.1:{srv.port}\r\n"
                     f"X-Agenda-Token: {srv.token}\r\nContent-Length: {length}\r\n"
                     "Connection: close\r\n\r\n").encode())


@pytest.mark.parametrize("length", ["-1", "abc", str(server.MAX_BODY + 1)])
def test_bad_content_length_rejected_quickly(srv, length):
    resp = _post_with_length(srv, length)  # a negative length used to hang the handler thread
    assert resp.startswith(b"HTTP/1.0 400"), resp[:80]
    assert srv.calls["refresh"] == []


@pytest.mark.parametrize("payload", [b"not json", b"[1, 2]", b"\xff\xfe"])
def test_bad_json_body_is_400(srv, payload):
    r = urllib.request.Request(srv.base + "/api/refresh", data=payload, method="POST",
                               headers={"X-Agenda-Token": srv.token})
    with pytest.raises(urllib.error.HTTPError) as exc:
        urllib.request.urlopen(r, timeout=5)
    assert exc.value.code == 400


def test_post_config_saves_wakes_and_reports_restart(srv):
    assert not srv.wake.is_set()
    new = {"calendars": [], "port": 9999, "refresh_minutes": 5}
    code, body = req(srv, "/api/config", method="POST", body={"config": new})
    out = json.loads(body)
    assert code == 200 and out["ok"] and out["restart_needed"] is True
    assert srv.wake.is_set()
    assert ca.load_config(srv.cfg_path).refresh_minutes == 5


def test_post_config_invalid_is_400(srv):
    code, body = req(srv, "/api/config", method="POST", body={"config": {"refresh_minutes": 0}})
    assert code == 400 and "refresh_minutes" in json.loads(body)["error"]


def test_token_persists(isolated_data_dir):
    t1 = server.load_token()
    assert server.load_token() == t1
    assert (isolated_data_dir / "dashboard-token").stat().st_mode & 0o777 == 0o600
