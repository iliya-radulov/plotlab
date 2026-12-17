"""Phase 4c: opening sessions every way, adding files with or without the import
dialog, menus, toolbar, help (offscreen Qt)."""

import os

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import shutil  # noqa: E402
from pathlib import Path  # noqa: E402

import numpy as np  # noqa: E402
import pandas as pd  # noqa: E402
import pytest  # noqa: E402

pytest.importorskip("PySide6")

from matplotlib.colors import to_hex  # noqa: E402
from PySide6.QtCore import QMimeData, QPointF, Qt, QUrl  # noqa: E402
from PySide6.QtGui import QDropEvent, QKeySequence  # noqa: E402
from PySide6.QtWidgets import QApplication  # noqa: E402

from plotlab.gui import app as app_module  # noqa: E402
from plotlab.gui.controller import PlotController  # noqa: E402
from plotlab.gui.main_window import HELP_LINES, HELP_TITLE, MainWindow  # noqa: E402
from plotlab.gui.settings import AppSettings  # noqa: E402
from plotlab.loaders import PresetStore  # noqa: E402


@pytest.fixture(scope="module")
def qapp():
    return QApplication.instance() or QApplication([])


def make_window(tmp_path):
    w = MainWindow(
        PlotController(PresetStore(tmp_path / "presets.json")),
        AppSettings(tmp_path / "settings.ini"),
    )
    w.errors, w.notices, w.dialogs = [], [], []
    w.show_error = lambda title, text: w.errors.append((title, text))
    w.show_warning = lambda title, text: w.notices.append((title, text))
    w.ask_save_changes = lambda: "discard"
    w.dialog_answer = True

    def run(dlg):  # the import dialog: record it, press OK (or Cancel)
        w.dialogs.append((dlg.windowTitle(), dlg.ctl.path.name, dlg.detected_label.text()))
        return w.dialog_answer

    w.run_import_dialog = run
    return w


@pytest.fixture
def win(qapp, tmp_path):
    w = make_window(tmp_path)
    yield w
    w.close()


def scans(folder: Path, n: int) -> list[Path]:
    x = np.linspace(10, 80, 100)
    out = []
    for i in range(n):
        p = folder / f"scan{i + 1}.csv"
        pd.DataFrame({"2theta (deg)": x, "I (counts)": x * (i + 1)}).to_csv(p, index=False)
        out.append(p)
    return out


def drop(win, files) -> None:
    mime = QMimeData()
    mime.setUrls([QUrl.fromLocalFile(str(f)) for f in files])
    win.dropEvent(
        QDropEvent(
            QPointF(5, 5),
            Qt.DropAction.CopyAction,
            mime,
            Qt.MouseButton.LeftButton,
            Qt.KeyboardModifier.NoModifier,
        )
    )


@pytest.fixture
def session(qapp, tmp_path):
    """A saved session with two files; returns its path."""
    folder = tmp_path / "s"
    folder.mkdir()
    files = scans(folder, 2)
    w = make_window(tmp_path)
    try:
        assert w.open_path(files[0]) and w.add_path(files[1])
        w.ctl.update_spec(title="saved plot")
        assert w.save_session_as(folder / "two")
    finally:
        w.close()
    return folder / "two.plotlab.json"


def quiet_start(monkeypatch, tmp_path):
    """``app.start`` makes a real window: own presets, errors collected, no dialogs."""
    monkeypatch.setattr(
        "plotlab.gui.main_window.default_preset_store",
        lambda: PresetStore(tmp_path / "p.json"),
    )
    errors = []
    monkeypatch.setattr(MainWindow, "errors", errors, raising=False)
    monkeypatch.setattr(MainWindow, "show_error", lambda self, t, x: errors.append((t, x)))


def check_session_open(w, path):
    assert [d.label_text for d in w.ctl.datasets] == ["scan1.csv", "scan2.csv"]
    assert w.ctl.spec.title == "saved plot"
    assert w.session_path == path
    assert w.windowTitle() == "PlotLab: two.plotlab.json"
    assert w.errors == []


# ---------------------------------------------------------------- sessions every way


def test_open_data_file_with_a_session_opens_the_session(win, session):
    assert win.open_path(session)
    check_session_open(win, session)
    win.ctl.update_spec(title="changed")
    win.replot()
    assert win.windowTitle() == "PlotLab: two.plotlab.json*"


def test_dropping_a_session_opens_it(win, session):
    drop(win, [session])
    check_session_open(win, session)


