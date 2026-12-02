"""Packaging: the Homebrew formula in this repo (its own tap), bootstrap.sh and release.yml."""
from __future__ import annotations

import re
import shutil
import subprocess
from pathlib import Path

import pytest
import yaml

ROOT = Path(__file__).resolve().parent.parent
FORMULA = ROOT / "Formula" / "calweave.rb"
BOOTSTRAP = ROOT / "bootstrap.sh"
WORKFLOW = ROOT / ".github" / "workflows" / "release.yml"
FULL_NAME = "francoisharmse/calweave/calweave"
TAP_LINE = "brew tap francoisharmse/calweave https://github.com/francoisharmse/calweave"


@pytest.fixture(scope="module")
def formula() -> str:
    return FORMULA.read_text()


@pytest.mark.skipif(shutil.which("ruby") is None, reason="ruby not installed")
def test_formula_parses_with_ruby():
    r = subprocess.run(["ruby", "-c", str(FORMULA)], capture_output=True, text=True, timeout=60)
    assert r.returncode == 0, r.stderr
    assert "Syntax OK" in r.stdout


def test_formula_points_at_this_repo(formula):
    assert "homebrew-tap" not in formula
    assert re.search(r'^  url "https://github\.com/francoisharmse/calweave/archive/refs/tags/v[\d.]+\.tar\.gz"$',
                     formula, re.M)
    assert re.search(r'^  sha256 "[0-9a-f]{64}"$', formula, re.M)
    for root_url in re.findall(r'root_url "([^"]+)"', formula):
        assert root_url.startswith("https://github.com/francoisharmse/calweave/releases/download/v")


def test_formula_has_no_hardcoded_rebuild(formula):
    # the release workflow writes the whole bottle block with brew bottle --merge --write
    assert not re.search(r"^\s*rebuild\s+\d", formula, re.M)


def test_formula_keeps_python_pinned(formula):
    # python@3.13 is part of launch.conf (libpython path); another version means new TCC grants
    assert 'depends_on "python@3.13"' in formula
    assert 'site_packages("python3.13")' in formula


def test_formula_installs_web_assets(formula):
    for name in ("dashboard.html", "help.html", "config.example.yaml"):
        assert f'"{name}"' in formula
    assert 'Dir["assets/*"]' in formula


def test_formula_caveats_use_fully_qualified_name(formula):
    caveats = formula[formula.index("def caveats"):formula.index("test do")]
    assert "calweave-app install" in caveats
    assert f"brew uninstall {FULL_NAME}" in caveats
    assert re.search(r"brew (?:un)?install calweave\b", caveats) is None


def test_bootstrap_is_valid_bash():
    r = subprocess.run(["bash", "-n", str(BOOTSTRAP)], capture_output=True, text=True, timeout=30)
    assert r.returncode == 0, r.stderr


def test_bootstrap_installs_from_this_tap():
    src = BOOTSTRAP.read_text()
    assert src.startswith("#!/bin/bash")
    assert "set -euo pipefail" in src
    assert "main()" in src and src.rstrip().endswith('main "$@"')
    assert 'TAP="francoisharmse/calweave"' in src
    assert 'TAP_URL="https://github.com/francoisharmse/calweave"' in src
    assert '"$BREW" tap "$TAP" "$TAP_URL"' in src
    assert 'FORMULA="$TAP/calweave"' in src
    assert '"$BREW" install --formula "$FORMULA"' in src
    assert '"$APP_CMD" install' in src
    assert "sudo" not in src


