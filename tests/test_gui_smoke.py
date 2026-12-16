"""Smoke tests of the real Qt widgets, on the offscreen platform (no visible window)."""

import os

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import pytest  # noqa: E402

pytest.importorskip("PySide6")

from PySide6.QtCore import QMimeData, QPointF, Qt, QUrl  # noqa: E402
from PySide6.QtGui import QDropEvent  # noqa: E402
from PySide6.QtWidgets import QApplication  # noqa: E402

from plotlab.gui.controller import PlotController  # noqa: E402
from plotlab.gui.import_dialog import ImportDialog  # noqa: E402
from plotlab.gui.main_window import MainWindow  # noqa: E402
from plotlab.loaders import ImportOptions, PresetStore, detect_options  # noqa: E402


@pytest.fixture(scope="module")
def qapp():
    return QApplication.instance() or QApplication([])


@pytest.fixture
def win(qapp, tmp_path):
    w = MainWindow(PlotController(PresetStore(tmp_path / "presets.json")))
    w.errors = []
    w.show_error = lambda title, text: w.errors.append((title, text))
    w.notices = []
    w.show_warning = lambda title, text: w.notices.append((title, text))
    w.ask_save_changes = lambda: "discard"  # no modal question on close
    yield w
    w.close()


def _check(win, *names):
    for i in range(win.y_list.count()):
        item = win.y_list.item(i)
        on = item.data(Qt.ItemDataRole.UserRole) in names
        item.setCheckState(Qt.CheckState.Checked if on else Qt.CheckState.Unchecked)


def test_open_plot_and_switch_types(win, fx):
    assert win.open_path(fx("sps_log.csv"))
    assert win.import_btn.isEnabled()
    assert win.x_combo.findText("AV Force (kN)") >= 0  # units shown in lists
    win.x_combo.setCurrentIndex(win.x_combo.findData("Process time (s)"))
    _check(win, "AV Force", "SV Temperature")
    assert set(win.checked_ys()) == {"AV Force", "SV Temperature"}
    win.yerr_combo.setCurrentIndex(win.yerr_combo.findData("AV Force"))
    for kind in ("line", "scatter", "line+markers", "histogram", "bar", "heatmap", "contour"):
        win.plot_type.setCurrentText(kind)
        win.replot()
        assert win.ctl.spec.plot_type == kind
        assert win.last_result is not None, kind
        assert win.z_combo.isEnabled() == (kind in ("heatmap", "contour"))
        assert win.yerr_combo.isEnabled() == (kind not in ("histogram", "heatmap", "contour"))
        if kind in ("heatmap", "contour"):
            assert win.z_combo.currentData() == win.ctl.spec.z is not None
    assert win.model.rowCount() == 50  # preview table
    assert win.errors == []


def test_axis_controls_reach_the_plot(win, fx):
    win.open_path(fx("xrd_pattern.xy"))
    win.ylog.setChecked(True)
    win.title_edit.setText("XRD")
    win.xmin.setText("6")
    win.xmax.setText("oops")  # ignored, marked red, no crash
    win.replot()
    ax = win.figure.axes[0]
    assert ax.get_yscale() == "log" and ax.get_title() == "XRD"
    assert ax.get_xlim()[0] == 6
    assert win.ctl.spec.xlim == (6.0, None)


def test_parquet_disables_import_settings(win, fx):
    win.open_path(fx("daily_prices.parquet"))
    assert not win.import_btn.isEnabled()
    win.replot()
    assert len(win.figure.axes[0].lines) == 1


def test_broken_file_shows_error_and_keeps_running(win, fx):
    win.open_path(fx("xrd_pattern.xy"))
    assert not win.open_path(fx("broken_binary.dat"))
    assert win.errors and "binary" in win.errors[0][1]
    assert win.ctl.path.name == "xrd_pattern.xy"


def test_drop_file_opens_it(win, fx):
    mime = QMimeData()
    mime.setUrls([QUrl.fromLocalFile(str(fx("monthly_counts.csv")))])
    ev = QDropEvent(
        QPointF(10, 10),
        Qt.DropAction.CopyAction,
        mime,
        Qt.MouseButton.LeftButton,
        Qt.KeyboardModifier.NoModifier,
    )
    win.dropEvent(ev)
    assert win.ctl.path.name == "monthly_counts.csv"
    assert win.ctl.spec.x == "Month"


