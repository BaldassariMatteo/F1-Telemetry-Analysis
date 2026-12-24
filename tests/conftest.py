"""Realistic synthetic FastF1 session fixtures for deterministic offline testing."""

from __future__ import annotations

from types import SimpleNamespace
import numpy as np
import pandas as pd
import pytest


class FakeTelemetryDF(pd.DataFrame):
    """Mimics fastf1.core.Telemetry DataFrame."""

    def add_distance(self) -> "FakeTelemetryDF":
        return self


class FakeLap(pd.Series):
    """Mimics fastf1.core.Lap Series with .get_telemetry()."""

    _telemetry_df: pd.DataFrame | None = None

    def get_telemetry(self) -> pd.DataFrame:
        return self._telemetry_df


class FakeLaps:
    """Mimics fastf1.core.Laps collection with pick_drivers() and pick_fastest()."""

    def __init__(self, rows: list[dict], telemetries: dict[tuple[str, int], pd.DataFrame]) -> None:
        self._df = pd.DataFrame(rows)
        self._telemetries = telemetries

    def __len__(self) -> int:
        return len(self._df)

    @property
    def columns(self):
        return self._df.columns

    def __getitem__(self, key):
        res = self._df[key]
        if isinstance(res, pd.DataFrame):
            return FakeLapsFromDF(res, self._telemetries)
        return res

    def pick_drivers(self, code: str) -> "FakeLapsFromDF":
        sub = self._df[self._df["Driver"] == code].copy()
        return FakeLapsFromDF(sub, self._telemetries)


class FakeLapsFromDF(FakeLaps):
    def __init__(self, df: pd.DataFrame, telemetries: dict[tuple[str, int], pd.DataFrame]) -> None:
        self._df = df
        self._telemetries = telemetries

    def sort_values(self, col: str) -> "FakeLapsFromDF":
        return FakeLapsFromDF(self._df.sort_values(col), self._telemetries)

    def groupby(self, col: str, dropna: bool = True):
        return self._df.groupby(col, dropna=dropna)

    @property
    def iloc(self):
        parent = self

        class _Iloc:
            def __getitem__(self, idx: int) -> FakeLap:
                row = parent._df.iloc[idx]
                return parent._wrap_row(row)

        return _Iloc()

    def iterrows(self):
        return self._df.iterrows()

    def pick_fastest(self) -> FakeLap | None:
        valid = self._df[self._df["LapTime"].notna()]
        if len(valid) == 0:
            return None
        best_idx = valid["LapTime"].idxmin()
        return self._wrap_row(self._df.loc[best_idx])

    def _wrap_row(self, row: pd.Series) -> FakeLap:
        fl = FakeLap(row)
        object.__setattr__(
            fl,
            "_telemetry_df",
            self._telemetries[(str(row["Driver"]), int(row["LapNumber"]))],
        )
        return fl


def _make_lap_telemetry(lap_duration_s: float, speed_bias: float = 0.0) -> pd.DataFrame:
    """Create a realistic 650-sample lap around a 5793m closed circuit."""
    n = 650
    dist = np.linspace(0.0, 5793.0, num=n)
    theta = np.linspace(0.0, 2.0 * np.pi, num=n)

    # Monza-inspired elongated circuit loop in 1/10th meter FastF1 units
    x = (1600.0 * np.cos(theta) + 420.0 * np.sin(2 * theta)) * 10.0
    y = (780.0 * np.sin(theta) - 260.0 * np.cos(3 * theta)) * 10.0

    # Realistic speed profile with 4 heavy braking zones (chicanes/lesmos/parabolica)
    corner_dips = (
        185.0 * np.exp(-((dist - 880.0) / 115.0) ** 2)
        + 145.0 * np.exp(-((dist - 2150.0) / 130.0) ** 2)
        + 120.0 * np.exp(-((dist - 3650.0) / 150.0) ** 2)
        + 110.0 * np.exp(-((dist - 5050.0) / 160.0) ** 2)
    )
    speed = np.clip(336.0 + speed_bias - corner_dips, 78.0, 354.0)
    ds_dt = np.gradient(speed, dist)
    brake = (ds_dt < -0.18).astype(bool)
    throttle = np.where(brake, 0.0, np.clip(75.0 + ds_dt * 120.0, 25.0, 100.0))
    gear = np.clip(np.rint(speed / 43.0), 1, 8).astype(int)
    rpm = 9200.0 + (speed % 43.0) / 43.0 * 2900.0
    drs = np.where((speed > 295.0) & (~brake) & ((dist < 800) | ((dist > 2600) & (dist < 3450))), 12, 0)

    # Integrate realistic non-linear elapsed time scaled to exact lap_duration_s
    inv_v = 1.0 / np.maximum(speed / 3.6, 10.0)
    raw_t = np.cumsum(np.gradient(dist) * inv_v)
    raw_t -= raw_t[0]
    scaled_t = raw_t * (lap_duration_s / raw_t[-1])

    return pd.DataFrame(
        {
            "Distance": dist,
            "Speed": speed,
            "Throttle": throttle,
            "Brake": brake,
            "nGear": gear,
            "RPM": rpm,
            "DRS": drs,
            "X": x,
            "Y": y,
            "Time": pd.to_timedelta(scaled_t, unit="s"),
        }
    )


