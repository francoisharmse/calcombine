#!/usr/bin/env python3
"""
calendar_agenda.py - local, read-only consolidated agenda for macOS.

Calendar types (configured in config.yaml or in the dashboard's Calendars dialog):
  apple - a calendar in macOS Calendar (Exchange, Google, iCloud, subscriptions), read via EventKit.
          Nothing needs to be open.
  web   - a calendar only reachable in a browser (e.g. Outlook Web), read from the open tab via
          the Accessibility API (outlook_web_reader.py). Needs the tab open when a refresh runs;
          otherwise the last read is used.
  ics   - an .ics / webcal link, downloaded directly.

Only time windows, a label and busy/tentative status are used. Titles, notes, locations and
attendees are never stored or shown.

    uv run calendar-agenda --open            # week-view dashboard (starts the local server if needed)
    uv run calendar-agenda                   # refresh, then print today's agenda
    uv run calendar-agenda --list-calendars  # calendars available in macOS Calendar
"""
from __future__ import annotations

import argparse
import datetime as dt
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import threading
import time
import urllib.request
from dataclasses import dataclass, field
from pathlib import Path

SCRIPT_DIR = Path(__file__).resolve().parent
DATA_DIR = Path(os.path.expanduser("~/Library/Application Support/CalendarAgenda"))
DEFAULT_CONFIG = SCRIPT_DIR / "config.yaml"
if not DEFAULT_CONFIG.exists():
    DEFAULT_CONFIG = DATA_DIR / "config.yaml"  # packaged install (pip/brew): config lives in the data dir
FALLBACK_COLOR = "#8e8e93"
HEX_COLOR = re.compile(r"^#[0-9A-Fa-f]{6}$")
SOURCE_TYPES = ("apple", "web", "ics")
DEFAULT_OUTLOOK_URL = "https://outlook.office.com/calendar/view/workweek"
BROWSER_APPS = {"edge": "Microsoft Edge", "chrome": "Google Chrome", "brave": "Brave Browser"}

# EventKit constants (numeric so this module imports without pyobjc)
EK_AUTH_DENIED, EK_AUTH_RESTRICTED, EK_AUTH_FULL, EK_AUTH_WRITE_ONLY = 2, 1, 3, 4
EK_STATUS_CANCELED = 3
EK_AVAILABILITY_FREE, EK_AVAILABILITY_TENTATIVE = 1, 2
EK_PARTICIPANT_DECLINED = 3
EK_SOURCE_TYPES = {0: "local", 1: "exchange", 2: "caldav", 3: "mobileme", 4: "subscribed", 5: "birthdays"}


class CalendarAccessError(RuntimeError):
    pass


class ConfigError(ValueError):
    pass


# =========================================================================== config

@dataclass(frozen=True)
class CalendarInfo:
    identifier: str
    title: str
    account: str = ""
    account_type: str = ""


@dataclass
class Source:
    label: str
    type: str = "apple"
    color: str = FALLBACK_COLOR
    enabled: bool = True
    # apple
    title: str | None = None
    account: str | None = None
    id: str | None = None
    # web
    browser: str = "edge"
    window_title_contains: str | None = None
    profile_directory: str | None = None
    open_if_missing: bool = True
    max_age_minutes: int = 120
    # web (page to open) / ics (feed)
    url: str | None = None
    skip_free: bool = True

    @property
    def key(self) -> str:
        slug = re.sub(r"[^a-z0-9]+", "-", self.label.lower()).strip("-") or "calendar"
        return f"{self.type}-{slug}"

    def matches(self, cal: CalendarInfo) -> bool:
        if self.type != "apple":
            return False
        if self.id:
            return cal.identifier == self.id
        if self.title is None and self.account is None:
            return False
        return (self.title is None or cal.title == self.title) and \
               (self.account is None or cal.account == self.account)


FIELDS = {
    "apple": ("title", "account", "id", "skip_free"),
    "web": ("browser", "url", "profile_directory", "window_title_contains", "open_if_missing",
            "max_age_minutes", "skip_free"),
    "ics": ("url", "skip_free"),
}


