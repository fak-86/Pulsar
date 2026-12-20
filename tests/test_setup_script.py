"""Run the Windows entry point against an isolated checkout and command doubles."""

import shutil
import subprocess
import sys
from pathlib import Path

import pytest

pytestmark = pytest.mark.skipif(sys.platform != "win32", reason="Windows PowerShell installer")
SHELL = shutil.which("pwsh.exe") or "powershell.exe"
SCRIPT = Path(__file__).resolve().parents[1] / "scripts" / "start.ps1"

# The alias intercepts even the explicit venv path. No real app, browser or installer runs.
HARNESS = r"""
$ErrorActionPreference = 'Stop'
function Write-TestStep {
    Write-Output "STEP $args"
    $global:LASTEXITCODE = [int]("$args" -eq $env:FAIL_STEP)
}
function uv { Write-TestStep uv @args }
function npm.cmd { Write-TestStep npm @args }
function Invoke-TestPython { Write-TestStep python @args }
New-Alias -Name '.\.venv\Scripts\python.exe' -Value Invoke-TestPython
& .\scripts\start.ps1
""".strip()

SYNC = "uv sync --frozen --python 3.12"
TRANSLATE = "python -X utf8 -m pids install-translator"
CI = "npm --prefix web ci --no-audit --no-fund"
BUILD = "npm --prefix web run build"
SETUP = "python -X utf8 -m pids.startup setup"
SERVE = "python -X utf8 -m pids serve"
INSTALL_STEPS = [SYNC, TRANSLATE, CI, BUILD, SETUP]


@pytest.fixture
def start(tmp_path, monkeypatch):
    (tmp_path / "scripts").mkdir()
    shutil.copyfile(SCRIPT, tmp_path / "scripts" / SCRIPT.name)
    monkeypatch.delenv("PULSAR_DATA", raising=False)

    def run(options="", *, installed=False, fail=""):
        if installed:
            for file in (".venv/Scripts/python.exe", "web/dist/index.html"):
                target = tmp_path / file
                target.parent.mkdir(parents=True)
                target.touch()
        monkeypatch.setenv("FAIL_STEP", fail)
        result = subprocess.run(
            [SHELL, "-NoProfile", "-NonInteractive", "-Command", f"{HARNESS} {options}"],
            cwd=tmp_path,
            check=False,
            capture_output=True,
            timeout=30,
        )
        assert (result.returncode != 0) == bool(fail), result.stderr
        return [
            line[5:]
            for line in result.stdout.decode(errors="replace").splitlines()
            if line.startswith("STEP ")
        ]

    return run


@pytest.mark.parametrize("options", ["", "-Setup"])
def test_first_start_runs_setup_after_build(start, options):
    assert start(options) == INSTALL_STEPS


def test_update_passes_startup_options(start):
    assert start("-Setup -NoSchedule -SkipTranslator", installed=True) == [
        SYNC,
        CI,
        BUILD,
        SETUP + " --no-schedule",
    ]


def test_existing_install_stays_in_foreground(start):
    assert start("-NoSchedule", installed=True) == [SERVE + " --no-schedule"]


def test_custom_data_avoids_desktop_setup(start, tmp_path, monkeypatch):
    monkeypatch.setenv("PULSAR_DATA", str(tmp_path / "alternate"))
    assert start("-Setup") == [SYNC, TRANSLATE, CI, BUILD, SERVE]


@pytest.mark.parametrize("failure", [SYNC, CI, BUILD, SETUP])
def test_required_step_failure_aborts_setup(start, failure):
    assert start("-Setup", fail=failure) == INSTALL_STEPS[: INSTALL_STEPS.index(failure) + 1]
