"""Vectorized telemetry alignment, delta-time computation, circuit geometry, and race pace."""

from __future__ import annotations

import logging
from typing import Any

import numpy as np
import pandas as pd

from src.core.models import (
    ComparisonBundle,
    CornerMarker,
    DriverInfo,
    DriverPaceSeries,
    DriverTelemetryTrace,
    LapSelection,
    StintSegment,
    format_lap_time,
)
from src.core.session_manager import disambiguate_trace_styles

logger = logging.getLogger(__name__)

DEFAULT_GRID_POINTS = 2000
NUM_MINISECTORS = 25


def rotate_xy(x: np.ndarray, y: np.ndarray, angle_deg: float) -> tuple[np.ndarray, np.ndarray]:
    """Rotate 2D track coordinates by angle_deg (counter-clockwise, matching FastF1 circuit_info)."""
    if abs(angle_deg) < 1e-6:
        return x.copy(), y.copy()
    rad = np.deg2rad(angle_deg)
    cos_a, sin_a = float(np.cos(rad)), float(np.sin(rad))
    xr = x * cos_a - y * sin_a
    yr = x * sin_a + y * cos_a
    return xr, yr


def _td_to_seconds(val: Any) -> float | None:
    if val is None or pd.isna(val):
        return None
    if hasattr(val, "total_seconds"):
        return float(val.total_seconds())
    try:
        return float(val)
    except (TypeError, ValueError):
        return None


