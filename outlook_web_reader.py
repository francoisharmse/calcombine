"""
outlook_web_reader.py - read busy blocks from an Outlook Web calendar that is open in a
browser window, using the macOS Accessibility API (the same text VoiceOver reads).

Only start time, end time and busy/tentative status are kept. Event titles, organisers
and every other part of the label are discarded as soon as each label is parsed, and
are never written to disk.

Requirements:
  - the Outlook calendar is the front tab of a browser window (any view; Work Week is best)
  - the process running this has Accessibility permission
    (System Settings > Privacy & Security > Accessibility; on macOS 27.0-27.2 this pane is
    called Device Control and Data Access)
"""
from __future__ import annotations

import calendar
import datetime as dt
import json
import os
import platform
import re
import sys
import tempfile
import time
from dataclasses import dataclass, field
from pathlib import Path

BROWSERS = {
    "edge": "com.microsoft.edgemac",
    "chrome": "com.google.Chrome",
    "brave": "com.brave.Browser",
}


def _macos_version() -> tuple[int, int]:
    try:
        parts = [int(p) for p in platform.mac_ver()[0].split(".")[:2]]
        return tuple((parts + [0, 0])[:2])
    except (ValueError, IndexError):
        return (0, 0)


def accessibility_pane_name() -> str:
    version = _macos_version()
    if (27, 0) <= version < (27, 3):
        return "Device Control and Data Access"
    return "Accessibility"


def accessibility_settings_path() -> str:
    return f"System Settings > Privacy & Security > {accessibility_pane_name()}"

_MONTHS_EN = ["january", "february", "march", "april", "may", "june", "july", "august",
              "september", "october", "november", "december"]
_MONTHS_NL = ["januari", "februari", "maart", "april", "mei", "juni", "juli", "augustus",
              "september", "oktober", "november", "december"]
MONTHS = {**{m: i for i, m in enumerate(_MONTHS_EN, 1)}, **{m: i for i, m in enumerate(_MONTHS_NL, 1)},
          **{m[:3]: i for i, m in enumerate(_MONTHS_EN, 1)}}
_MONTH_RE = "|".join(sorted(MONTHS, key=len, reverse=True))
_DAY_RE = ("monday|tuesday|wednesday|thursday|friday|saturday|sunday|"
           "maandag|dinsdag|woensdag|donderdag|vrijdag|zaterdag|zondag")
_T = r"(\d{1,2})[:.](\d{2})"

# "..., 09:00 to 09:15, Friday, December 04, 2026, ..."  /  "..., 09:00 tot 09:15, vrijdag 4 december 2026, ..."
EVENT_RE = re.compile(
    rf",\s*{_T}\s+(?:to|tot|-|–)\s+{_T},\s*(?:{_DAY_RE}),?\s+"
    rf"(?:(?P<m1>{_MONTH_RE})\s+(?P<d1>\d{{1,2}}),?\s+(?P<y1>\d{{4}})|(?P<d2>\d{{1,2}})\s+(?P<m2>{_MONTH_RE}),?\s+(?P<y2>\d{{4}}))",
    re.I,
)
# Month view labels put the date before the times: "..., Friday, December 04, 2026, 09:00 to 09:15, ..."
EVENT_RE2 = re.compile(
    rf",\s*(?:{_DAY_RE}),?\s+"
    rf"(?:(?P<m1>{_MONTH_RE})\s+(?P<d1>\d{{1,2}}),?\s+(?P<y1>\d{{4}})|(?P<d2>\d{{1,2}})\s+(?P<m2>{_MONTH_RE}),?\s+(?P<y2>\d{{4}}))"
    rf"\s*,?\s*{_T}\s+(?:to|tot|-|–)\s+{_T}",
    re.I,
)
# "December 2026" heading of the month grid (and of the mini-month picker).
MONTH_YEAR_RE = re.compile(rf"^\s*(?P<m>{_MONTH_RE})\s+(?P<y>\d{{4}})\s*$", re.I)
STATUS_RE = re.compile(
    r",\s*(busy|tentative|free|away|working elsewhere|out of office|"
    r"bezet|voorlopig|beschikbaar|vrij|afwezig|elders aan het werk|niet op kantoor|buiten kantoor)\s*(?:,|$)",
    re.I,
)
CANCELLED_RE = re.compile(r"^\s*(canceled|cancelled|geannuleerd|declined|geweigerd)\s*:", re.I)
# Day column headers in day/week views: "December 04, ..." (EN) or "4 december, ..." (NL).
# The mini-month picker uses "4, December, 2026", which these deliberately don't match.
HEADER_RE = re.compile(
    rf"^\s*(?:(?P<m1>{_MONTH_RE})\s+(?P<d1>\d{{1,2}})|(?P<d2>\d{{1,2}})\s+(?P<m2>{_MONTH_RE}))\s*,", re.I
)
FREE = {"free", "beschikbaar", "vrij"}
TENTATIVE = {"tentative", "voorlopig"}


