"""Top control bar for Season/GP/Session loading and 1, 2, or 3 Driver/Lap selection."""

from __future__ import annotations

from PySide6.QtCore import Qt, Signal
from PySide6.QtWidgets import (
    QButtonGroup,
    QComboBox,
    QFrame,
    QHBoxLayout,
    QLabel,
    QPushButton,
    QSizePolicy,
    QVBoxLayout,
    QWidget,
)

from src.core.models import DriverInfo, EventItem, LapSelection
from src.core.session_manager import get_supported_seasons

NONE_DRIVER_CODE = "__NONE__"


class DriverSlotSelector(QFrame):
    """Compact driver + lap selector card for one slot (Slot 1 mandatory, Slots 2 & 3 optional)."""

    selection_changed = Signal()

    def __init__(self, slot_index: int, title: str, optional: bool = False, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setObjectName("DriverSlotCard")
        self.slot_index = slot_index
        self.optional = optional
        self._drivers_map: dict[str, DriverInfo] = {}
        self._updating = False

        layout = QHBoxLayout(self)
        layout.setContentsMargins(8, 5, 8, 5)
        layout.setSpacing(6)

        self.color_dot = QLabel("●")
        self.color_dot.setStyleSheet("color: #64748B; font-size: 15px; font-weight: bold;")
        layout.addWidget(self.color_dot)

        self.title_lbl = QLabel(title)
        self.title_lbl.setObjectName("MutedLabel")
        layout.addWidget(self.title_lbl)

        self.driver_combo = QComboBox()
        self.driver_combo.setMinimumWidth(165)
        self.driver_combo.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
        layout.addWidget(self.driver_combo, 2)

        self.lap_combo = QComboBox()
        self.lap_combo.setMinimumWidth(155)
        self.lap_combo.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
        layout.addWidget(self.lap_combo, 2)

        self.driver_combo.currentIndexChanged.connect(self._on_driver_changed)
        self.lap_combo.currentIndexChanged.connect(self._on_lap_changed)

        self.setEnabled(False)

    def populate_drivers(self, drivers: list[DriverInfo], default_index: int | None = None) -> None:
        """Load session drivers into the combo box."""
        self._updating = True
        self._drivers_map = {d.code: d for d in drivers}
        self.driver_combo.clear()

        if self.optional:
            self.driver_combo.addItem("— Nessuno —", NONE_DRIVER_CODE)

        for drv in drivers:
            time_hint = f" ({drv.fastest_lap_str})" if drv.fastest_lap_s else ""
            label = f"{drv.code} — {drv.team_name}{time_hint}"
            self.driver_combo.addItem(label, drv.code)

        self.setEnabled(bool(drivers))

        if drivers:
            if default_index is not None:
                combo_idx = default_index + (1 if self.optional else 0)
                if 0 <= combo_idx < self.driver_combo.count():
                    self.driver_combo.setCurrentIndex(combo_idx)
                else:
                    self.driver_combo.setCurrentIndex(0)
            else:
                self.driver_combo.setCurrentIndex(0)

        self._refresh_laps_for_current_driver()
        self._updating = False

    def set_active_enabled(self, active: bool, fallback_driver_idx: int = 0) -> None:
        """Activate or clear an optional slot according to 1 / 2 / 3 driver mode."""
        if not self.optional:
            return
        self._updating = True
        if not active:
            self.driver_combo.setCurrentIndex(0)  # NONE_DRIVER_CODE
            self.setVisible(False)
        else:
            self.setVisible(True)
            if self.driver_combo.currentData() == NONE_DRIVER_CODE and self.driver_combo.count() > 1:
                target_idx = min(fallback_driver_idx + 1, self.driver_combo.count() - 1)
                self.driver_combo.setCurrentIndex(max(1, target_idx))
        self._refresh_laps_for_current_driver()
        self._updating = False

    def set_badge_color(self, hex_color: str) -> None:
        self.color_dot.setStyleSheet(f"color: {hex_color}; font-size: 15px; font-weight: bold;")

    def current_selection(self) -> LapSelection | None:
        code = self.driver_combo.currentData()
        if not code or code == NONE_DRIVER_CODE:
            return None
        lap_data = self.lap_combo.currentData()
        lap_num = int(lap_data) if lap_data is not None else None
        return LapSelection(driver_code=str(code), lap_number=lap_num, slot_index=self.slot_index)

    def _refresh_laps_for_current_driver(self) -> None:
        code = self.driver_combo.currentData()
        self.lap_combo.blockSignals(True)
        self.lap_combo.clear()

        if not code or code == NONE_DRIVER_CODE or code not in self._drivers_map:
            self.lap_combo.addItem("—", None)
            self.lap_combo.setEnabled(False)
            self.set_badge_color("#475569")
            self.lap_combo.blockSignals(False)
            return

        drv = self._drivers_map[code]
        self.set_badge_color(drv.primary_color)
        self.lap_combo.setEnabled(True)

        pb_text = f"⚡ Giro Veloce ({drv.fastest_lap_str})"
        self.lap_combo.addItem(pb_text, None)

        for lap_num, lt_str, comp, is_pb in drv.available_laps:
            star = " ★" if is_pb else ""
            comp_short = f" [{comp[0]}]" if comp and comp != "—" else ""
            self.lap_combo.addItem(f"Giro {lap_num:02d} — {lt_str}{comp_short}{star}", lap_num)

        self.lap_combo.setCurrentIndex(0)
        self.lap_combo.blockSignals(False)

    def _on_driver_changed(self) -> None:
        if self._updating:
            return
        self._refresh_laps_for_current_driver()
        self.selection_changed.emit()

    def _on_lap_changed(self) -> None:
        if self._updating:
            return
        self.selection_changed.emit()


class SessionSelectorBar(QFrame):
    """Two-row Pitwall control bar: Season/GP/Session loader + 1/2/3 Driver Telemetry selector."""

    year_changed = Signal(int)
    load_session_requested = Signal(int, int, str)  # (year, round_number, session_key)
    telemetry_comparison_changed = Signal(list)     # list[LapSelection]
    export_png_requested = Signal()
    export_csv_requested = Signal()
    f1_auth_requested = Signal()

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setObjectName("HeaderBar")
        self._events: list[EventItem] = []
        self._drivers: list[DriverInfo] = []
        self._suppress_emit = False

        root = QVBoxLayout(self)
        root.setContentsMargins(12, 10, 12, 10)
        root.setSpacing(8)

        # --- ROW 1: Season, Grand Prix, Session, Load Button, Export Buttons ---
        row1 = QHBoxLayout()
        row1.setSpacing(10)

        brand = QLabel("🏎️  F1 TELEMETRY STUDIO")
        brand.setStyleSheet("font-size: 14px; font-weight: 800; color: #FFFFFF; letter-spacing: 0.8px;")
        row1.addWidget(brand)

        row1.addSpacing(8)

        lbl_year = QLabel("STAGIONE")
        lbl_year.setObjectName("MutedLabel")
        row1.addWidget(lbl_year)

        self.year_combo = QComboBox()
        self.year_combo.setFixedWidth(88)
        seasons = get_supported_seasons()
        for y in seasons:
            self.year_combo.addItem(str(y), y)
        # Default to 2024 as a guaranteed complete reference season on first boot if desired, or latest
        idx_2024 = self.year_combo.findData(2024)
        if idx_2024 >= 0 and seasons[0] >= 2026:
            # Keep latest year selected if user wants, or 2025/2024; let's select 2025 if present else 2024
            idx_2025 = self.year_combo.findData(2025)
            self.year_combo.setCurrentIndex(idx_2025 if idx_2025 >= 0 else idx_2024)
        row1.addWidget(self.year_combo)

        lbl_gp = QLabel("GRAN PREMIO")
        lbl_gp.setObjectName("MutedLabel")
        row1.addWidget(lbl_gp)

        self.event_combo = QComboBox()
        self.event_combo.setMinimumWidth(250)
        self.event_combo.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
        row1.addWidget(self.event_combo, 2)

        lbl_ses = QLabel("SESSIONE")
        lbl_ses.setObjectName("MutedLabel")
        row1.addWidget(lbl_ses)

        self.session_combo = QComboBox()
        self.session_combo.setMinimumWidth(175)
        row1.addWidget(self.session_combo, 1)

        self.load_btn = QPushButton("CARICA SESSIONE")
        self.load_btn.setObjectName("PrimaryButton")
        self.load_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        row1.addWidget(self.load_btn)

        row1.addStretch(1)

        self.export_png_btn = QPushButton("📷 PNG")
        self.export_png_btn.setToolTip("Esporta i grafici telemetrici correnti in un'immagine PNG ad alta risoluzione")
        self.export_png_btn.setEnabled(False)
        row1.addWidget(self.export_png_btn)

        self.export_csv_btn = QPushButton("📄 CSV")
        self.export_csv_btn.setToolTip("Esporta i dati telemetrici allineati in formato CSV")
        self.export_csv_btn.setEnabled(False)
        row1.addWidget(self.export_csv_btn)

        self.auth_btn = QPushButton("🔑 F1 TV")
        self.auth_btn.setToolTip(
            "Stagioni 2023-oggi attive gratis via OpenF1 • Clicca per collegare un account F1 TV (archivio 2018-2022)"
        )
        self.auth_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        row1.addWidget(self.auth_btn)

        root.addLayout(row1)

        # --- ROW 2: Mode Selector (1 / 2 / 3 Drivers) + Driver Slot Cards ---
        row2 = QHBoxLayout()
        row2.setSpacing(8)

        mode_lbl = QLabel("MODALITÀ:")
        mode_lbl.setObjectName("MutedLabel")
        row2.addWidget(mode_lbl)

        self.mode_group = QButtonGroup(self)
        self.mode_group.setExclusive(True)

        self.btn_mode_1 = QPushButton("1 Pilota")
        self.btn_mode_2 = QPushButton("2 Piloti")
        self.btn_mode_3 = QPushButton("3 Piloti")

        for idx_m, btn in enumerate((self.btn_mode_1, self.btn_mode_2, self.btn_mode_3), start=1):
            btn.setObjectName("ModePill")
            btn.setCheckable(True)
            btn.setCursor(Qt.CursorShape.PointingHandCursor)
            self.mode_group.addButton(btn, idx_m)
            row2.addWidget(btn)

        self.btn_mode_2.setChecked(True)

        self.slot1 = DriverSlotSelector(0, "P1 (RIF)", optional=False)
        self.slot2 = DriverSlotSelector(1, "P2", optional=True)
        self.slot3 = DriverSlotSelector(2, "P3", optional=True)
        self.slot3.setVisible(False)

        row2.addWidget(self.slot1, 1)
        row2.addWidget(self.slot2, 1)
        row2.addWidget(self.slot3, 1)

        root.addLayout(row2)

        # Connect signals
        self.year_combo.currentIndexChanged.connect(self._on_year_combo_changed)
        self.event_combo.currentIndexChanged.connect(self._on_event_combo_changed)
        self.load_btn.clicked.connect(self._on_load_clicked)
        self.mode_group.idClicked.connect(self._on_mode_changed)

        self.slot1.selection_changed.connect(self._emit_telemetry_selection)
        self.slot2.selection_changed.connect(self._emit_telemetry_selection)
        self.slot3.selection_changed.connect(self._emit_telemetry_selection)

        self.export_png_btn.clicked.connect(self.export_png_requested.emit)
        self.export_csv_btn.clicked.connect(self.export_csv_requested.emit)
        self.auth_btn.clicked.connect(self.f1_auth_requested.emit)

    def current_year(self) -> int:
        return int(self.year_combo.currentData())

    def set_loading_state(self, loading: bool) -> None:
        self.year_combo.setEnabled(not loading)
        self.event_combo.setEnabled(not loading and bool(self._events))
        self.session_combo.setEnabled(not loading and bool(self._events))
        self.load_btn.setEnabled(not loading and bool(self._events))
        self.load_btn.setText("CARICAMENTO..." if loading else "CARICA SESSIONE")

    def set_events(self, events: list[EventItem]) -> None:
        self._events = events
        self.event_combo.blockSignals(True)
        self.event_combo.clear()

        for ev in events:
            self.event_combo.addItem(f"R{ev.round_number:02d}  •  {ev.event_name} ({ev.location})", ev)

        # Default to Monza (Italy) if present, else last completed round
        target_idx = max(0, len(events) - 1)
        for i, ev in enumerate(events):
            if "italian" in ev.event_name.lower() or "monza" in ev.location.lower():
                target_idx = i
                break

        if events:
            self.event_combo.setCurrentIndex(target_idx)
        self.event_combo.blockSignals(False)
        self._populate_sessions_for_current_event()
        self.event_combo.setEnabled(bool(events))
        self.session_combo.setEnabled(bool(events))
        self.load_btn.setEnabled(bool(events))

    def set_drivers(self, drivers: list[DriverInfo]) -> None:
        """Populate driver slots after a session finishes loading."""
        self._suppress_emit = True
        self._drivers = drivers
        mode = self.mode_group.checkedId()  # 1, 2, or 3

        self.slot1.populate_drivers(drivers, default_index=0)
        self.slot2.populate_drivers(drivers, default_index=1 if len(drivers) > 1 else 0)
        self.slot3.populate_drivers(drivers, default_index=2 if len(drivers) > 2 else 0)

        self.slot2.set_active_enabled(mode >= 2, fallback_driver_idx=1 if len(drivers) > 1 else 0)
        self.slot3.set_active_enabled(mode >= 3, fallback_driver_idx=2 if len(drivers) > 2 else 0)

        self.export_png_btn.setEnabled(bool(drivers))
        self.export_csv_btn.setEnabled(bool(drivers))
        self._suppress_emit = False

        if drivers:
            self._emit_telemetry_selection()

    def active_selections(self) -> list[LapSelection]:
        selections: list[LapSelection] = []
        for slot in (self.slot1, self.slot2, self.slot3):
            if slot.isVisible():
                sel = slot.current_selection()
                if sel is not None:
                    selections.append(sel)
        return selections

    def update_resolved_colors(self, colors_by_slot: list[str]) -> None:
        """Sync badge dots with disambiguated trace colors (e.g. when comparing teammates)."""
        active_slots = [s for s in (self.slot1, self.slot2, self.slot3) if s.isVisible() and s.current_selection() is not None]
        for slot_widget, hex_c in zip(active_slots, colors_by_slot):
            slot_widget.set_badge_color(hex_c)

    def _on_year_combo_changed(self) -> None:
        self.year_changed.emit(self.current_year())

    def _on_event_combo_changed(self) -> None:
        self._populate_sessions_for_current_event()

    def _populate_sessions_for_current_event(self) -> None:
        self.session_combo.clear()
        ev: EventItem | None = self.event_combo.currentData()
        if not ev:
            return
        qual_idx = len(ev.sessions) - 1
        for i, (s_key, s_label) in enumerate(ev.sessions):
            self.session_combo.addItem(s_label, s_key)
            if s_key == "Qualifying":
                qual_idx = i
        if ev.sessions:
            self.session_combo.setCurrentIndex(qual_idx)

    def _on_load_clicked(self) -> None:
        ev: EventItem | None = self.event_combo.currentData()
        s_key = self.session_combo.currentData()
        if not ev or not s_key:
            return
        self.load_session_requested.emit(self.current_year(), ev.round_number, str(s_key))

    def _on_mode_changed(self, mode_id: int) -> None:
        self._suppress_emit = True
        n_drv = len(self._drivers)
        self.slot2.set_active_enabled(mode_id >= 2, fallback_driver_idx=1 if n_drv > 1 else 0)
        self.slot3.set_active_enabled(mode_id >= 3, fallback_driver_idx=2 if n_drv > 2 else 0)
        self._suppress_emit = False
        if self._drivers:
            self._emit_telemetry_selection()

    def _emit_telemetry_selection(self) -> None:
        if self._suppress_emit:
            return
        sels = self.active_selections()
        # Keep mode pills visually in sync if user manually picks "— Nessuno —"
        if len(sels) == 1 and not self.btn_mode_1.isChecked():
            self.btn_mode_1.setChecked(True)
            self.slot2.setVisible(False)
            self.slot3.setVisible(False)
        if sels:
            self.telemetry_comparison_changed.emit(sels)
