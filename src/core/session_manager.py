"""FastF1 calendar, session loading, driver metadata, and color resolution."""

from __future__ import annotations

from collections.abc import Callable
from datetime import datetime, timezone
import logging
from typing import Any

import fastf1
import fastf1.plotting
import numpy as np
import pandas as pd

from src.core.f1_auth import disable_interactive_cli_prompt, has_valid_f1tv_token
from src.core.models import DriverInfo, EventItem, format_lap_time
from src.core.openf1_provider import load_openf1_session

logger = logging.getLogger(__name__)

# High-contrast fallback palette when FastF1 lacks a driver/team color or for teammates
FALLBACK_PALETTE = [
    "#00D2BE",
    "#FF8700",
    "#E10600",
    "#3671C6",
    "#39B54A",
    "#FFD12E",
    "#FF66C4",
    "#A855F7",
]

SECONDARY_ACCENTS = [
    "#38BDF8",  # Vivid sky cyan for 2nd car of same team
    "#FACC15",  # Bright yellow for 3rd car / same driver 3rd lap
    "#F472B6",
]

SESSION_LABELS_IT: dict[str, str] = {
    "Practice 1": "Prove Libere 1 (FP1)",
    "Practice 2": "Prove Libere 2 (FP2)",
    "Practice 3": "Prove Libere 3 (FP3)",
    "Sprint Qualifying": "Sprint Qualifying (SQ)",
    "Sprint Shootout": "Sprint Shootout (SQ)",
    "Sprint": "Sprint (S)",
    "Qualifying": "Qualifiche (Q)",
    "Race": "Gara (R)",
}


def get_supported_seasons() -> list[int]:
    """Return seasons with full high-frequency FastF1 telemetry (2018..current year)."""
    current_year = datetime.now().year
    # Cap sensibly if system clock is in late off-season or future
    max_year = min(current_year, 2026)
    return list(range(max_year, 2017, -1))


def fetch_season_events(year: int) -> list[EventItem]:
    """Fetch official Grand Prix events for a given season (excluding pre-season testing)."""
    schedule = fastf1.get_event_schedule(year, include_testing=False)
    now_utc = datetime.now(timezone.utc)
    events: list[EventItem] = []

    for _, row in schedule.iterrows():
        round_num = int(row.get("RoundNumber", 0) or 0)
        if round_num <= 0:
            continue

        # Build available sessions for this weekend
        sessions: list[tuple[str, str]] = []
        for idx in range(1, 6):
            s_name = row.get(f"Session{idx}")
            if not s_name or pd.isna(s_name):
                continue
            s_name_str = str(s_name).strip()
            if not s_name_str or s_name_str.lower() == "none":
                continue

            # Check session date if available so future unrun races aren't misleading,
            # though we still list scheduled weekends if no date filter blocks all.
            s_date = row.get(f"Session{idx}DateUtc")
            if s_date is not None and not pd.isna(s_date):
                try:
                    ts = pd.Timestamp(s_date)
                    if ts.tzinfo is None:
                        ts = ts.tz_localize("UTC")
                    if ts > now_utc + pd.Timedelta(hours=3):
                        continue
                except Exception:
                    pass

            label_it = SESSION_LABELS_IT.get(s_name_str, s_name_str)
            sessions.append((s_name_str, label_it))

        if not sessions:
            continue

        events.append(
            EventItem(
                round_number=round_num,
                event_name=str(row.get("EventName", f"Round {round_num}")),
                country=str(row.get("Country", "")),
                location=str(row.get("Location", "")),
                event_format=str(row.get("EventFormat", "conventional")),
                sessions=sessions,
            )
        )

    return events


def resolve_driver_color(driver_code: str, team_name: str, session: Any, index: int = 0) -> str:
    """Resolve official hex color for a driver/team using FastF1 plotting or OpenF1 team_colour."""
    try:
        color = fastf1.plotting.get_driver_color(driver_code, session=session)
        if color and isinstance(color, str) and color.startswith("#"):
            return color.upper()
    except Exception:
        pass

    try:
        if team_name:
            color = fastf1.plotting.get_team_color(team_name, session=session)
            if color and isinstance(color, str) and color.startswith("#"):
                return color.upper()
    except Exception:
        pass

    results = getattr(session, "results", None)
    if results is not None and "Abbreviation" in results.columns and "TeamColor" in results.columns:
        match = results[results["Abbreviation"] == driver_code]
        if len(match) > 0:
            tc = str(match.iloc[0].get("TeamColor") or "").strip()
            if tc.startswith("#") and len(tc) == 7:
                return tc.upper()

    return FALLBACK_PALETTE[index % len(FALLBACK_PALETTE)]