def build_telemetry_comparison(
    session: Any,
    selections: list[LapSelection],
    drivers_map: dict[str, DriverInfo],
    weather_summary: str = "",
    num_points: int = DEFAULT_GRID_POINTS,
    num_minisectors: int = NUM_MINISECTORS,
) -> ComparisonBundle:
    """Extract, interpolate, and align telemetry for 1, 2, or 3 selected driver laps."""
    if not selections:
        raise ValueError("Seleziona almeno un pilota per l'analisi telemetrica.")

    laps_all = session.laps
    selected_laps: list[tuple[LapSelection, Any, pd.DataFrame]] = []

    for sel in selections:
        drv_laps = laps_all.pick_drivers(sel.driver_code)
        if drv_laps is None or len(drv_laps) == 0:
            raise ValueError(f"Nessun giro disponibile per {sel.driver_code}.")

        if sel.lap_number is None:
            lap = drv_laps.pick_fastest()
            if lap is None or (isinstance(lap, pd.DataFrame) and len(lap) == 0):
                # Fallback to first lap with telemetry
                lap = drv_laps.iloc[0]
        else:
            matching = drv_laps[drv_laps["LapNumber"] == sel.lap_number]
            if len(matching) == 0:
                raise ValueError(f"Giro {sel.lap_number} non trovato per {sel.driver_code}.")
            lap = matching.iloc[0]

        tel = lap.get_telemetry()
        if tel is None or len(tel) < 5:
            raise ValueError(
                f"Dati telemetrici insufficienti per {sel.driver_code} (Giro {lap.get('LapNumber')})."
            )
        if "Distance" not in tel.columns:
            tel = tel.add_distance()

        selected_laps.append((sel, lap, tel))

    # Circuit rotation and corners
    rotation_deg = 0.0
    raw_corners: pd.DataFrame | None = None
    try:
        c_info = session.get_circuit_info()
        if c_info is not None:
            rotation_deg = float(getattr(c_info, "rotation", 0.0) or 0.0)
            raw_corners = getattr(c_info, "corners", None)
    except Exception:
        rotation_deg = 0.0

    # Determine shared distance axis
    max_distances = [float(np.nanmax(tel["Distance"].to_numpy(dtype=float))) for _, _, tel in selected_laps]
    track_length = max(max_distances)
    if not np.isfinite(track_length) or track_length <= 50.0:
        raise ValueError("Lunghezza tracciato non valida nei dati telemetrici.")

    common_dist = np.linspace(0.0, track_length, num=num_points)

    # Disambiguate colors & line styles (handles teammates or same driver across 2-3 laps)
    codes = [sel.driver_code for sel, _, _ in selected_laps]
    raw_colors = [
        drivers_map[code].primary_color if code in drivers_map else "#00D2BE"
        for code in codes
    ]
    styled_colors = disambiguate_trace_styles(raw_colors, codes)
    duplicate_drivers = {c for c in codes if codes.count(c) > 1}

    traces: list[DriverTelemetryTrace] = []

    for idx, ((sel, lap, tel), (color, line_style)) in enumerate(
        zip(selected_laps, styled_colors)
    ):
        dist_raw = tel["Distance"].to_numpy(dtype=float)
        # Ensure strictly non-decreasing unique distance points for np.interp
        order = np.argsort(dist_raw, kind="mergesort")
        dist_sorted = dist_raw[order]
        unique_mask = np.concatenate(([True], np.diff(dist_sorted) > 1e-4))
        d_src = dist_sorted[unique_mask]

        def _interp_col(col_name: str, default_val: float = 0.0, kind: str = "linear") -> np.ndarray:
            if col_name not in tel.columns:
                return np.full_like(common_dist, default_val, dtype=float)
            raw_vals = tel[col_name].to_numpy()
            if raw_vals.dtype == bool:
                vals = raw_vals.astype(float) * 100.0
            else:
                vals = pd.to_numeric(pd.Series(raw_vals), errors="coerce").ffill().bfill().fillna(default_val).to_numpy(dtype=float)
            vals = vals[order][unique_mask]
            if kind == "nearest":
                indices = np.searchsorted(d_src, common_dist, side="right") - 1
                indices = np.clip(indices, 0, len(vals) - 1)
                return vals[indices]
            return np.interp(common_dist, d_src, vals)

        speed = _interp_col("Speed", 0.0)
        throttle = np.clip(_interp_col("Throttle", 0.0), 0.0, 100.0)

        # Normalize Brake to 0..100% whether FastF1 yields bool or percentage
        brake_raw = _interp_col("Brake", 0.0)
        if np.nanmax(brake_raw) <= 1.5 and np.nanmax(brake_raw) > 0:
            brake = np.clip(brake_raw * 100.0, 0.0, 100.0)
        else:
            brake = np.clip(brake_raw, 0.0, 100.0)

        gear = np.rint(_interp_col("nGear", 1.0, kind="nearest")).clip(0, 8)
        rpm = np.clip(_interp_col("RPM", 0.0), 0.0, 20000.0)

        drs_vals = _interp_col("DRS", 0.0, kind="nearest")
        # FastF1 F1 timing: DRS flap open corresponds to values 10, 12, 14 (or 1 if pre-normalized)
        if np.nanmax(drs_vals) > 2.0:
            drs = (drs_vals >= 10.0).astype(float)
        else:
            drs = (drs_vals >= 1.0).astype(float)

        # Spatial coordinates (X, Y) in 1/10th meter units -> meters, rotated
        x_raw = _interp_col("X", 0.0) / 10.0
        y_raw = _interp_col("Y", 0.0) / 10.0
        x_rot, y_rot = rotate_xy(x_raw, y_raw, rotation_deg)

        # Elapsed time vector along lap
        if "Time" in tel.columns:
            t_series = tel["Time"]
            if hasattr(t_series, "dt"):
                t_sec = t_series.dt.total_seconds().to_numpy(dtype=float)
            else:
                t_sec = pd.to_numeric(t_series, errors="coerce").to_numpy(dtype=float)
            t_sec = pd.Series(t_sec).ffill().fillna(0.0).to_numpy(dtype=float)
            t_src = t_sec[order][unique_mask]
            # Anchor start of lap at t = 0.0
            t_src = t_src - t_src[0]
            time_s = np.interp(common_dist, d_src, t_src)
        else:
            # Physics fallback: integrate dt = ds / v
            v_ms = np.maximum(speed / 3.6, 5.0)
            ds = np.gradient(common_dist)
            time_s = np.cumsum(ds / v_ms)
            time_s -= time_s[0]

        lap_num = int(lap.get("LapNumber", 0) or 0)
        lt_s = _td_to_seconds(lap.get("LapTime"))
        if lt_s is None or lt_s <= 0:
            lt_s = float(time_s[-1]) if len(time_s) > 0 else 0.0
        lt_str = format_lap_time(lt_s)

        comp = str(lap.get("Compound", "") or "—").upper()
        if comp in ("NAN", "NONE", ""):
            comp = "—"
        tyre_life_raw = lap.get("TyreLife")
        tyre_life = int(tyre_life_raw) if (tyre_life_raw is not None and not pd.isna(tyre_life_raw)) else 0

        s1_str = format_lap_time(_td_to_seconds(lap.get("Sector1Time")))
        s2_str = format_lap_time(_td_to_seconds(lap.get("Sector2Time")))
        s3_str = format_lap_time(_td_to_seconds(lap.get("Sector3Time")))

        short_lbl = f"{sel.driver_code} G{lap_num}" if sel.driver_code in duplicate_drivers else sel.driver_code
        full_lbl = f"{sel.driver_code}  •  Giro {lap_num} ({lt_str})"

        drv_meta = drivers_map.get(sel.driver_code)
        team_name = drv_meta.team_name if drv_meta else str(lap.get("Team", "") or "")

        full_throttle_pct = float(np.mean(throttle >= 98.0) * 100.0)
        braking_pct = float(np.mean(brake >= 10.0) * 100.0)

        traces.append(
            DriverTelemetryTrace(
                slot_index=idx,
                driver_code=sel.driver_code,
                short_label=short_lbl,
                full_label=full_lbl,
                team_name=team_name,
                color=color,
                line_style=line_style,
                lap_number=lap_num,
                lap_time_s=lt_s,
                lap_time_str=lt_str,
                compound=comp,
                tyre_life=tyre_life,
                sector1_str=s1_str,
                sector2_str=s2_str,
                sector3_str=s3_str,
                top_speed_kmh=float(np.nanmax(speed)),
                min_speed_kmh=float(np.nanmin(speed)),
                avg_speed_kmh=float(np.nanmean(speed)),
                full_throttle_pct=full_throttle_pct,
                braking_pct=braking_pct,
                speed=speed,
                throttle=throttle,
                brake=brake,
                gear=gear,
                rpm=rpm,
                drs=drs,
                x=x_rot,
                y=y_rot,
                time_s=time_s,
                delta_s=np.zeros_like(common_dist),
            )
        )

    # Compute Delta Time relative to Trace 0 (Reference Driver)
    # delta_s > 0 => trace took MORE time than reference (slower / behind)
    # delta_s < 0 => trace took LESS time than reference (faster / ahead)
    ref_time = traces[0].time_s
    for tr in traces:
        tr.delta_s = tr.time_s - ref_time

    # Parse and rotate corner markers (projecting onto reference track if Distance is NaN, as in mvapi)
    corners: list[CornerMarker] = []
    if raw_corners is not None and len(raw_corners) > 0:
        ref_x, ref_y = traces[0].x, traces[0].y
        for _, crow in raw_corners.iterrows():
            c_num = int(crow.get("Number", 0) or 0)
            c_let = str(crow.get("Letter", "") or "").strip()
            cx_raw = float(crow.get("X", 0.0) or 0.0) / 10.0
            cy_raw = float(crow.get("Y", 0.0) or 0.0) / 10.0
            cx_arr, cy_arr = rotate_xy(np.array([cx_raw]), np.array([cy_raw]), rotation_deg)
            cx_f, cy_f = float(cx_arr[0]), float(cy_arr[0])

            raw_d = crow.get("Distance")
            if raw_d is not None and not pd.isna(raw_d):
                c_dist = float(raw_d)
            else:
                nearest_idx = int(np.argmin((ref_x - cx_f) ** 2 + (ref_y - cy_f) ** 2))
                c_dist = float(common_dist[nearest_idx])

            if 0.0 <= c_dist <= track_length:
                corners.append(
                    CornerMarker(
                        number=c_num,
                        letter=c_let,
                        label=f"T{c_num}{c_let}",
                        distance=c_dist,
                        x=cx_f,
                        y=cy_f,
                    )
                )

    # Compute 25 Mini-Sector dominance segments along Reference track geometry
    ms_x, ms_y, ms_winner = _compute_minisectors(traces, num_minisectors=num_minisectors)

    event_name = ""
    session_name = ""
    try:
        event_name = str(session.event.get("EventName", ""))
        session_name = str(getattr(session, "name", ""))
        year_str = str(session.event.get("EventDate", "")).split("-")[0]
        title = f"{year_str} {event_name}  —  {session_name}".strip(" —")
    except Exception:
        title = "Sessione F1"

    return ComparisonBundle(
        session_title=title,
        track_length_m=track_length,
        distance=common_dist,
        traces=traces,
        corners=corners,
        minisector_segments_x=ms_x,
        minisector_segments_y=ms_y,
        minisector_fastest_slot=ms_winner,
        weather_summary=weather_summary,
    )


