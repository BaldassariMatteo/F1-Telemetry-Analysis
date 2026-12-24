"""Entry point for F1 Telemetry Studio Desktop App (PySide6 + PyQtGraph + FastF1)."""

from __future__ import annotations

import ctypes
import logging
import sys

from PySide6.QtCore import Qt
from PySide6.QtWidgets import QApplication

from src.core.cache_manager import init_cache
from src.core.f1_auth import disable_interactive_cli_prompt
from src.ui.main_window import MainWindow
from src.ui.theme import PITWALL_QSS, configure_pyqtgraph_defaults


def _configure_windows_app_id() -> None:
    if sys.platform == "win32":
        try:
            ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID("antigravity.f1.telemetry.studio.1")
        except Exception:
            pass


def main() -> int:
    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s [%(levelname)s] %(name)s: %(message)s",
    )
    _configure_windows_app_id()

    # Enable crisp High-DPI scaling on Windows monitors
    QApplication.setHighDpiScaleFactorRoundingPolicy(
        Qt.HighDpiScaleFactorRoundingPolicy.PassThrough
    )

    init_cache()
    disable_interactive_cli_prompt()
    configure_pyqtgraph_defaults()

    app = QApplication(sys.argv)
    app.setApplicationName("F1 Telemetry Studio")
    app.setOrganizationName("F1TelemetryStudio")
    app.setStyleSheet(PITWALL_QSS)

    window = MainWindow(auto_fetch_calendar=True)
    window.show()
    return app.exec()


if __name__ == "__main__":
    raise SystemExit(main())
