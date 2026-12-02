from __future__ import annotations

import datetime as dt
import io

import pytest

import calendar_agenda as ca


# ------------------------------------------------------------------ config
def test_minimal_config_defaults(tmp_path):
    cfg = ca.config_from_dict({}, tmp_path / "c.yaml")
    assert (cfg.refresh_minutes, cfg.port, cfg.day_start_hour, cfg.day_end_hour, cfg.backend) == \
        (15, 8765, 8, 18, "auto")
    assert cfg.sources == []


def test_sources_parsed_and_round_trip(tmp_path):
    data = {"calendars": [
        {"label": "Work", "type": "apple", "title": "Calendar", "account": "Exchange", "color": "#0078D4"},
        {"label": "Client", "type": "web", "browser": "chrome", "url": "https://outlook.office.com/x",
         "max_age_minutes": 1},
        {"label": "Feed", "type": "ics", "url": "webcal://example.com/f.ics", "enabled": False},
    ], "refresh_minutes": 30}
    path = tmp_path / "config.yaml"
    cfg = ca.save_config(data, path)
    assert [s.key for s in cfg.sources] == ["apple-work", "web-client", "ics-feed"]
    assert cfg.sources[1].max_age_minutes == 5  # clamped
    assert cfg.sources[1].skip_free is True and cfg.sources[0].skip_free is False
    assert [s.label for s in cfg.of_type("ics")] == []  # disabled
    again = ca.load_config(path)
    assert again.to_dict() == cfg.to_dict()
    assert path.stat().st_mode & 0o777 == 0o600
    ca.save_config(data, path)
    assert (tmp_path / "config.yaml.bak").exists()


@pytest.mark.parametrize("data,msg", [
    ("not a mapping", "mapping"),
    ({"calendars": [{"type": "apple", "title": "x"}]}, "needs a label"),
    ({"calendars": [{"label": "A", "type": "exchange"}]}, "type must be"),
    ({"calendars": [{"label": "A", "title": "x", "color": "blue"}]}, "color"),
    ({"calendars": [{"label": "A", "type": "apple"}]}, "title, account or id"),
    ({"calendars": [{"label": "A", "type": "web", "browser": "safari"}]}, "browser"),
    ({"calendars": [{"label": "A", "type": "web", "url": "http://x"}]}, "https://"),
    ({"calendars": [{"label": "A", "type": "ics", "url": "ftp://x"}]}, "ICS entry"),
    ({"calendars": [{"label": "A", "type": "ics", "url": "https://a"},
                    {"label": "a", "type": "ics", "url": "https://b"}]}, "labels must differ"),
    ({"refresh_minutes": 0}, "refresh_minutes"),
    ({"port": 80}, "port"),
    ({"port": "x"}, "whole number"),
    ({"day_start_hour": 18, "day_end_hour": 9}, "before day_end_hour"),
    ({"backend": "caldav"}, "backend"),
])
def test_config_validation(data, msg):
    with pytest.raises(ca.ConfigError, match=msg):
        ca.config_from_dict(data)


def test_save_config_validates_before_writing(tmp_path):
    path = tmp_path / "config.yaml"
    path.write_text("calendars: []\n")
    with pytest.raises(ca.ConfigError):
        ca.save_config({"port": 1}, path)
    assert path.read_text() == "calendars: []\n"


def test_legacy_outlook_web_block():
    cfg = ca.config_from_dict({"outlook_web": {"label": "Old", "browser": "edge"}})
    assert [(s.type, s.label) for s in cfg.sources] == [("web", "Old")]


def test_missing_config_file(tmp_path):
    assert ca.load_config(tmp_path / "nope.yaml", require=False) is None
    with pytest.raises(ca.ConfigError, match="not found"):
        ca.load_config(tmp_path / "nope.yaml")


def test_invalid_yaml(tmp_path):
    p = tmp_path / "bad.yaml"
    p.write_text("calendars: [\n")
    with pytest.raises(ca.ConfigError, match="invalid YAML"):
        ca.load_config(p)


# ------------------------------------------------------------------ overlaps / model
def at(h, m=0, day=dt.date(2026, 12, 1)):
    return dt.datetime.combine(day, dt.time(h, m)).astimezone()


def ev(s, e, label):
    return ca.Event(s, e, label, "#000000", label)


def test_finalize_flags_overlaps_sorts_and_dedupes():
    out = ca.finalize([
        ev(at(10), at(11), "B"),
        ev(at(9), at(10), "A"),        # ends when B starts: no overlap
        ev(at(10, 30), at(12), "C"),   # overlaps B
        ev(at(10, 30), at(12), "C"),   # duplicate
        ev(at(11, 30), at(11, 45), "D"),  # inside C
    ])
    assert [e.label for e in out] == ["A", "B", "C", "D"]
    by = {e.label: e for e in out}
    assert not by["A"].overlap
    assert by["B"].overlaps_with == ["C"]
    assert sorted(by["C"].overlaps_with) == ["B", "D"]
    assert by["D"].overlaps_with == ["C"]
    assert by["C"].to_json()["overlap"] is True


