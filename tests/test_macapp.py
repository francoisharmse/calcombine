"""macapp.py: bundle layout, cdhash stability inputs, login agent and uninstall.

Nothing real runs: subprocess.run (codesign, lsregister, launchctl, tccutil, ps), the icon
drawing and os.kill are replaced, and every path points into tmp_path.
"""
from __future__ import annotations

import os
import plistlib
import pwd
import shutil
import signal
import subprocess
import sys
import sysconfig
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

import macapp  # noqa: E402

PYVER = "3.13"


class FakeRun:
    """Stands in for subprocess.run and records every command."""

    def __init__(self):
        self.calls: list[list[str]] = []
        self.loaded_labels: set[str] = set()  # what launchctl print finds
        self.cdhash = "aaaa"         # what codesign -dvvv reports
        self.ps_command = ""         # what ps -o command= prints

    def __call__(self, cmd, *args, **kwargs):
        cmd = [str(c) for c in cmd]
        self.calls.append(cmd)
        rc, out, err = 0, "", ""
        name = Path(cmd[0]).name
        if name == "launchctl" and cmd[1] == "print":
            rc = 0 if cmd[2].rsplit("/", 1)[-1] in self.loaded_labels else 113
        elif name == "launchctl" and cmd[1] == "bootstrap":
            self.loaded_labels.add(plistlib.loads(Path(cmd[3]).read_bytes())["Label"])
        elif name == "launchctl" and cmd[1] == "bootout":
            label = cmd[2].rsplit("/", 1)[-1]
            rc = 0 if label in self.loaded_labels else 3
            self.loaded_labels.discard(label)
        elif name == "codesign" and "-dvvv" in cmd:
            err = f"Executable=x\nCDHash={self.cdhash}\n"
        elif name == "ps":
            rc = 0 if self.ps_command else 1
            out = self.ps_command
        return subprocess.CompletedProcess(cmd, rc, out, err)

    def names(self):
        return [" ".join([Path(c[0]).name] + c[1:2]) for c in self.calls]


# the real home, read before any fixture can repoint HOME
REAL_HOME = Path(pwd.getpwuid(os.getuid()).pw_dir).resolve()
REAL_PLACES = [REAL_HOME / "Applications", REAL_HOME / "Library"]


def _is_real(path) -> bool:
    try:
        p = Path(path).resolve()
    except (TypeError, ValueError):
        return False
    return any(p == place or p.is_relative_to(place) for place in REAL_PLACES)


@pytest.fixture(autouse=True)
def _never_touch_the_real_app(tmp_path, monkeypatch):
    """Runs before every test (and before any build): every HOME-derived location macapp
    uses points into tmp_path, subprocess.run is a recorder, and anything that would copy,
    move, delete or run a command on the user's real ~/Applications or ~/Library fails."""
    import calendar_agenda as ca
    home = tmp_path / "guard-home"
    monkeypatch.setenv("HOME", str(home))
    monkeypatch.setattr(macapp, "APP_PATH", home / "Applications" / "CalWeave.app")
    monkeypatch.setattr(macapp, "AGENT_PLIST", home / "Library" / "LaunchAgents" / f"{macapp.AGENT_LABEL}.plist")
    monkeypatch.setattr(macapp, "LOG", home / "Library" / "Logs" / "calendar-agenda.log")
    monkeypatch.setattr(ca, "DATA_DIR", home / "Library" / "Application Support" / "CalendarAgenda")

    fake = FakeRun()
    monkeypatch.setattr(subprocess, "run", fake)

    def guard(fn):
        def wrapped(*args, **kw):
            for a in args:
                assert not _is_real(a), f"test tried {fn.__name__} on real path {a}"
            return fn(*args, **kw)
        return wrapped

    for name in ("rmtree", "move", "copy"):
        monkeypatch.setattr(macapp.shutil, name, guard(getattr(shutil, name)))
    yield fake
    for value in (macapp.APP_PATH, macapp.AGENT_PLIST, macapp.LOG, ca.DATA_DIR):
        assert not _is_real(value), f"real path in use: {value}"
    for cmd in fake.calls:
        for arg in cmd:
            assert not _is_real(arg), f"command touched a real path: {cmd}"