def test_bootstrap_piped_survives_brew_reading_stdin(tmp_path):
    """Simulates `curl ... | bash` where `brew` attempts to drain stdin mid-script."""
    home = tmp_path / "boot_home"
    prefix = tmp_path / "prefix"
    bin_dir = prefix / "bin"
    bin_dir.mkdir(parents=True)
    home.mkdir()
    log = tmp_path / "calls.log"

    (bin_dir / "brew").write_text(f"""#!/bin/bash
echo "brew:$*" >> "{log}"
case "$1" in
  --prefix) echo "{prefix}" ;;
  tap) echo "francoisharmse/calweave" ;;
  list) exit 1 ;;
  install) cat ;;  # tries to steal unread bytes from stdin if not redirected
esac
""")
    (bin_dir / "calweave-app").write_text(f"""#!/bin/bash
echo "calweave-app:$*" >> "{log}"
mkdir -p "{home}/Applications/CalWeave.app"
""")
    (bin_dir / "launchctl").write_text(f"""#!/bin/bash
echo "launchctl:$*" >> "{log}"
exit 0
""")
    for name in ("brew", "calweave-app", "launchctl"):
        (bin_dir / name).chmod(0o755)

    env = {"PATH": f"{bin_dir}:/usr/bin:/bin", "HOME": str(home)}
    r = subprocess.run(["bash"], input=BOOTSTRAP.read_text(), text=True, capture_output=True, env=env, timeout=30)
    assert r.returncode == 0, r.stderr
    calls = log.read_text().splitlines()
    assert "brew:install --formula francoisharmse/calweave/calweave" in calls
    assert "calweave-app:install --open" in calls
    assert "CalWeave is in the menu bar." in r.stdout


def test_docs_use_the_new_install_line():
    one_liner = "curl -fsSL https://raw.githubusercontent.com/francoisharmse/calweave/main/bootstrap.sh | bash"
    for doc in ("README.md", "help.html"):
        text = (ROOT / doc).read_text()
        assert one_liner in text, doc
        assert TAP_LINE in text, doc
        assert f"brew install {FULL_NAME}" in text, doc
        assert "brew install francoisharmse/tap/calweave" not in text, doc
    assert TAP_LINE in BOOTSTRAP.read_text()


@pytest.fixture(scope="module")
def workflow() -> dict:
    return yaml.safe_load(WORKFLOW.read_text())


def test_workflow_uses_only_github_token(workflow):
    text = WORKFLOW.read_text()
    assert "TAP_DISPATCH_TOKEN" not in text
    assert "homebrew-tap" not in text
    assert set(re.findall(r"secrets\.(\w+)", text)) <= {"GITHUB_TOKEN"}


def test_workflow_triggers(workflow):
    on = workflow[True]  # YAML 1.1 reads the key "on" as True
    assert on["push"]["branches"] == ["main"]
    assert on["push"]["tags"] == ["v*"]
    assert on["pull_request"]["branches"] == ["main"]


def test_workflow_jobs(workflow):
    jobs = workflow["jobs"]
    test_steps = " ".join(s.get("run", "") for s in jobs["test"]["steps"])
    assert jobs["test"]["runs-on"] == "macos-15"
    assert "if" not in jobs["test"]
    for cmd in ("uv sync --frozen", "uv run pytest", "ruby -c Formula/calweave.rb"):
        assert cmd in test_steps
    for name in ("prepare", "bottle", "publish"):
        assert jobs[name]["if"] == "startsWith(github.ref, 'refs/tags/v')"
    assert jobs["prepare"]["needs"] == "test"
    assert jobs["bottle"]["needs"] == "prepare"
    assert set(jobs["publish"]["needs"]) == {"prepare", "bottle"}
    assert jobs["publish"]["permissions"] == {"contents": "write"}
    assert workflow["permissions"] == {"contents": "read"}


def test_workflow_release_steps(workflow):
    jobs = workflow["jobs"]
    runs = lambda job: "\n".join(s.get("run", "") for s in jobs[job]["steps"])  # noqa: E731
    assert "pyproject.toml" in runs("prepare")
    assert "brew bottle --json" in runs("bottle")
    assert "brew bottle --merge --write" in runs("publish")
    assert "gh release create" in runs("publish")
    assert "git push origin HEAD:main" in runs("publish")
    assert "for i in" in runs("publish")  # retry loop on push races


def test_pyproject_version_is_a_release_version():
    import tomllib
    version = tomllib.loads((ROOT / "pyproject.toml").read_text())["project"]["version"]
    assert re.fullmatch(r"\d+\.\d+\.\d+", version)
    tag = re.search(r"/tags/v([\d.]+)\.tar\.gz", FORMULA.read_text()).group(1)
    as_tuple = lambda v: tuple(int(x) for x in v.split("."))  # noqa: E731
    assert as_tuple(version) >= as_tuple(tag)