class ReadError(RuntimeError):
    pass


@dataclass
class Block:
    start: dt.datetime
    end: dt.datetime
    status: str  # busy | tentative | free | other


@dataclass
class ReadResult:
    blocks: list[Block] = field(default_factory=list)
    days: set[dt.date] = field(default_factory=set)  # days visible in the view (even if empty)
    unparsed: int = 0
    month_years: set[tuple[int, int]] = field(default_factory=set)  # (year, month) headings seen


def month_grid_days(year: int, month: int) -> set[dt.date]:
    """Every day a month grid shows: the full Mon-Sun weeks containing any day of the month."""
    first = dt.date(year, month, 1)
    last = dt.date(year, month, calendar.monthrange(year, month)[1])
    start = first - dt.timedelta(days=first.weekday())
    end = last + dt.timedelta(days=6 - last.weekday())
    return {start + dt.timedelta(days=i) for i in range((end - start).days + 1)}


# --------------------------------------------------------------------------- parsing (pure)

def _norm_status(s: str | None) -> str:
    if not s:
        return "busy"
    s = s.lower()
    if s in FREE:
        return "free"
    if s in TENTATIVE:
        return "tentative"
    return "busy"


def parse_event_label(label: str) -> Block | None:
    """Return the time block described by an Outlook Web event label, or None."""
    if CANCELLED_RE.match(label):
        return None
    m = EVENT_RE.search(label)
    off = 0
    if not m:
        m = EVENT_RE2.search(label)  # month view: date before times
        off = 6
    if not m:
        return None
    h1, mi1, h2, mi2 = (int(m.group(off + i)) for i in range(1, 5))
    month = MONTHS[(m.group("m1") or m.group("m2")).lower()]
    day = int(m.group("d1") or m.group("d2"))
    year = int(m.group("y1") or m.group("y2"))
    date = dt.date(year, month, day)
    start = dt.datetime.combine(date, dt.time(h1, mi1)).astimezone()
    end = dt.datetime.combine(date, dt.time(h2 % 24, mi2)).astimezone()
    if end <= start:  # runs past midnight
        end += dt.timedelta(days=1)
    st = STATUS_RE.search(label, m.end())
    return Block(start=start, end=end, status=_norm_status(st.group(1) if st else None))


def parse_day_header(text: str, today: dt.date) -> dt.date | None:
    if EVENT_RE.search(text):
        return None
    m = HEADER_RE.match(text)
    if not m:
        return None
    month = MONTHS[(m.group("m1") or m.group("m2")).lower()]
    day = int(m.group("d1") or m.group("d2"))
    candidates = []
    for y in (today.year - 1, today.year, today.year + 1):  # headers carry no year: pick the closest
        try:
            candidates.append(dt.date(y, month, day))
        except ValueError:
            pass
    return min(candidates, key=lambda d: abs((d - today).days)) if candidates else None


# --------------------------------------------------------------------------- accessibility

class CalendarNotVisible(ReadError):
    """The browser isn't running, or no window shows an Outlook calendar in its front tab."""


LOCAL_STATE = {
    "edge": "~/Library/Application Support/Microsoft Edge/Local State",
    "chrome": "~/Library/Application Support/Google/Chrome/Local State",
    "brave": "~/Library/Application Support/BraveSoftware/Brave-Browser/Local State",
}


