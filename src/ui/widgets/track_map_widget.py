"""Interactive 2D vector Circuit Map, Driver Lap Summary Cards, and Live Cursor HUD."""

from __future__ import annotations

import numpy as np
from PySide6.QtCore import QPointF, Qt, Signal
from PySide6.QtGui import QColor
from PySide6.QtWidgets import (
    QButtonGroup,
    QFrame,
    QGridLayout,
    QHBoxLayout,
    QLabel,
    QPushButton,
    QVBoxLayout,
    QWidget,
)
import pyqtgraph as pg

from src.core.models import ComparisonBundle, CornerMarker, DriverTelemetryTrace
from src.ui.theme import (
    BG_CARD,
    BG_INPUT,
    BG_PANEL,
    BORDER,
    TEXT_MUTED,
    TEXT_PRIMARY,
    TEXT_SECONDARY,
    compound_color,
)


def _speed_to_hex(norm_val: float) -> str:
    """Map normalized speed [0..1] to an engineering heatmap (blue -> cyan -> green -> yellow -> red)."""
    stops = [
        (0.00, (59, 130, 246)),   # Slow hairpin blue
        (0.30, (6, 182, 212)),    # Cyan
        (0.55, (34, 197, 94)),    # Medium-fast green
        (0.80, (250, 204, 21)),   # High-speed yellow
        (1.00, (239, 68, 68)),    # Top-speed crimson
    ]
    v = float(np.clip(norm_val, 0.0, 1.0))
    for i in range(len(stops) - 1):
        p0, c0 = stops[i]
        p1, c1 = stops[i + 1]
        if p0 <= v <= p1:
            t = (v - p0) / max(p1 - p0, 1e-6)
            r = int(c0[0] + t * (c1[0] - c0[0]))
            g = int(c0[1] + t * (c1[1] - c0[1]))
            b = int(c0[2] + t * (c1[2] - c0[2]))
            return f"#{r:02X}{g:02X}{b:02X}"
    return "#EF4444"


