# Contributing to CalWeave

Thanks for your interest in contributing to CalWeave! Whether you're fixing a bug, improving documentation, or proposing a new feature, contributions are very welcome.

## Development setup

CalWeave targets macOS (Python >= 3.11; `.python-version` pins `3.13.1`) and uses [uv](https://docs.astral.sh/uv/) for dependency management.

1. Prerequisites:
   - macOS 13 Ventura or later
   - [uv](https://docs.astral.sh/uv/) (`brew install uv`)
   - Ruby (preinstalled on macOS, used to validate `Formula/calweave.rb`)
2. Set up the virtual environment:
   ```bash
   uv sync
   ```
3. Useful local commands:
   ```bash
   uv run calendar-agenda --serve               # Run the dashboard server on 127.0.0.1:8765
   uv run calendar-agenda-menubar --with-server # Run the menu bar app + server
   uv run calendar-agenda --open                # Open the week view
   ```

## Contribution workflow (Fork → Branch → Commit → PR)

1. **Fork** the repository on GitHub (`https://github.com/francoisharmse/calweave`) and clone your fork locally:
   ```bash
   git clone https://github.com/<your-username>/calweave.git
   cd calweave
   git remote add upstream https://github.com/francoisharmse/calweave.git
   ```
2. **Branch** from an up-to-date `main` using a descriptive branch name (for example, `fix/ics-timezone` or `feat/week-navigation`):
   ```bash
   git checkout main
   git pull upstream main
   git checkout -b <branch-name>
   ```
3. **Commit** focused, logical changes with clear commit messages explaining *what* changed and *why*. Keep unrelated changes out of the same PR.
4. **Test** your changes locally (see [Running tests](#running-tests)) before pushing.
5. **Open a Pull Request** against `main` on `francoisharmse/calweave`, and complete the checklist in the PR template.

For larger features or architectural changes, please [open an issue](https://github.com/francoisharmse/calweave/issues) first to discuss the approach before investing time in a full implementation.

## Coding style and project conventions

- **Privacy and read-only guarantees:** CalWeave is strictly local and read-only. Never write back to any user calendar, send calendar data off-device, or store appointment titles, notes, locations, or attendees.
- **Python compatibility:** Target Python 3.11+ and include `from __future__ import annotations` in Python modules.
- **Typing and structure:** Use clear type hints, small single-purpose functions, and concise docstrings/comments explaining *why* non-obvious behavior exists.
- **macOS dependencies:** Keep macOS framework imports (`EventKit`, `ApplicationServices`, `AppKit`) lazy where appropriate so modules remain importable and testable in isolation.
- **Local configuration:** Do not commit personal `config.yaml` files or local logs; use [`config.example.yaml`](config.example.yaml) for generic examples.
- **Homebrew formula:** If you change dependencies, Python version, or entry points in `pyproject.toml`, check whether [`Formula/calweave.rb`](Formula/calweave.rb) also needs updating.

## Running tests

Run the full test suite locally with:

```bash
uv run pytest
```

If you modified [`Formula/calweave.rb`](Formula/calweave.rb), also verify its Ruby syntax:

```bash
ruby -c Formula/calweave.rb
```

Note: CI runs both `uv run pytest` and `ruby -c Formula/calweave.rb` on `macos-15` for every pull request targeting `main`. Tests use fake `rumps` and `webview` modules from [`tests/conftest.py`](tests/conftest.py) so they run without opening a macOS window or modifying your personal `~/Library/Application Support/CalendarAgenda` directory.

## Community standards

Please note that this project follows a [Code of Conduct](CODE_OF_CONDUCT.md). By participating, you are expected to uphold it. To report a security issue, please see [SECURITY.md](SECURITY.md) instead of opening a public issue.
