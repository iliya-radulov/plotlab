"""Sessions, export and settings in the real window (offscreen Qt)."""

import os

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import json  # noqa: E402
import shutil  # noqa: E402
from pathlib import Path  # noqa: E402

import pytest  # noqa: E402

pytest.importorskip("PySide6")

from PIL import Image  # noqa: E402
from PySide6.QtWidgets import QApplication  # noqa: E402

from plotlab import export as ex  # noqa: E402
from plotlab.gui.controller import PlotController  # noqa: E402
from plotlab.gui.export_dialogs import CsvExportDialog, FigureExportDialog  # noqa: E402
from plotlab.gui.main_window import MainWindow  # noqa: E402
from plotlab.gui.settings import ENV_FILE, AppSettings  # noqa: E402
from plotlab.loaders import PresetStore  # noqa: E402


@pytest.fixture(scope="module")
def qapp():
    return QApplication.instance() or QApplication([])


def make_window(tmp_path, settings=None):
    w = MainWindow(
        PlotController(PresetStore(tmp_path / "presets.json")),
        settings or AppSettings(tmp_path / "settings.ini"),
    )
    w.errors, w.notices, w.asked = [], [], []
    w.show_error = lambda title, text: w.errors.append((title, text))
    w.show_warning = lambda title, text: w.notices.append((title, text))

    def ask():
        w.asked.append(True)
        return w.answer

    w.answer = "discard"
    w.ask_save_changes = ask
    return w


@pytest.fixture
def win(qapp, tmp_path):
    w = make_window(tmp_path)
    yield w
    w.answer = "discard"
    w.close()


@pytest.fixture
def data(tmp_path, fx):
    p = tmp_path / "xrd_pattern.xy"
    shutil.copy(fx("xrd_pattern.xy"), p)
    return p


def test_tests_use_a_temporary_settings_file(qapp, tmp_path):
    assert os.environ[ENV_FILE]  # set by conftest for every test
    s = AppSettings()
    assert Path(s.location) == Path(os.environ[ENV_FILE])
    assert "PlotLab.plist" not in s.location and ".config" not in s.location


def test_save_and_open_session_in_the_window(win, data, tmp_path, qapp):
    assert win.open_path(data)
    assert win.windowTitle() == "PlotLab: xrd_pattern.xy"  # just opened: nothing to save
    win.formula_panel.input.setText(r"y = A \sin(\omega x)")
    win.formula_panel.parse_now()
    win.ctl.formula.set_param("A", 3.5)
    win.title_edit.setText("My XRD")
    win.replot()
    assert win.windowTitle().endswith("*") and win.is_modified()
    assert win.save_session_as(tmp_path / "xrd")
    assert win.session_path.name == "xrd.plotlab.json"
    assert win.windowTitle() == "PlotLab: xrd.plotlab.json"
    assert not win.is_modified()

    other = make_window(tmp_path)
    try:
        assert other.open_session(win.session_path)
        assert other.windowTitle() == "PlotLab: xrd.plotlab.json"
        assert other.formula_panel.input.text() == r"y = A \sin(\omega x)"
        assert other.ctl.formula.params["A"].value == 3.5
        assert other.formula_panel._param_rows["A"][0].text() == "3.5"
        assert other.title_edit.text() == "My XRD"
        assert other.errors == [] and other.notices == []
        assert not other.is_modified()
        assert other.settings.folder("session") == str(tmp_path.resolve())
    finally:
        other.close()


def test_close_asks_only_with_unsaved_changes(win, data, tmp_path):
    assert win.open_path(data)
    assert win.maybe_save() and win.asked == []
    win.title_edit.setText("changed")
    win.answer = "cancel"
    assert not win.maybe_save() and win.asked == [True]
    win.answer = "save"
    win.session_path = tmp_path / "auto.plotlab.json"
    assert win.maybe_save()  # saved, then closes
    assert (tmp_path / "auto.plotlab.json").exists() and not win.is_modified()


