"""Main Desktop Window orchestrating FastF1 workers, telemetry charts, circuit map, and exports."""

from __future__ import annotations

from pathlib import Path
import re
from typing import Any

import numpy as np
import pandas as pd
from PySide6.QtCore import Qt, QThreadPool
from PySide6.QtWidgets import (
    QFileDialog,
    QLabel,
    QMainWindow,
    QMessageBox,
    QProgressBar,
    QPushButton,
    QSplitter,
    QStatusBar,
    QTabWidget,
    QVBoxLayout,
    QWidget,
)

from src.core.cache_manager import clear_cache, get_active_cache_dir, get_cache_size_mb
from src.core.f1_auth import has_valid_f1tv_token
from src.core.models import ComparisonBundle, DriverInfo, DriverPaceSeries, EventItem, LapSelection
from src.core.session_manager import fetch_season_events, load_f1_session
from src.core.telemetry_processor import build_pace_and_stints, build_telemetry_comparison
from src.core.workers import TaskWorker
from src.ui.widgets.f1_login_dialog import F1LoginDialog
from src.ui.widgets.session_bar import SessionSelectorBar
from src.ui.widgets.stint_pace_widget import StintPaceWidget
from src.ui.widgets.telemetry_canvas import TelemetryCanvas
from src.ui.widgets.track_map_widget import TrackMapWidget