def test_import_dialog_roundtrip_and_live_preview(qapp, fx, tmp_path):
    ctl = PlotController(PresetStore(tmp_path / "presets.json"))
    for name in ("sps_log.csv", "xrd_pattern.xy", "ppms_loop_header.dat"):
        ctl.open(fx(name))
        dlg = ImportDialog(ctl)
        assert dlg.options() == ctl.options, name  # widgets show exactly the options in use
        assert dlg.error is None and dlg.model.rowCount() > 0
        dlg.close()

    ctl.open(fx("sps_log.csv"))
    dlg = ImportDialog(ctl)
    dlg.decimal.setCurrentIndex(dlg.decimal.findData("."))
    dlg.refresh_preview()
    assert "try ','" in dlg.messages.text()

    dlg.has_units.setChecked(False)
    dlg.skip_rows.setValue(1)
    dlg.refresh_preview()
    assert dlg.options().skip_rows == 1 and dlg.options().units_row is None

    dlg.convert_dates.setChecked(False)
    assert dlg.options().combine_date_time is None
    dlg.convert_dates.setChecked(True)
    assert dlg.options().combine_date_time == ("Datum", "Zeit")

    dlg.delimiter.setCurrentIndex(dlg.delimiter.findData("\t"))
    dlg.refresh_preview()
    assert "single column (delimiter: tab)" in dlg.messages.text()

    dlg.has_header.setChecked(True)
    dlg.header_row.setValue(5000)  # beyond the end: error shown, OK disabled
    dlg.refresh_preview()
    assert dlg.error and "does not exist" in dlg.error
    assert not dlg.buttons.button(dlg.buttons.StandardButton.Ok).isEnabled()

    dlg.reset_to_detected()
    assert dlg.options() == ctl.detected and dlg.error is None
    dlg.close()


def test_import_dialog_presets(qapp, fx, tmp_path):
    ctl = PlotController(PresetStore(tmp_path / "presets.json"))
    ctl.open(fx("xrd_pattern.xy"))
    dlg = ImportDialog(ctl)
    dlg.names.setPlainText("2theta (deg)\nIntensity (counts)")
    dlg.refresh_preview()
    assert list(dlg.last_preview.data.columns) == ["2theta (deg)", "Intensity (counts)"]
    dlg.save_preset("XRD", "*.xy")
    assert dlg.presets.count() == 1
    dlg.reset_to_detected()
    dlg.apply_selected_preset()
    assert dlg.options().column_names == ("2theta (deg)", "Intensity (counts)")
    dlg.close()
    assert ctl.open(fx("xrd_pattern.xy")).preset == "XRD"  # used next time a *.xy is opened


def test_apply_options_from_dialog_updates_window(win, fx):
    win.open_path(fx("xrd_pattern.xy"))
    opts, _ = detect_options(fx("xrd_pattern.xy"))
    assert win.apply_import_options(opts.with_changes(column_names=("a", "b")))
    assert [win.x_combo.itemData(i) for i in range(win.x_combo.count())] == [None, "a", "b"]
    assert not win.apply_import_options(ImportOptions(skip_rows=-1))
    assert win.errors and "Invalid import settings" in win.errors[-1][1]


def test_import_dialog_hide_columns_and_remember(win, fx):
    win.open_path(fx("ppms_loop.dat"))
    dlg = ImportDialog(win.ctl, win)
    items = {
        dlg.column_list.item(i).text(): dlg.column_list.item(i)
        for i in range(dlg.column_list.count())
    }
    items["Time Stamp (sec)"].setCheckState(Qt.CheckState.Unchecked)
    assert dlg.hidden_columns() == ("Time Stamp (sec)",)
    dlg.remember.setChecked(True)
    dlg.remember_pattern.setText("*.dat")
    assert win.apply_import_dialog(dlg)
    assert "Time Stamp (sec)" not in [win.x_combo.itemData(i) for i in range(win.x_combo.count())]
    p = win.ctl.presets.get("*.dat")
    assert p.remember and p.hidden_columns == ("Time Stamp (sec)",)
    # a mapping change in the main window is remembered
    win.x_combo.setCurrentIndex(win.x_combo.findData("Magnetic Field (Oe)"))
    assert win.ctl.presets.get("*.dat").mapping["x"] == "Magnetic Field (Oe)"
    # reopening the dialog shows the remembered state
    dlg2 = ImportDialog(win.ctl, win)
    assert dlg2.remember.isChecked() and dlg2.remember_pattern.text() == "*.dat"
    assert dlg2.hidden_columns() == ("Time Stamp (sec)",)
    dlg.close()
    dlg2.close()


# ---------------------------------------------------------------- formula panel (3a)


def _formula(win, text, mode="LaTeX"):
    panel = win.formula_panel
    panel.mode.setCurrentText(mode)
    panel.input.setText(text)
    panel.parse_now()
    win.replot()
    return panel


def test_formula_sliders_move_the_curve(win, fx):
    """Acceptance 4 in the window: A and omega get sliders; moving them moves the curve."""
    assert win.open_path(fx("xrd_pattern.xy"))
    panel = _formula(win, r"y = A \sin(\omega x)")
    assert panel.error.text() == ""
    assert panel.preview.pixmap() is not None and not panel.preview.pixmap().isNull()
    assert list(panel._param_rows) == ["A", "omega"]
    panel.show_curve.setChecked(True)
    win.replot()
    ax = win.figure.axes[0]
    assert len(ax.lines) == 2
    before = ax.lines[-1].get_ydata().copy()
    value, slider, lo, hi = panel._param_rows["A"]
    slider.setValue(900)  # 0..1000 over -10..10 -> A = 8
    assert win.ctl.formula.params["A"].value == pytest.approx(8.0)
    win.replot()
    assert not (win.figure.axes[0].lines[-1].get_ydata() == before).all()
    value.setText("2.5")
    value.editingFinished.emit()
    assert win.ctl.formula.params["A"].value == 2.5 and slider.value() == 625
    assert win.errors == []