@pytest.fixture()
def synthetic_f1_session():
    """Build a synthetic 3-driver FastF1 session (LEC, VER, NOR — plus teammate PIA)."""
    telemetries: dict[tuple[str, int], pd.DataFrame] = {}
    rows: list[dict] = []

    specs = [
        ("LEC", "Charles Leclerc", "16", "Ferrari", 79.327, 3.0, "SOFT"),
        ("VER", "Max Verstappen", "1", "Red Bull Racing", 79.485, 0.0, "SOFT"),
        ("NOR", "Lando Norris", "4", "McLaren", 79.410, 1.5, "MEDIUM"),
        ("PIA", "Oscar Piastri", "81", "McLaren", 79.590, -1.0, "HARD"),
    ]

    for code, _full, _num, team, base_lt, bias, comp in specs:
        for lap_n in (1, 2, 3):
            lt_s = base_lt + (0.45 if lap_n == 1 else (0.0 if lap_n == 2 else 8.5))
            telemetries[(code, lap_n)] = _make_lap_telemetry(lt_s, speed_bias=bias - (lap_n == 1) * 2.0)
            rows.append(
                {
                    "Driver": code,
                    "Team": team,
                    "LapNumber": lap_n,
                    "LapTime": pd.Timedelta(seconds=lt_s),
                    "Sector1Time": pd.Timedelta(seconds=lt_s * 0.33),
                    "Sector2Time": pd.Timedelta(seconds=lt_s * 0.34),
                    "Sector3Time": pd.Timedelta(seconds=lt_s * 0.33),
                    "Compound": comp if lap_n < 3 else "MEDIUM",
                    "TyreLife": lap_n + 2,
                    "Stint": 1 if lap_n < 3 else 2,
                    "PitInTime": pd.Timedelta(seconds=100) if lap_n == 3 else pd.NaT,
                    "PitOutTime": pd.NaT,
                    "SpeedST": 346.0 + bias,
                }
            )

    results = pd.DataFrame(
        [
            {"Abbreviation": c, "FullName": fn, "DriverNumber": num, "TeamName": t}
            for c, fn, num, t, *_ in specs
        ]
    )

    corners = pd.DataFrame(
        [
            {"Number": 1, "Letter": "", "Distance": 880.0, "X": 12000.0, "Y": 4000.0},
            {"Number": 4, "Letter": "", "Distance": 2150.0, "X": -9000.0, "Y": 6200.0},
            {"Number": 8, "Letter": "", "Distance": 3650.0, "X": -11000.0, "Y": -4500.0},
            {"Number": 11, "Letter": "", "Distance": 5050.0, "X": 9500.0, "Y": -5100.0},
        ]
    )

    weather = pd.DataFrame(
        {"AirTemp": [27.4, 27.6], "TrackTemp": [43.2, 43.8], "Humidity": [41.0, 40.0], "Rainfall": [False, False]}
    )

    session = SimpleNamespace(
        name="Qualifying",
        event={"EventName": "Italian Grand Prix", "EventDate": "2024-09-01"},
        laps=FakeLaps(rows, telemetries),
        results=results,
        weather_data=weather,
        get_circuit_info=lambda: SimpleNamespace(rotation=28.0, corners=corners),
    )
    return session
