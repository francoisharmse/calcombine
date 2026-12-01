"""
server.py - local dashboard for calendar_agenda: week view, Refresh button and a Calendars
dialog to add/edit calendars. Listens on 127.0.0.1 only.

    uv run calendar-agenda --open     # start (if needed) and open in the browser
    uv run calendar-agenda --serve    # run in the foreground (what the launchd agent does)
"""
from __future__ import annotations

import datetime as dt
import json
import os
import secrets
import subprocess
import sys
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlparse

import calendar_agenda as ca

DASHBOARD = ca.SCRIPT_DIR / "dashboard.html"
HELP = ca.SCRIPT_DIR / "help.html"
ICON = ca.SCRIPT_DIR / "assets" / "icon-256.png"
MAX_BODY = 1_000_000


def load_token() -> str:
    """Token kept across restarts, so open dashboard tabs keep working when the app restarts."""
    path = ca.DATA_DIR / "dashboard-token"
    try:
        tok = path.read_text().strip()
        if len(tok) >= 24:
            return tok
    except OSError:
        pass
    tok = secrets.token_urlsafe(24)
    try:
        ca.DATA_DIR.mkdir(parents=True, exist_ok=True)
        fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
        with os.fdopen(fd, "w") as f:
            f.write(tok)
    except OSError:
        pass
    return tok


class AgendaServer(ThreadingHTTPServer):
    daemon_threads = True
    allow_reuse_address = True

    def __init__(self, cfg_path: Path, port: int):
        super().__init__(("127.0.0.1", port), Handler)
        self.cfg_path = cfg_path
        self.port = self.server_address[1]  # the real port when port=0 (tests)
        self.token = load_token()  # required on every /api call (blocks other websites)
        self.last_refresh: dict = {}
        self.wake = threading.Event()

    def config(self) -> ca.Config:
        return ca.load_config(self.cfg_path)

    def do_refresh(self, allow_open: bool) -> list[dict]:
        results = ca.refresh_all(self.config(), allow_open=allow_open)
        self.last_refresh = {"at": dt.datetime.now().astimezone().isoformat(timespec="seconds"),
                             "results": results}
        return results


