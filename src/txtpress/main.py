"""Application entrypoint for TxtPress Desktop Transcriber."""

from __future__ import annotations

import sys

from PySide6.QtWidgets import QApplication

from txtpress import APP_NAME
from txtpress.ui.main_window import MainWindow
from txtpress.ui.theme import APP_STYLESHEET


def main() -> int:
    app = QApplication(sys.argv)
    app.setApplicationName(APP_NAME)
    app.setStyleSheet(APP_STYLESHEET)

    window = MainWindow()
    window.show()
    return app.exec()


if __name__ == "__main__":
    raise SystemExit(main())
