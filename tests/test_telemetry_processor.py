"""Unit tests for FastF1 telemetry processor, 1/2/3 driver modes, delta-time, and pace analysis."""

from __future__ import annotations

import numpy as np

from src.core.models import LapSelection, format_lap_time
from src.core.session_manager import (
    disambiguate_trace_styles,
    extract_session_drivers,
    summarize_weather,
)
from src.core.telemetry_processor import (
    build_pace_and_stints,
    build_telemetry_comparison,
    rotate_xy,
)


def test_format_lap_time():
    assert format_lap_time(79.327) == "1:19.327"
    assert format_lap_time(54.05) == "54.050s"
    assert format_lap_time(None) == "—"
    assert format_lap_time(-1.0) == "—"


def test_rotate_xy_preserves_vector_length():
    x = np.array([100.0, 0.0, -50.0])
    y = np.array([0.0, 200.0, 120.0])
    xr, yr = rotate_xy(x, y, 37.5)
    np.testing.assert_allclose(np.hypot(x, y), np.hypot(xr, yr), rtol=1e-6)


def test_teammate_and_same_driver_color_disambiguation():
    styles = disambiguate_trace_styles(
        ["#FF8000", "#FF8000", "#FF8000"],
        ["NOR", "PIA", "NOR"],
    )
    assert len(styles) == 3
    assert styles[0][1] == "solid"
    assert styles[1][1] == "dash"
    assert styles[2][1] == "dot"
    assert len({c for c, _s in styles}) == 3


def test_single_driver_telemetry_mode(synthetic_f1_session):
    drivers = extract_session_drivers(synthetic_f1_session)
    dmap = {d.code: d for d in drivers}
    weather = summarize_weather(synthetic_f1_session)
    assert "Aria 27.5°C" in weather

    bundle = build_telemetry_comparison(
        session=synthetic_f1_session,
        selections=[LapSelection(driver_code="LEC", lap_number=None, slot_index=0)],
        drivers_map=dmap,
        weather_summary=weather,
    )

    assert bundle.is_single_driver is True
    assert len(bundle.traces) == 1
    tr = bundle.traces[0]
    assert tr.driver_code == "LEC"
    assert tr.lap_number == 2  # Fastest lap
    assert len(bundle.distance) == 2000
    np.testing.assert_allclose(tr.delta_s, np.zeros(2000))
    # DRS raw values (0 / 12) normalized to 0.0 / 1.0
    assert set(np.unique(tr.drs)).issubset({0.0, 1.0})
    assert tr.drs.max() == 1.0
    assert len(bundle.corners) == 4


def test_two_and_three_driver_comparison_and_delta_sign(synthetic_f1_session):
    drivers = extract_session_drivers(synthetic_f1_session)
    dmap = {d.code: d for d in drivers}

    # Reference = VER (79.485s), P2 = LEC (79.327s -> faster -> negative delta!), P3 = PIA (79.590s -> slower -> positive delta!)
    bundle = build_telemetry_comparison(
        session=synthetic_f1_session,
        selections=[
            LapSelection("VER", None, 0),
            LapSelection("LEC", None, 1),
            LapSelection("PIA", None, 2),
        ],
        drivers_map=dmap,
    )

    assert bundle.is_single_driver is False
    assert len(bundle.traces) == 3
    ver_tr, lec_tr, pia_tr = bundle.traces

    assert abs(ver_tr.delta_s[-1]) < 1e-6
    assert lec_tr.delta_s[-1] < -0.10  # LEC finished ahead of VER
    assert pia_tr.delta_s[-1] > 0.05   # PIA finished behind VER
    assert len(bundle.minisector_fastest_slot) == 25
    assert all(w in (0, 1, 2) for w in bundle.minisector_fastest_slot)


def test_same_driver_two_laps_comparison(synthetic_f1_session):
    drivers = extract_session_drivers(synthetic_f1_session)
    dmap = {d.code: d for d in drivers}

    bundle = build_telemetry_comparison(
        session=synthetic_f1_session,
        selections=[
            LapSelection("LEC", lap_number=2, slot_index=0),
            LapSelection("LEC", lap_number=1, slot_index=1),
        ],
        drivers_map=dmap,
    )

    assert len(bundle.traces) == 2
    assert bundle.traces[0].short_label == "LEC G2"
    assert bundle.traces[1].short_label == "LEC G1"
    assert bundle.traces[0].color != bundle.traces[1].color
    assert bundle.traces[1].line_style == "dash"
    assert bundle.traces[1].delta_s[-1] > 0.40  # Lap 1 was 0.45s slower than Lap 2


def test_pace_stints_and_clean_lap_filtering(synthetic_f1_session):
    drivers = extract_session_drivers(synthetic_f1_session)
    dmap = {d.code: d for d in drivers}

    pace_list = build_pace_and_stints(
        session=synthetic_f1_session,
        driver_codes=["LEC", "NOR"],
        drivers_map=dmap,
    )

    assert len(pace_list) == 2
    lec_pace = pace_list[0]
    assert len(lec_pace.lap_numbers) == 3
    # Lap 3 had PitInTime and +8.5s (>107%), so is_quick_clean must exclude Lap 3
    assert list(lec_pace.is_quick_clean) == [True, True, False]
    assert len(lec_pace.stints) == 2
    assert lec_pace.ideal_lap_s is not None
    assert abs(lec_pace.ideal_lap_s - 79.327) < 0.01