def disambiguate_trace_styles(
    raw_colors: list[str],
    driver_codes: list[str],
) -> list[tuple[str, str]]:
    """Ensure 2 or 3 traces (e.g., teammates or 2 laps of same driver) are visually distinct.

    Returns a list of (hex_color, line_style) tuples.
    """
    resolved: list[tuple[str, str]] = []
    seen_colors: dict[str, int] = {}

    for idx, (color, _code) in enumerate(zip(raw_colors, driver_codes)):
        norm_color = _normalize_hex(color)
        # Check perceptual closeness against already assigned colors
        collision = False
        for prev_color in seen_colors:
            if _color_distance(norm_color, prev_color) < 48.0:
                collision = True
                norm_color = prev_color
                break

        if not collision:
            seen_colors[norm_color] = 1
            resolved.append((norm_color, "solid"))
        else:
            count = seen_colors[norm_color]
            seen_colors[norm_color] = count + 1
            accent = SECONDARY_ACCENTS[(count - 1) % len(SECONDARY_ACCENTS)]
            # ensure accent itself isn't identical to primary
            if _color_distance(accent, norm_color) < 60.0:
                accent = "#FFFFFF" if count == 1 else "#FF66C4"
            style = "dash" if count == 1 else "dot"
            resolved.append((accent, style))

    return resolved


def _normalize_hex(hex_color: str) -> str:
    c = hex_color.strip().lstrip("#")
    if len(c) == 3:
        c = "".join(ch * 2 for ch in c)
    if len(c) != 6:
        return "#00D2BE"
    return f"#{c.upper()}"


def _color_distance(hex_a: str, hex_b: str) -> float:
    ra, ga, ba = int(hex_a[1:3], 16), int(hex_a[3:5], 16), int(hex_a[5:7], 16)
    rb, gb, bb = int(hex_b[1:3], 16), int(hex_b[3:5], 16), int(hex_b[5:7], 16)
    return float(np.hypot(np.hypot(ra - rb, ga - gb), ba - bb))


def load_f1_session(
    year: int,
    round_or_event: int | str,
    session_identifier: str,
    progress_cb: Callable[[str], None] | None = None,
) -> tuple[Any, list[DriverInfo], str]:
    """Load an F1 session via FastF1 (when F1 TV token is active) or free OpenF1 hybrid engine."""
    disable_interactive_cli_prompt()

    if progress_cb:
        progress_cb(f"Inizializzazione sessione {year} - Round {round_or_event} ({session_identifier})...")

    session_stub = fastf1.get_session(year, round_or_event, session_identifier)
    has_token, _status = has_valid_f1tv_token()

    active_session: Any = None
    if has_token:
        if progress_cb:
            progress_cb("Download / lettura cache telemetria FastF1 (F1 TV autenticato)...")
        try:
            session_stub.load(laps=True, telemetry=True, weather=True, messages=False)
            # Verify laps actually loaded (FastF1 logs warnings instead of raising on 401)
            _ = len(session_stub.laps)
            active_session = session_stub
        except Exception as exc:
            logger.warning("FastF1 diretto fallito (%s), tentativo fallback OpenF1...", exc)
            if year >= 2023:
                active_session = load_openf1_session(
                    year, session_stub, session_identifier, progress_cb=progress_cb
                )
            else:
                raise

    if active_session is None:
        active_session = load_openf1_session(
            year, session_stub, session_identifier, progress_cb=progress_cb
        )

    if progress_cb:
        progress_cb("Estrazione piloti, giri cronometrati e condizioni meteo...")

    drivers_info = extract_session_drivers(active_session)
    if not drivers_info:
        raise RuntimeError("Nessun pilota con giri validi trovato in questa sessione.")

    weather_str = summarize_weather(active_session)
    return active_session, drivers_info, weather_str


