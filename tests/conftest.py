import os
from pathlib import Path

import pytest

FIXTURES = Path(__file__).parent / "fixtures"


@pytest.fixture(scope="session", autouse=True)
def _temporary_settings(tmp_path_factory):
    """The real PlotLab settings (QSettings) are never touched by the tests."""
    path = tmp_path_factory.mktemp("settings") / "plotlab-test-settings.ini"
    old = os.environ.get("PLOTLAB_SETTINGS_FILE")
    os.environ["PLOTLAB_SETTINGS_FILE"] = str(path)
    yield path
    if old is None:
        os.environ.pop("PLOTLAB_SETTINGS_FILE", None)
    else:
        os.environ["PLOTLAB_SETTINGS_FILE"] = old


@pytest.fixture
def fx():
    return lambda name: FIXTURES / name
