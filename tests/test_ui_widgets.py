"""GUI tests (pytest-qt) verifying MainWindow, 1/2/3 driver modes, 60 FPS cursor sync, and exports."""

from __future__ import annotations

import os
from pathlib import Path

from src.core.models import LapSelection
from src.core.session_manager import extract_session_drivers, summarize_weather
from src.core.telemetry_processor import build_pace_and_stints, build_telemetry_comparison
from src.ui.main_window import MainWindow
from src.ui.theme import PITWALL_QSS, configure_pyqtgraph_defaults


def test_main_window_modes_cursor_sync_and_renders(qtbot, synthetic_f1_session, tmp_path):
    configure_pyqtgraph_defaults()
    window = MainWindow(auto_fetch_calendar=False)
    window.setStyleSheet(PITWALL_QSS)
    qtbot.addWidget(window)
    window.resize(1500, 900)
    window.show()

    drivers = extract_session_drivers(synthetic_f1_session)
    dmap = {d.code: d for d in drivers}
    weather = summarize_weather(synthetic_f1_session)

    # Inject loaded synthetic session
    window._on_session_loaded((synthetic_f1_session, drivers, weather))

    # Default mode is 2 Piloti
    assert window.session_bar.btn_mode_2.isChecked()
    assert len(window.session_bar.active_selections()) == 2

    # --- Switch to 1 Pilota mode ---
    window.session_bar.btn_mode_1.click()
    sels_1 = window.session_bar.active_selections()
    assert len(sels_1) == 1
    assert not window.session_bar.slot2.isVisible()
    assert not window.session_bar.slot3.isVisible()

    bundle_1 = build_telemetry_comparison(synthetic_f1_session, sels_1, dmap, weather)
    pace_1 = build_pace_and_stints(synthetic_f1_session, [s.driver_code for s in sels_1], dmap)
    window._on_comparison_ready((bundle_1, pace_1))

    # In 1-driver mode, Delta Time auto-hides & Circuit Map auto-selects Speed heatmap
    assert not window.telemetry_canvas._channel_checks["delta"].isChecked()
    assert window.track_map.btn_speed.isChecked()

    preview_dir = os.environ.get("F1_CAPTURE_PREVIEW_DIR")
    if preview_dir:
        out_dir = Path(preview_dir)
        out_dir.mkdir(parents=True, exist_ok=True)
        window.thread_pool.waitForDone(3000)
        window.telemetry_canvas.set_cursor_index(460)
        qtbot.wait(100)
        window.grab().save(str(out_dir / "preview_telemetry_1driver.png"))

    # --- Switch to 3 Piloti mode ---
    window.session_bar.btn_mode_3.click()
    window.thread_pool.waitForDone(3000)
    sels_3 = window.session_bar.active_selections()
    assert len(sels_3) == 3
    assert window.session_bar.slot2.isVisible()
    assert window.session_bar.slot3.isVisible()

    bundle_3 = build_telemetry_comparison(
        synthetic_f1_session,
        [LapSelection("LEC", None, 0), LapSelection("VER", None, 1), LapSelection("NOR", None, 2)],
        dmap,
        weather,
    )
    pace_3 = build_pace_and_stints(synthetic_f1_session, ["LEC", "VER", "NOR"], dmap)
    window._on_comparison_ready((bundle_3, pace_3))
    window.telemetry_canvas.set_cursor_index(720)

    # In 3-driver mode, Delta Time auto-shows & Circuit Map enables Mini-Sectors dominance
    assert window.telemetry_canvas._channel_checks["delta"].isChecked()
    assert window.track_map.btn_minisec.isChecked()
    assert window.stint_pace_widget.sectors_table.rowCount() == 3

    # Verify bi-directional 60 FPS cursor sync
    window.telemetry_canvas.set_cursor_index(720)
    assert window.track_map._cursor_idx == 720
    assert "km/h" in window.track_map._hud_cells[(0, "speed")].text()

    window.track_map.track_point_hovered.emit(1340)
    assert window.track_map._cursor_idx == 1340

    # Verify PNG & CSV exports work cleanly
    png_out = tmp_path / "telemetry_export.png"
    window.telemetry_canvas.export_png(png_out)
    assert png_out.exists() and png_out.stat().st_size > 5000

    csv_out = tmp_path / "telemetry_export.csv"
    window._write_bundle_csv(csv_out)
    assert csv_out.exists() and csv_out.stat().st_size > 10000

    # Optional visual preview capture when F1_CAPTURE_PREVIEW_DIR env var is provided
    preview_dir = os.environ.get("F1_CAPTURE_PREVIEW_DIR")
    if preview_dir:
        out_dir = Path(preview_dir)
        out_dir.mkdir(parents=True, exist_ok=True)
        window.tabs.setCurrentIndex(0)
        qtbot.wait(120)
        window.grab().save(str(out_dir / "preview_telemetry_3drivers.png"))

        window.tabs.setCurrentIndex(1)
        qtbot.wait(120)
        window.grab().save(str(out_dir / "preview_pace_stints.png"))
