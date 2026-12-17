"""Start the PlotLab window: ``plotlab [file]`` or ``python -m plotlab [file]``.

The argument may be a data file (opened as a new plot) or a session
(``*.plotlab.json``, opened as a session).
"""

from __future__ import annotations

import sys

from PySide6.QtWidgets import QApplication


def start(argv: list[str]):
    """Create the window and open the file named in ``argv[1:]`` (if any)."""
    app = QApplication.instance() or QApplication(argv)
    app.setOrganizationName("PlotLab")
    app.setApplicationName("PlotLab")

    from plotlab.gui.main_window import MainWindow  # after QApplication exists

    win = MainWindow()
    win.show()
    if len(argv) > 1:
        win.open_path(argv[1])  # a *.plotlab.json opens as a session
    return app, win


def main(argv: list[str] | None = None) -> int:
    app, _win = start(list(sys.argv if argv is None else argv))
    return app.exec()


if __name__ == "__main__":
    raise SystemExit(main())