class MainWindow(QMainWindow):
    """F1 Telemetry Studio native Qt6 Pitwall MainWindow."""

    def __init__(self, auto_fetch_calendar: bool = True) -> None:
        super().__init__()
        self.setWindowTitle("F1 Telemetry Studio — FastF1 Pitwall Desktop")
        self.resize(1520, 920)
        self.setMinimumSize(1120, 720)

        self.thread_pool = QThreadPool.globalInstance()
        self._active_session: Any = None
        self._drivers_map: dict[str, DriverInfo] = {}
        self._weather_summary: str = ""
        self._current_bundle: ComparisonBundle | None = None
        self._fallback_year_attempted = False
        self._comparison_req_id = 0
        # Strong Python references to active QRunnables so PySide6 never GCs WorkerSignals mid-task
        self._active_workers: set[TaskWorker] = set()

        # Central container
        central = QWidget()
        self.setCentralWidget(central)
        main_vbox = QVBoxLayout(central)
        main_vbox.setContentsMargins(10, 10, 10, 6)
        main_vbox.setSpacing(8)

        # 1. Top Selector Bar
        self.session_bar = SessionSelectorBar()
        main_vbox.addWidget(self.session_bar)

        # 2. Main Tabbed Workspace
        self.tabs = QTabWidget()

        # Tab 1: Telemetry Stack (Left) + Circuit Map & Live HUD (Right)
        self.telemetry_splitter = QSplitter(Qt.Orientation.Horizontal)
        self.telemetry_canvas = TelemetryCanvas()
        self.track_map = TrackMapWidget()

        self.telemetry_splitter.addWidget(self.telemetry_canvas)
        self.telemetry_splitter.addWidget(self.track_map)
        self.telemetry_splitter.setStretchFactor(0, 68)
        self.telemetry_splitter.setStretchFactor(1, 32)
        self.telemetry_splitter.setSizes([1020, 460])

        self.tabs.addTab(self.telemetry_splitter, "📈  Telemetria Sul Giro && Circuito")

        # Tab 2: Race Pace, Tyre Stints & Purple Sectors
        self.stint_pace_widget = StintPaceWidget()
        self.tabs.addTab(self.stint_pace_widget, "🛞  Passo Sessione, Stint && Settori")

        main_vbox.addWidget(self.tabs, 1)

        # 3. Status Bar with Async Progress & Cache Management
        self._build_status_bar()

        # Bi-directional 60 FPS cursor sync between Telemetry Charts & 2D Circuit Map
        self.telemetry_canvas.cursor_index_changed.connect(self.track_map.update_cursor_index)
        self.track_map.track_point_hovered.connect(self.telemetry_canvas.set_cursor_index)

        # Session bar signals
        self.session_bar.year_changed.connect(self.fetch_calendar_for_year)
        self.session_bar.load_session_requested.connect(self.load_selected_session)
        self.session_bar.telemetry_comparison_changed.connect(self.compute_comparison)
        self.session_bar.export_png_requested.connect(self.export_telemetry_png)
        self.session_bar.export_csv_requested.connect(self.export_telemetry_csv)
        self.session_bar.f1_auth_requested.connect(self._open_f1_auth_dialog)
        self._refresh_auth_button_badge()

        if auto_fetch_calendar:
            self.fetch_calendar_for_year(self.session_bar.current_year())

    def _build_status_bar(self) -> None:
        status = QStatusBar()
        self.setStatusBar(status)

        self.status_lbl = QLabel("Pronto — seleziona Stagione, Gran Premio e Sessione per iniziare.")
        status.addWidget(self.status_lbl, 1)

        self.progress_bar = QProgressBar()
        self.progress_bar.setRange(0, 0)  # Indeterminate smooth pulse
        self.progress_bar.setFixedWidth(160)
        self.progress_bar.setVisible(False)
        status.addPermanentWidget(self.progress_bar)

        self.cache_lbl = QLabel("")
        self.cache_lbl.setStyleSheet("color: #94A3B8; padding: 0 10px; font-size: 12px;")
        status.addPermanentWidget(self.cache_lbl)

        self.clear_cache_btn = QPushButton("Svuota Cache")
        self.clear_cache_btn.setStyleSheet("padding: 2px 8px; font-size: 11px;")
        self.clear_cache_btn.clicked.connect(self._on_clear_cache_clicked)
        status.addPermanentWidget(self.clear_cache_btn)

        self._refresh_cache_badge()

    def _refresh_cache_badge(self) -> None:
        mb = get_cache_size_mb()
        cache_dir = get_active_cache_dir()
        self.cache_lbl.setText(f"Cache FastF1: {mb:.1f} MB")
        self.cache_lbl.setToolTip(f"Percorso cache locale: {cache_dir}")

    def _set_busy(self, busy: bool, message: str = "") -> None:
        self.progress_bar.setVisible(busy)
        if message:
            self.status_lbl.setText(message)

    def _start_worker(self, worker: TaskWorker) -> None:
        """Keep a strong reference to worker until finished so Qt signals are never GC'd."""
        self._active_workers.add(worker)
        worker.signals.finished.connect(lambda w=worker: self._active_workers.discard(w))
        self.thread_pool.start(worker)

    def _refresh_auth_button_badge(self) -> None:
        valid, msg = has_valid_f1tv_token()
        self.session_bar.auth_btn.setText("🔑 F1 TV ✓" if valid else "🔑 F1 TV")
        self.session_bar.auth_btn.setToolTip(msg)

    def _open_f1_auth_dialog(self) -> None:
        dlg = F1LoginDialog(self)
        dlg.exec()
        self._refresh_auth_button_badge()

    # ------------------------------------------------------------------
    # Async Worker Flows
    # ------------------------------------------------------------------
    def fetch_calendar_for_year(self, year: int) -> None:
        """Fetch Grand Prix calendar for selected season in background."""
        self._set_busy(True, f"Caricamento calendario F1 {year} in corso...")
        self.session_bar.set_loading_state(True)

        worker = TaskWorker(fetch_season_events, year)
        worker.signals.result.connect(lambda events, y=year: self._on_calendar_loaded(y, events))
        worker.signals.error.connect(self._on_worker_error)
        worker.signals.finished.connect(lambda: self._set_busy(False))
        self._start_worker(worker)

    def _on_calendar_loaded(self, year: int, events: list[EventItem]) -> None:
        if not events and not self._fallback_year_attempted and year > 2024:
            # Automatically fall back to previous completed season if current season hasn't started
            self._fallback_year_attempted = True
            idx_prev = self.session_bar.year_combo.findData(year - 1)
            if idx_prev >= 0:
                self.session_bar.year_combo.setCurrentIndex(idx_prev)
                return

        self.session_bar.set_events(events)
        self.session_bar.set_loading_state(False)
        self._refresh_cache_badge()
        if events:
            self.status_lbl.setText(
                f"Calendario {year} caricato ({len(events)} Gran Premi disponibili). Premi CARICA SESSIONE."
            )
        else:
            self.status_lbl.setText(f"Nessun evento completato trovato per la stagione {year}.")

    def load_selected_session(self, year: int, round_number: int, session_key: str) -> None:
        """Load full FastF1 session telemetry & laps asynchronously."""
        self.session_bar.set_loading_state(True)
        self._set_busy(True, f"Connessione a FastF1: {year} Round {round_number} ({session_key})...")

        worker = TaskWorker(
            load_f1_session,
            year,
            round_number,
            session_key,
            accepts_progress=True,
        )
        worker.signals.progress.connect(self.status_lbl.setText)
        worker.signals.result.connect(self._on_session_loaded)
        worker.signals.error.connect(self._on_session_error)
        self._start_worker(worker)

    def _on_session_loaded(self, payload: tuple[Any, list[DriverInfo], str]) -> None:
        session, drivers_list, weather_str = payload
        self._active_session = session
        self._drivers_map = {d.code: d for d in drivers_list}
        self._weather_summary = weather_str

        self.session_bar.set_loading_state(False)
        self._set_busy(False, f"Sessione caricata ({len(drivers_list)} piloti con telemetria valida).")
        self._refresh_cache_badge()
        self.session_bar.set_drivers(drivers_list)

    def _on_session_error(self, short_msg: str, full_tb: str) -> None:
        self.session_bar.set_loading_state(False)
        self._set_busy(False, f"Errore durante il caricamento sessione: {short_msg}")
        self._show_error_dialog("Errore Caricamento Sessione FastF1", short_msg, full_tb)

    def compute_comparison(self, selections: list[LapSelection]) -> None:
        """Align telemetry & build pace charts for 1, 2, or 3 selected driver laps."""
        if self._active_session is None or not selections:
            return

        labels = ", ".join(
            f"{s.driver_code} ({'Best' if s.lap_number is None else f'G{s.lap_number}'})"
            for s in selections
        )
        self._set_busy(True, f"Elaborazione telemetria ad alta risoluzione per: {labels}...")

        def _compute_job() -> tuple[ComparisonBundle, list[DriverPaceSeries]]:
            bundle = build_telemetry_comparison(
                session=self._active_session,
                selections=selections,
                drivers_map=self._drivers_map,
                weather_summary=self._weather_summary,
            )
            pace = build_pace_and_stints(
                session=self._active_session,
                driver_codes=[s.driver_code for s in selections],
                drivers_map=self._drivers_map,
            )
            return bundle, pace

        self._comparison_req_id += 1
        req_id = self._comparison_req_id

        worker = TaskWorker(_compute_job)
        worker.signals.result.connect(
            lambda payload, rid=req_id: self._on_comparison_ready(payload, rid)
        )
        worker.signals.error.connect(self._on_worker_error)
        self._start_worker(worker)

    def _on_comparison_ready(
        self,
        payload: tuple[ComparisonBundle, list[DriverPaceSeries]],
        req_id: int | None = None,
    ) -> None:
        if req_id is not None and req_id != self._comparison_req_id:
            return
        bundle, pace_series = payload
        self._current_bundle = bundle

        # Sync disambiguated colors (e.g. teammates) back to top selector badges
        self.session_bar.update_resolved_colors([tr.color for tr in bundle.traces])

        self.telemetry_canvas.set_comparison_bundle(bundle)
        self.track_map.set_comparison_bundle(bundle)
        self.stint_pace_widget.set_pace_series(pace_series)

        mode_desc = (
            f"Analisi Singola ({bundle.traces[0].short_label})"
            if bundle.is_single_driver
            else " vs ".join(tr.short_label for tr in bundle.traces)
        )
        self._set_busy(
            False,
            f"Telemetria pronta: {mode_desc}  •  Tracciato {bundle.track_length_m:,.0f} m  •  Scorri sui grafici per l'HUD live.",
        )

    def _on_worker_error(self, short_msg: str, full_tb: str) -> None:
        self.session_bar.set_loading_state(False)
        self._set_busy(False, f"Errore: {short_msg}")
        self._show_error_dialog("Errore Elaborazione Dati", short_msg, full_tb)

    # ------------------------------------------------------------------
    # Exports & Cache Utilities
    # ------------------------------------------------------------------
    def _default_export_stem(self) -> Path:
        exports_dir = Path.cwd() / "exports"
        exports_dir.mkdir(parents=True, exist_ok=True)
        if self._current_bundle is None:
            return exports_dir / "f1_telemetry"
        slug = re.sub(r"[^A-Za-z0-9_-]+", "_", self._current_bundle.session_title).strip("_")
        drivers_slug = "_vs_".join(tr.short_label.replace(" ", "") for tr in self._current_bundle.traces)
        return exports_dir / f"{slug}_{drivers_slug}"

    def export_telemetry_png(self) -> None:
        if self._current_bundle is None:
            return
        default_file = str(self._default_export_stem().with_suffix(".png"))
        path_str, _ = QFileDialog.getSaveFileName(
            self,
            "Esporta Grafici Telemetrici in PNG",
            default_file,
            "Immagine PNG (*.png)",
        )
        if not path_str:
            return
        try:
            self.telemetry_canvas.export_png(Path(path_str))
            self.status_lbl.setText(f"Immagine PNG esportata con successo: {path_str}")
        except Exception as exc:
            QMessageBox.critical(self, "Errore Esportazione PNG", str(exc))

    def export_telemetry_csv(self) -> None:
        if self._current_bundle is None:
            return
        default_file = str(self._default_export_stem().with_suffix(".csv"))
        path_str, _ = QFileDialog.getSaveFileName(
            self,
            "Esporta Dati Telemetrici Allineati in CSV",
            default_file,
            "File CSV (*.csv)",
        )
        if not path_str:
            return

        try:
            self._write_bundle_csv(Path(path_str))
            self.status_lbl.setText(f"CSV telemetrico esportato con successo: {path_str}")
        except Exception as exc:
            QMessageBox.critical(self, "Errore Esportazione CSV", str(exc))

    def _write_bundle_csv(self, target_path: Path) -> None:
        if self._current_bundle is None:
            raise ValueError("Nessun dato telemetrico attivo da esportare.")
        b = self._current_bundle
        cols: dict[str, Any] = {"Distance_m": np.round(b.distance, 2)}
        for tr in b.traces:
            p = tr.short_label.replace(" ", "_")
            cols[f"{p}_Speed_kmh"] = np.round(tr.speed, 2)
            cols[f"{p}_Throttle_pct"] = np.round(tr.throttle, 1)
            cols[f"{p}_Brake_pct"] = np.round(tr.brake, 1)
            cols[f"{p}_Gear"] = tr.gear.astype(int)
            cols[f"{p}_RPM"] = np.round(tr.rpm, 0)
            cols[f"{p}_DRS"] = tr.drs.astype(int)
            cols[f"{p}_Time_s"] = np.round(tr.time_s, 4)
            cols[f"{p}_Delta_s"] = np.round(tr.delta_s, 4)
        pd.DataFrame(cols).to_csv(target_path, index=False, encoding="utf-8-sig")

    def _on_clear_cache_clicked(self) -> None:
        ans = QMessageBox.question(
            self,
            "Svuota Cache FastF1",
            "Vuoi svuotare i file scaricati nella cache locale di FastF1?\n"
            "(Le sessioni future verranno riscaricate alla prima apertura).",
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
        )
        if ans == QMessageBox.StandardButton.Yes:
            clear_cache()
            self._refresh_cache_badge()
            self.status_lbl.setText("Cache locale FastF1 svuotata.")

    def _show_error_dialog(self, title: str, short_msg: str, details: str) -> None:
        box = QMessageBox(self)
        box.setIcon(QMessageBox.Icon.Warning)
        box.setWindowTitle(title)
        box.setText(short_msg)
        box.setInformativeText("Verifica la connessione Internet se la sessione non è ancora nella cache locale.")
        box.setDetailedText(details)
        box.exec()