def test_missing_data_file_lets_the_user_choose(win, data, tmp_path):
    assert win.open_path(data)
    assert win.save_session_as(tmp_path / "s")
    moved = tmp_path / "moved.xy"
    data.rename(moved)
    other = make_window(tmp_path)
    asked = []
    other.ask_for_missing_data = lambda message, name: asked.append((message, name)) or moved
    try:
        assert other.open_session(tmp_path / "s.plotlab.json")
        assert "was not found" in asked[0][0] and asked[0][1] == "xrd_pattern.xy"
        assert other.ctl.path == moved
        # cancelled choice: nothing opened, no crash
        third = make_window(tmp_path)
        third.ask_for_missing_data = lambda message, name: None
        moved.rename(tmp_path / "gone.xy")
        assert not third.open_session(tmp_path / "s.plotlab.json")
        assert third.ctl.loaded is None and third.errors == []
        third.close()
    finally:
        other.close()


def test_changed_file_warns(win, tmp_path):
    p = tmp_path / "m.csv"
    p.write_text("a,b,c\n1,2,3\n2,3,4\n3,4,5\n")
    assert win.open_path(p)
    win.ctl.update_spec(x="a", ys=["b", "c"])
    assert win.save_session_as(tmp_path / "m")
    p.write_text("a,b\n1,2\n2,3\n3,4\n")
    other = make_window(tmp_path)
    try:
        assert other.open_session(tmp_path / "m.plotlab.json")
        assert other.notices and "c" in other.notices[0][1]
        assert other.ctl.spec.ys == ("b",)
    finally:
        other.close()


def test_bad_and_newer_session_files_give_errors(win, tmp_path):
    bad = tmp_path / "bad.plotlab.json"
    bad.write_text("{ not json")
    assert not win.open_session(bad)
    newer = tmp_path / "new.plotlab.json"
    newer.write_text(json.dumps({"app": "PlotLab", "version": 9}))
    assert not win.open_session(newer)
    assert "broken JSON" in win.errors[0][1] and "newer PlotLab" in win.errors[1][1]


def test_export_from_the_window(win, data, tmp_path):
    assert win.open_path(data)
    win.figure.axes[0].set_xlim(5.1, 5.3)  # zoomed in the window
    assert win.export_plot(tmp_path / "p.png", ex.FigureOptions(10, 5, "cm", 200))
    with Image.open(tmp_path / "p.png") as im:
        assert im.size == ex.FigureOptions(10, 5, "cm", 200).pixels() == (787, 394)
    assert win.export_plot(tmp_path / "p.pdf") and (tmp_path / "p.pdf").stat().st_size > 0
    assert win.export_data(tmp_path / "d.csv") and (tmp_path / "d.csv").exists()
    assert not win.export_fit(tmp_path / "f.txt")  # no fit yet: a message, no crash
    assert "press Fit first" in win.errors[-1][1]
    assert win.settings.folder("export") == str(tmp_path.resolve())


def test_export_dialogs_and_remembered_values(win, qapp):
    dlg = FigureExportDialog(ex.FigureOptions(), "pdf")
    assert dlg.fmt() == "pdf" and dlg.options() == ex.FigureOptions()
    dlg.format.setCurrentIndex(dlg.format.findData("png"))
    assert dlg.pixels.text() == "1890 x 1181 pixels"
    dlg.unit.setCurrentIndex(dlg.unit.findData("in"))  # size kept, shown in inches
    assert dlg.options().width == pytest.approx(16 / 2.54, abs=0.01)
    win.settings.set_json("export/figure", {**dlg.options().to_dict(), "format": "png"})
    options, fmt = win.figure_options()
    assert fmt == "png" and options.unit == "in"
    csv = CsvExportDialog(ex.CsvOptions())
    csv.decimal.setCurrentIndex(csv.decimal.findData(","))
    assert "must differ" in csv.problem.text()  # comma + comma
    csv.delimiter.setCurrentIndex(csv.delimiter.findData(";"))
    assert csv.problem.text() == "" and csv.options() == ex.CsvOptions(";", ",", True, False)
    win.settings.set_json("export/csv", csv.options().to_dict())
    assert win.csv_options() == ex.CsvOptions(";", ",", True)