def browser_profiles(browser: str) -> list[dict]:
    """Profiles of a Chromium browser (folder name, display name, signed-in account)."""
    path = Path(os.path.expanduser(LOCAL_STATE.get(browser, "")))
    try:
        info = json.loads(path.read_text(encoding="utf-8")).get("profile", {}).get("info_cache", {})
    except (OSError, ValueError):
        return []
    return sorted(({"dir": d, "name": v.get("name") or d, "email": v.get("user_name") or ""}
                   for d, v in info.items()), key=lambda p: p["dir"])


def _ax():
    try:
        import ApplicationServices as AS
        from AppKit import NSWorkspace
    except ImportError as exc:
        raise ReadError("pyobjc-framework-ApplicationServices is not installed (run: uv sync)") from exc
    return AS, NSWorkspace


def is_trusted(prompt: bool = False) -> bool:
    AS, _ = _ax()
    return bool(AS.AXIsProcessTrustedWithOptions({AS.kAXTrustedCheckOptionPrompt: prompt}))


def _browser_app(browser: str):
    AS, NSWorkspace = _ax()
    if not is_trusted(prompt=False):
        who = ("CalWeave" if os.environ.get("CALENDAR_AGENDA_APP")
               else os.path.realpath(sys.executable))
        raise ReadError(f"no Accessibility permission for {who} "
                        f"({accessibility_settings_path()}: switch it on)")
    bundle_id = BROWSERS.get(browser, browser)
    apps = [a for a in NSWorkspace.sharedWorkspace().runningApplications() if a.bundleIdentifier() == bundle_id]
    if not apps:
        raise CalendarNotVisible(f"{browser} is not running")
    app = AS.AXUIElementCreateApplication(apps[0].processIdentifier())
    AS.AXUIElementSetMessagingTimeout(app, 3.0)
    # Chromium only builds the web accessibility tree when asked to.
    AS.AXUIElementSetAttributeValue(app, "AXManualAccessibility", True)

    def get(el, attr):
        err, v = AS.AXUIElementCopyAttributeValue(el, attr, None)
        return v if err == 0 else None

    return app, get


def _scan_window(get, win, today: dt.date, deadline: float) -> ReadResult:
    res, stack, n = ReadResult(), [win], 0
    while stack and n < 60000 and time.monotonic() < deadline:
        el = stack.pop()
        n += 1
        role = get(el, "AXRole")
        if role == "AXButton":
            label = get(el, "AXDescription") or get(el, "AXTitle")
            if isinstance(label, str) and label:
                block = parse_event_label(label)
                if block:
                    res.blocks.append(block)
                elif (d := parse_day_header(label, today)):
                    res.days.add(d)
                elif re.search(rf"{_T}\s+(?:to|tot)\s+{_T}", label) and not CANCELLED_RE.match(label):
                    res.unparsed += 1
                del label  # never kept beyond this point
        if role in ("AXButton", "AXStaticText", "AXHeading"):
            text = get(el, "AXDescription") or get(el, "AXTitle") or get(el, "AXValue")
            if isinstance(text, str) and (my := MONTH_YEAR_RE.match(text)):
                res.month_years.add((int(my.group("y")), MONTHS[my.group("m").lower()]))
        stack.extend(get(el, "AXChildren") or [])
    res.days |= {b.start.date() for b in res.blocks}
    if res.days and (max(res.days) - min(res.days)).days >= 10:
        # a view this wide is a month grid: mark every shown day read, even the empty ones.
        # Only expand months that contain a day we actually saw, so a mini-month picker
        # for another month can't falsely mark days as read.
        for y, m in res.month_years:
            grid = month_grid_days(y, m)
            if res.days & grid:
                res.days |= grid
    return res


def _calendar_windows(browser: str, time_budget: float):
    """Yield (window title, ReadResult) for each window whose front tab shows a calendar."""
    app, get = _browser_app(browser)
    for attempt in range(2):
        found, today, deadline = [], dt.date.today(), time.monotonic() + time_budget
        for win in get(app, "AXWindows") or []:
            if get(win, "AXMinimized"):
                continue
            res = _scan_window(get, win, today, deadline)
            if res.blocks or res.days:
                found.append((str(get(win, "AXTitle") or ""), res))
        if found or attempt:
            return found
        time.sleep(1.5)  # first call after enabling AXManualAccessibility: tree is built asynchronously
    return []