def test_session_as_command_line_argument(qapp, session, monkeypatch, tmp_path):
    quiet_start(monkeypatch, tmp_path)
    _app, w = app_module.start(["plotlab", str(session)])
    try:
        check_session_open(w, session)
    finally:
        w.close()


def test_data_file_as_command_line_argument(qapp, tmp_path, monkeypatch):
    quiet_start(monkeypatch, tmp_path)
    (f,) = scans(tmp_path, 1)
    _app, w = app_module.start(["plotlab", str(f)])
    try:
        assert w.ctl.path == f and w.session_path is None
        assert w.windowTitle() == "PlotLab: scan1.csv"
    finally:
        w.close()


def test_dropping_data_files_works_as_before(win, tmp_path):
    a, b, c = scans(tmp_path, 3)
    drop(win, [a])
    assert win.ctl.path == a and win.dialogs == []
    drop(win, [b, c])  # opens the first (a new plot) and adds the rest, silently
    assert [d.label_text for d in win.ctl.datasets] == ["scan2.csv", "scan3.csv"]
    assert win.dialogs == []
    assert (
        win.statusBar()
        .currentMessage()
        .startswith("Added scan2.csv, scan3.csv (2 files in the plot).")
    )


def test_adding_a_session_is_refused(win, session, tmp_path):
    (a,) = scans(tmp_path, 1)
    assert win.open_path(a)
    assert not win.add_path(session)
    assert "Use Open session" in win.errors[-1][1]


# ---------------------------------------------------------------- adding files


def test_one_added_file_goes_through_the_import_dialog(win, tmp_path):
    a, b = scans(tmp_path, 2)
    assert win.open_path(a) and win.dialogs == []  # Open: as before, no dialog
    assert win.add_paths([b]) == [b]
    assert win.dialogs[0][:2] == ("Import settings: scan2.csv (add to the plot)", "scan2.csv")
    assert win.ctl.path == b and len(win.ctl.datasets) == 2
    assert win.statusBar().currentMessage() == "Added scan2.csv (2 files in the plot)."


def test_cancel_in_the_import_dialog_adds_nothing(win, tmp_path):
    a, b = scans(tmp_path, 2)
    assert win.open_path(a)
    win.dialog_answer = False
    assert win.add_paths([b]) == []
    assert len(win.ctl.datasets) == 1 and win.ctl.path == a
    assert win.statusBar().currentMessage() == "Not added: scan2.csv."


def test_remember_in_the_add_dialog_saves_a_preset(win, tmp_path, fx):
    (a,) = scans(tmp_path, 1)
    xy = tmp_path / "xrd_pattern.xy"
    shutil.copy(fx("xrd_pattern.xy"), xy)
    assert win.open_path(a)

    def ok(dlg):
        dlg.remember.setChecked(True)
        dlg.remember_pattern.setText("*.xy")
        return True

    win.run_import_dialog = ok
    assert win.add_paths([xy]) == [xy]
    assert [p.pattern for p in win.ctl.presets.presets()] == ["*.xy"]
    assert win.ctl.preset_name is not None


def test_several_files_are_added_silently(win, tmp_path, fx):
    files = scans(tmp_path, 3)
    assert win.open_path(files[0])
    xy = tmp_path / "xrd_pattern.xy"
    shutil.copy(fx("xrd_pattern.xy"), xy)
    added = win.add_paths([files[1], xy, files[2]])
    assert added == [files[1], xy, files[2]]
    assert win.dialogs == []
    assert win.statusBar().currentMessage() == (
        "Added scan2.csv, xrd_pattern.xy, scan3.csv (4 files in the plot)."
    )


def test_unknown_format_among_several_opens_the_dialog(win, tmp_path, fx):
    a, b = scans(tmp_path, 2)
    assert win.open_path(a)
    odd = tmp_path / "odd.txt"
    odd.write_text("instrument log\nno numbers here at all\njust text\n")
    win.dialog_answer = False  # Cancel: that file is left out, the others are added
    added = win.add_paths([odd, b])
    assert added == [b]
    assert len(win.dialogs) == 1
    title, name, detected = win.dialogs[0]
    assert name == "odd.txt" and "add to the plot" in title
    assert detected.startswith("Could not be read with the detected settings:")
    assert win.statusBar().currentMessage() == (
        "Added scan2.csv (2 files in the plot). Not added: odd.txt."
    )
    assert win.errors == []