def _compute_minisectors(
    traces: list[DriverTelemetryTrace],
    num_minisectors: int = NUM_MINISECTORS,
) -> tuple[list[np.ndarray], list[np.ndarray], list[int]]:
    """Split track into equal mini-sectors and determine which active trace is fastest in each."""
    ref = traces[0]
    n_pts = len(ref.x)
    boundaries = np.linspace(0, n_pts - 1, num=num_minisectors + 1, dtype=int)

    seg_x: list[np.ndarray] = []
    seg_y: list[np.ndarray] = []
    winners: list[int] = []

    for i in range(num_minisectors):
        i0 = int(boundaries[i])
        i1 = min(int(boundaries[i + 1]) + 1, n_pts)  # +1 overlap so segments connect seamlessly
        if i1 - i0 < 2:
            continue

        seg_x.append(ref.x[i0:i1])
        seg_y.append(ref.y[i0:i1])

        if len(traces) == 1:
            winners.append(0)
        else:
            # Fastest driver in mini-sector = lowest elapsed time (time_s[i1-1] - time_s[i0]),
            # falling back to highest mean speed if time delta is degenerate.
            best_slot = 0
            best_dt = float("inf")
            for slot_idx, tr in enumerate(traces):
                dt = float(tr.time_s[i1 - 1] - tr.time_s[i0])
                if dt <= 1e-5:
                    dt = 1.0 / max(float(np.mean(tr.speed[i0:i1])), 1.0)
                if dt < best_dt:
                    best_dt = dt
                    best_slot = slot_idx
            winners.append(best_slot)

    return seg_x, seg_y, winners


