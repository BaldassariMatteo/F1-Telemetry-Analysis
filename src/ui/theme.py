"""F1 Pitwall Dark QSS theme, color palettes, and PyQtGraph pen helpers."""

from __future__ import annotations

from PySide6.QtCore import Qt
from PySide6.QtGui import QColor, QPen
import pyqtgraph as pg

BG_MAIN = "#0B0E14"
BG_PANEL = "#121722"
BG_CARD = "#171E2C"
BG_INPUT = "#0E131D"
BORDER = "#243044"
BORDER_LIGHT = "#364763"
ACCENT_F1 = "#E10600"
ACCENT_F1_HOVER = "#FF241E"
TEXT_PRIMARY = "#F1F5F9"
TEXT_SECONDARY = "#94A3B8"
TEXT_MUTED = "#64748B"

PIRELLI_COLORS: dict[str, str] = {
    "SOFT": "#FF3333",
    "MEDIUM": "#FFD12E",
    "HARD": "#F1F5F9",
    "INTERMEDIATE": "#39B54A",
    "WET": "#00AEEF",
    "SUPERSOFT": "#FF4D6D",
    "ULTRASOFT": "#C77DFF",
    "HYPERSOFT": "#FF8FA3",
    "UNKNOWN": "#94A3B8",
    "—": "#94A3B8",
}


def compound_color(compound: str) -> str:
    """Return official Pirelli hex color for a tyre compound name."""
    return PIRELLI_COLORS.get((compound or "").upper().strip(), "#94A3B8")


def make_pg_pen(hex_color: str, width: float = 2.2, line_style: str = "solid") -> QPen:
    """Build a crisp PyQtGraph QPen supporting solid, dash, and dot styles."""
    qt_style = Qt.PenStyle.SolidLine
    if line_style == "dash":
        qt_style = Qt.PenStyle.DashLine
    elif line_style == "dot":
        qt_style = Qt.PenStyle.DotLine

    pen = pg.mkPen(color=QColor(hex_color), width=width, style=qt_style)
    pen.setCosmetic(True)
    return pen


def configure_pyqtgraph_defaults() -> None:
    """Set global PyQtGraph rendering options for crisp high-FPS dark charts."""
    pg.setConfigOptions(
        antialias=True,
        background=BG_PANEL,
        foreground=TEXT_SECONDARY,
        useOpenGL=False,  # QPainter software vector path is rock-solid across all Windows GPUs
    )