def list_calendar_windows(browser: str = "edge") -> list[dict]:
    """Window titles of open calendar tabs, to pick a 'window_title_contains' filter."""
    return [
        {"title": title, "days": len(res.days), "events": len(res.blocks)}
        for title, res in _calendar_windows(browser, 20.0)
    ]


def read_browser(browser: str = "edge", window_title_contains: str | None = None,
                 time_budget: float = 20.0) -> ReadResult:
    out = ReadResult()
    for title, res in _calendar_windows(browser, time_budget):
        if window_title_contains and window_title_contains.lower() not in title.lower():
            continue
        out.blocks += res.blocks
        out.days |= res.days
        out.unparsed += res.unparsed
        out.month_years |= res.month_years
    if not out.blocks and not out.days:
        where = f" whose title contains {window_title_contains!r}" if window_title_contains else ""
        raise CalendarNotVisible(f"no Outlook calendar found in the front tab of any {browser} window{where}")
    return out


# --------------------------------------------------------------------------- cache

def _write_json(path: Path, data) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp = tempfile.mkstemp(dir=path.parent, prefix=".cache-", suffix=".tmp")
    with os.fdopen(fd, "w", encoding="utf-8") as f:
        json.dump(data, f, indent=1)
    os.chmod(tmp, 0o600)
    os.replace(tmp, path)


def load_cache(path: Path) -> dict:
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (FileNotFoundError, json.JSONDecodeError):
        return {"version": 1, "days": {}}


def update_cache(path: Path, res: ReadResult, now: dt.datetime | None = None, keep_days: int = 45) -> dict:
    """Replace the cached blocks of every day visible in this read; keep other days."""
    now = now or dt.datetime.now().astimezone()
    cache = load_cache(path)
    days = cache.setdefault("days", {})
    for d in res.days:
        days[d.isoformat()] = {"read_at": now.isoformat(timespec="seconds"), "blocks": []}
    for b in res.blocks:
        key = b.start.date().isoformat()
        if key in days:
            days[key]["blocks"].append([b.start.isoformat(), b.end.isoformat(), b.status])
    cutoff = (now.date() - dt.timedelta(days=keep_days)).isoformat()
    cache["days"] = {k: v for k, v in sorted(days.items()) if k >= cutoff}
    cache["last_read_at"] = now.isoformat(timespec="seconds")
    cache.pop("last_error", None)
    _write_json(path, cache)
    return cache


def record_error(path: Path, message: str) -> None:
    cache = load_cache(path)
    cache["last_error"] = {"at": dt.datetime.now().astimezone().isoformat(timespec="seconds"), "message": message}
    _write_json(path, cache)


def blocks_in_range(cache: dict, first: dt.date, ndays: int) -> tuple[list[Block], dict[dt.date, dt.datetime]]:
    """Cached blocks touching [first, first+ndays) and, per day in that range, when it was read."""
    days = cache.get("days", {})
    blocks, read_at = [], {}
    for i in range(-1, ndays):  # -1: blocks that start the evening before
        d = first + dt.timedelta(days=i)
        entry = days.get(d.isoformat())
        if not entry:
            continue
        if i >= 0:
            read_at[d] = dt.datetime.fromisoformat(entry["read_at"])
        for s, e, st in entry.get("blocks", []):
            blocks.append(Block(dt.datetime.fromisoformat(s), dt.datetime.fromisoformat(e), st))
    return blocks, read_at


def main() -> int:
    """Manual test: read the browser calendar and print times only (nothing is cached)."""
    try:
        r = read_browser(sys.argv[1] if len(sys.argv) > 1 else "edge")
    except ReadError as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 2
    print("days visible:", ", ".join(d.isoformat() for d in sorted(r.days)))
    for b in sorted(r.blocks, key=lambda b: b.start):
        print(f"{b.start:%a %d %b %H:%M}-{b.end:%H:%M}  {b.status}")
    if r.unparsed:
        print(f"({r.unparsed} event labels with times could not be parsed)")
    return 0


if __name__ == "__main__":
    sys.exit(main())