def extract_session_drivers(session: Any) -> list[DriverInfo]:
    """Extract sorted list of drivers with valid laps from a loaded FastF1 session."""
    drivers_list: list[DriverInfo] = []
    results = getattr(session, "results", None)
    laps_all = getattr(session, "laps", None)
    if laps_all is None or len(laps_all) == 0:
        return []

    driver_codes: list[str] = []
    if results is not None and len(results) > 0 and "Abbreviation" in results.columns:
        for abbr in results["Abbreviation"].dropna().astype(str):
            if abbr and abbr not in driver_codes:
                driver_codes.append(abbr)

    if not driver_codes and "Driver" in laps_all.columns:
        driver_codes = list(laps_all["Driver"].dropna().astype(str).unique())

    for idx, code in enumerate(driver_codes):
        drv_laps = laps_all.pick_drivers(code)
        if drv_laps is None or len(drv_laps) == 0:
            continue

        full_name = code
        team_name = ""
        drv_num = ""

        if results is not None and "Abbreviation" in results.columns:
            match = results[results["Abbreviation"] == code]
            if len(match) > 0:
                row0 = match.iloc[0]
                full_name = str(row0.get("FullName", "") or row0.get("BroadcastName", "") or code)
                team_name = str(row0.get("TeamName", "") or "")
                drv_num = str(row0.get("DriverNumber", "") or "")

        if not team_name and "Team" in drv_laps.columns:
            non_na_teams = drv_laps["Team"].dropna()
            if len(non_na_teams) > 0:
                team_name = str(non_na_teams.iloc[0])

        color = resolve_driver_color(code, team_name, session, index=idx)

        # Fastest valid lap
        fastest_s: float | None = None
        fastest_lap_num: int | None = None
        try:
            fastest_lap = drv_laps.pick_fastest()
            if fastest_lap is not None and not pd.isna(fastest_lap.get("LapTime")):
                fastest_s = float(fastest_lap["LapTime"].total_seconds())
                fastest_lap_num = int(fastest_lap["LapNumber"])
        except Exception:
            fastest_s = None

        available_laps: list[tuple[int, str, str, bool]] = []
        sorted_laps = drv_laps.sort_values("LapNumber")
        for _, lap_row in sorted_laps.iterrows():
            lap_num_raw = lap_row.get("LapNumber")
            if pd.isna(lap_num_raw):
                continue
            lap_num = int(lap_num_raw)
            lt = lap_row.get("LapTime")
            lt_s = float(lt.total_seconds()) if (lt is not None and not pd.isna(lt)) else None
            lt_str = format_lap_time(lt_s)
            comp = str(lap_row.get("Compound", "") or "UNKNOWN").upper()
            if comp in ("NAN", "NONE", ""):
                comp = "—"
            is_pb = fastest_lap_num is not None and lap_num == fastest_lap_num
            available_laps.append((lap_num, lt_str, comp, is_pb))

        if not available_laps:
            continue

        drivers_list.append(
            DriverInfo(
                code=code,
                full_name=full_name,
                driver_number=drv_num,
                team_name=team_name,
                primary_color=color,
                fastest_lap_s=fastest_s,
                fastest_lap_str=format_lap_time(fastest_s),
                available_laps=available_laps,
            )
        )

    return drivers_list


def summarize_weather(session: Any) -> str:
    """Build a concise Italian weather summary string from session.weather_data."""
    try:
        w = getattr(session, "weather_data", None)
        if w is None or len(w) == 0:
            return "Meteo non disponibile"
        air = float(w["AirTemp"].dropna().mean())
        track = float(w["TrackTemp"].dropna().mean())
        hum = float(w["Humidity"].dropna().mean())
        rain = bool(w["Rainfall"].dropna().any()) if "Rainfall" in w.columns else False
        cond = "Pioggia rilevata" if rain else "Pista asciutta"
        return f"Aria {air:.1f}°C  •  Asfalto {track:.1f}°C  •  Umidità {hum:.0f}%  •  {cond}"
    except Exception:
        return "Meteo N/D"
