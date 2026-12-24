"""Synchronized 7-channel 60 FPS PyQtGraph telemetry strip-chart canvas."""

from __future__ import annotations

from pathlib import Path

import numpy as np
from PySide6.QtCore import QPointF, Qt, Signal
from PySide6.QtWidgets import (
    QCheckBox,
    QFrame,
    QHBoxLayout,
    QLabel,
    QPushButton,
    QVBoxLayout,
    QWidget,
)
import pyqtgraph as pg
import pyqtgraph.exporters

from src.core.models import ComparisonBundle
from src.ui.theme import BG_PANEL, TEXT_MUTED, TEXT_PRIMARY, TEXT_SECONDARY, make_pg_pen

CHANNEL_SPECS: list[tuple[str, str, str, int]] = [
    # (key, title_label, unit_str, row_stretch_weight)
    ("delta", "Δ Time", "s", 2),
    ("speed", "Velocità", "km/h", 4),
    ("throttle", "Gas", "%", 2),
    ("brake", "Freno", "%", 2),
    ("gear", "Marcia", "", 2),
    ("rpm", "RPM", "", 2),
    ("drs", "DRS", "", 1),
]


class TelemetryCanvas(QFrame):
    """Multi-channel X-linked telemetry plots with magnetic 60 FPS crosshair."""

    cursor_index_changed = Signal(int)

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setObjectName("Card")
        self._bundle: ComparisonBundle | None = None
        self._plots: dict[str, pg.PlotItem] = {}
        self._crosshairs: dict[str, pg.InfiniteLine] = {}
        self._corner_items: list[pg.GraphicsObject] = []
        self._channel_checks: dict[str, QCheckBox] = {}
        self._user_toggled_delta = False

        root = QVBoxLayout(self)
        root.setContentsMargins(10, 8, 10, 8)
        root.setSpacing(6)

        # --- Row 1: Session Title, Weather & Reset Zoom ---
        title_bar = QHBoxLayout()
        title_bar.setSpacing(10)

        self.session_lbl = QLabel("Nessuna sessione caricata — seleziona un GP in alto e premi CARICA SESSIONE")
        self.session_lbl.setObjectName("SectionTitle")
        title_bar.addWidget(self.session_lbl)

        self.weather_lbl = QLabel("")
        self.weather_lbl.setStyleSheet(f"color: {TEXT_SECONDARY}; font-size: 12px;")
        title_bar.addWidget(self.weather_lbl)

        title_bar.addStretch(1)

        self.reset_zoom_btn = QPushButton("🔍 Reset Zoom")
        self.reset_zoom_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self.reset_zoom_btn.clicked.connect(self.reset_zoom)
        title_bar.addWidget(self.reset_zoom_btn)

        root.addLayout(title_bar)

        # --- Row 2: Channel Visibility Toggles ---
        toggles_bar = QHBoxLayout()
        toggles_bar.setSpacing(12)

        ch_lbl = QLabel("CANALI:")
        ch_lbl.setObjectName("MutedLabel")
        toggles_bar.addWidget(ch_lbl)

        for key, label, _unit, _w in CHANNEL_SPECS:
            cb = QCheckBox(label)
            cb.setChecked(True)
            cb.toggled.connect(lambda checked, k=key: self._on_channel_toggled(k, checked))
            self._channel_checks[key] = cb
            toggles_bar.addWidget(cb)

        self.corners_cb = QCheckBox("Curve T1..Tn")
        self.corners_cb.setChecked(True)
        self.corners_cb.toggled.connect(self._refresh_plot_layout)
        toggles_bar.addWidget(self.corners_cb)

        toggles_bar.addStretch(1)
        root.addLayout(toggles_bar)

        # --- PyQtGraph Multi-Row GraphicsLayoutWidget ---
        self.graphics_widget = pg.GraphicsLayoutWidget()
        self.graphics_widget.setBackground(BG_PANEL)
        self.graphics_widget.ci.layout.setSpacing(4)
        self.graphics_widget.ci.layout.setContentsMargins(4, 4, 8, 4)
        root.addWidget(self.graphics_widget, 1)

        self._init_plot_items()

        # Rate-limited 60 FPS mouse proxy for buttery-smooth cursor movement
        self._mouse_proxy = pg.SignalProxy(
            self.graphics_widget.scene().sigMouseMoved,
            rateLimit=60,
            slot=self._on_scene_mouse_moved,
        )

    def _init_plot_items(self) -> None:
        crosshair_pen = pg.mkPen(color="#94A3B8", width=1.1, style=Qt.PenStyle.DashLine)
        crosshair_pen.setCosmetic(True)

        for key, title, unit, _weight in CHANNEL_SPECS:
            p = pg.PlotItem()
            p.setMenuEnabled(False)
            p.hideButtons()
            p.showGrid(x=True, y=True, alpha=0.22)

            left_axis = p.getAxis("left")
            left_axis.enableAutoSIPrefix(False)
            left_axis.setWidth(66)  # Fixed pixel width aligns X=0..L vertically across all 7 charts
            unit_suffix = f" [{unit}]" if unit else ""
            left_axis.setLabel(f"{title}{unit_suffix}", color=TEXT_PRIMARY)
            left_axis.setTextPen(pg.mkPen(TEXT_SECONDARY))

            bottom_axis = p.getAxis("bottom")
            bottom_axis.enableAutoSIPrefix(False)
            bottom_axis.setTextPen(pg.mkPen(TEXT_SECONDARY))

            vb = p.getViewBox()
            vb.setMouseEnabled(x=True, y=False)
            vb.setDefaultPadding(0.02)

            if key == "gear":
                left_axis.setTicks([[(i, str(i)) for i in range(1, 9)]])
            elif key == "drs":
                left_axis.setTicks([[(0, "OFF"), (1, "ON")]])

            vline = pg.InfiniteLine(angle=90, movable=False, pen=crosshair_pen)
            vline.setVisible(False)
            p.addItem(vline, ignoreBounds=True)

            self._plots[key] = p
            self._crosshairs[key] = vline

    def set_comparison_bundle(self, bundle: ComparisonBundle) -> None:
        """Render 1, 2, or 3 aligned driver telemetry traces across all active channels."""
        self._bundle = bundle
        self.session_lbl.setText(bundle.session_title)
        self.weather_lbl.setText(f"  |  {bundle.weather_summary}" if bundle.weather_summary else "")

        # Smart auto-toggle for Delta Time: hide in 1-driver analysis unless user explicitly toggled
        if not self._user_toggled_delta:
            self._channel_checks["delta"].blockSignals(True)
            self._channel_checks["delta"].setChecked(not bundle.is_single_driver)
            self._channel_checks["delta"].blockSignals(False)

        self._redraw_curves()
        self._refresh_plot_layout()
        self.reset_zoom()
        self.set_cursor_index(len(bundle.distance) // 4)

    def _redraw_curves(self) -> None:
        if self._bundle is None:
            return

        bundle = self._bundle
        dist = bundle.distance

        for key, p in self._plots.items():
            # Keep only crosshair line, remove old data curves & corner markers
            vline = self._crosshairs[key]
            p.clear()
            p.addItem(vline, ignoreBounds=True)

        self._corner_items.clear()

        # Zero reference line on Delta Time plot
        zero_line = pg.InfiniteLine(
            pos=0.0,
            angle=0,
            movable=False,
            pen=pg.mkPen(color="#475569", width=1.2, style=Qt.PenStyle.DotLine),
        )
        self._plots["delta"].addItem(zero_line, ignoreBounds=True)

        # Corner vertical guides on Speed plot
        if self.corners_cb.isChecked() and bundle.corners:
            corner_pen = pg.mkPen(color=(71, 85, 105, 130), width=1.0, style=Qt.PenStyle.DotLine)
            max_spd = max(tr.top_speed_kmh for tr in bundle.traces)
            for c in bundle.corners:
                cl = pg.InfiniteLine(pos=c.distance, angle=90, movable=False, pen=corner_pen)
                self._plots["speed"].addItem(cl, ignoreBounds=True)
                self._corner_items.append(cl)

                txt = pg.TextItem(text=c.label, color=TEXT_MUTED, anchor=(0.5, 0.0))
                txt.setPos(c.distance, max_spd + 16.0)
                self._plots["speed"].addItem(txt, ignoreBounds=True)
                self._corner_items.append(txt)

        # Legend on Speed plot
        speed_plot = self._plots["speed"]
        if speed_plot.legend is not None:
            speed_plot.legend.scene().removeItem(speed_plot.legend)
            speed_plot.legend = None
        legend = speed_plot.addLegend(offset=(12, 10), labelTextColor=TEXT_PRIMARY)
        legend.setBrush(pg.mkBrush(14, 19, 29, 210))
        legend.setPen(pg.mkPen("#243044"))

        # Plot each trace
        for tr in bundle.traces:
            pen_main = make_pg_pen(tr.color, width=2.2, line_style=tr.line_style)
            pen_thin = make_pg_pen(tr.color, width=1.8, line_style=tr.line_style)

            self._plots["delta"].plot(dist, tr.delta_s, pen=pen_thin)
            self._plots["speed"].plot(dist, tr.speed, pen=pen_main, name=tr.full_label)
            self._plots["throttle"].plot(dist, tr.throttle, pen=pen_thin)
            self._plots["brake"].plot(dist, tr.brake, pen=pen_thin)
            self._plots["gear"].plot(dist, tr.gear, pen=pen_thin)
            self._plots["rpm"].plot(dist, tr.rpm, pen=pen_thin)
            self._plots["drs"].plot(dist, tr.drs, pen=pen_thin)

        # Configure X limits and clean Y ranges
        x_max = float(bundle.track_length_m)
        for key, p in self._plots.items():
            vb = p.getViewBox()
            vb.setLimits(xMin=-20.0, xMax=x_max + 20.0, minXRange=40.0, maxXRange=x_max + 60.0)

        self._apply_default_y_ranges()

    def _apply_default_y_ranges(self) -> None:
        if self._bundle is None:
            return
        traces = self._bundle.traces

        # Delta Time symmetric/padded Y range
        all_deltas = np.concatenate([tr.delta_s for tr in traces])
        d_min, d_max = float(np.nanmin(all_deltas)), float(np.nanmax(all_deltas))
        pad_d = max(0.15, (d_max - d_min) * 0.15)
        self._plots["delta"].setYRange(d_min - pad_d, d_max + pad_d, padding=0.0)

        min_spd = min(tr.min_speed_kmh for tr in traces)
        max_spd = max(tr.top_speed_kmh for tr in traces)
        self._plots["speed"].setYRange(max(0.0, min_spd - 20.0), max_spd + 26.0, padding=0.0)

        self._plots["throttle"].setYRange(-4.0, 105.0, padding=0.0)
        self._plots["brake"].setYRange(-4.0, 105.0, padding=0.0)
        self._plots["gear"].setYRange(0.5, 8.6, padding=0.0)

        all_rpm = np.concatenate([tr.rpm for tr in traces])
        r_min = max(3000.0, float(np.nanmin(all_rpm)) - 600.0)
        r_max = max(12500.0, float(np.nanmax(all_rpm)) + 600.0)
        self._plots["rpm"].setYRange(r_min, r_max, padding=0.0)

        self._plots["drs"].setYRange(-0.18, 1.25, padding=0.0)

    def _refresh_plot_layout(self) -> None:
        """Rebuild visible rows in GraphicsLayoutWidget, X-linking all to the master plot."""
        self.graphics_widget.clear()

        visible_keys = [
            key for key, _lbl, _u, _w in CHANNEL_SPECS if self._channel_checks[key].isChecked()
        ]
        if not visible_keys:
            # Always keep Speed visible if user unchecks everything
            self._channel_checks["speed"].blockSignals(True)
            self._channel_checks["speed"].setChecked(True)
            self._channel_checks["speed"].blockSignals(False)
            visible_keys = ["speed"]

        weights = {k: w for k, _l, _u, w in CHANNEL_SPECS}
        master_plot = self._plots[visible_keys[0]]

        for row_idx, key in enumerate(visible_keys):
            p = self._plots[key]
            self.graphics_widget.addItem(p, row=row_idx, col=0)
            self.graphics_widget.ci.layout.setRowStretchFactor(row_idx, weights[key])

            if row_idx == 0:
                p.setXLink(None)
            else:
                p.setXLink(master_plot)

            is_last = row_idx == len(visible_keys) - 1
            p.getAxis("bottom").setStyle(showValues=is_last)
            p.getAxis("bottom").setLabel("Distanza Tracciato [m]" if is_last else "")

        if self._bundle is not None:
            self._redraw_curves()

    def _on_channel_toggled(self, key: str, _checked: bool) -> None:
        if key == "delta":
            self._user_toggled_delta = True
        self._refresh_plot_layout()

    def reset_zoom(self) -> None:
        """Reset X-axis to full circuit length and restore crisp channel Y-ranges."""
        if self._bundle is None:
            return
        for p in self._plots.values():
            p.setXRange(0.0, float(self._bundle.track_length_m), padding=0.01)
        self._apply_default_y_ranges()

    def set_cursor_index(self, index: int) -> None:
        """Position all vertical crosshairs at sample index and notify synced widgets."""
        if self._bundle is None or len(self._bundle.distance) == 0:
            return
        idx = int(np.clip(index, 0, len(self._bundle.distance) - 1))
        x_pos = float(self._bundle.distance[idx])
        for vline in self._crosshairs.values():
            vline.setPos(x_pos)
            vline.setVisible(True)
        self.cursor_index_changed.emit(idx)

    def export_png(self, target_path: Path) -> None:
        """Export high-resolution PNG image of the telemetry graphics canvas."""
        exporter = pg.exporters.ImageExporter(self.graphics_widget.scene())
        exporter.parameters()["width"] = 1920
        exporter.export(str(target_path))

    def _on_scene_mouse_moved(self, evt: tuple[QPointF]) -> None:
        if self._bundle is None or not evt:
            return
        pos = evt[0]
        for key, p in self._plots.items():
            if not self._channel_checks[key].isChecked():
                continue
            if p.sceneBoundingRect().contains(pos):
                mouse_point = p.vb.mapSceneToView(pos)
                x_m = float(mouse_point.x())
                idx = int(np.searchsorted(self._bundle.distance, x_m))
                self.set_cursor_index(idx)
                break