PITWALL_QSS = f"""
QMainWindow, QWidget {{
    background-color: {BG_MAIN};
    color: {TEXT_PRIMARY};
    font-family: "Segoe UI", "Inter", sans-serif;
    font-size: 13px;
}}

QFrame#HeaderBar, QFrame#Card {{
    background-color: {BG_PANEL};
    border: 1px solid {BORDER};
    border-radius: 8px;
}}

QFrame#DriverSlotCard {{
    background-color: {BG_CARD};
    border: 1px solid {BORDER};
    border-radius: 6px;
}}

QLabel {{
    background: transparent;
    color: {TEXT_PRIMARY};
}}

QLabel#MutedLabel {{
    color: {TEXT_SECONDARY};
    font-size: 11px;
    font-weight: 600;
    letter-spacing: 0.5px;
}}

QLabel#SectionTitle {{
    color: {TEXT_PRIMARY};
    font-size: 13px;
    font-weight: 700;
    letter-spacing: 0.4px;
}}

QLabel#HudValue {{
    font-family: "Consolas", "Cascadia Mono", monospace;
    font-size: 13px;
    font-weight: 700;
}}

QComboBox {{
    background-color: {BG_INPUT};
    color: {TEXT_PRIMARY};
    border: 1px solid {BORDER};
    border-radius: 5px;
    padding: 5px 10px;
    min-height: 24px;
}}

QComboBox:hover {{
    border: 1px solid {BORDER_LIGHT};
}}

QComboBox:disabled {{
    color: {TEXT_MUTED};
    background-color: #0A0D13;
}}

QComboBox::drop-down {{
    border: none;
    width: 22px;
}}

QComboBox QAbstractItemView {{
    background-color: {BG_CARD};
    color: {TEXT_PRIMARY};
    border: 1px solid {BORDER_LIGHT};
    selection-background-color: #263449;
    selection-color: #FFFFFF;
    outline: 0;
}}

QPushButton {{
    background-color: {BG_CARD};
    color: {TEXT_PRIMARY};
    border: 1px solid {BORDER};
    border-radius: 5px;
    padding: 6px 13px;
    font-weight: 600;
}}

QPushButton:hover {{
    background-color: #202A3C;
    border: 1px solid {BORDER_LIGHT};
}}

QPushButton:pressed {{
    background-color: #141B27;
}}

QPushButton:disabled {{
    color: {TEXT_MUTED};
    background-color: #0E121A;
    border: 1px solid #1A2230;
}}

QPushButton#PrimaryButton {{
    background-color: {ACCENT_F1};
    color: #FFFFFF;
    border: 1px solid #FF3B30;
    font-weight: 700;
}}

QPushButton#PrimaryButton:hover {{
    background-color: {ACCENT_F1_HOVER};
}}

QPushButton#PrimaryButton:disabled {{
    background-color: #4A1210;
    border: 1px solid #5E1B18;
    color: #94A3B8;
}}

QPushButton#ModePill {{
    padding: 5px 11px;
    font-size: 12px;
    border-radius: 5px;
}}

QPushButton#ModePill:checked {{
    background-color: #223047;
    color: #FFFFFF;
    border: 1px solid #38BDF8;
}}

QTabWidget::pane {{
    border: 1px solid {BORDER};
    border-radius: 8px;
    background-color: {BG_PANEL};
    top: -1px;
}}

QTabBar::tab {{
    background-color: {BG_MAIN};
    color: {TEXT_SECONDARY};
    border: 1px solid {BORDER};
    border-bottom: none;
    border-top-left-radius: 6px;
    border-top-right-radius: 6px;
    padding: 8px 18px;
    margin-right: 4px;
    font-weight: 600;
}}

QTabBar::tab:hover {{
    color: {TEXT_PRIMARY};
    background-color: {BG_CARD};
}}

QTabBar::tab:selected {{
    background-color: {BG_PANEL};
    color: #FFFFFF;
    border-top: 2px solid {ACCENT_F1};
}}

QSplitter::handle {{
    background-color: {BG_MAIN};
    width: 6px;
    height: 6px;
}}

QSplitter::handle:hover {{
    background-color: {ACCENT_F1};
}}

QTableWidget {{
    background-color: {BG_INPUT};
    alternate-background-color: {BG_PANEL};
    color: {TEXT_PRIMARY};
    gridline-color: {BORDER};
    border: 1px solid {BORDER};
    border-radius: 6px;
}}

QHeaderView::section {{
    background-color: {BG_CARD};
    color: {TEXT_SECONDARY};
    border: none;
    border-bottom: 1px solid {BORDER};
    border-right: 1px solid {BORDER};
    padding: 6px 8px;
    font-weight: 700;
    font-size: 11px;
}}

QCheckBox {{
    color: {TEXT_PRIMARY};
    spacing: 7px;
    font-weight: 600;
}}

QProgressBar {{
    background-color: {BG_INPUT};
    border: 1px solid {BORDER};
    border-radius: 4px;
    text-align: center;
    color: {TEXT_PRIMARY};
    max-height: 14px;
}}

QProgressBar::chunk {{
    background-color: {ACCENT_F1};
    border-radius: 3px;
}}

QStatusBar {{
    background-color: {BG_PANEL};
    color: {TEXT_SECONDARY};
    border-top: 1px solid {BORDER};
}}

QScrollBar:vertical {{
    background: {BG_MAIN};
    width: 10px;
    margin: 0px;
}}

QScrollBar::handle:vertical {{
    background: {BORDER_LIGHT};
    min-height: 24px;
    border-radius: 5px;
}}
"""