def test_time_range_across_midnight():
    day = dt.date(2026, 12, 1)
    e = ev(at(22, day=day), at(2, day=day + dt.timedelta(days=1)), "Night")
    assert e.time_range() == "22:00-02:00"
    assert e.time_range(day) == "22:00-24:00"
    assert e.time_range(day + dt.timedelta(days=1)) == "00:00-02:00"


def test_render_text():
    a = ca.Agenda(dt.date(2026, 12, 1), 1, ca.finalize([ev(at(9), at(10), "A"), ev(at(9, 30), at(10), "B")]),
                  notices=["stale"])
    text = ca.render_text(a)
    assert "09:00-10:00 - A   ⚠ OVERLAP" in text and "! stale" in text


# ------------------------------------------------------------------ ics
def _ics(day: dt.date) -> bytes:
    d = day.strftime("%Y%m%d")
    return f"""BEGIN:VCALENDAR
VERSION:2.0
PRODID:-//test//EN
BEGIN:VEVENT
UID:busy
DTSTART:{d}T090000Z
DTEND:{d}T100000Z
SUMMARY:Secret title
END:VEVENT
BEGIN:VEVENT
UID:allday
DTSTART;VALUE=DATE:{d}
DTEND;VALUE=DATE:{d}
SUMMARY:Holiday
END:VEVENT
BEGIN:VEVENT
UID:cancelled
DTSTART:{d}T110000Z
DTEND:{d}T120000Z
STATUS:CANCELLED
END:VEVENT
BEGIN:VEVENT
UID:free
DTSTART:{d}T130000Z
DTEND:{d}T140000Z
TRANSP:TRANSPARENT
END:VEVENT
BEGIN:VEVENT
UID:tentative
DTSTART:{d}T150000Z
DURATION:PT30M
X-MICROSOFT-CDO-BUSYSTATUS:TENTATIVE
END:VEVENT
BEGIN:VEVENT
UID:weekly
DTSTART;TZID=Europe/Amsterdam:{d}T170000
DTEND;TZID=Europe/Amsterdam:{d}T173000
RRULE:FREQ=WEEKLY;COUNT=3
END:VEVENT
END:VCALENDAR
""".replace("\n", "\r\n").encode()


class FakeResponse(io.BytesIO):
    def __enter__(self):
        return self

    def __exit__(self, *a):
        self.close()


@pytest.fixture
def ics_source(monkeypatch):
    day = dt.date.today() + dt.timedelta(days=1)
    seen = {}

    def urlopen(req, timeout=None):
        seen["url"] = req.full_url
        return FakeResponse(_ics(day))

    monkeypatch.setattr(ca.urllib.request, "urlopen", urlopen)
    src = ca.source_from_dict({"label": "Feed", "type": "ics", "url": "webcal://example.com/f.ics"}, "t")
    return src, day, seen


def test_refresh_ics_keeps_only_time_blocks(ics_source):
    src, day, seen = ics_source
    assert ca.refresh_ics(src) == "downloaded, 6 events"  # busy, free, tentative and 3 weekly
    assert seen["url"] == "https://example.com/f.ics"
    cached = ca.ics_cache_path(src).read_text()
    assert "Secret title" not in cached and "Holiday" not in cached


def test_fetch_ics_events(ics_source):
    src, day, _ = ics_source
    ca.refresh_ics(src)
    events, notices, status = ca.fetch_ics(src, day, 1)
    assert notices == [] and status.startswith("downloaded")
    got = sorted((e.start.astimezone(dt.timezone.utc).strftime("%H:%M"), e.tentative) for e in events)
    # 09:00Z busy, 15:00Z tentative, 17:00 Amsterdam (16:00Z in winter / 15:00Z in summer); free one skipped
    assert ("09:00", False) in got and ("15:00", True) in got
    assert len(got) == 3
    week = ca.fetch_ics(src, day, 21)[0]
    assert len([e for e in week if e.end - e.start == dt.timedelta(minutes=30) and not e.tentative]) == 3


def test_fetch_ics_free_kept_when_not_skipping(ics_source):
    src, day, _ = ics_source
    ca.refresh_ics(src)
    src.skip_free = False
    assert len(ca.fetch_ics(src, day, 1)[0]) == 4


def test_fetch_ics_never_downloaded_notice(ics_source):
    src, day, _ = ics_source
    events, notices, status = ca.fetch_ics(src, day, 1)
    assert events == [] and status == "never downloaded" and "not downloaded yet" in notices[0]


