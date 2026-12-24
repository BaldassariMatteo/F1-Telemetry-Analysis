"""Strongly-typed data structures for F1 session, telemetry, and race pace analysis."""

from __future__ import annotations

from dataclasses import dataclass, field
import numpy as np


def format_lap_time(seconds: float | None) -> str:
    """Format seconds into F1 timing notation M:SS.mmm (or SS.mmm if < 60s)."""
    if seconds is None or not np.isfinite(seconds) or seconds <= 0:
        return "—"
    minutes = int(seconds // 60)
    rem = seconds - minutes * 60
    if minutes > 0:
        return f"{minutes}:{rem:06.3f}"
    return f"{rem:06.3f}s"


@dataclass(slots=True)
class EventItem:
    """Represents a Grand Prix weekend in a season calendar."""

    round_number: int
    event_name: str
    country: str
    location: str
    event_format: str
    sessions: list[tuple[str, str]]  # [(session_key, display_name), ...]


@dataclass(slots=True)
class DriverInfo:
    """Metadata and selectable laps for a driver in a loaded session."""

    code: str
    full_name: str
    driver_number: str
    team_name: str
    primary_color: str
    fastest_lap_s: float | None
    fastest_lap_str: str
    available_laps: list[tuple[int, str, str, bool]]
    # (lap_number, formatted_time, compound, is_personal_best)


@dataclass(slots=True)
class LapSelection:
    """User selection for one telemetry comparison slot (1 to 3 active slots)."""

    driver_code: str
    lap_number: int | None = None  # None = automatic fastest valid lap
    slot_index: int = 0


@dataclass(slots=True)
class CornerMarker:
    """Circuit corner coordinate and track distance marker."""

    number: int
    letter: str
    label: str
    distance: float
    x: float
    y: float


@dataclass(slots=True)
class DriverTelemetryTrace:
    """Interpolated telemetry channels for a single driver/lap on the shared distance grid."""

    slot_index: int
    driver_code: str
    short_label: str
    full_label: str
    team_name: str
    color: str
    line_style: str  # "solid" | "dash" | "dot"
    lap_number: int
    lap_time_s: float
    lap_time_str: str
    compound: str
    tyre_life: int
    sector1_str: str
    sector2_str: str
    sector3_str: str
    top_speed_kmh: float
    min_speed_kmh: float
    avg_speed_kmh: float
    full_throttle_pct: float
    braking_pct: float
    speed: np.ndarray
    throttle: np.ndarray
    brake: np.ndarray
    gear: np.ndarray
    rpm: np.ndarray
    drs: np.ndarray
    x: np.ndarray
    y: np.ndarray
    time_s: np.ndarray
    delta_s: np.ndarray


@dataclass(slots=True)
class ComparisonBundle:
    """Complete aligned telemetry package for 1, 2, or 3 driver laps."""

    session_title: str
    track_length_m: float
    distance: np.ndarray
    traces: list[DriverTelemetryTrace]
    corners: list[CornerMarker] = field(default_factory=list)
    minisector_segments_x: list[np.ndarray] = field(default_factory=list)
    minisector_segments_y: list[np.ndarray] = field(default_factory=list)
    minisector_fastest_slot: list[int] = field(default_factory=list)
    weather_summary: str = ""

    @property
    def is_single_driver(self) -> bool:
        return len(self.traces) == 1


@dataclass(slots=True)
class StintSegment:
    """A contiguous tyre stint during a session."""

    stint_number: int
    compound: str
    start_lap: int
    end_lap: int
    lap_count: int
    avg_pace_s: float | None


@dataclass(slots=True)
class DriverPaceSeries:
    """Lap-by-lap pace, tyre compounds, stints, and best sectors for a driver."""

    driver_code: str
    team_name: str
    color: str
    line_style: str
    lap_numbers: np.ndarray
    lap_times_s: np.ndarray
    compounds: list[str]
    tyre_lives: list[int]
    is_quick_clean: np.ndarray
    stints: list[StintSegment]
    best_s1_s: float | None
    best_s2_s: float | None
    best_s3_s: float | None
    ideal_lap_s: float | None
    actual_best_s: float | None
    speed_trap_max: float | None