@pytest.fixture
def run(_never_touch_the_real_app):
    return _never_touch_the_real_app


def test_guard_is_active():
    import calendar_agenda as ca
    assert subprocess.run.__class__ is FakeRun
    for value in (macapp.APP_PATH, macapp.AGENT_PLIST, macapp.LOG, ca.DATA_DIR):
        assert not _is_real(value)
    with pytest.raises(AssertionError):
        macapp.shutil.rmtree(REAL_HOME / "Applications" / "CalWeave.app")


@pytest.fixture
def brew_layout(tmp_path, monkeypatch, run):
    """A fake Homebrew prefix: calweave and python@3.13 kegs under Cellar plus opt links."""
    prefix = tmp_path / "opt" / "homebrew"
    keg = prefix / "Cellar" / "calweave" / "0.0.14"
    site = keg / "libexec" / "lib" / f"python{PYVER}" / "site-packages"
    (site / "assets").mkdir(parents=True)
    shutil.copy(ROOT / "assets" / "launcher", site / "assets" / "launcher")
    (site / "menubar.py").write_text("# fake\n")
    py_keg = prefix / "Cellar" / "python@3.13" / "3.13.1"
    base = py_keg / "Frameworks" / "Python.framework" / "Versions" / PYVER
    (base / "lib").mkdir(parents=True)
    (base / "bin").mkdir()
    (prefix / "opt").mkdir()
    (prefix / "opt" / "calweave").symlink_to(keg)
    (prefix / "opt" / "python@3.13").symlink_to(py_keg)

    config_vars = {"LIBDIR": str(base / "lib")}
    monkeypatch.setattr(macapp, "PROJECT_DIR", site)
    monkeypatch.setattr(sysconfig, "get_config_var", lambda k: config_vars.get(k))
    monkeypatch.setattr(sysconfig, "get_python_version", lambda: PYVER)
    monkeypatch.setattr(sysconfig, "get_path", lambda k, *a, **kw: str(site))
    monkeypatch.setattr(sys, "base_prefix", str(base))
    monkeypatch.setattr(sys, "executable", str(base / "bin" / f"python{PYVER}"))

    icons = iter(b"icon-%d" % i for i in range(100))  # a different icon on every call
    monkeypatch.setattr(macapp, "make_icon", lambda dest: Path(dest).write_bytes(next(icons)))

    app = tmp_path / "Applications" / "CalWeave.app"
    monkeypatch.setattr(macapp, "APP_PATH", app)
    monkeypatch.setattr(macapp, "AGENT_PLIST", tmp_path / "LaunchAgents" / f"{macapp.AGENT_LABEL}.plist")
    return {"prefix": prefix, "site": site, "app": app, "tmp": tmp_path}


# ---------------------------------------------------------------- _stable_path
def test_stable_path_rewrites_cellar_to_opt(tmp_path):
    (tmp_path / "opt" / "calweave").mkdir(parents=True)
    p = tmp_path / "Cellar" / "calweave" / "0.0.14" / "libexec" / "menubar.py"
    assert macapp._stable_path(p) == tmp_path / "opt" / "calweave" / "libexec" / "menubar.py"


def test_stable_path_keeps_keg_name_with_at_sign(tmp_path):
    (tmp_path / "opt" / "python@3.13").mkdir(parents=True)
    p = tmp_path / "Cellar" / "python@3.13" / "3.13.1" / "bin" / "python3.13"
    assert macapp._stable_path(p) == tmp_path / "opt" / "python@3.13" / "bin" / "python3.13"


def test_stable_path_leaves_other_paths_alone(tmp_path):
    p = tmp_path / "src" / "calweave" / "menubar.py"
    assert macapp._stable_path(p) == p


