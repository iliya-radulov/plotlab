"""The start script and the console entry point (no window)."""

import os
import shutil
import subprocess
import tomllib
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
SCRIPT = ROOT / "plotlab.sh"


def test_start_script_is_executable_and_passes_arguments():
    assert SCRIPT.is_file() and os.access(SCRIPT, os.X_OK)
    text = SCRIPT.read_text()
    assert text.startswith("#!/usr/bin/env bash")
    assert ".venv/bin/activate" in text and 'python -m plotlab "$@"' in text


@pytest.mark.skipif(shutil.which("bash") is None, reason="no bash")
def test_start_script_syntax_and_missing_venv(tmp_path):
    assert subprocess.run(["bash", "-n", str(SCRIPT)]).returncode == 0
    copy = tmp_path / "plotlab.sh"  # a folder without .venv: a clear message
    shutil.copy(SCRIPT, copy)
    r = subprocess.run(["bash", str(copy)], capture_output=True, text=True)
    assert r.returncode == 1 and "no .venv" in r.stderr


def test_console_script_entry_point():
    meta = tomllib.loads((ROOT / "pyproject.toml").read_text())
    assert meta["project"]["scripts"] == {"plotlab": "plotlab.gui.app:main"}