def test_binary_file_among_several_is_an_error_not_a_dialog(win, tmp_path, fx):
    a, b = scans(tmp_path, 2)
    assert win.open_path(a)
    added = win.add_paths([fx("broken_binary.dat"), b])
    assert added == [b] and win.dialogs == []
    assert "binary" in win.errors[-1][1]


def test_import_settings_for_any_dataset(win, tmp_path):
    a, b = scans(tmp_path, 2)
    assert win.open_path(a) and win.add_path(b)
    panel = win.datasets_panel
    menu = panel.context_actions(0)
    assert [x.text() for x in menu.actions()] == ["Import settings…", "Remove"]
    menu.actions()[0].trigger()
    assert win.ctl.active_index == 0
    assert win.dialogs[-1][:2] == ("Import settings: scan1.csv", "scan1.csv")
    panel.list.setCurrentRow(1)
    panel.import_btn.click()
    assert win.dialogs[-1][1] == "scan2.csv"


def test_x_switch_note_is_shown(win, tmp_path, fx):
    (a,) = scans(tmp_path, 1)
    assert win.open_path(a)
    assert win.add_paths([fx("sps_log.csv"), fx("monthly_counts.csv")]) == [fx("sps_log.csv")]
    note = "X of sps_log.csv switched to 'AV Pyro top (°C)' to match the numbers"
    assert note in win.statusBar().currentMessage()
    assert "Not added: monthly_counts.csv." in win.statusBar().currentMessage()
    win.replot()
    assert note in win.messages.text()
    assert note in win.statusBar().currentMessage()  # also in the status line of the plot


# ---------------------------------------------------------------- menus, buttons, help


def test_toolbar_buttons_and_shortcuts(win):
    tb = [a.text() or "|" for a in win.main_toolbar.actions()]
    assert tb == [
        "Open data file…",
        "Add file to plot…",
        "|",
        "Open session…",
        "Save session",
        "|",
        "Export plot…",
        "Export data…",
        "|",
        "How to use PlotLab",
    ]
    for a in win.main_toolbar.actions():
        if a.text():
            assert a.toolTip()
            assert not a.icon().isNull()  # every button has an icon
    assert win.act_open.shortcut() == QKeySequence(QKeySequence.StandardKey.Open)
    assert win.act_save_session.shortcut() == QKeySequence(QKeySequence.StandardKey.Save)
    assert win.act_save_session_as.shortcut() == QKeySequence(QKeySequence.StandardKey.SaveAs)
    assert "(" in win.act_save_session.toolTip()  # the shortcut is in the tooltip


def test_file_box_session_buttons(win, tmp_path, monkeypatch):
    (a,) = scans(tmp_path, 1)
    assert win.open_path(a)
    texts = [x.text() for x in win.export_btn.menu().actions()]
    assert texts == ["Export plot…", "Export data…", "Export fit report…"]
    asked = []

    def save_as(path=None):
        asked.append(path)
        return win.write_session(tmp_path / "first.plotlab.json")

    monkeypatch.setattr(win, "save_session_as", save_as)
    win.save_session_btn.click()  # first time: asks for a name
    assert asked == [None] and win.session_path == tmp_path / "first.plotlab.json"
    win.ctl.update_spec(title="more")
    win.replot()
    assert win.windowTitle() == "PlotLab: first.plotlab.json*"
    win.save_session_btn.click()  # then: saves to the same file
    assert asked == [None]
    assert win.windowTitle() == "PlotLab: first.plotlab.json"


def test_help_window(win):
    dlg = win.show_help()
    assert dlg.windowTitle() == HELP_TITLE == "How to use PlotLab"
    assert 8 <= len(HELP_LINES) <= 10
    text = " ".join(HELP_LINES).lower()
    for word in ("open", "columns", "plot type", "formula", "fit", "datasets", "session", "export"):
        assert word in text
    menus = [a.text() for a in win.menuBar().actions()]
    assert menus == ["&File", "&Help"]


def test_fit_curve_in_the_window_has_the_dataset_colour(win, tmp_path):
    a, b = scans(tmp_path, 2)
    assert win.open_path(a) and win.add_path(b)
    win.ctl.formula.set_formula("y = k x")
    assert win.ctl.fit.run().ok
    win.replot()
    ax = win.figure.axes[0]
    fit = [ln for ln in ax.get_lines() if ln.get_linestyle() == "--"]
    assert len(fit) == 1
    assert to_hex(fit[0].get_color()) == win.ctl.color_of(win.ctl.active).lower()