def build_pace_and_stints(
    session: Any,
    driver_codes: list[str],
    drivers_map: dict[str, DriverInfo],
) -> list[DriverPaceSeries]:
    """Extract lap-by-lap pace, Pirelli compounds, stints, and ideal sector times."""
    laps_all = getattr(session, "laps", None)
    if laps_all is None or len(laps_all) == 0 or not driver_codes:
        return []

    unique_codes: list[str] = []
    for c in driver_codes:
        if c and c not in unique_codes:
            unique_codes.append(c)

    raw_colors = [
        drivers_map[c].primary_color if c in drivers_map else "#00D2BE"
        for c in unique_codes
    ]
    styled = disambiguate_trace_styles(raw_colors, unique_codes)

    series_list: list[DriverPaceSeries] = []

    for code, (color, line_style) in zip(unique_codes, styled):
        drv_laps = laps_all.pick_drivers(code).sort_values("LapNumber")
        if drv_laps is None or len(drv_laps) == 0:
            continue

        valid_mask = drv_laps["LapTime"].notna() & drv_laps["LapNumber"].notna()
        timed = drv_laps[valid_mask]
        if len(timed) == 0:
            continue

        lap_nums = timed["LapNumber"].to_numpy(dtype=int)
        lap_times = timed["LapTime"].dt.total_seconds().to_numpy(dtype=float)

        compounds: list[str] = []
        tyre_lives: list[int] = []
        for _, row in timed.iterrows():
            comp = str(row.get("Compound", "") or "UNKNOWN").upper()
            if comp in ("NAN", "NONE", ""):
                comp = "UNKNOWN"
            compounds.append(comp)
            tl = row.get("TyreLife")
            tyre_lives.append(int(tl) if (tl is not None and not pd.isna(tl)) else 0)

        # Clean quick-lap mask: no pit in/out & within 107% of driver's fastest lap
        min_lt = float(np.nanmin(lap_times))
        threshold_107 = min_lt * 1.07

        pit_in = timed["PitInTime"].notna().to_numpy() if "PitInTime" in timed.columns else np.zeros(len(timed), dtype=bool)
        pit_out = timed["PitOutTime"].notna().to_numpy() if "PitOutTime" in timed.columns else np.zeros(len(timed), dtype=bool)
        is_clean = (~pit_in) & (~pit_out) & (lap_times <= threshold_107)

        # Stints summary across ALL laps of the driver (even untimed in/out laps)
        stints: list[StintSegment] = []
        if "Stint" in drv_laps.columns and drv_laps["Stint"].notna().any():
            for stint_id, grp in drv_laps.groupby("Stint", dropna=True):
                s_laps = grp["LapNumber"].dropna().astype(int)
                if len(s_laps) == 0:
                    continue
                s_comp_series = grp["Compound"].dropna().astype(str)
                s_comp = s_comp_series.iloc[0].upper() if len(s_comp_series) > 0 else "UNKNOWN"
                # Clean average pace in stint
                s_lt = grp["LapTime"].dropna().dt.total_seconds()
                s_clean = s_lt[s_lt <= threshold_107]
                avg_p = float(s_clean.mean()) if len(s_clean) > 0 else (float(s_lt.mean()) if len(s_lt) > 0 else None)
                stints.append(
                    StintSegment(
                        stint_number=int(stint_id),
                        compound=s_comp,
                        start_lap=int(s_laps.min()),
                        end_lap=int(s_laps.max()),
                        lap_count=int(len(s_laps)),
                        avg_pace_s=avg_p,
                    )
                )

        # Best sectors & ideal theoretical lap
        def _min_td_col(col: str) -> float | None:
            if col not in drv_laps.columns:
                return None
            vals = drv_laps[col].dropna()
            if len(vals) == 0:
                return None
            return float(vals.dt.total_seconds().min())

        b_s1 = _min_td_col("Sector1Time")
        b_s2 = _min_td_col("Sector2Time")
        b_s3 = _min_td_col("Sector3Time")
        ideal = (b_s1 + b_s2 + b_s3) if (b_s1 and b_s2 and b_s3) else None

        st_max: float | None = None
        for st_col in ("SpeedST", "SpeedI2", "SpeedFL"):
            if st_col in drv_laps.columns:
                s_vals = pd.to_numeric(drv_laps[st_col], errors="coerce").dropna()
                if len(s_vals) > 0:
                    st_max = float(s_vals.max())
                    break

        drv_meta = drivers_map.get(code)
        series_list.append(
            DriverPaceSeries(
                driver_code=code,
                team_name=drv_meta.team_name if drv_meta else "",
                color=color,
                line_style=line_style,
                lap_numbers=lap_nums,
                lap_times_s=lap_times,
                compounds=compounds,
                tyre_lives=tyre_lives,
                is_quick_clean=is_clean,
                stints=stints,
                best_s1_s=b_s1,
                best_s2_s=b_s2,
                best_s3_s=b_s3,
                ideal_lap_s=ideal,
                actual_best_s=min_lt,
                speed_trap_max=st_max,
            )
        )

    return series_list
