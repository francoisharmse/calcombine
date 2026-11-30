# CalWeave

**One local, read-only week view of all your calendars on your Mac, with double bookings highlighted.**

If your appointments are spread over several calendars (a work Outlook, a client's Outlook that you can
only open in the browser, a personal Google calendar, …), it's easy to check one, think you're free, and
double-book yourself. CalWeave weaves them together into a single week view and marks every overlap.

- **100% local.** No cloud sync service, no account, no server outside your Mac.
- **Read-only.** Nothing is ever written back to any calendar; colleagues see nothing new.
- **Times only.** It shows *when* you're busy and *in which calendar*: no titles, locations or attendees.
- **Works with calendars you can't add to your Mac.** It can read Outlook on the web from an open browser
  tab, the way a screen reader does.

The app itself is called **Calendar Agenda**: a menu bar app plus a week view in your browser at
http://127.0.0.1:8765.

```
 macOS Calendar (Exchange, Google, iCloud, …) ─┐
 Outlook on the web in Edge / Chrome / Brave ──┼──▶  Calendar Agenda  ──▶  week view + menu bar
 .ics / webcal links ──────────────────────────┘     (this Mac only)
```

## Contents
- [Features](#features)
- [Requirements](#requirements)
- [Install](#install)
- [First run: permissions](#first-run-permissions)
- [Adding calendars](#adding-calendars)
- [Using the week view](#using-the-week-view)
- [Menu bar app](#menu-bar-app)
- [Configuration file](#configuration-file)
- [Command line](#command-line)
- [Updating and uninstalling](#updating-and-uninstalling)
- [Troubleshooting](#troubleshooting)
- [How it works](#how-it-works)
- [Privacy and security](#privacy-and-security)
- [Development](#development)
- [License](#license)

## Features
- Week view (work week or full week) of any number of calendars, each with its own label and colour.
- Overlapping appointments outlined in amber, with a count per day and per week; hover to see what clashes.
- Tentative appointments shown hatched; declined invitations and "free" appointments can be hidden.
- **⟳ Refresh** button that reads every calendar again, plus automatic background refresh (every 15 min).
- **⚙ Calendars** dialog to add, edit, switch off and remove calendars, no file editing needed.
- Menu bar app showing the current or next appointment and today's agenda; starts at login.
- Built-in help page (**? Help** in the week view, **Help** in the menu bar).
- Command line for printing the agenda (text or JSON) and scripting.

## Requirements
- macOS 13 Ventura or later (Apple silicon or Intel).
- [uv](https://docs.astral.sh/uv/) to manage Python and the dependencies: `brew install uv`
  (or see the uv install docs). uv installs the right Python by itself.
- Apple's Command Line Tools, to compile the app's small launcher: `xcode-select --install`.
- For browser calendars: Microsoft Edge, Google Chrome or Brave.

## Install
```bash
git clone https://github.com/francoisharmse/CalWeave.git
cd CalWeave
./install.sh
```

`install.sh` (no `sudo` needed):
1. runs `uv sync` to create `.venv` with the pinned Python and dependencies;
2. copies `config.example.yaml` to `config.yaml` if you don't have one yet;
3. builds **~/Applications/Calendar Agenda.app**, starts it, and registers it to start at every login.

Then open the week view from the menu bar (**Open week view**) or with:
```bash
uv run calendar-agenda --open
```

> The app runs the code from the folder you cloned. Keep the folder where it is; if you move it, run
> `./install.sh` again.

Prefer no menu bar app? `./install.sh --no-app` installs only the background dashboard server
(as a launchd agent).

## First run: permissions
macOS asks once for each of these; grant them to **Calendar Agenda**:

| Permission | Needed for | Where |
|---|---|---|
| Calendars (full access) | Apple Calendar calendars | System Settings › Privacy & Security › Calendars |
| Accessibility | Browser calendars (Outlook on the web) | System Settings › Privacy & Security › Accessibility |

If Calendar Agenda isn't in the Accessibility list, click **+** and add `~/Applications/Calendar Agenda.app`.

The app is ad-hoc signed on your Mac. When a rebuild changes it, macOS sees a different app and refuses the
old Accessibility permission even though the switch still looks on. `install.sh` detects this, clears the
old entry and asks you to switch it on again.

## Adding calendars
Click **⚙ Calendars** in the week view, then **+ Add calendar**, and choose a type:

| Type | Use it for | Must something be open? |
|---|---|---|
| **Apple Calendar** (`apple`) | Anything your Mac already syncs: Outlook for Mac / Exchange / Microsoft 365, Google, iCloud, CalDAV, subscribed calendars. Add the account in *System Settings › Internet Accounts* first, then pick it from the list. | No, not even Calendar.app. |
| **Web, browser tab** (`web`) | Accounts you can only open in a browser, such as a client's Outlook on the web that their policies don't let you add to your Mac. | **Yes, at refresh time** (see below). |
| **ICS link** (`ics`) | Any `.ics` / `webcal://` link: published Outlook or Google calendars, school, sports club, public holidays. | No. |

Give each calendar a short **label** (printed on every block, e.g. WORK, CLIENT, PERSONAL) and a
**colour**, then **Save**. Settings go to `config.yaml`; the previous version is kept as `config.yaml.bak`.

### Browser calendars
CalWeave reads the calendar page through the macOS Accessibility API. It only reads appointment times;
it never clicks, types or changes anything on the page.

- At refresh time the calendar must be the **front tab** of a browser window. The window may sit behind
  other windows, but must **not be minimised**.
- Use Outlook's **Work week** or **Week** view; only the days on screen are read. To fill in next week, show
  next week in Outlook and press **⟳ Refresh**. Days that were read are remembered; days never read are marked
  *not read* in the week view rather than looking free.
- **⟳ Refresh** opens the calendar (in the configured browser profile) if it isn't open. The automatic
  background refresh never opens windows; it keeps the last reading and shows its age.
- Several browser calendars? Put each in its own window or profile, click **Detect open calendar windows**
  and set a *window title filter* unique to each.

## Using the week view
| You see | Meaning |
|---|---|
| Coloured block "CLIENT 10:00–11:00" | Busy in that calendar |
| Amber outline | Overlaps another appointment (hover to see which) |
| Hatched block, "?" | Tentative |
| Faded block | Already over |
| Red line | Now |
| "CLIENT: not read" | That day wasn't read from the browser calendar |

The legend under the header shows each calendar's state, e.g. *live from macOS Calendar* or *read Mon 13:55*.

Keyboard: **←/→** previous/next week, **T** this week, **R** refresh, **?** help.
The **Weekend** checkbox shows or hides Saturday and Sunday.

## Menu bar app
The menu bar shows the current appointment (`● CLIENT → 11:00`) or the next one (`14:00 WORK`),
prefixed with ⚠ when an upcoming appointment overlaps another one. The menu lists today's agenda and has
**Refresh now**, **Open week view**, **Calendars…**, **Help**, **Open at login** and **Quit**.

The app starts at login and is restarted if it crashes, but not after **Quit**. It has no Dock icon.

## Configuration file
`config.yaml` (git-ignored: it's yours) is normally edited through the dashboard. See
[`config.example.yaml`](config.example.yaml) for a commented example with generic calendars:

```yaml
calendars:
- label: WORK                 # Outlook / Microsoft 365 synced to macOS Calendar
  type: apple
  color: '#D83B01'
  title: Calendar
  account: you@example-company.com
- label: PERSONAL             # Google calendar via Internet Accounts
  type: apple
  color: '#107C10'
  title: you@gmail.com
  account: Google
- label: CLIENT               # Outlook on the web, read from an Edge tab
  type: web
  color: '#0078D4'
  browser: edge
  url: https://outlook.office.com/calendar/view/workweek
  profile_directory: Profile 1
refresh_minutes: 15
day_start_hour: 8
day_end_hour: 18
skip_declined: true
port: 8765
```

| Key | Applies to | Meaning |
|---|---|---|
| `label`, `type`, `color` | all | Name on the blocks, `apple` / `web` / `ics`, `#RRGGBB` |
| `enabled` | all | `false` keeps the calendar but doesn't show it |
| `skip_free` | all | Ignore appointments marked free (default: true for web/ics, false for apple) |
| `title`, `account` or `id` | apple | Which macOS calendar; see `--list-calendars` |
| `browser` | web | `edge`, `chrome` or `brave` |
| `url` | web, ics | Page to open / feed to download |
| `profile_directory` | web | Browser profile folder, e.g. `Default`, `Profile 1` |
| `window_title_contains` | web | Tell several open calendars apart |
| `open_if_missing` | web | Let Refresh open the URL when the tab isn't found |
| `max_age_minutes` | web | Warn when the last reading is older than this |
| `refresh_minutes` | global | Background refresh interval for web/ics |
| `day_start_hour`, `day_end_hour` | global | Hours always shown in the week view |
| `skip_declined` | global | Hide declined invitations |
| `port` | global | Dashboard port (restart the app after changing it) |
| `backend` | global | How apple calendars are read: `auto`, `eventkit` or `applescript` |

## Command line
Run in the project folder:

| Command | What it does |
|---|---|
| `uv run calendar-agenda --open` | Open the week view (starts the server if needed) |
| `uv run calendar-agenda` | Refresh web/ics calendars, print today's agenda |
| `uv run calendar-agenda --days 5 --date 2026-12-07` | Print several days from a date |
| `uv run calendar-agenda --json` | JSON instead of text |
| `uv run calendar-agenda --no-refresh` | Use cached web/ics data |
| `uv run calendar-agenda --refresh --open-missing` | Only refresh; open web calendars that aren't open |
| `uv run calendar-agenda --list-calendars` | Calendars macOS Calendar knows about (for `title`/`account`) |
| `uv run calendar-agenda --serve` | Run the dashboard server in the foreground |
| `uv run calendar-agenda-menubar` | Run the menu bar app from the terminal |
| `uv run calendar-agenda-app install \| build \| status \| uninstall` | Manage Calendar Agenda.app |
| `uv run outlook-web-read` | Test the browser reader (prints times only) |

When you run commands from a terminal, the *terminal app* needs the permissions above, not Calendar Agenda.

## Updating and uninstalling
```bash
git pull && ./install.sh          # update; switch Accessibility on again if asked
./uninstall.sh                    # stop the app and remove the login item (keeps the app)
./uninstall.sh --remove-app       # also delete ~/Applications/Calendar Agenda.app
```
The project folder, `config.yaml` and the cached data in
`~/Library/Application Support/CalendarAgenda/` are left alone; delete them yourself if you want.

## Troubleshooting
| Problem | Fix |
|---|---|
| *no Accessibility permission for Calendar Agenda* | Switch it on in Privacy & Security › Accessibility. Already on? Remove it with **−** and add `~/Applications/Calendar Agenda.app` again with **+**. |
| *… is not running* / calendar not visible | Open the calendar in the browser as the front tab of a window that isn't minimised, or press **⟳ Refresh** with *open if missing* on. |
| Days marked *not read* | Show those days in Outlook on the web and press **⟳ Refresh**. |
| Apple calendar missing | Check it appears in Calendar.app and that Calendar Agenda has full Calendars access. |
| *missing or wrong token* | Reload the page. |
| Week view doesn't open | Is Calendar Agenda in the menu bar? Run `uv run calendar-agenda-app status`. |

- Log: `~/Library/Logs/calendar-agenda.log`
- Restart: `launchctl kickstart -k gui/$(id -u)/local.calendar-agenda.app`

## How it works
| File | Role |
|---|---|
| `calendar_agenda.py` | Config, calendar sources (EventKit/AppleScript, web cache, ICS), agenda and overlap detection, CLI |
| `outlook_web_reader.py` | Reads Outlook on the web from a browser tab through the Accessibility API; caches time blocks |
| `server.py` | Local dashboard server (127.0.0.1) with the JSON API and background refresh |
| `dashboard.html` | Week view, Refresh button and Calendars dialog |
| `help.html` | Built-in help page (`/help`) |
| `menubar.py` | Menu bar app (rumps); also hosts the dashboard server |
| `macapp.py` | Builds `Calendar Agenda.app` (native launcher, icon, Info.plist, ad-hoc signature) and its login agent |
| `install.sh`, `uninstall.sh` | Set up / remove everything |
| `config.example.yaml` | Example configuration |

The app is a tiny compiled launcher that starts the project's `.venv/bin/python menubar.py --with-server`.
Because the app is the "responsible process", macOS attributes the Calendars and Accessibility permissions to
Calendar Agenda rather than to Python.

## Privacy and security
- Stored: start/end times, busy/tentative status and the calendar label, in
  `~/Library/Application Support/CalendarAgenda/`. Not stored: titles, locations, attendees, notes.
- The dashboard listens only on `127.0.0.1`, checks the `Host` header (against DNS rebinding) and requires a
  secret token on every API call, so other websites open in your browser can't read or change it.
- Nothing leaves your Mac, except downloading the ICS links you configure.
- Reading a browser calendar needs Accessibility permission. Some organisations' device policies block this;
  everything else still works.

## Development
```bash
uv sync                                   # create .venv
uv run calendar-agenda --serve            # dashboard in the foreground
uv run calendar-agenda-menubar --with-server
uv add <package>                          # add a dependency (updates pyproject.toml and uv.lock)
```
`.python-version` pins the interpreter and `uv.lock` pins the dependencies. After changing code that the app
runs, restart the app (`launchctl kickstart -k gui/$(id -u)/local.calendar-agenda.app`). Rebuilding the
app (`uv run calendar-agenda-app install`) is only needed when `macapp.py` changes.

Issues and pull requests are welcome: https://github.com/francoisharmse/CalWeave/issues

## License
[MIT](LICENSE) © 2026 Francois Harmse. Free to use, copy, change and share.