def test_refresh_all_records_ics_failure(monkeypatch):
    def fail(req, timeout=None):
        raise OSError("offline")
    monkeypatch.setattr(ca.urllib.request, "urlopen", fail)
    cfg = ca.config_from_dict({"calendars": [{"label": "Feed", "type": "ics", "url": "https://x/f.ics"}]})
    (res,) = ca.refresh_all(cfg)
    assert res["ok"] is False and "offline" in res["message"]
    _, notices, _ = ca.fetch_ics(cfg.sources[0], dt.date.today(), 1)
    assert "offline" in notices[0]


# ------------------------------------------------------------------ backends
def test_run_backend_falls_back_to_applescript():
    def ek():
        raise ca.CalendarAccessError("denied")
    assert ca._run_backend("auto", ek, lambda: "as") == "as"
    assert ca._run_backend("applescript", ek, lambda: "as") == "as"
    with pytest.raises(ca.CalendarAccessError):
        ca._run_backend("eventkit", ek, lambda: "as")


class FakeEK:
    EKEntityTypeEvent = 0

    def __init__(self, status, grant=True):
        ek = self

        class Store:
            @staticmethod
            def authorizationStatusForEntityType_(_):
                return status

            @classmethod
            def alloc(cls):
                return cls()

            def init(self):
                return self

            def requestFullAccessToEventsWithCompletion_(self, handler):
                handler(grant, None)

        self.EKEventStore = Store


class FakeFoundation:
    """The completion handler answers at once, so the wait loop never has to spin."""
    class NSRunLoop:
        @staticmethod
        def currentRunLoop():
            return FakeFoundation.NSRunLoop()

        def runUntilDate_(self, _date):
            raise AssertionError("handler already answered: no run loop spin needed")

    class NSDate:
        @staticmethod
        def dateWithTimeIntervalSinceNow_(s):
            return s


@pytest.mark.parametrize("status,grant,ok", [
    (ca.EK_AUTH_FULL, True, True),
    (ca.EK_AUTH_DENIED, True, False),
    (ca.EK_AUTH_RESTRICTED, True, False),
    (ca.EK_AUTH_WRITE_ONLY, True, False),
    (0, True, True),   # not determined, user grants
    (0, False, False),  # not determined, user refuses
])
def test_open_event_store(monkeypatch, status, grant, ok):
    monkeypatch.setattr(ca, "_import_eventkit", lambda: (FakeEK(status, grant), FakeFoundation))
    if ok:
        store, _ = ca.open_event_store(timeout=1)
        assert store is not None
    else:
        with pytest.raises(ca.CalendarAccessError):
            ca.open_event_store(timeout=1)


def test_dashboard_url_and_server_running_without_server(tmp_path):
    cfg = ca.config_from_dict({"port": 1025})
    assert ca.dashboard_url(cfg) == "http://127.0.0.1:1025/"


def test_cli_open_starts_installed_app_instead_of_foreground_server(tmp_path, monkeypatch):
    import macapp
    import server
    app = tmp_path / "CalWeave.app"
    app.mkdir()
    cfg_path = tmp_path / "config.yaml"
    cfg_path.write_text("calendars: []\n")
    monkeypatch.setattr(ca, "DEFAULT_CONFIG", cfg_path)
    monkeypatch.setattr(macapp, "APP_PATH", app)
    monkeypatch.setattr(ca, "server_running", lambda cfg: False)
    monkeypatch.setattr(ca, "wait_for_server", lambda cfg, timeout=5.0: True)
    calls = []
    monkeypatch.setattr(macapp, "ensure_agent", lambda path, restart=False: calls.append(("ensure", path, restart)) or "loaded")
    monkeypatch.setattr(ca.subprocess, "run", lambda cmd, **kw: calls.append(("open", cmd)))
    monkeypatch.setattr(server, "serve", lambda *a, **kw: pytest.fail("should not fall back to foreground server"))

    assert ca.main(["--config", str(cfg_path), "--open"]) == 0
    # a freshly (re)started app opens its own window via the open-on-start marker: `open` on an
    # app LaunchServices does not know yet fails with error -600
    assert calls == [("ensure", app, False)]
    assert (ca.DATA_DIR / "open-on-start").exists()


def test_cli_open_without_app_prints_tip_before_serving(tmp_path, monkeypatch, capsys):
    import macapp
    import server
    cfg_path = tmp_path / "config.yaml"
    cfg_path.write_text("calendars: []\n")
    monkeypatch.setattr(macapp, "APP_PATH", tmp_path / "missing.app")
    monkeypatch.setattr(ca, "server_running", lambda cfg: False)
    monkeypatch.setattr(server, "serve", lambda path, open_browser=False: 0)

    assert ca.main(["--config", str(cfg_path), "--open"]) == 0
    assert "calweave-app install" in capsys.readouterr().err