def test_stable_path_needs_an_opt_link(tmp_path):
    p = tmp_path / "Cellar" / "calweave" / "0.0.14" / "menubar.py"
    assert macapp._stable_path(p) == p


def test_stable_path_ignores_too_short_cellar_paths(tmp_path):
    p = tmp_path / "Cellar" / "calweave"
    assert macapp._stable_path(p) == p


# ---------------------------------------------------------------- bundle
def _launch_conf(app: Path) -> list[str]:
    return (app / "Contents" / "Resources" / "launch.conf").read_text().splitlines()


def _info(app: Path) -> dict:
    return plistlib.loads((app / "Contents" / "Info.plist").read_bytes())


def test_launch_conf_has_no_versioned_cellar_path(brew_layout):
    app = macapp.build()
    lines = _launch_conf(app)
    opt = brew_layout["prefix"] / "opt"
    assert len(lines) == 7
    for line in lines:
        assert "/Cellar/" not in line
        assert "0.0.14" not in line and "3.13.1" not in line
    libpython, menubar, config, project, purelib, base, exe = lines
    assert libpython == str(opt / "python@3.13" / "Frameworks" / "Python.framework" / "Versions" / PYVER
                            / "lib" / f"libpython{PYVER}.dylib")
    site = opt / "calweave" / "libexec" / "lib" / f"python{PYVER}" / "site-packages"
    assert menubar == str(site / "menubar.py")
    assert project == purelib == str(site)
    assert base == str(opt / "python@3.13" / "Frameworks" / "Python.framework" / "Versions" / PYVER)
    assert exe == base + f"/bin/python{PYVER}"
    import calendar_agenda as ca
    assert config == str(ca.DEFAULT_CONFIG)


def test_bundle_contents(brew_layout, run):
    app = macapp.build()
    exe = app / "Contents" / "MacOS" / macapp.EXECUTABLE
    assert exe.read_bytes() == (ROOT / "assets" / "launcher").read_bytes()
    assert exe.stat().st_mode & 0o111
    assert (app / "Contents" / "Resources" / "AppIcon.icns").exists()
    codesign = [c for c in run.calls if Path(c[0]).name == "codesign"]
    assert codesign == [["codesign", "--force", "--sign", "-", "--timestamp=none", codesign[0][-1]]]


def test_info_plist_has_constant_version(brew_layout):
    info = _info(macapp.build())
    assert info["CFBundleVersion"] == macapp.BUNDLE_VERSION == "0.0.0"
    assert info["CFBundleShortVersionString"] == macapp.BUNDLE_SHORT_VERSION == "0.0.0"
    assert info["CFBundleIdentifier"] == macapp.BUNDLE_ID
    assert info["CFBundleExecutable"] == macapp.EXECUTABLE
    assert info["LSUIElement"] is True
    assert info["NSCalendarsFullAccessUsageDescription"]
    assert info["NSCalendarsUsageDescription"]


def test_info_plist_ignores_pyproject_version(brew_layout):
    app = brew_layout["app"]
    macapp.build()
    before = (app / "Contents" / "Info.plist").read_bytes()
    (brew_layout["site"] / "pyproject.toml").write_text('[project]\nname = "x"\nversion = "9.9.9"\n')
    shutil.rmtree(app)
    macapp.build()
    assert (app / "Contents" / "Info.plist").read_bytes() == before
    assert b"9.9.9" not in before


def test_install_app_is_idempotent(brew_layout, run):
    app, changed = macapp.install_app()
    assert changed
    files = {p: p.read_bytes() for p in app.rglob("*") if p.is_file()}
    app2, changed2 = macapp.install_app()
    assert app2 == app and not changed2
    assert {p: p.read_bytes() for p in app.rglob("*") if p.is_file()} == files  # icon reused, nothing rewritten
    lsregister = [c for c in run.calls if Path(c[0]).name == "lsregister"]
    assert len(lsregister) == 1