def source_from_dict(d, where: str) -> Source:
    if not isinstance(d, dict):
        raise ConfigError(f"{where}: must be a mapping")
    label = str(d.get("label") or "").strip()
    if not label:
        raise ConfigError(f"{where}: needs a label")
    typ = str(d.get("type") or "apple").lower()
    if typ not in SOURCE_TYPES:
        raise ConfigError(f"{label}: type must be one of {', '.join(SOURCE_TYPES)}")
    color = str(d.get("color") or FALLBACK_COLOR)
    if not HEX_COLOR.match(color):
        raise ConfigError(f"{label}: color {color!r} must look like #0078D4")

    def opt(k):
        v = d.get(k)
        return None if v is None or str(v).strip() == "" else str(v).strip()

    s = Source(label=label, type=typ, color=color, enabled=bool(d.get("enabled", True)),
               skip_free=bool(d.get("skip_free", typ != "apple")))
    if typ == "apple":
        s.title, s.account, s.id = opt("title"), opt("account"), opt("id")
        if not (s.title or s.account or s.id):
            raise ConfigError(f"{label}: an Apple Calendar entry needs a calendar title, account or id")
    elif typ == "web":
        s.browser = str(d.get("browser") or "edge").lower()
        if s.browser not in BROWSER_APPS:
            raise ConfigError(f"{label}: browser must be one of {', '.join(BROWSER_APPS)}")
        s.url, s.profile_directory = opt("url"), opt("profile_directory")
        s.window_title_contains = opt("window_title_contains")
        s.open_if_missing = bool(d.get("open_if_missing", True))
        try:
            s.max_age_minutes = max(5, int(d.get("max_age_minutes") or 120))
        except (TypeError, ValueError):
            raise ConfigError(f"{label}: max_age_minutes must be a number")
        if s.url and not re.match(r"^https://", s.url, re.I):
            raise ConfigError(f"{label}: url must start with https://")
    else:
        s.url = opt("url")
        if not s.url or not re.match(r"^(https?|webcal)://", s.url, re.I):
            raise ConfigError(f"{label}: an ICS entry needs an https:// or webcal:// url")
    return s


def source_to_dict(s: Source) -> dict:
    d = {"label": s.label, "type": s.type, "color": s.color}
    if not s.enabled:
        d["enabled"] = False
    for k in FIELDS[s.type]:
        v = getattr(s, k)
        if v is not None:
            d[k] = v
    return d


@dataclass
class Config:
    sources: list[Source]
    refresh_minutes: int = 15
    port: int = 8765
    day_start_hour: int = 8
    day_end_hour: int = 18
    skip_declined: bool = True
    backend: str = "auto"  # auto | eventkit | applescript (apple calendars)
    path: Path = DEFAULT_CONFIG

    def of_type(self, typ: str) -> list[Source]:
        return [s for s in self.sources if s.enabled and s.type == typ]

    def apple_source_for(self, cal: CalendarInfo) -> Source | None:
        return next((s for s in self.of_type("apple") if s.matches(cal)), None)

    def to_dict(self) -> dict:
        return {
            "calendars": [source_to_dict(s) for s in self.sources],
            "refresh_minutes": self.refresh_minutes,
            "day_start_hour": self.day_start_hour,
            "day_end_hour": self.day_end_hour,
            "skip_declined": self.skip_declined,
            "port": self.port,
            "backend": self.backend,
        }


def config_from_dict(data, path: Path = DEFAULT_CONFIG) -> Config:
    data = data or {}
    if not isinstance(data, dict):
        raise ConfigError("config must be a mapping")
    raw = list(data.get("calendars") or [])
    old = data.get("outlook_web")  # format of the first version
    if isinstance(old, dict) and old.get("enabled", True):
        raw.append({**old, "type": "web"})
    sources = [source_from_dict(c, f"calendar #{i}") for i, c in enumerate(raw, 1)]
    seen = set()
    for s in sources:
        if s.type != "apple":
            if s.key in seen:
                raise ConfigError(f"two {s.type} calendars are labelled {s.label!r}; labels must differ")
            seen.add(s.key)

    def num(key, default, lo, hi):
        try:
            v = int(data.get(key, default) if data.get(key) is not None else default)
        except (TypeError, ValueError):
            raise ConfigError(f"{key} must be a whole number")
        if not lo <= v <= hi:
            raise ConfigError(f"{key} must be between {lo} and {hi}")
        return v

    backend = str(data.get("backend") or "auto").lower()
    if backend not in ("auto", "eventkit", "applescript"):
        raise ConfigError("backend must be auto, eventkit or applescript")
    cfg = Config(
        sources=sources,
        refresh_minutes=num("refresh_minutes", 15, 1, 1440),
        port=num("port", 8765, 1024, 65535),
        day_start_hour=num("day_start_hour", 8, 0, 23),
        day_end_hour=num("day_end_hour", 18, 1, 24),
        skip_declined=bool(data.get("skip_declined", True)),
        backend=backend,
        path=path,
    )
    if cfg.day_start_hour >= cfg.day_end_hour:
        raise ConfigError("day_start_hour must be before day_end_hour")
    return cfg


def load_config(path: Path = DEFAULT_CONFIG, require: bool = True) -> Config | None:
    if not path.exists():
        # first run of a packaged install: seed the user config from the bundled example
        example = SCRIPT_DIR / "config.example.yaml"
        if path == DEFAULT_CONFIG and example.exists():
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(example.read_text(encoding="utf-8"), encoding="utf-8")
        elif not require:
            return None
        else:
            raise ConfigError(f"config file not found: {path} (copy config.example.yaml to config.yaml)")
    import yaml
    try:
        data = yaml.safe_load(path.read_text(encoding="utf-8"))
    except yaml.YAMLError as exc:
        raise ConfigError(f"{path.name}: invalid YAML: {exc}")
    return config_from_dict(data, path)