def test_layout_is_remembered_and_reset(qapp, tmp_path):
    settings = AppSettings(tmp_path / "layout.ini")
    w = make_window(tmp_path, settings)
    w.resize(1300, 850)
    w.main_splitter.setSizes([600, 700])
    wanted = w.main_splitter.sizes()[0]
    w.close()
    assert settings.get_bytes("window/geometry") is not None
    w2 = make_window(tmp_path, AppSettings(tmp_path / "layout.ini"))
    assert w2.main_splitter.sizes()[0] == wanted != 440
    w2.settings.set_folder("data", tmp_path)
    w2.reset_settings()
    assert w2.settings.get_bytes("window/geometry") is None
    assert w2.settings.folder("data") == str(Path.home())
    w2.close()


def test_menu_entries_exist(win):
    entries = [a.text() or "|" for a in win.menuBar().actions()[0].menu().actions()]
    assert entries == [
        "Open data file…",
        "Add file to plot…",
        "|",
        "Open session…",
        "Save session",
        "Save session as…",
        "|",
        "Export plot…",
        "Export data…",
        "Export fit report…",
        "|",
        "Reset settings…",
        "Quit",
    ]


def test_damaged_session_ends_in_the_error_dialog(win, data, tmp_path, monkeypatch):
    assert win.open_path(data)
    assert win.save_session_as(tmp_path / "ok")
    state = json.loads((tmp_path / "ok.plotlab.json").read_text())
    state["datasets"][0]["formula"]["parameters"] = [
        {"name": "A", "value": 10**400, "min": 0, "max": 1}
    ]
    bad = tmp_path / "bad.plotlab.json"
    bad.write_text(json.dumps(state))
    assert not win.open_session(bad)
    assert "/datasets/0/formula/parameters/0/value" in win.errors[-1][1]

    # anything unexpected still ends in the dialog, and the window keeps working
    from plotlab import session as sess

    def explode(*args):
        raise OverflowError("something nobody expected")

    monkeypatch.setattr(sess, "apply_session", explode)
    assert not win.open_session(tmp_path / "ok.plotlab.json")
    assert win.errors[-1] == (
        "Cannot open the session",
        "Unexpected problem: something nobody expected",
    )
    assert "Traceback" not in win.errors[-1][1]
    win.replot()
    assert win.ctl.loaded is not None


# ---------------------------------------------------------------- several files


def _scans(tmp_path, n=3):
    import numpy as np
    import pandas as pd

    x = np.linspace(10, 80, 200)
    out = []
    for i in range(n):
        p = tmp_path / f"scan{i + 1}.csv"
        y = 100 + 50 * np.exp(-((x - 30 - 5 * i) ** 2) / 4)
        pd.DataFrame({"2theta (deg)": x, "I (counts)": y}).to_csv(p, index=False)
        out.append(p)
    return out