def test_install_app_replaces_a_changed_bundle(brew_layout):
    app, _ = macapp.install_app()
    (app / "Contents" / "Resources" / "launch.conf").write_text("stale\n")
    _, changed = macapp.install_app()
    assert changed
    assert _launch_conf(app)[0].endswith(f"libpython{PYVER}.dylib")


def test_install_app_removes_pre_rename_bundle(brew_layout):
    old = brew_layout["app"].parent / "Calendar Agenda.app"
    old.mkdir(parents=True)
    macapp.install_app()
    assert not old.exists()


# ---------------------------------------------------------------- login agent
def test_agent_plist_content(brew_layout, run):
    app = brew_layout["app"]
    macapp.install_agent(app, start=False)
    data = plistlib.loads(macapp.AGENT_PLIST.read_bytes())
    assert data == {
        "Label": macapp.AGENT_LABEL,
        "ProgramArguments": [str(app / "Contents" / "MacOS" / macapp.EXECUTABLE)],
        "AssociatedBundleIdentifiers": [macapp.BUNDLE_ID],
        "RunAtLoad": True,
        "KeepAlive": {"SuccessfulExit": False},
        "ThrottleInterval": 30,
        "ProcessType": "Interactive",
        "LimitLoadToSessionType": "Aqua",
    }
    assert run.calls == []  # start=False must not stop the running instance


def test_install_agent_with_start_reloads(brew_layout, run):
    macapp.install_agent(brew_layout["app"])
    assert run.names() == ["launchctl bootout", "launchctl bootstrap"]


def test_ensure_agent_loads_then_leaves_alone(brew_layout, run):
    app = brew_layout["app"]
    assert macapp.ensure_agent(app) == "loaded"
    run.calls.clear()
    mtime = macapp.AGENT_PLIST.stat().st_mtime_ns
    assert macapp.ensure_agent(app) == "unchanged"
    assert run.names() == ["launchctl print"]
    assert macapp.AGENT_PLIST.stat().st_mtime_ns == mtime


def test_ensure_agent_restart_uses_kickstart(brew_layout, run):
    app = brew_layout["app"]
    macapp.ensure_agent(app)
    run.calls.clear()
    assert macapp.ensure_agent(app, restart=True) == "restarted"
    assert run.calls[-1][:3] == ["launchctl", "kickstart", "-k"]


def test_ensure_agent_reloads_when_app_changed(brew_layout, run):
    app = brew_layout["app"]
    macapp.ensure_agent(app)
    run.calls.clear()
    assert macapp.ensure_agent(app, app_changed=True) == "loaded"
    assert run.names() == ["launchctl print", "launchctl bootout", "launchctl bootstrap"]


# ---------------------------------------------------------------- main
def _main(monkeypatch, *argv):
    monkeypatch.setattr(sys, "argv", ["calweave-app", *argv])
    assert macapp.main() == 0


def test_install_twice_keeps_identity(brew_layout, run, monkeypatch):
    _main(monkeypatch, "install")
    _main(monkeypatch, "install")
    assert not [c for c in run.calls if Path(c[0]).name == "tccutil"]
    assert run.calls[-1][:3] == ["launchctl", "kickstart", "-k"]


def test_ensure_after_install_does_nothing(brew_layout, run, monkeypatch, capsys):
    _main(monkeypatch, "install")
    run.calls.clear()
    _main(monkeypatch, "ensure")
    assert "already running" in capsys.readouterr().out
    assert not [c for c in run.calls if Path(c[0]).name in ("tccutil", "lsregister")]
    assert not [c for c in run.calls if c[:2] in (["launchctl", "bootstrap"], ["launchctl", "kickstart"])]


