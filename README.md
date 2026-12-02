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

The app itself is called **CalWeave**: a menu bar app plus a week view in your browser at
http://127.0.0.1:8765.

```
 macOS Calendar (Exchange, Google, iCloud, …) ─┐
 Outlook on the web in Edge / Chrome / Brave ──┼──▶  CalWeave  ──▶  week view + menu bar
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
- macOS 13 Ventura or later, Apple silicon (prebuilt bottle: macOS 15 or later, Apple silicon; other Macs
  build from source automatically).
- [Homebrew](https://brew.sh).
- For browser calendars: Microsoft Edge, Google Chrome or Brave.

## Install
One line in Terminal:
```bash
curl -fsSL https://raw.githubusercontent.com/francoisharmse/calweave/main/bootstrap.sh | bash
```

On first install, this installs CalWeave, creates **~/Applications/CalWeave.app**, starts it in the menu bar (and at login), verifies the login agent is running, and opens the week view automatically.

You can also run the same steps by hand:

```bash
brew tap francoisharmse/calweave https://github.com/francoisharmse/calweave
brew install francoisharmse/calweave/calweave
calweave-app install --open
```

- This repository is its own Homebrew tap. The tap needs the URL because the repository isn't named
  `homebrew-…`; always use the full name `francoisharmse/calweave/calweave` so brew trusts the formula.
- `brew install` downloads a prebuilt bottle (no compiler or Command Line Tools needed) with Python and
  all dependencies included. Bottles are built for Apple silicon on macOS 15 or later; on other Macs, or
  for a release whose bottle is not published yet, brew builds from source (needs the Command Line Tools).
- `calweave-app install` builds **~/Applications/CalWeave.app**, starts it, and registers it to start at
  every login (pass `--open` to open the week view once ready). Running it again is safe: an unchanged app
  is not rebuilt, so permissions are kept.

### Moving from francoisharmse/tap
*(This is a migration, not an uninstall — to remove CalWeave see [Updating and uninstalling](#updating-and-uninstalling).)*
Earlier versions came from the `francoisharmse/tap` tap. Switch once; the app does not need to be rebuilt
and keeps its permissions:

```bash
brew uninstall calweave
brew untap francoisharmse/tap                  # skip if you installed other formulas from it
curl -fsSL https://raw.githubusercontent.com/francoisharmse/calweave/main/bootstrap.sh | bash
```

The install line also does the first two steps for you when it finds the old tap.

To open the week view later, use **Open week view** in the menu bar or run:
```bash
calweave --open
```

If `CalWeave.app` is installed, `calweave --open` starts it if needed and opens its window (no foreground
terminal server). Prefer no menu bar app? `calweave --serve` runs only the dashboard server in the
foreground.

## First run: permissions
macOS asks once for each of these; grant them to **CalWeave**:

| Permission | Needed for | Where |
|---|---|---|
| Calendars (full access) | Apple Calendar calendars | System Settings › Privacy & Security › Calendars |
| Accessibility | Browser calendars (Outlook on the web) | System Settings › Privacy & Security › Accessibility |

On macOS 27.0–27.2 the Accessibility pane is called **Device Control and Data Access**. This command opens the
correct pane on either naming scheme:

```bash
open "x-apple.systempreferences:com.apple.preference.security?Privacy_Accessibility"
```

If CalWeave isn't in the Accessibility list, click **+** and add `~/Applications/CalWeave.app`.

The app is ad-hoc signed on your Mac, but its contents never change once installed — not even when you
upgrade CalWeave with brew — so macOS keeps recognising it and these permissions are granted exactly once.
If you ever build the app yourself from a source checkout and macOS stops recognising it, remove the stale entry
from the Accessibility list with **−** and grant it again.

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

The week view opens in its own window, separate from the menu bar:
- **Closing the window** ends the window process and frees its memory. The menu bar, the dashboard server
  and the background refresh keep running; **Open week view** opens a fresh window.
- **Quit** (or Cmd-Q, logging out, or `calweave-app uninstall`) also closes the window. The window closes
  by itself if the menu bar app stops for any other reason, so no orphaned window is left behind.
- **Calendars…** and **Help** jump to that page in the window if it is already open, or open it there.
- Only one window is open at a time; choosing **Open week view** again brings it to the front.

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
The commands are on your PATH after `brew install` (the old `calendar-agenda*` names still work as aliases):

| Command | What it does |
|---|---|
| `calweave --open` | Open the week view (starts `CalWeave.app` if installed, or the local server) |
| `calweave` | Refresh web/ics calendars, print today's agenda |
| `calweave --days 5 --date 2026-12-07` | Print several days from a date |
| `calweave --json` | JSON instead of text |
| `calweave --no-refresh` | Use cached web/ics data |
| `calweave --refresh --open-missing` | Only refresh; open web calendars that aren't open |
| `calweave --list-calendars` | Calendars macOS Calendar knows about (for `title`/`account`) |
| `calweave --serve` | Run the dashboard server in the foreground |
| `calweave-menubar` | Run the menu bar app from the terminal |
| `calweave-app install [--open] \| ensure [--open] \| build \| status \| uninstall` | Manage `CalWeave.app` (`ensure` leaves an up-to-date running app alone) |
| `outlook-web-read` | Test the browser reader (prints times only) |

When you run commands from a terminal, the *terminal app* needs the permissions above, not CalWeave.

## Updating and uninstalling
Run the install line again; it upgrades the package and restarts the app:

```bash
curl -fsSL https://raw.githubusercontent.com/francoisharmse/calweave/main/bootstrap.sh | bash
```

Or by hand:

```bash
brew upgrade francoisharmse/calweave/calweave  # the running menu bar app detects the upgrade and restarts automatically
```

(Or force an immediate restart with `launchctl kickstart -k gui/$(id -u)/local.calendar-agenda.app`.)

To uninstall, in this order (`brew uninstall` removes the `calweave-app` command itself, so the app
step must come first):

```bash
calweave-app uninstall --remove-app            # stop the app and its window, remove the login item and the .app
brew uninstall francoisharmse/calweave/calweave # remove the brew package
brew untap francoisharmse/calweave             # remove the tap
```

Already ran `brew uninstall` first? A self-contained uninstaller is kept with your data, so you can
still cleanly stop the app, remove the login item and delete the .app:

```bash
bash "$HOME/Library/Application Support/CalendarAgenda/uninstall-calweave.sh" --remove-app
```

Both steps leave your personal data alone. For a complete wipe also remove:

```bash
rm -rf ~/Library/Application\ Support/CalendarAgenda   # your config.yaml and cached calendar data
rm ~/Library/Logs/calendar-agenda.log                  # the log file
```

The CalWeave entries under System Settings › Privacy & Security (Calendars, Accessibility) become inert
once the app is gone; remove them there if you want.

## Troubleshooting
| Problem | Fix |
|---|---|
| *no Accessibility permission for CalWeave* | Switch it on in Privacy & Security › Accessibility (called **Device Control and Data Access** on macOS 27.0–27.2). Already on? Remove it with **−** and add `~/Applications/CalWeave.app` again with **+**. |
| *… is not running* / calendar not visible | Open the calendar in the browser as the front tab of a window that isn't minimised, or press **⟳ Refresh** with *open if missing* on. |
| Days marked *not read* | Show those days in Outlook on the web and press **⟳ Refresh**. |
| Apple calendar missing | Check it appears in Calendar.app and that CalWeave has full Calendars access. |
| *missing or wrong token* | Reload the page. |
| Week view doesn't open | Is CalWeave in the menu bar? Run `calweave-app status`. |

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
| `macapp.py` | Builds `CalWeave.app` (native launcher, icon, Info.plist, ad-hoc signature) and its login agent |
| `install.sh`, `uninstall.sh` | Set up / remove everything from a source checkout |
| `bootstrap.sh` | One-line install and update with Homebrew |
| `Formula/calweave.rb` | Homebrew formula (this repository is its own tap) |
| `config.example.yaml` | Example configuration |

The app is a small universal binary that embeds the Python interpreter in-process and runs `menubar.py
--with-server`. Because the app itself is the running process, macOS attributes the Calendars and
Accessibility permissions — and the menu bar ownership — to CalWeave rather than to Python.

## Privacy and security
- Stored: start/end times, busy/tentative status and the calendar label, in
  `~/Library/Application Support/CalendarAgenda/`. Not stored: titles, locations, attendees, notes.
- The dashboard listens only on `127.0.0.1`, checks the `Host` header (against DNS rebinding) and requires a
  secret token on every API call, so other websites open in your browser can't read or change it.
- Nothing leaves your Mac, except downloading the ICS links you configure.
- Reading a browser calendar needs Accessibility permission. Some organisations' device policies block this;
  everything else still works.
- To report a security vulnerability privately, see [SECURITY.md](SECURITY.md).

## Development
```bash
git clone https://github.com/francoisharmse/calweave.git
cd calweave
brew install uv
uv sync                                   # create .venv
uv run calendar-agenda --serve            # dashboard in the foreground
uv run calendar-agenda-menubar --with-server
uv add <package>                          # add a dependency (updates pyproject.toml and uv.lock)
```
`.python-version` pins the interpreter and `uv.lock` pins the dependencies. After changing code that the app
runs, restart the app (`launchctl kickstart -k gui/$(id -u)/local.calendar-agenda.app`). Rebuilding the
app (`uv run calendar-agenda-app install`) is only needed when `macapp.py` changes.

Tests: `uv run pytest`. Releases: bump `version` in `pyproject.toml`, then push a matching tag
(`git tag v0.0.14 && git push origin v0.0.14`). `.github/workflows/release.yml` runs the tests, builds the
bottle, creates the GitHub release with it and commits the updated `Formula/calweave.rb` to `main`.

Contributions are welcome! See the [Contributing Guide](CONTRIBUTING.md) for the fork/branch/PR workflow, coding conventions and testing instructions, and our [Code of Conduct](CODE_OF_CONDUCT.md). Open issues at https://github.com/francoisharmse/calweave/issues.

## License
[MIT](LICENSE) © 2026 Francois Harmse. Free to use, copy, change and share.
