"""Race/Session Pace Evolution, Pirelli Tyre Stint Strategy, and Purple Sectors comparison."""

from __future__ import annotations

import numpy as np
from PySide6.QtCore import Qt
from PySide6.QtGui import QBrush, QColor, QFont
from PySide6.QtWidgets import (
    QAbstractItemView,
    QCheckBox,
    QFrame,
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QSplitter,
    QTableWidget,
    QTableWidgetItem,
    QVBoxLayout,
    QWidget,
)
import pyqtgraph as pg

from src.core.models import DriverPaceSeries, format_lap_time
from src.ui.theme import (
    BG_INPUT,
    BG_PANEL,
    TEXT_PRIMARY,
    TEXT_SECONDARY,
    compound_color,
    make_pg_pen,
)


class LapTimeAxisItem(pg.AxisItem):
    """Formats Y-axis seconds as F1 lap time strings (M:SS.s)."""

    def tickStrings(self, values: list[float], scale: float, spacing: float) -> list[str]:
        out: list[str] = []
        for v in values:
            if not np.isfinite(v) or v <= 0:
                out.append("")
                continue
            mins = int(v // 60)
            secs = v - mins * 60
            if mins > 0:
                out.append(f"{mins}:{secs:04.1f}")
            else:
                out.append(f"{secs:.1f}s")
        return out


class StintPaceWidget(QFrame):
    """Tab 2: Lap-time evolution by compound, horizontal stint bars, and sector bests table."""

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setObjectName("Card")
        self._series: list[DriverPaceSeries] = []

        root = QVBoxLayout(self)
        root.setContentsMargins(10, 8, 10, 8)
        root.setSpacing(8)

        # --- Header & Controls ---
        hdr = QHBoxLayout()
        title = QLabel("PASSO SESSIONE, STRATEGIA MESCOLE & SETTORI IDEALI")
        title.setObjectName("SectionTitle")
        hdr.addWidget(title)

        hdr.addSpacing(16)

        self.clean_only_cb = QCheckBox("Filtra giri lenti / Pit In-Out (entro 107%)")
        self.clean_only_cb.setChecked(True)
        self.clean_only_cb.toggled.connect(self._redraw_all)
        hdr.addWidget(self.clean_only_cb)

        hdr.addStretch(1)

        legend_html = (
            "Mescole Pirelli:  "
            "<span style='color:#FF3333;font-weight:700;'>● SOFT</span>   "
            "<span style='color:#FFD12E;font-weight:700;'>● MEDIUM</span>   "
            "<span style='color:#F1F5F9;font-weight:700;'>● HARD</span>   "
            "<span style='color:#39B54A;font-weight:700;'>● INTER</span>   "
            "<span style='color:#00AEEF;font-weight:700;'>● WET</span>"
        )
        comp_legend = QLabel(legend_html)
        comp_legend.setStyleSheet("font-size: 12px;")
        hdr.addWidget(comp_legend)

        root.addLayout(hdr)

        # --- Vertical Splitter: Top = Lap Times Chart, Bottom = Stints + Sectors Table ---
        v_split = QSplitter(Qt.Orientation.Vertical)

        # 1. Lap Times Evolution Plot
        self.pace_plot = pg.PlotWidget(axisItems={"left": LapTimeAxisItem(orientation="left")})
        self.pace_plot.setBackground(BG_PANEL)
        self.pace_plot.showGrid(x=True, y=True, alpha=0.25)
        self.pace_plot.setLabel("left", "Tempo sul Giro", color=TEXT_PRIMARY)
        self.pace_plot.setLabel("bottom", "Numero Giro", color=TEXT_PRIMARY)
        self.pace_plot.getAxis("left").setTextPen(pg.mkPen(TEXT_SECONDARY))
        self.pace_plot.getAxis("bottom").setTextPen(pg.mkPen(TEXT_SECONDARY))
        v_split.addWidget(self.pace_plot)

        # 2. Bottom Container: Horizontal Stints + Purple Sectors Table
        bottom_widget = QWidget()
        bottom_hbox = QHBoxLayout(bottom_widget)
        bottom_hbox.setContentsMargins(0, 4, 0, 0)
        bottom_hbox.setSpacing(10)

        # 2a. Stint Strategy Bar Plot
        stint_card = QFrame()
        stint_card.setObjectName("Card")
        stint_vbox = QVBoxLayout(stint_card)
        stint_vbox.setContentsMargins(8, 6, 8, 6)
        stint_lbl = QLabel("STRATEGIA STINT & VITA GOMME")
        stint_lbl.setObjectName("SectionTitle")
        stint_vbox.addWidget(stint_lbl)

        self.stint_plot = pg.PlotWidget()
        self.stint_plot.setBackground(BG_INPUT)
        self.stint_plot.showGrid(x=True, y=False, alpha=0.25)
        self.stint_plot.setMenuEnabled(False)
        self.stint_plot.hideButtons()
        self.stint_plot.setLabel("bottom", "Giro", color=TEXT_SECONDARY)
        stint_vbox.addWidget(self.stint_plot, 1)
        bottom_hbox.addWidget(stint_card, 1)

        # 2b. Best Sectors & Ideal Lap Table
        sec_card = QFrame()
        sec_card.setObjectName("Card")
        sec_vbox = QVBoxLayout(sec_card)
        sec_vbox.setContentsMargins(8, 6, 8, 6)
        sec_lbl = QLabel("CONFRONTO MIGLIORI SETTORI & IDEAL LAP (VIOLA = BEST)")
        sec_lbl.setObjectName("SectionTitle")
        sec_vbox.addWidget(sec_lbl)

        self.sectors_table = QTableWidget(0, 8)
        self.sectors_table.setHorizontalHeaderLabels(
            ["Pilota", "Best S1", "Best S2", "Best S3", "Ideal Lap", "Best Reale", "Margine", "Speed Trap"]
        )
        self.sectors_table.verticalHeader().setVisible(False)
        self.sectors_table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self.sectors_table.setSelectionMode(QAbstractItemView.SelectionMode.NoSelection)
        self.sectors_table.setAlternatingRowColors(True)
        self.sectors_table.horizontalHeader().setSectionResizeMode(QHeaderView.ResizeMode.Stretch)
        sec_vbox.addWidget(self.sectors_table, 1)
        bottom_hbox.addWidget(sec_card, 1)

        v_split.addWidget(bottom_widget)
        v_split.setStretchFactor(0, 3)
        v_split.setStretchFactor(1, 2)

        root.addWidget(v_split, 1)

    def set_pace_series(self, series_list: list[DriverPaceSeries]) -> None:
        self._series = series_list
        self._redraw_all()

    def _redraw_all(self) -> None:
        self._redraw_pace_chart()
        self._redraw_stint_chart()
        self._populate_sectors_table()

    def _redraw_pace_chart(self) -> None:
        self.pace_plot.clear()
        if self.pace_plot.plotItem.legend is not None:
            self.pace_plot.plotItem.legend.scene().removeItem(self.pace_plot.plotItem.legend)
            self.pace_plot.plotItem.legend = None

        if not self._series:
            return

        legend = self.pace_plot.addLegend(offset=(12, 10), labelTextColor=TEXT_PRIMARY)
        legend.setBrush(pg.mkBrush(14, 19, 29, 215))
        legend.setPen(pg.mkPen("#243044"))

        clean_only = self.clean_only_cb.isChecked()

        for ser in self._series:
            mask = ser.is_quick_clean if clean_only else np.ones(len(ser.lap_numbers), dtype=bool)
            if not np.any(mask):
                # Fallback to showing all timed laps if 107% filter left 0 laps
                mask = np.ones(len(ser.lap_numbers), dtype=bool)

            x_laps = ser.lap_numbers[mask]
            y_times = ser.lap_times_s[mask]

            pen = make_pg_pen(ser.color, width=2.1, line_style=ser.line_style)
            self.pace_plot.plot(x_laps, y_times, pen=pen, name=f"{ser.driver_code} ({ser.team_name})")

            spots = []
            masked_indices = np.flatnonzero(mask)
            for idx_orig in masked_indices:
                c_hex = compound_color(ser.compounds[idx_orig])
                lt_fmt = format_lap_time(float(ser.lap_times_s[idx_orig]))
                tl = ser.tyre_lives[idx_orig]
                tip = f"{ser.driver_code} • Giro {ser.lap_numbers[idx_orig]} • {lt_fmt} • {ser.compounds[idx_orig]} ({tl}g)"
                spots.append(
                    {
                        "pos": (float(ser.lap_numbers[idx_orig]), float(ser.lap_times_s[idx_orig])),
                        "brush": pg.mkBrush(QColor(c_hex)),
                        "pen": pg.mkPen(QColor(ser.color), width=1.6),
                        "size": 9,
                        "data": tip,
                    }
                )

            scatter = pg.ScatterPlotItem(spots=spots, hoverable=True, tip=lambda x, y, data: str(data))
            self.pace_plot.addItem(scatter)

        self.pace_plot.autoRange(padding=0.06)

    def _redraw_stint_chart(self) -> None:
        self.stint_plot.clear()
        if not self._series:
            return

        y_ticks: list[tuple[float, str]] = []
        n_drv = len(self._series)

        for idx, ser in enumerate(self._series):
            y_pos = float(n_drv - 1 - idx)
            y_ticks.append((y_pos, ser.driver_code))

            for st in ser.stints:
                c_hex = compound_color(st.compound)
                x0 = float(st.start_lap) - 0.35
                width = max(float(st.end_lap - st.start_lap) + 0.7, 0.7)

                bar = pg.BarGraphItem(
                    x0=[x0],
                    width=[width],
                    y0=[y_pos - 0.28],
                    height=[0.56],
                    brush=pg.mkBrush(QColor(c_hex)),
                    pen=pg.mkPen("#0B0E14", width=1.5),
                )
                self.stint_plot.addItem(bar)

                comp_initial = st.compound[0] if st.compound and st.compound != "UNKNOWN" else "?"
                pace_txt = f" • {format_lap_time(st.avg_pace_s)}" if st.avg_pace_s else ""
                lbl_txt = f"{comp_initial} ({st.lap_count}g{pace_txt})" if st.lap_count >= 3 else f"{comp_initial}"

                text_color = "#0B0E14" if st.compound in ("MEDIUM", "HARD") else "#FFFFFF"
                txt = pg.TextItem(lbl_txt, color=text_color, anchor=(0.5, 0.5))
                txt.setPos(x0 + width / 2.0, y_pos)
                self.stint_plot.addItem(txt)

        left_ax = self.stint_plot.getAxis("left")
        left_ax.setTicks([y_ticks])
        left_ax.setTextPen(pg.mkPen(TEXT_PRIMARY))
        self.stint_plot.setYRange(-0.6, max(n_drv - 0.4, 0.6), padding=0.05)
        self.stint_plot.enableAutoRange(axis="x")

    def _populate_sectors_table(self) -> None:
        self.sectors_table.setRowCount(len(self._series))
        if not self._series:
            return

        def _best_min(vals: list[float | None]) -> float | None:
            clean = [v for v in vals if v is not None and np.isfinite(v)]
            return min(clean) if clean else None

        def _best_max(vals: list[float | None]) -> float | None:
            clean = [v for v in vals if v is not None and np.isfinite(v)]
            return max(clean) if clean else None

        min_s1 = _best_min([s.best_s1_s for s in self._series])
        min_s2 = _best_min([s.best_s2_s for s in self._series])
        min_s3 = _best_min([s.best_s3_s for s in self._series])
        min_ideal = _best_min([s.ideal_lap_s for s in self._series])
        min_real = _best_min([s.actual_best_s for s in self._series])
        max_st = _best_max([s.speed_trap_max for s in self._series])

        mono_font = QFont("Consolas", 10)
        mono_font.setBold(True)
        purple_brush = QBrush(QColor("#C084FC"))
        normal_brush = QBrush(QColor(TEXT_PRIMARY))

        for row_idx, ser in enumerate(self._series):
            drv_item = QTableWidgetItem(f"● {ser.driver_code}")
            drv_item.setForeground(QBrush(QColor(ser.color)))
            drv_font = QFont("Segoe UI", 10)
            drv_font.setBold(True)
            drv_item.setFont(drv_font)
            self.sectors_table.setItem(row_idx, 0, drv_item)

            def _make_cell(val_str: str, is_purple: bool) -> QTableWidgetItem:
                it = QTableWidgetItem(val_str)
                it.setTextAlignment(Qt.AlignmentFlag.AlignCenter)
                it.setFont(mono_font)
                it.setForeground(purple_brush if (is_purple and len(self._series) > 1) else normal_brush)
                return it

            self.sectors_table.setItem(
                row_idx,
                1,
                _make_cell(
                    format_lap_time(ser.best_s1_s),
                    ser.best_s1_s is not None and min_s1 is not None and abs(ser.best_s1_s - min_s1) < 1e-4,
                ),
            )
            self.sectors_table.setItem(
                row_idx,
                2,
                _make_cell(
                    format_lap_time(ser.best_s2_s),
                    ser.best_s2_s is not None and min_s2 is not None and abs(ser.best_s2_s - min_s2) < 1e-4,
                ),
            )
            self.sectors_table.setItem(
                row_idx,
                3,
                _make_cell(
                    format_lap_time(ser.best_s3_s),
                    ser.best_s3_s is not None and min_s3 is not None and abs(ser.best_s3_s - min_s3) < 1e-4,
                ),
            )
            self.sectors_table.setItem(
                row_idx,
                4,
                _make_cell(
                    format_lap_time(ser.ideal_lap_s),
                    ser.ideal_lap_s is not None and min_ideal is not None and abs(ser.ideal_lap_s - min_ideal) < 1e-4,
                ),
            )
            self.sectors_table.setItem(
                row_idx,
                5,
                _make_cell(
                    format_lap_time(ser.actual_best_s),
                    ser.actual_best_s is not None and min_real is not None and abs(ser.actual_best_s - min_real) < 1e-4,
                ),
            )

            if ser.actual_best_s and ser.ideal_lap_s:
                gain = max(0.0, ser.actual_best_s - ser.ideal_lap_s)
                margin_str = f"-{gain:.3f}s"
            else:
                margin_str = "—"
            self.sectors_table.setItem(row_idx, 6, _make_cell(margin_str, False))

            st_str = f"{ser.speed_trap_max:.0f} km/h" if ser.speed_trap_max else "—"
            is_best_st = (
                ser.speed_trap_max is not None and max_st is not None and abs(ser.speed_trap_max - max_st) < 0.1
            )
            self.sectors_table.setItem(row_idx, 7, _make_cell(st_str, is_best_st))