CONFIG_HEADER = """\
# Calendar Agenda configuration.
# Edit here or in the dashboard (uv run calendar-agenda --open > Calendars).
# Saving from the dashboard rewrites this file (comments are not kept; a backup goes to config.yaml.bak).
#
# calendars[].type:  apple = macOS Calendar (title + account, or id; see --list-calendars)
#                    web   = read from an open browser tab (Outlook Web)
#                    ics   = .ics / webcal link

"""
_config_lock = threading.Lock()


def save_config(data: dict, path: Path = DEFAULT_CONFIG) -> Config:
    cfg = config_from_dict(data, path)  # validate before touching the file
    import yaml
    with _config_lock:
        if path.exists():
            shutil.copy2(path, path.with_name(path.name + ".bak"))
        write_atomic(path, CONFIG_HEADER + yaml.safe_dump(cfg.to_dict(), sort_keys=False, allow_unicode=True),
                     mode=0o600)
    return cfg


# =========================================================================== model

@dataclass
class Event:
    start: dt.datetime
    end: dt.datetime
    label: str
    color: str
    source: str
    tentative: bool = False
    overlaps_with: list[str] = field(default_factory=list)

    @property
    def overlap(self) -> bool:
        return bool(self.overlaps_with)

    def time_range(self, day: dt.date | None = None) -> str:
        s, e, end_txt = self.start, self.end, None
        if day:
            ds, de = day_bounds(day)
            s, e = max(s, ds), min(e, de)
            if self.end > de:
                end_txt = "24:00"
        return f"{s:%H:%M}-{end_txt or format(e, '%H:%M')}"

    def to_json(self) -> dict:
        return {
            "start": self.start.isoformat(timespec="minutes"),
            "end": self.end.isoformat(timespec="minutes"),
            "label": self.label,
            "color": self.color,
            "source": self.source,
            "tentative": self.tentative,
            "overlap": self.overlap,
            "overlaps_with": sorted(set(self.overlaps_with)),
        }


@dataclass
class Agenda:
    start: dt.date
    days: int
    events: list[Event]
    notices: list[str] = field(default_factory=list)
    sources: list[dict] = field(default_factory=list)
    missing: dict[str, list[str]] = field(default_factory=dict)  # date -> labels with no data

    def to_json(self) -> dict:
        return {
            "start": self.start.isoformat(),
            "days": self.days,
            "generated": dt.datetime.now().astimezone().isoformat(timespec="seconds"),
            "events": [e.to_json() for e in self.events],
            "notices": self.notices,
            "sources": self.sources,
            "missing": self.missing,
        }


def day_bounds(day: dt.date) -> tuple[dt.datetime, dt.datetime]:
    start = dt.datetime.combine(day, dt.time.min).astimezone()
    end = dt.datetime.combine(day + dt.timedelta(days=1), dt.time.min).astimezone()
    return start, end


def range_bounds(first: dt.date, ndays: int) -> tuple[dt.datetime, dt.datetime]:
    return day_bounds(first)[0], day_bounds(first + dt.timedelta(days=ndays - 1))[1]


def finalize(events: list[Event]) -> list[Event]:
    """Dedupe, sort chronologically and flag overlaps."""
    seen, unique = set(), []
    for ev in events:
        key = (ev.start, ev.end, ev.label)
        if key not in seen:
            seen.add(key)
            unique.append(ev)
    unique.sort(key=lambda e: (e.start, e.end, e.label))
    for i, a in enumerate(unique):
        for b in unique[i + 1:]:
            if b.start >= a.end:
                break  # sorted by start: nothing later can overlap a
            if a.start < b.end:
                a.overlaps_with.append(b.label)
                b.overlaps_with.append(a.label)
    return unique