def test_install_resets_accessibility_only_when_cdhash_changes(brew_layout, run, monkeypatch):
    _main(monkeypatch, "install")
    (brew_layout["app"] / "Contents" / "Resources" / "launch.conf").write_text("old\n")
    seen = iter(["old-hash", "new-hash"])
    real = run.__call__

    def with_hashes(cmd, *a, **kw):
        r = real(cmd, *a, **kw)
        if Path(str(cmd[0])).name == "codesign" and "-dvvv" in cmd:
            r.stderr = f"CDHash={next(seen)}\n"
        return r

    monkeypatch.setattr(subprocess, "run", with_hashes)
    _main(monkeypatch, "install")
    assert ["tccutil", "reset", "Accessibility", macapp.BUNDLE_ID] in run.calls


def test_uninstall_stops_webview_and_agent(brew_layout, run, monkeypatch, tmp_path):
    pidfile = tmp_path / "webview.pid"
    pidfile.write_text("4242")
    monkeypatch.setattr(macapp, "_webview_pidfile", lambda: pidfile)
    killed = []
    monkeypatch.setattr(macapp.os, "kill", lambda pid, sig: killed.append((pid, sig)))
    run.ps_command = "/opt/homebrew/opt/python@3.13/bin/python3.13 webview_window.py http://127.0.0.1:8765/"
    macapp.install_agent(brew_layout["app"], start=False)
    _main(monkeypatch, "uninstall", "--remove-app")
    assert killed == [(4242, signal.SIGTERM)]
    assert not pidfile.exists()
    assert not macapp.AGENT_PLIST.exists()
    assert ["launchctl", "bootout", f"gui/{macapp._uid()}/{macapp.AGENT_LABEL}"] in run.calls


# ---------------------------------------------------------------- stop_webview
def test_stop_webview_ignores_reused_pid(run, monkeypatch, tmp_path):
    pidfile = tmp_path / "webview.pid"
    pidfile.write_text("4242\n")
    killed = []
    monkeypatch.setattr(macapp.os, "kill", lambda pid, sig: killed.append(pid))
    run.ps_command = "/usr/bin/some-other-process"
    assert macapp.stop_webview(pidfile) is False
    assert killed == []
    assert not pidfile.exists()


def test_stop_webview_without_pidfile(run, tmp_path):
    assert macapp.stop_webview(tmp_path / "missing.pid") is False
    assert run.calls == []


def test_stop_webview_tolerates_exited_process(run, monkeypatch, tmp_path):
    pidfile = tmp_path / "webview.pid"
    pidfile.write_text("4242")
    run.ps_command = "python webview_window.py"

    def gone(pid, sig):
        raise ProcessLookupError

    monkeypatch.setattr(macapp.os, "kill", gone)
    assert macapp.stop_webview(pidfile) is False


def test_default_webview_pidfile_is_in_data_dir():
    import calendar_agenda as ca
    assert macapp._webview_pidfile() == ca.DATA_DIR / "webview.pid"


def test_install_open_writes_open_on_start_marker(brew_layout, run, monkeypatch):
    """A fresh (re)start can't be opened with `open` (LaunchServices error -600 for an app that
    is not registered yet), so install leaves a marker and the app opens its own window."""
    import calendar_agenda as ca
    monkeypatch.setattr(ca, "load_config", lambda *a, **kw: ca.config_from_dict({}))
    monkeypatch.setattr(ca, "wait_for_server", lambda cfg, timeout=5.0: True)
    _main(monkeypatch, "install", "--open")
    assert (ca.DATA_DIR / "open-on-start").exists()
    assert ["open", str(brew_layout["app"])] not in run.calls


def test_install_writes_fallback_uninstaller(brew_layout, run, monkeypatch):
    """The self-contained uninstaller sits with the user's data: it survives brew uninstall,
    which removes the calweave-app command itself."""
    import calendar_agenda as ca
    _main(monkeypatch, "install")
    script = ca.DATA_DIR / "uninstall-calweave.sh"
    assert script.exists()
    text = script.read_text()
    assert "launchctl bootout" in text and "CalWeave.app" in text
    assert script.stat().st_mode & 0o111