class Handler(BaseHTTPRequestHandler):
    server: AgendaServer

    def log_message(self, fmt, *args):  # keep the log quiet
        pass

    # ------------------------------------------------------------------ helpers
    def _send(self, code: int, body, ctype: str = "application/json") -> None:
        if isinstance(body, (dict, list)):
            body = json.dumps(body)
        data = body.encode("utf-8") if isinstance(body, str) else body
        self.send_response(code)
        self.send_header("Content-Type", f"{ctype}; charset=utf-8")
        self.send_header("Content-Length", str(len(data)))
        self.send_header("Cache-Control", "no-store")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("Referrer-Policy", "no-referrer")
        if ctype == "text/html":
            self.send_header("Content-Security-Policy",
                             "default-src 'none'; script-src 'unsafe-inline'; style-src 'unsafe-inline'; "
                             "connect-src 'self'; img-src 'self' data:; frame-ancestors 'none'; base-uri 'none'; "
                             "form-action 'none'")
        self.end_headers()
        self.wfile.write(data)

    def _host_ok(self) -> bool:  # defeats DNS-rebinding
        return self.headers.get("Host", "") in (f"127.0.0.1:{self.server.port}", f"localhost:{self.server.port}")

    def _authed(self) -> bool:
        return secrets.compare_digest(self.headers.get("X-Agenda-Token", ""), self.server.token)

    def _body(self) -> dict:
        try:
            n = int(self.headers.get("Content-Length") or 0)
        except ValueError:
            raise ca.ConfigError("bad Content-Length")
        if n < 0:  # rfile.read(-1) would block this thread until the client hangs up
            raise ca.ConfigError("bad Content-Length")
        if n > MAX_BODY:
            raise ca.ConfigError("request too large")
        try:
            data = json.loads(self.rfile.read(n) or b"{}")
        except ValueError:  # includes UnicodeDecodeError
            raise ca.ConfigError("request body is not valid JSON")
        if not isinstance(data, dict):
            raise ca.ConfigError("request body must be a JSON object")
        return data

    def _guard(self) -> bool:
        if not self._host_ok():
            self._send(403, {"error": "bad host"})
            return False
        return True

    def _api(self, fn) -> None:
        if not self._authed():
            return self._send(403, {"error": "missing or wrong token - reload the page"})
        try:
            self._send(200, fn())
        except ca.ConfigError as exc:
            self._send(400, {"error": str(exc)})
        except Exception as exc:
            self._send(500, {"error": f"{type(exc).__name__}: {exc}"})

    # ------------------------------------------------------------------ routes
    def do_GET(self):
        if not self._guard():
            return
        u = urlparse(self.path)
        q = {k: v[0] for k, v in parse_qs(u.query).items()}
        if u.path == "/healthz":
            return self._send(200, "calendar-agenda", "text/plain")
        if u.path == "/":
            html = DASHBOARD.read_text(encoding="utf-8").replace("__TOKEN__", self.server.token)
            return self._send(200, html, "text/html")
        if u.path in ("/help", "/help.html"):  # static, contains no calendar data
            return self._send(200, HELP.read_text(encoding="utf-8"), "text/html")
        if u.path in ("/icon.png", "/favicon.ico"):
            return self._send(200, ICON.read_bytes(), "image/png")
        routes = {
            "/api/week": lambda: self.week(q),
            "/api/config": self.get_config,
            "/api/apple-calendars": self.apple_calendars,
            "/api/browser-windows": lambda: self.browser_windows(q),
            "/api/browser-profiles": lambda: self.browser_profiles(q),
        }
        if u.path in routes:
            return self._api(routes[u.path])
        self._send(404, {"error": "not found"})

    def do_POST(self):
        if not self._guard():
            return
        u = urlparse(self.path)
        if u.path == "/api/refresh":
            return self._api(lambda: {"results": self.server.do_refresh(bool(self._body().get("open_missing")))})
        if u.path == "/api/config":
            return self._api(self.post_config)
        self._send(404, {"error": "not found"})

    # ------------------------------------------------------------------ handlers
    def week(self, q):
        cfg = self.server.config()
        today = dt.date.today()
        start = dt.date.fromisoformat(q["start"]) if q.get("start") else today - dt.timedelta(days=today.weekday())
        days = max(1, min(int(q.get("days") or 7), 42))  # 42: a month view can span 6 weeks
        out = ca.build_agenda(cfg, start, days).to_json()
        out["settings"] = {"day_start_hour": cfg.day_start_hour, "day_end_hour": cfg.day_end_hour,
                           "refresh_minutes": cfg.refresh_minutes}
        out["last_refresh"] = self.server.last_refresh
        return out

    def get_config(self):
        cfg = self.server.config()
        return {"config": cfg.to_dict(), "types": list(ca.SOURCE_TYPES), "browsers": ca.BROWSER_APPS,
                "default_outlook_url": ca.DEFAULT_OUTLOOK_URL, "config_path": str(cfg.path)}

    def post_config(self):
        cfg = ca.save_config(self._body().get("config") or {}, self.server.cfg_path)
        self.server.wake.set()  # refresh new/changed calendars soon
        return {"ok": True, "config": cfg.to_dict(),
                "restart_needed": cfg.port != self.server.port}

    def apple_calendars(self):
        cfg = self.server.config()
        return {"calendars": [{"title": c.title, "account": c.account, "type": c.account_type, "id": c.identifier}
                              for c in ca.list_calendars(cfg.backend)]}

    def browser_windows(self, q):
        import outlook_web_reader as ow
        try:
            return {"windows": ow.list_calendar_windows(q.get("browser") or "edge")}
        except ow.ReadError as exc:
            return {"windows": [], "error": str(exc)}

    def browser_profiles(self, q):
        import outlook_web_reader as ow
        return {"profiles": ow.browser_profiles(q.get("browser") or "edge")}


def _background_refresh(srv: AgendaServer) -> None:
    """Refresh web/ics calendars at start-up and then every refresh_minutes (never opens windows)."""
    time.sleep(2)
    while True:
        try:
            srv.do_refresh(allow_open=False)
        except Exception as exc:
            print(f"[server] background refresh failed: {exc}", file=sys.stderr)
        try:
            minutes = srv.config().refresh_minutes
        except Exception:
            minutes = 15
        srv.wake.wait(timeout=minutes * 60)
        srv.wake.clear()
        time.sleep(1)


def make_server(cfg_path: Path) -> AgendaServer:
    try:
        port = ca.load_config(cfg_path).port
    except ca.ConfigError as exc:  # still serve, so the problem is visible in the dashboard
        print(f"[server] config problem: {exc}; using port 8765", file=sys.stderr)
        port = 8765
    srv = AgendaServer(cfg_path, port)
    threading.Thread(target=_background_refresh, args=(srv,), daemon=True, name="refresh").start()
    return srv


def start_in_thread(cfg_path: Path) -> AgendaServer:
    """Run the server inside another process (used by the menu bar app)."""
    srv = make_server(cfg_path)
    threading.Thread(target=srv.serve_forever, daemon=True, name="http").start()
    return srv


def serve(cfg_path: Path, open_browser: bool = False) -> int:
    try:
        srv = make_server(cfg_path)
    except OSError as exc:
        print(f"Cannot listen on the dashboard port: {exc}", file=sys.stderr)
        return 1
    url = f"http://127.0.0.1:{srv.port}/"
    print(f"Calendar agenda dashboard: {url}  (Ctrl-C to stop; ./install.sh keeps it running in the background)",
          file=sys.stderr)
    if open_browser:
        subprocess.run(["open", url], check=False)
    try:
        srv.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        srv.server_close()
    return 0