class TrackMapWidget(QFrame):
    """Right-hand telemetry sidebar: Lap Summary Cards + 2D Circuit Map + Live HUD Readout."""

    track_point_hovered = Signal(int)  # Emits distance grid index when user clicks/drags on track map

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setObjectName("Card")
        self._bundle: ComparisonBundle | None = None
        self._map_mode = "minisectors"  # "minisectors" | "speed" | "braking"
        self._user_picked_mode = False
        self._cursor_idx = 0

        root = QVBoxLayout(self)
        root.setContentsMargins(10, 8, 10, 8)
        root.setSpacing(8)

        # --- 1. Driver Lap Summary Cards ---
        self.cards_container = QWidget()
        self.cards_container.setFixedHeight(80)
        self.cards_layout = QHBoxLayout(self.cards_container)
        self.cards_layout.setContentsMargins(0, 0, 0, 0)
        self.cards_layout.setSpacing(6)
        root.addWidget(self.cards_container)

        # --- 2. Circuit Map Header & Mode Switcher ---
        map_hdr = QHBoxLayout()
        map_hdr.setSpacing(6)

        map_title = QLabel("MAPPA CIRCUITO")
        map_title.setObjectName("SectionTitle")
        map_hdr.addWidget(map_title)

        map_hdr.addStretch(1)

        self.mode_group = QButtonGroup(self)
        self.mode_group.setExclusive(True)

        self.btn_minisec = QPushButton("Mini-Settori")
        self.btn_speed = QPushButton("Velocità")
        self.btn_brake = QPushButton("Frenata")

        for idx, (btn, m_key) in enumerate(
            ((self.btn_minisec, "minisectors"), (self.btn_speed, "speed"), (self.btn_brake, "braking"))
        ):
            btn.setObjectName("ModePill")
            btn.setCheckable(True)
            btn.setCursor(Qt.CursorShape.PointingHandCursor)
            self.mode_group.addButton(btn, idx)
            btn.clicked.connect(lambda _c=False, mk=m_key: self._on_mode_clicked(mk))
            map_hdr.addWidget(btn)

        self.btn_minisec.setChecked(True)
        root.addLayout(map_hdr)

        self.map_legend_lbl = QLabel("Passa il mouse sui grafici o clicca sulla pista per sincronizzare il cursore")
        self.map_legend_lbl.setStyleSheet(f"color: {TEXT_SECONDARY}; font-size: 11px;")
        self.map_legend_lbl.setWordWrap(True)
        root.addWidget(self.map_legend_lbl)

        # --- 2D Vector Track PlotWidget ---
        self.track_plot = pg.PlotWidget()
        self.track_plot.setBackground(BG_INPUT)
        self.track_plot.setMenuEnabled(False)
        self.track_plot.hideButtons()
        self.track_plot.setAspectLocked(True)
        self.track_plot.hideAxis("left")
        self.track_plot.hideAxis("bottom")
        self.track_plot.setMinimumHeight(250)
        root.addWidget(self.track_plot, 1)

        self._car_markers = pg.ScatterPlotItem(size=13, pxMode=True)
        self._car_markers.setZValue(50)

        self._map_click_proxy = pg.SignalProxy(
            self.track_plot.scene().sigMouseClicked,
            rateLimit=30,
            slot=self._on_track_clicked,
        )

        # --- 3. Live Telemetry Cursor HUD ---
        self.hud_frame = QFrame()
        self.hud_frame.setObjectName("HudFrame")
        self.hud_frame.setMinimumHeight(148)
        self.hud_frame.setStyleSheet(
            f"QFrame#HudFrame {{ background-color: {BG_CARD}; border: 1px solid {BORDER}; border-radius: 6px; }}"
        )
        hud_vbox = QVBoxLayout(self.hud_frame)
        hud_vbox.setContentsMargins(10, 8, 10, 8)
        hud_vbox.setSpacing(6)

        self.hud_header_lbl = QLabel("📍 POSIZIONE CURSORE: —")
        self.hud_header_lbl.setStyleSheet("font-weight: 700; font-size: 12px; color: #38BDF8;")
        hud_vbox.addWidget(self.hud_header_lbl)

        self.hud_grid = QGridLayout()
        self.hud_grid.setHorizontalSpacing(10)
        self.hud_grid.setVerticalSpacing(4)
        hud_vbox.addLayout(self.hud_grid)

        root.addWidget(self.hud_frame)

    def set_comparison_bundle(self, bundle: ComparisonBundle) -> None:
        self._bundle = bundle

        # Auto-select Speed heatmap for 1-driver mode, Mini-Sectors for 2-3 drivers (unless user manually chose)
        if not self._user_picked_mode:
            if bundle.is_single_driver:
                self._map_mode = "speed"
                self.btn_speed.setChecked(True)
            else:
                self._map_mode = "minisectors"
                self.btn_minisec.setChecked(True)

        self.btn_minisec.setEnabled(not bundle.is_single_driver)
        if bundle.is_single_driver and self._map_mode == "minisectors":
            self._map_mode = "speed"
            self.btn_speed.setChecked(True)

        self._rebuild_summary_cards()
        self._redraw_track_map()
        self._rebuild_hud_skeleton()
        self.update_cursor_index(0)

    def _rebuild_summary_cards(self) -> None:
        while self.cards_layout.count():
            item = self.cards_layout.takeAt(0)
            w = item.widget()
            if w is not None:
                w.hide()
                w.setParent(None)
                w.deleteLater()

        if self._bundle is None:
            return

        ref_lt = self._bundle.traces[0].lap_time_s
        for idx, tr in enumerate(self._bundle.traces):
            card = QFrame()
            card.setObjectName("SummaryCard")
            card.setFixedHeight(78)
            card.setStyleSheet(
                f"QFrame#SummaryCard {{ background-color: {BG_CARD}; border: 1px solid {BORDER}; "
                f"border-top: 3px solid {tr.color}; border-radius: 6px; }}"
            )
            vbox = QVBoxLayout(card)
            vbox.setContentsMargins(8, 6, 8, 6)
            vbox.setSpacing(2)

            if idx == 0:
                gap_str = "RIF"
                gap_color = "#94A3B8"
            else:
                diff = tr.lap_time_s - ref_lt
                sign = "+" if diff >= 0 else ""
                gap_str = f"{sign}{diff:.3f}s"
                gap_color = "#EF4444" if diff > 0 else "#22C55E"

            top_row = QHBoxLayout()
            drv_lbl = QLabel(f"{tr.short_label}  <span style='color:{TEXT_SECONDARY}; font-size:11px;'>G{tr.lap_number}</span>")
            drv_lbl.setStyleSheet("font-weight: 800; font-size: 13px;")
            top_row.addWidget(drv_lbl)
            top_row.addStretch(1)

            comp_c = compound_color(tr.compound)
            comp_short = tr.compound[:3] if tr.compound != "—" else "—"
            comp_lbl = QLabel(comp_short)
            comp_lbl.setStyleSheet(
                f"color: {comp_c}; font-weight: 800; font-size: 10px; "
                f"border: 1px solid {comp_c}; border-radius: 3px; padding: 1px 4px;"
            )
            top_row.addWidget(comp_lbl)
            vbox.addLayout(top_row)

            lt_lbl = QLabel(
                f"{tr.lap_time_str}  <span style='color:{gap_color}; font-size:11px;'>({gap_str})</span>"
            )
            lt_lbl.setObjectName("HudValue")
            vbox.addWidget(lt_lbl)

            stats_lbl = QLabel(
                f"Vmax {tr.top_speed_kmh:.0f} km/h • FullGas {tr.full_throttle_pct:.0f}%"
            )
            stats_lbl.setStyleSheet(f"color: {TEXT_SECONDARY}; font-size: 11px;")
            vbox.addWidget(stats_lbl)

            self.cards_layout.addWidget(card, 1)

    def _redraw_track_map(self) -> None:
        self.track_plot.clear()
        if self._bundle is None or not self._bundle.traces:
            return

        bundle = self._bundle
        ref = bundle.traces[0]

        # Base dark asphalt ribbon
        asphalt_pen = pg.mkPen(color="#222C3C", width=8.5)
        asphalt_pen.setCapStyle(Qt.PenCapStyle.RoundCap)
        asphalt_pen.setJoinStyle(Qt.PenJoinStyle.RoundJoin)
        asphalt_pen.setCosmetic(True)
        self.track_plot.plot(ref.x, ref.y, pen=asphalt_pen)

        if self._map_mode == "minisectors" and not bundle.is_single_driver:
            counts = [0] * len(bundle.traces)
            for sx, sy, win_slot in zip(
                bundle.minisector_segments_x,
                bundle.minisector_segments_y,
                bundle.minisector_fastest_slot,
            ):
                tr = bundle.traces[win_slot]
                counts[win_slot] += 1
                seg_pen = pg.mkPen(color=QColor(tr.color), width=4.6)
                seg_pen.setCapStyle(Qt.PenCapStyle.RoundCap)
                seg_pen.setCosmetic(True)
                self.track_plot.plot(sx, sy, pen=seg_pen)

            summary_parts = [
                f"<span style='color:{tr.color}; font-weight:700;'>■ {tr.short_label}: {cnt} settori</span>"
                for tr, cnt in zip(bundle.traces, counts)
            ]
            self.map_legend_lbl.setText("Dominanza 25 Mini-Settori:  " + "   ".join(summary_parts))

        elif self._map_mode == "speed":
            # Segment track into ~80 smooth pieces colored by reference speed
            n_seg = 80
            idxs = np.linspace(0, len(ref.x) - 1, num=n_seg + 1, dtype=int)
            v_min, v_max = ref.min_speed_kmh, max(ref.top_speed_kmh, ref.min_speed_kmh + 1.0)
            for i in range(n_seg):
                i0, i1 = int(idxs[i]), min(int(idxs[i + 1]) + 1, len(ref.x))
                v_mean = float(np.mean(ref.speed[i0:i1]))
                norm_v = (v_mean - v_min) / (v_max - v_min)
                seg_pen = pg.mkPen(color=QColor(_speed_to_hex(norm_v)), width=4.6)
                seg_pen.setCapStyle(Qt.PenCapStyle.RoundCap)
                seg_pen.setCosmetic(True)
                self.track_plot.plot(ref.x[i0:i1], ref.y[i0:i1], pen=seg_pen)

            self.map_legend_lbl.setText(
                f"Velocità ({ref.short_label}):  "
                f"<span style='color:#3B82F6;font-weight:700;'>■ Lento ({v_min:.0f} km/h)</span>  →  "
                f"<span style='color:#22C55E;font-weight:700;'>■ Medio</span>  →  "
                f"<span style='color:#EF4444;font-weight:700;'>■ Vmax ({v_max:.0f} km/h)</span>"
            )

        else:  # "braking"
            n_seg = 90
            idxs = np.linspace(0, len(ref.x) - 1, num=n_seg + 1, dtype=int)
            for i in range(n_seg):
                i0, i1 = int(idxs[i]), min(int(idxs[i + 1]) + 1, len(ref.x))
                brk = float(np.mean(ref.brake[i0:i1]))
                thr = float(np.mean(ref.throttle[i0:i1]))
                if brk >= 20.0:
                    c_hex = "#EF4444"  # Braking zone
                elif thr >= 90.0:
                    c_hex = "#10B981"  # Full throttle
                else:
                    c_hex = "#F59E0B"  # Partial throttle / apex coasting
                seg_pen = pg.mkPen(color=QColor(c_hex), width=4.6)
                seg_pen.setCapStyle(Qt.PenCapStyle.RoundCap)
                seg_pen.setCosmetic(True)
                self.track_plot.plot(ref.x[i0:i1], ref.y[i0:i1], pen=seg_pen)

            self.map_legend_lbl.setText(
                f"Input Guida ({ref.short_label}):  "
                "<span style='color:#10B981;font-weight:700;'>■ Full Gas</span>   "
                "<span style='color:#F59E0B;font-weight:700;'>■ Parzializzato/Apex</span>   "
                "<span style='color:#EF4444;font-weight:700;'>■ Staccata/Freno</span>"
            )

        # Start / Finish marker
        sf_scatter = pg.ScatterPlotItem(
            [float(ref.x[0])],
            [float(ref.y[0])],
            symbol="s",
            size=10,
            brush=pg.mkBrush("#FFFFFF"),
            pen=pg.mkPen("#E10600", width=2),
        )
        sf_scatter.setZValue(30)
        self.track_plot.addItem(sf_scatter)

        sf_txt = pg.TextItem("S/F", color="#FFFFFF", anchor=(0.5, 1.3))
        sf_txt.setPos(float(ref.x[0]), float(ref.y[0]))
        self.track_plot.addItem(sf_txt)

        # Corner number labels
        for c in bundle.corners:
            c_txt = pg.TextItem(str(c.number) + c.letter, color=TEXT_MUTED, anchor=(0.5, 0.5))
            c_txt.setPos(c.x, c.y)
            self.track_plot.addItem(c_txt)

        # Live moving car markers
        self.track_plot.addItem(self._car_markers)
        self.track_plot.autoRange(padding=0.08)

    def _rebuild_hud_skeleton(self) -> None:
        while self.hud_grid.count():
            item = self.hud_grid.takeAt(0)
            w = item.widget()
            if w is not None:
                w.hide()
                w.setParent(None)
                w.deleteLater()

        self._hud_cells: dict[tuple[int, str], QLabel] = {}
        if self._bundle is None:
            return

        row_defs = [
            ("delta", "Δ Time"),
            ("speed", "Velocità"),
            ("pedals", "Gas / Freno"),
            ("gear_rpm", "Marcia / RPM"),
            ("drs", "DRS"),
        ]

        hdr_param = QLabel("CANALE")
        hdr_param.setObjectName("MutedLabel")
        self.hud_grid.addWidget(hdr_param, 0, 0)

        for col_idx, tr in enumerate(self._bundle.traces, start=1):
            drv_hdr = QLabel(f"● {tr.short_label}")
            drv_hdr.setStyleSheet(f"color: {tr.color}; font-weight: 800; font-size: 12px;")
            self.hud_grid.addWidget(drv_hdr, 0, col_idx)

        for r_idx, (r_key, r_title) in enumerate(row_defs, start=1):
            if r_key == "delta" and self._bundle.is_single_driver:
                continue
            t_lbl = QLabel(r_title)
            t_lbl.setStyleSheet(f"color: {TEXT_SECONDARY}; font-size: 12px;")
            self.hud_grid.addWidget(t_lbl, r_idx, 0)

            for s_idx in range(len(self._bundle.traces)):
                val_lbl = QLabel("—")
                val_lbl.setObjectName("HudValue")
                self.hud_grid.addWidget(val_lbl, r_idx, s_idx + 1)
                self._hud_cells[(s_idx, r_key)] = val_lbl

    def update_cursor_index(self, idx: int) -> None:
        """Move live car markers on the 2D circuit and update all HUD values at 60 FPS."""
        if self._bundle is None or not self._bundle.traces:
            return

        bundle = self._bundle
        i = int(np.clip(idx, 0, len(bundle.distance) - 1))
        self._cursor_idx = i
        dist_m = float(bundle.distance[i])

        nearest_corner = self._find_nearest_corner(dist_m, bundle.corners)
        corner_hint = f"  •  {nearest_corner}" if nearest_corner else ""
        self.hud_header_lbl.setText(f"📍 DISTANZA: {dist_m:,.0f} m{corner_hint}")

        # Update moving car dots on circuit map
        spots = []
        for tr in bundle.traces:
            spots.append(
                {
                    "pos": (float(tr.x[i]), float(tr.y[i])),
                    "brush": pg.mkBrush(QColor(tr.color)),
                    "pen": pg.mkPen("#FFFFFF", width=2.0),
                    "size": 13 if tr.slot_index == 0 else 11,
                }
            )
        self._car_markers.setData(spots)

        # Update HUD numeric readouts
        for s_idx, tr in enumerate(bundle.traces):
            if (s_idx, "delta") in self._hud_cells:
                lbl_d = self._hud_cells[(s_idx, "delta")]
                if s_idx == 0:
                    lbl_d.setText("RIF (0.000s)")
                    lbl_d.setStyleSheet(f"color: {TEXT_SECONDARY}; font-family: Consolas; font-weight: 700;")
                else:
                    dv = float(tr.delta_s[i])
                    sign = "+" if dv >= 0 else ""
                    c_d = "#EF4444" if dv > 0.005 else ("#22C55E" if dv < -0.005 else TEXT_PRIMARY)
                    lbl_d.setText(f"{sign}{dv:.3f}s")
                    lbl_d.setStyleSheet(f"color: {c_d}; font-family: Consolas; font-weight: 700;")

            self._hud_cells[(s_idx, "speed")].setText(f"{tr.speed[i]:.0f} km/h")
            self._hud_cells[(s_idx, "pedals")].setText(f"{tr.throttle[i]:.0f}% / {tr.brake[i]:.0f}%")
            self._hud_cells[(s_idx, "gear_rpm")].setText(f"{int(tr.gear[i])}ª • {tr.rpm[i]:,.0f}")

            drs_open = tr.drs[i] >= 0.5
            drs_lbl = self._hud_cells[(s_idx, "drs")]
            drs_lbl.setText("APERTO" if drs_open else "CHIUSO")
            drs_lbl.setStyleSheet(
                f"color: {'#22C55E' if drs_open else TEXT_MUTED}; font-family: Consolas; font-weight: 700;"
            )

    @staticmethod
    def _find_nearest_corner(dist_m: float, corners: list[CornerMarker]) -> str:
        if not corners:
            return ""
        closest = min(corners, key=lambda c: abs(c.distance - dist_m))
        diff = dist_m - closest.distance
        if abs(diff) <= 95.0:
            return f"Curva {closest.label}"
        return ""

    def _on_mode_clicked(self, mode_key: str) -> None:
        self._user_picked_mode = True
        self._map_mode = mode_key
        self._redraw_track_map()
        self.update_cursor_index(self._cursor_idx)

    def _on_track_clicked(self, evt: tuple) -> None:
        """Snap telemetry cursor to the clicked location on the 2D circuit."""
        if self._bundle is None or not self._bundle.traces or not evt:
            return
        mouse_evt = evt[0]
        scene_pos: QPointF = mouse_evt.scenePos()
        if not self.track_plot.sceneBoundingRect().contains(scene_pos):
            return
        view_pt = self.track_plot.plotItem.vb.mapSceneToView(scene_pos)
        mx, my = float(view_pt.x()), float(view_pt.y())
        ref = self._bundle.traces[0]
        d2 = (ref.x - mx) ** 2 + (ref.y - my) ** 2
        nearest_idx = int(np.argmin(d2))
        self.track_point_hovered.emit(nearest_idx)