def test_broken_formula_shows_error_and_keeps_running(win, fx):
    """Acceptance 5 in the window."""
    assert win.open_path(fx("xrd_pattern.xy"))
    for bad, mode in [
        (r"\frac{1}{", "LaTeX"),
        (r"\int x dx", "LaTeX"),
        ('__import__("os")', "Plain text"),
        ("open('x')", "Plain text"),
        ("x +* 2", "Plain text"),
    ]:
        panel = _formula(win, bad, mode)
        assert panel.error.text(), bad
        assert win.last_result is not None
    assert win.errors == []


def test_alias_edit_and_add_column(win, fx):
    assert win.open_path(fx("sps_log.csv"))
    panel = win.formula_panel
    rows = {
        panel.alias_table.item(i, 0).data(Qt.ItemDataRole.UserRole): i
        for i in range(panel.alias_table.rowCount())
    }
    item = panel.alias_table.item(rows["AV Force"], 0)
    item.setText("F")
    assert win.ctl.formula.aliases()["F"] == "AV Force"
    item = panel.alias_table.item(rows["AV Force"], 0)
    item.setText("bad name")  # refused, old name back
    assert "not a valid name" in panel.error.text()
    _formula(win, r"\frac{F}{2}")
    panel.col_name.setText("Half force")
    panel.col_unit.setText("kN")
    panel.add_col.click()
    assert "Half force" in win.ctl.loaded.data.columns
    assert win.y_list.findItems("Half force (kN)", Qt.MatchFlag.MatchExactly)
    panel.columns.setCurrentRow(0)
    panel.remove_col.click()
    assert "Half force" not in win.ctl.loaded.data.columns
    assert win.errors == []


# ---------------------------------------------------------------- fit tab (3b)


def test_fit_tab(win, fx, tmp_path):
    import numpy as np
    import pandas as pd

    x = np.linspace(-5, 5, 300)
    p = tmp_path / "peak.csv"
    pd.DataFrame({"x": x, "counts": 3 * np.exp(-((x - 0.5) ** 2) / 2) + 1}).to_csv(p, index=False)
    assert win.open_path(p)
    win.tabs.setCurrentIndex(1)
    _formula(win, r"y = a \exp(-\frac{(x - b)^2}{2 s^2}) + c")
    win.tabs.setCurrentIndex(2)
    fp = win.fit_panel
    assert fp.params.rowCount() == 4 and "counts" in fp.what.text()
    fp.params.item(1, 2).setText("0.3")  # start value of b, shared with the Formula tab
    assert win.ctl.formula.params["b"].value == 0.3
    fp.params.item(0, 3).setText("0")  # min of a
    assert win.ctl.fit.bounds["a"] == (0.0, float("inf"))
    fp.xmin.setText("-4")
    fp.xmax.setText("4")
    fp.show_residuals.setChecked(True)
    fp.run_btn.click()
    r = win.ctl.fit.result
    assert r.ok, r.message
    assert r.values["a"] == pytest.approx(3) and r.values["b"] == pytest.approx(0.5)
    assert fp.results.rowCount() == 4 and "R² = 1" in fp.stats.text()
    win.replot()
    assert len(win.figure.axes) == 2  # plot + residuals
    fp.apply_btn.click()
    assert win.ctl.formula.params["b"].value == pytest.approx(0.5)
    fp.use_zoom.click()
    assert win.ctl.fit.x_range[0] < -4.9
    # a failed fit: message, no crash
    fp.params.item(0, 3).setText("5")  # min of a above the start value
    fp.run_btn.click()
    assert "Fit failed" in fp.message.text()
    fp.params.item(0, 3).setText("abc")
    assert "Bounds of a" in fp.message.text()
    assert win.errors == []


def test_fit_tab_range_by_rows(win, tmp_path):
    import numpy as np
    import pandas as pd

    h = np.concatenate([np.linspace(5, -5, 51), np.linspace(-5, 5, 51)])
    m = np.tanh(h - np.r_[np.full(51, -1.0), np.full(51, 1.0)])
    p = tmp_path / "loop.csv"
    pd.DataFrame({"H": h, "M": m}).to_csv(p, index=False)
    assert win.open_path(p)
    _formula(win, r"y = a \tanh(x - b)")
    win.tabs.setCurrentIndex(2)
    fp = win.fit_panel
    fp.range_by.setCurrentIndex(fp.range_by.findData("rows"))
    assert win.ctl.fit.range_by == "rows"
    fp.xmin.setText("52")
    fp.xmax.setText("102")
    fp.run_btn.click()
    r = win.ctl.fit.result
    assert r.ok and r.n_points == 51 and r.values["b"] == pytest.approx(1)
    assert "Rows 52 to 102 of 102" in fp.range_info.text()
    fp.xmax.setText("500")
    fp.run_btn.click()  # bad range: message, the old result stays
    assert "only 102 rows" in fp.message.text() and win.ctl.fit.result is r
    assert win.errors == []