def test_several_files_in_the_window(win, tmp_path):
    from PySide6.QtCore import Qt

    a, b, c = _scans(tmp_path)
    assert win.open_path(a)
    assert win.add_path(b) and win.add_path(c)
    panel = win.datasets_panel
    assert panel.list.count() == 3 and panel.list.currentRow() == 2
    assert win.windowTitle() == "PlotLab: scan3.csv*"
    win.replot()
    assert len(win.figure.axes[0].get_lines()) == 3

    # hide the second
    panel.list.item(1).setCheckState(Qt.CheckState.Unchecked)
    win.replot()
    assert win.ctl.datasets[1].visible is False
    assert len(win.figure.axes[0].get_lines()) == 2

    # each dataset has its own formula; the tabs follow the active one
    win.formula_panel.input.setText("y = a x")
    win.formula_panel.parse_now()
    panel.list.setCurrentRow(0)
    assert win.ctl.active_index == 0 and win.formula_panel.fc is win.ctl.formula
    assert win.formula_panel.input.text() == ""
    panel.list.setCurrentRow(2)
    assert win.formula_panel.input.text() == "y = a x"

    # look of a dataset
    panel.ask_color = lambda current: "#123456"
    panel.color_btn.click()
    panel.y_axis.setCurrentIndex(panel.y_axis.findData("right"))
    panel.label_edit.setText("hot")
    panel.label_edit.editingFinished.emit()
    assert win.ctl.datasets[2].color == "#123456" and win.ctl.datasets[2].y_axis == "right"
    assert win.ctl.datasets[2].name == "hot"
    win.replot()
    assert len(win.figure.axes) == 2  # the right-hand axis

    # move up, remove
    panel.move_active(-1)
    assert [d.label_text for d in win.ctl.datasets] == ["scan1.csv", "hot", "scan2.csv"]
    panel.remove_active()
    assert [d.label_text for d in win.ctl.datasets] == ["scan1.csv", "scan2.csv"]

    # session round trip and export
    assert win.save_session_as(tmp_path / "multi")
    other = make_window(tmp_path)
    try:
        assert other.open_session(tmp_path / "multi.plotlab.json")
        assert [d.label_text for d in other.ctl.datasets] == ["scan1.csv", "scan2.csv"]
        assert other.datasets_panel.list.count() == 2
        assert other.ctl.datasets[1].visible is False
        assert not other.is_modified() and other.errors == []
        out = tmp_path / "out"
        out.mkdir()
        assert other.export_data(out, ex.CsvOptions(datasets="each"))
        assert sorted(p.name for p in out.iterdir()) == ["scan1.csv"]  # the visible one
        assert other.export_plot(tmp_path / "multi.png", ex.FigureOptions(5, 4, "cm", 100))
    finally:
        other.close()


def test_mixed_x_refused_in_the_window(win, tmp_path, fx):
    (a,) = _scans(tmp_path, 1)
    assert win.open_path(a)
    assert not win.add_path(fx("daily_prices.parquet"))
    assert "cannot share one X axis" in win.errors[-1][1]
    assert win.datasets_panel.list.count() == 1


def test_missing_file_of_one_dataset_can_be_skipped(win, tmp_path):
    a, b = _scans(tmp_path, 2)
    assert win.open_path(a) and win.add_path(b)
    assert win.save_session_as(tmp_path / "two")
    b.unlink()
    other = make_window(tmp_path)
    asked = []
    other.ask_for_missing_data = lambda message, name: asked.append(name)  # cancel: None
    try:
        assert other.open_session(tmp_path / "two.plotlab.json")
        assert asked == ["scan2.csv"]
        assert [d.label_text for d in other.ctl.datasets] == ["scan1.csv"]
        assert "scan2.csv was left out" in other.notices[0][1]
    finally:
        other.close()


def test_drop_several_files_puts_them_in_one_plot(win, tmp_path):
    from PySide6.QtCore import QMimeData, QPointF, Qt, QUrl
    from PySide6.QtGui import QDropEvent

    files = _scans(tmp_path, 2)
    mime = QMimeData()
    mime.setUrls([QUrl.fromLocalFile(str(f)) for f in files])
    event = QDropEvent(
        QPointF(5, 5),
        Qt.DropAction.CopyAction,
        mime,
        Qt.MouseButton.LeftButton,
        Qt.KeyboardModifier.NoModifier,
    )
    win.dropEvent(event)
    assert [d.label_text for d in win.ctl.datasets] == ["scan1.csv", "scan2.csv"]
