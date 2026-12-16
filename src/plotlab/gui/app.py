"""Start the PlotLab window: ``plotlab [file]`` or ``python -m plotlab [file]``."""

from __future__ import annotations

import sys

from PySide6.QtWidgets import QApplication


def main(argv: list[str] | None = None) -> int:
    argv = list(sys.argv if argv is None else argv)
    app = QApplication.instance() or QApplication(argv)
    app.setOrganizationName("PlotLab")
    app.setApplicationName("PlotLab")

    from plotlab.gui.main_window import MainWindow  # after QApplication exists

    win = MainWindow()
    win.show()
    if len(argv) > 1:
        if argv[1].endswith(".plotlab.json"):
            win.open_session(argv[1])
        else:
            win.open_path(argv[1])
    return app.exec()


if __name__ == "__main__":
    raise SystemExit(main())