def _ago(delta: dt.timedelta) -> str:
    mins = int(delta.total_seconds() // 60)
    if mins < 60:
        return f"{mins}m"
    if mins < 48 * 60:
        return f"{mins // 60}h{mins % 60:02d}m"
    return f"{mins // 1440}d"


def write_atomic(path: Path, content: str, mode: int = 0o644) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp = tempfile.mkstemp(dir=path.parent, prefix="." + path.name + "-", suffix=".tmp")
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            f.write(content)
        os.chmod(tmp, mode)
        os.replace(tmp, path)
    except BaseException:
        if os.path.exists(tmp):
            os.unlink(tmp)
        raise


# =========================================================================== apple (EventKit)

def _import_eventkit():
    try:
        import EventKit
        import Foundation
    except ImportError as exc:
        raise ImportError("pyobjc-framework-EventKit is not installed (run: uv sync)") from exc
    return EventKit, Foundation


def open_event_store(timeout: float = 120.0):
    EK, Foundation = _import_eventkit()
    status = EK.EKEventStore.authorizationStatusForEntityType_(EK.EKEntityTypeEvent)
    if status == EK_AUTH_FULL:
        return EK.EKEventStore.alloc().init(), EK
    if status in (EK_AUTH_DENIED, EK_AUTH_RESTRICTED):
        raise CalendarAccessError("Calendar access denied: System Settings > Privacy & Security > Calendars")
    if status == EK_AUTH_WRITE_ONLY:
        raise CalendarAccessError("Calendar access is 'Add events only'; switch it to Full Access in "
                                  "System Settings > Privacy & Security > Calendars")
    store = EK.EKEventStore.alloc().init()
    done, result = threading.Event(), {}

    def handler(granted, error):
        result["granted"] = bool(granted)
        done.set()

    if hasattr(store, "requestFullAccessToEventsWithCompletion_"):  # macOS 14+
        store.requestFullAccessToEventsWithCompletion_(handler)
    else:
        store.requestAccessToEntityType_completion_(EK.EKEntityTypeEvent, handler)
    deadline = time.monotonic() + timeout
    run_loop = Foundation.NSRunLoop.currentRunLoop()
    while not done.is_set() and time.monotonic() < deadline:
        run_loop.runUntilDate_(Foundation.NSDate.dateWithTimeIntervalSinceNow_(0.1))
    if not result.get("granted"):
        raise CalendarAccessError("Calendar access not granted: System Settings > Privacy & Security > Calendars")
    return EK.EKEventStore.alloc().init(), EK


def _cal_info(cal) -> CalendarInfo:
    src = cal.source()
    return CalendarInfo(
        identifier=str(cal.calendarIdentifier()),
        title=str(cal.title()),
        account=str(src.title()) if src is not None else "",
        account_type=EK_SOURCE_TYPES.get(int(src.sourceType()), "?") if src is not None else "",
    )


def _to_nsdate(d: dt.datetime):
    from Foundation import NSDate
    return NSDate.dateWithTimeIntervalSince1970_(d.timestamp())


def _from_nsdate(nsdate) -> dt.datetime:
    return dt.datetime.fromtimestamp(nsdate.timeIntervalSince1970()).astimezone()


def _declined_by_me(ev) -> bool:
    for p in ev.attendees() or []:
        try:
            if p.isCurrentUser() and p.participantStatus() == EK_PARTICIPANT_DECLINED:
                return True
        except Exception:
            continue
    return False


def list_calendars_eventkit() -> list[CalendarInfo]:
    store, EK = open_event_store()
    return [_cal_info(c) for c in store.calendarsForEntityType_(EK.EKEntityTypeEvent)]


def fetch_apple_eventkit(cfg: Config, start: dt.datetime, end: dt.datetime) -> list[Event]:
    store, EK = open_event_store()
    by_id, cals = {}, []
    for cal in store.calendarsForEntityType_(EK.EKEntityTypeEvent):
        src = cfg.apple_source_for(_cal_info(cal))
        if src:
            by_id[str(cal.calendarIdentifier())] = src
            cals.append(cal)
    if not cals:
        return []
    pred = store.predicateForEventsWithStartDate_endDate_calendars_(_to_nsdate(start), _to_nsdate(end), cals)
    events = []
    for ev in store.eventsMatchingPredicate_(pred) or []:  # recurrences are expanded by EventKit
        if ev.isAllDay() or ev.status() == EK_STATUS_CANCELED:
            continue
        src = by_id.get(str(ev.calendar().calendarIdentifier()))
        if src is None:
            continue
        if src.skip_free and ev.availability() == EK_AVAILABILITY_FREE:
            continue
        if cfg.skip_declined and _declined_by_me(ev):
            continue
        s, e = _from_nsdate(ev.startDate()), _from_nsdate(ev.endDate())
        if e > start and s < end:
            events.append(Event(s, e, src.label, src.color, src.key,
                                tentative=ev.availability() == EK_AVAILABILITY_TENTATIVE))
    return events


def refresh_apple() -> None:
    """Ask macOS to sync Exchange/CalDAV accounts now (it also does so on its own schedule)."""
    store, _ = open_event_store()
    store.refreshSourcesIfNecessary()


# --------------------------------------------------------------------------- apple (AppleScript fallback)

def _as_str(s: str) -> str:
    return '"' + s.replace("\\", "\\\\").replace('"', '\\"') + '"'


def _osascript(script: str, timeout: int = 180) -> str:
    try:
        res = subprocess.run(["osascript", "-e", script], capture_output=True, text=True, timeout=timeout)
    except subprocess.TimeoutExpired:
        raise CalendarAccessError("Calendar.app did not answer via AppleScript in time")
    if res.returncode != 0:
        raise CalendarAccessError(f"AppleScript failed: {res.stderr.strip()}")
    return res.stdout


def list_calendars_applescript() -> list[CalendarInfo]:
    out = _osascript('set o to ""\ntell application "Calendar"\nrepeat with c in calendars\n'
                     'set o to o & (name of c) & linefeed\nend repeat\nend tell\nreturn o')
    return [CalendarInfo(identifier="", title=n) for n in out.splitlines() if n.strip()]


def fetch_apple_applescript(cfg: Config, start: dt.datetime, end: dt.datetime) -> list[Event]:
    """Slow best-effort fallback: title-only matching; recurring events are unreliable."""
    srcs = [s for s in cfg.of_type("apple") if s.title and not s.id]
    titles = sorted({s.title for s in srcs})
    if not titles:
        return []
    offset = (start.date() - dt.date.today()).days
    ndays = max(1, (end.date() - start.date()).days)
    script = f'''
on fmt(d)
    return ((year of d) as integer as text) & "-" & ((month of d) as integer as text) & "-" & ((day of d) as text) & "-" & ((hours of d) as text) & "-" & ((minutes of d) as text)
end fmt
set rangeStart to (current date) - (time of (current date)) + ({offset} * days)
set rangeEnd to rangeStart + ({ndays} * days)
set o to ""
tell application "Calendar"
    repeat with calName in {{{", ".join(_as_str(t) for t in titles)}}}
        repeat with cal in (every calendar whose name is (contents of calName))
            set evs to (every event of cal whose start date < rangeEnd and end date > rangeStart and allday event is false)
            repeat with ev in evs
                set o to o & (contents of calName) & "|" & my fmt(start date of ev) & "|" & my fmt(end date of ev) & linefeed
            end repeat
        end repeat
    end repeat
end tell
return o
'''
    events = []
    for line in _osascript(script).splitlines():
        parts = line.split("|")
        if len(parts) != 3:
            continue
        src = next((s for s in srcs if s.title == parts[0]), None)  # no account info in AppleScript
        if src:
            s, e = (dt.datetime(*map(int, p.split("-"))).astimezone() for p in parts[1:])
            events.append(Event(s, e, src.label, src.color, src.key))
    return events


def _run_backend(backend: str, eventkit_fn, applescript_fn, *args):
    if backend == "eventkit":
        return eventkit_fn(*args)
    if backend == "applescript":
        return applescript_fn(*args)
    try:
        return eventkit_fn(*args)
    except (ImportError, CalendarAccessError) as exc:
        print(f"[calendar_agenda] EventKit unavailable ({exc}); falling back to AppleScript", file=sys.stderr)
        return applescript_fn(*args)


def list_calendars(backend: str = "auto") -> list[CalendarInfo]:
    cals = _run_backend(backend, list_calendars_eventkit, list_calendars_applescript)
    return sorted(cals, key=lambda c: (c.account.lower(), c.title.lower()))


# =========================================================================== web (browser tab)

def web_cache_path(src: Source) -> Path:
    return DATA_DIR / "web" / f"{src.key}.json"


def open_in_browser(src: Source) -> None:
    app = BROWSER_APPS.get(src.browser, src.browser)
    args = ["open", "-na", app, "--args"]
    if src.profile_directory:
        args.append(f"--profile-directory={src.profile_directory}")
    args += ["--new-window", src.url or DEFAULT_OUTLOOK_URL]
    subprocess.run(args, check=False, timeout=20)


def refresh_web(src: Source, allow_open: bool = False) -> str:
    import outlook_web_reader as ow
    try:
        try:
            res = ow.read_browser(src.browser, src.window_title_contains)
        except ow.CalendarNotVisible:
            time.sleep(2)  # the page may be mid-redraw; try once more before giving up
            res = ow.read_browser(src.browser, src.window_title_contains)
    except ow.CalendarNotVisible:
        if not (allow_open and src.open_if_missing and src.url):
            raise
        open_in_browser(src)
        deadline, res = time.monotonic() + 45, None
        while time.monotonic() < deadline:
            time.sleep(2.5)
            try:
                ow.read_browser(src.browser, src.window_title_contains)
            except ow.CalendarNotVisible:
                continue
            time.sleep(3)  # let the freshly loaded page fill in all events, then read for real
            res = ow.read_browser(src.browser, src.window_title_contains)
            break
        if res is None:
            raise ow.CalendarNotVisible(f"opened {src.url} in {src.browser}, but no calendar appeared "
                                        "(signed in? calendar view?)")
    ow.update_cache(web_cache_path(src), res)
    msg = f"read {len(res.blocks)} events over {len(res.days)} days"
    return msg + (f" ({res.unparsed} unreadable)" if res.unparsed else "")


def fetch_web(src: Source, first: dt.date, ndays: int):
    import outlook_web_reader as ow
    cache = ow.load_cache(web_cache_path(src))
    blocks, read_at = ow.blocks_in_range(cache, first, ndays)
    rs, re_ = range_bounds(first, ndays)
    events = [Event(b.start, b.end, src.label, src.color, src.key, tentative=b.status == "tentative")
              for b in blocks if not (src.skip_free and b.status == "free") and b.end > rs and b.start < re_]

    now, today = dt.datetime.now().astimezone(), dt.date.today()
    days = [first + dt.timedelta(days=i) for i in range(ndays)]
    missing = [d for d in days if d.weekday() < 5 and d not in read_at]
    err = cache.get("last_error")
    tail = f" Last attempt: {err['message']}." if err else ""
    browser = BROWSER_APPS.get(src.browser, src.browser)
    notices = []
    if missing:
        names = ", ".join(f"{d:%a} {d.day}" for d in missing[:5]) + ("…" if len(missing) > 5 else "")
        notices.append(f"{src.label}: not read for {names}. Show that week in {browser} and press Refresh.{tail}")
    current = [read_at[d] for d in days if d in read_at and d >= today]
    if current and now - min(current) > dt.timedelta(minutes=src.max_age_minutes):
        oldest = min(current)
        notices.append(f"{src.label}: last read {oldest:%a %H:%M} ({_ago(now - oldest)} ago), may be out of "
                       f"date. Keep it as the front tab in {browser}, or press Refresh.{tail}")
    last = cache.get("last_read_at")
    status = f"read {dt.datetime.fromisoformat(last):%a %H:%M}" if last else "never read"
    if err:
        status += " · last attempt failed"
    return events, notices, missing, status


# =========================================================================== ics

def ics_cache_path(src: Source) -> Path:
    return DATA_DIR / "ics" / f"{src.key}.json"


def refresh_ics(src: Source) -> str:
    """Download the feed and keep only time blocks (-31..+180 days); the raw feed is never written."""
    import icalendar
    import recurring_ical_events
    url = re.sub(r"(?i)^webcal://", "https://", src.url or "")
    req = urllib.request.Request(url, headers={"User-Agent": "calendar-agenda/0.2"})
    with urllib.request.urlopen(req, timeout=30) as r:
        raw = r.read(50_000_000)
    cal = icalendar.Calendar.from_ical(raw)
    today = dt.date.today()
    rs, _ = day_bounds(today - dt.timedelta(days=31))
    _, re_ = day_bounds(today + dt.timedelta(days=180))
    blocks = []
    for comp in recurring_ical_events.of(cal).between(rs, re_):
        if comp.get("DTSTART") is None:
            continue
        s = comp.get("DTSTART").dt
        if not isinstance(s, dt.datetime):
            continue  # all-day
        if comp.get("DTEND") is not None:
            e = comp.get("DTEND").dt
        elif comp.get("DURATION") is not None:
            e = s + comp.get("DURATION").dt
        else:
            e = s
        if not isinstance(e, dt.datetime):
            continue
        s = s.astimezone() if s.tzinfo else s.astimezone()  # naive = floating local time
        e = e.astimezone() if e.tzinfo else e.astimezone()
        status = str(comp.get("STATUS", "")).upper()
        if status == "CANCELLED":
            continue
        busy = str(comp.get("X-MICROSOFT-CDO-BUSYSTATUS", "")).upper()
        transp = str(comp.get("TRANSP", "OPAQUE")).upper()
        st = "tentative" if "TENTATIVE" in (status, busy) else (
            "free" if transp == "TRANSPARENT" or busy == "FREE" else "busy")
        blocks.append([s.isoformat(), e.isoformat(), st])
    data = {"fetched_at": dt.datetime.now().astimezone().isoformat(timespec="seconds"), "blocks": blocks}
    write_atomic(ics_cache_path(src), json.dumps(data), mode=0o600)
    return f"downloaded, {len(blocks)} events"


def _ics_record_error(src: Source, message: str) -> None:
    path = ics_cache_path(src)
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        data = {"blocks": []}
    data["last_error"] = message
    write_atomic(path, json.dumps(data), mode=0o600)


def fetch_ics(src: Source, first: dt.date, ndays: int):
    try:
        data = json.loads(ics_cache_path(src).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        data = {}
    rs, re_ = range_bounds(first, ndays)
    events = []
    for s, e, st in data.get("blocks", []):
        s, e = dt.datetime.fromisoformat(s), dt.datetime.fromisoformat(e)
        if e > rs and s < re_ and not (src.skip_free and st == "free"):
            events.append(Event(s, e, src.label, src.color, src.key, tentative=st == "tentative"))
    notices = []
    if not data.get("fetched_at"):
        notices.append(f"{src.label}: feed not downloaded yet. Press Refresh."
                       + (f" Last attempt: {data['last_error']}" if data.get("last_error") else ""))
    elif data.get("last_error"):
        notices.append(f"{src.label}: last download failed ({data['last_error']}); showing the copy from "
                       f"{dt.datetime.fromisoformat(data['fetched_at']):%a %H:%M}.")
    status = (f"downloaded {dt.datetime.fromisoformat(data['fetched_at']):%a %H:%M}"
              if data.get("fetched_at") else "never downloaded")
    return events, notices, status


# =========================================================================== refresh + build

_refresh_lock = threading.Lock()
AX_PROMPT_EVERY = dt.timedelta(hours=24)


def _maybe_prompt_accessibility() -> None:
    """Show the macOS Accessibility prompt, at most once a day for background runs."""
    import outlook_web_reader as ow
    marker = DATA_DIR / ".ax_prompted"
    try:
        if sys.stdin.isatty() or not marker.exists() or \
                time.time() - marker.stat().st_mtime > AX_PROMPT_EVERY.total_seconds():
            ow.is_trusted(prompt=True)
            marker.parent.mkdir(parents=True, exist_ok=True)
            marker.touch()
    except Exception:
        pass


def refresh_all(cfg: Config, allow_open: bool = False) -> list[dict]:
    """Read every web calendar and download every ics feed. With allow_open, web calendars whose
    tab isn't open are opened in their browser (only do this when the user asked for a refresh)."""
    import outlook_web_reader as ow
    results = []
    with _refresh_lock:
        if cfg.of_type("apple") and cfg.backend != "applescript":
            try:
                refresh_apple()
            except Exception:
                pass
        for src in cfg.of_type("web"):
            try:
                results.append({"label": src.label, "type": "web", "ok": True, "message": refresh_web(src, allow_open)})
            except ow.ReadError as exc:
                ow.record_error(web_cache_path(src), str(exc))
                if "Accessibility" in str(exc):
                    _maybe_prompt_accessibility()
                results.append({"label": src.label, "type": "web", "ok": False, "message": str(exc)})
        for src in cfg.of_type("ics"):
            try:
                results.append({"label": src.label, "type": "ics", "ok": True, "message": refresh_ics(src)})
            except Exception as exc:
                _ics_record_error(src, str(exc)[:200])
                results.append({"label": src.label, "type": "ics", "ok": False, "message": str(exc)[:200]})
    return results


def build_agenda(cfg: Config, first: dt.date, ndays: int = 1) -> Agenda:
    """Assemble events for [first, first+ndays) from all enabled calendars (no browser reads here)."""
    rs, re_ = range_bounds(first, ndays)
    raw, notices, statuses, missing = [], [], {}, {}
    if cfg.of_type("apple"):
        try:
            raw += _run_backend(cfg.backend, fetch_apple_eventkit, fetch_apple_applescript, cfg, rs, re_)
            for s in cfg.of_type("apple"):
                statuses[s.key] = "live from macOS Calendar"
        except (CalendarAccessError, ImportError) as exc:
            notices.append(f"Apple Calendar: {exc}")
            for s in cfg.of_type("apple"):
                statuses[s.key] = "error"
    for src in cfg.of_type("web"):
        ev, n, miss, st = fetch_web(src, first, ndays)
        raw += ev
        notices += n
        statuses[src.key] = st
        for d in miss:
            missing.setdefault(d.isoformat(), []).append(src.label)
    for src in cfg.of_type("ics"):
        ev, n, st = fetch_ics(src, first, ndays)
        raw += ev
        notices += n
        statuses[src.key] = st
    sources = [{"key": s.key, "label": s.label, "type": s.type, "color": s.color, "enabled": s.enabled,
                "status": statuses.get(s.key, "disabled")} for s in cfg.sources]
    return Agenda(start=first, days=ndays, events=finalize(raw), notices=notices, sources=sources,
                  missing=missing)


def get_agenda(cfg: Config, day: dt.date | None = None) -> Agenda:
    return build_agenda(cfg, day or dt.date.today(), 1)


def render_text(agenda: Agenda) -> str:
    lines = []
    for i in range(agenda.days):
        day = agenda.start + dt.timedelta(days=i)
        ds, de = day_bounds(day)
        todays = [e for e in agenda.events if e.end > ds and e.start < de]
        if agenda.days > 1:
            lines.append(f"\n{day:%A %d %B}")
        lines += [f"{e.time_range(day)} - {e.label}" + (" (tentative)" if e.tentative else "")
                  + ("   ⚠ OVERLAP" if e.overlap else "") for e in todays] or ["No appointments."]
    lines += [f"! {n}" for n in agenda.notices]
    return "\n".join(lines).lstrip("\n")


# =========================================================================== dashboard server

def dashboard_url(cfg: Config) -> str:
    return f"http://127.0.0.1:{cfg.port}/"


def server_running(cfg: Config) -> bool:
    try:
        with urllib.request.urlopen(dashboard_url(cfg) + "healthz", timeout=1.5) as r:
            return r.read(64) == b"calendar-agenda"
    except Exception:
        return False


def wait_for_server(cfg: Config, timeout: float = 5.0) -> bool:
    """Poll the local dashboard server until it responds or timeout expires."""
    deadline = time.monotonic() + timeout
    while True:
        if server_running(cfg):
            return True
        if time.monotonic() >= deadline:
            return False
        time.sleep(0.1)


# =========================================================================== CLI

def cmd_list_calendars(config_path: Path, backend: str) -> int:
    cfg = load_config(config_path, require=False)
    rows = [("CALENDAR (title)", "ACCOUNT", "TYPE", "MAPPED TO", "ID")]
    for c in list_calendars(backend):
        src = cfg.apple_source_for(c) if cfg else None
        rows.append((c.title, c.account, c.account_type, src.label if src else "-", c.identifier))
    widths = [max(len(r[i]) for r in rows) for i in range(4)]
    for r in rows:
        print("  ".join(r[i].ljust(widths[i]) for i in range(4)) + "  " + r[4])
    print("\nAdd calendars in the dashboard (uv run calendar-agenda --open > Calendars) or in config.yaml.")
    return 0


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(description="Local, read-only consolidated agenda for macOS.")
    p.add_argument("--config", type=Path, default=DEFAULT_CONFIG, help=f"config file (default: {DEFAULT_CONFIG})")
    p.add_argument("--open", action="store_true", help="open the week-view dashboard (starts the server if needed)")
    p.add_argument("--serve", action="store_true", help="run the dashboard server in the foreground")
    p.add_argument("--list-calendars", action="store_true", help="list calendars in macOS Calendar and exit")
    p.add_argument("--date", type=dt.date.fromisoformat, help="first day to print, YYYY-MM-DD (default: today)")
    p.add_argument("--days", type=int, default=1, help="number of days to print (default: 1)")
    p.add_argument("--json", action="store_true", help="print JSON instead of text")
    p.add_argument("--print", dest="print_text", action="store_true", help="print text (the default)")
    p.add_argument("--refresh", action="store_true", help="only refresh web/ics calendars, print results")
    p.add_argument("--open-missing", action="store_true",
                   help="with a refresh: open web calendars in their browser if their tab isn't found")
    p.add_argument("--no-refresh", "--no-browser-read", dest="no_refresh", action="store_true",
                   help="don't read browsers / download feeds; use cached data")
    p.add_argument("--backend", choices=["auto", "eventkit", "applescript"], help="override config backend")
    args = p.parse_args(argv)

    try:
        if args.list_calendars:
            return cmd_list_calendars(args.config, args.backend or "auto")
        if args.serve or args.open:
            import macapp
            import server
            cfg = load_config(args.config, require=False)
            if args.open and cfg and server_running(cfg):
                if macapp.APP_PATH.exists() and macapp.agent_loaded():
                    r = subprocess.run(["open", str(macapp.APP_PATH)], capture_output=True)
                    if r.returncode != 0:
                        subprocess.run(["open", dashboard_url(cfg)], check=False)
                else:
                    subprocess.run(["open", dashboard_url(cfg)], check=False)
                print(f"Dashboard: {dashboard_url(cfg)}")
                return 0
            if args.open and args.config == DEFAULT_CONFIG and macapp.APP_PATH.exists():
                marker = macapp._request_open_on_start()
                done = macapp.ensure_agent(macapp.APP_PATH, restart=False)
                target_cfg = cfg or load_config(args.config, require=False)
                if target_cfg and wait_for_server(target_cfg):
                    if done == "unchanged":
                        marker.unlink(missing_ok=True)
                        macapp._open_running_app(macapp.APP_PATH)
                    print(f"CalWeave is running in the menu bar. Dashboard: {dashboard_url(target_cfg)}")
                    return 0
                marker.unlink(missing_ok=True)
            if args.open and not macapp.APP_PATH.exists():
                print("Tip: run 'calweave-app install' to add CalWeave to the menu bar and start it at login.",
                      file=sys.stderr)
            return server.serve(args.config, open_browser=args.open)

        cfg = load_config(args.config)
        if args.backend:
            cfg.backend = args.backend
        if not args.no_refresh:
            for r in refresh_all(cfg, allow_open=args.open_missing):
                print(f"[{r['label']}] {'ok' if r['ok'] else 'FAILED'}: {r['message']}", file=sys.stderr)
        if args.refresh:
            return 0
        agenda = build_agenda(cfg, args.date or dt.date.today(), max(1, min(args.days, 31)))
        print(json.dumps(agenda.to_json(), indent=2) if args.json else render_text(agenda))
        return 0
    except ConfigError as exc:
        print(f"config error: {exc}", file=sys.stderr)
        return 1
    except CalendarAccessError as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    sys.exit(main())
