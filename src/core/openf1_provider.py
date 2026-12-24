"""Free, zero-account F1 telemetry & session provider powered by OpenF1 + FastF1 CircuitInfo.

Covers all F1 sessions from 2023 onwards with local JSON disk caching and fast per-lap telemetry
loading, seamlessly matching FastF1's Session / Laps / Lap / Telemetry duck-typed interface.
"""

from __future__ import annotations

from collections.abc import Callable
import hashlib
import json
import logging
from pathlib import Path
from typing import Any

from fastf1.mvapi import get_circuit_info
import numpy as np
import pandas as pd
import requests

from src.core.cache_manager import get_active_cache_dir

logger = logging.getLogger(__name__)

OPENF1_BASE = "https://api.openf1.org/v1"
HTTP_TIMEOUT = 20

SESSION_KEY_ALIASES: dict[str, set[str]] = {
    "Practice 1": {"Practice 1"},
    "FP1": {"Practice 1"},
    "Practice 2": {"Practice 2"},
    "FP2": {"Practice 2"},
    "Practice 3": {"Practice 3"},
    "FP3": {"Practice 3"},
    "Qualifying": {"Qualifying"},
    "Q": {"Qualifying"},
    "Sprint": {"Sprint"},
    "S": {"Sprint"},
    "Sprint Qualifying": {"Sprint Qualifying", "Sprint Shootout"},
    "Sprint Shootout": {"Sprint Shootout", "Sprint Qualifying"},
    "SQ": {"Sprint Qualifying", "Sprint Shootout"},
    "SS": {"Sprint Shootout", "Sprint Qualifying"},
    "Race": {"Race"},
    "R": {"Race"},
}


def _openf1_cache_dir() -> Path:
    d = get_active_cache_dir() / "openf1_json"
    d.mkdir(parents=True, exist_ok=True)
    return d


def _cached_get_json(url: str, ttl_permanent: bool = True) -> list[dict[str, Any]]:
    """Fetch JSON list from OpenF1 with local disk cache to make repeat loads instant."""
    digest = hashlib.sha256(url.encode("utf-8")).hexdigest()[:24]
    cache_file = _openf1_cache_dir() / f"{digest}.json"

    if ttl_permanent and cache_file.exists():
        try:
            data = json.loads(cache_file.read_text(encoding="utf-8"))
            if isinstance(data, list):
                return data
        except Exception:
            pass

    resp = requests.get(url, timeout=HTTP_TIMEOUT)
    resp.raise_for_status()
    data = resp.json()
    if not isinstance(data, list):
        raise RuntimeError(f"Risposta imprevista da OpenF1: {data}")

    # Only persist non-empty responses permanently so live/just-finished sessions don't cache empty
    if data:
        try:
            cache_file.write_text(json.dumps(data), encoding="utf-8")
        except OSError:
            pass
    return data


def _fmt_utc_z(ts: pd.Timestamp) -> str:
    if ts.tzinfo is None:
        ts = ts.tz_localize("UTC")
    else:
        ts = ts.tz_convert("UTC")
    return ts.strftime("%Y-%m-%dT%H:%M:%S.%fZ")


class OpenF1TelemetryDF(pd.DataFrame):
    """DataFrame subclass providing FastF1's .add_distance() method."""

    def add_distance(self) -> "OpenF1TelemetryDF":
        return self


class OpenF1Lap(pd.Series):
    """FastF1-compatible Lap row that lazily downloads & caches single-lap 3.7 Hz telemetry."""

    _session_ref: "OpenF1Session | None" = None

    def get_telemetry(self) -> pd.DataFrame:
        sess = getattr(self, "_session_ref", None)
        if sess is None:
            raise RuntimeError("Riferimento sessione OpenF1 mancante sul giro.")
        return sess.fetch_lap_telemetry(self)


class OpenF1Laps:
    """FastF1-compatible Laps collection supporting pick_drivers(), pick_fastest(), filtering, etc."""

    def __init__(self, df: pd.DataFrame, session_ref: "OpenF1Session") -> None:
        self._df = df
        self._session_ref = session_ref

    def __len__(self) -> int:
        return len(self._df)

    @property
    def columns(self):
        return self._df.columns

    def __getitem__(self, key):
        res = self._df[key]
        if isinstance(res, pd.DataFrame):
            return OpenF1Laps(res, self._session_ref)
        return res

    def pick_drivers(self, code: str) -> "OpenF1Laps":
        sub = self._df[self._df["Driver"] == str(code)].copy()
        return OpenF1Laps(sub, self._session_ref)

    def pick_driver(self, code: str) -> "OpenF1Laps":
        return self.pick_drivers(code)

    def sort_values(self, col: str) -> "OpenF1Laps":
        return OpenF1Laps(self._df.sort_values(col), self._session_ref)

    def groupby(self, col: str, dropna: bool = True):
        return self._df.groupby(col, dropna=dropna)

    def iterrows(self):
        return self._df.iterrows()

    @property
    def iloc(self):
        parent = self

        class _Iloc:
            def __getitem__(self, idx: int) -> OpenF1Lap:
                return parent._wrap(parent._df.iloc[idx])

        return _Iloc()

    def pick_fastest(self) -> OpenF1Lap | None:
        valid = self._df[self._df["LapTime"].notna()]
        if len(valid) == 0:
            return None
        best_idx = valid["LapTime"].idxmin()
        return self._wrap(self._df.loc[best_idx])

    def _wrap(self, row: pd.Series) -> OpenF1Lap:
        lap = OpenF1Lap(row)
        object.__setattr__(lap, "_session_ref", self._session_ref)
        return lap


class OpenF1Session:
    """FastF1-compatible Session backed by OpenF1 REST API + FastF1 MultiViewer CircuitInfo."""

    def __init__(
        self,
        year: int,
        session_meta: dict[str, Any],
        event_name: str,
        results_df: pd.DataFrame,
        laps_df: pd.DataFrame,
        weather_df: pd.DataFrame,
    ) -> None:
        self.year = year
        self.session_key = int(session_meta["session_key"])
        self.circuit_key = int(session_meta.get("circuit_key", 0) or 0)
        self.name = str(session_meta.get("session_name", "Session"))
        date_str = str(session_meta.get("date_start", f"{year}-01-01"))[:10]
        self.event = {
            "EventName": event_name,
            "EventDate": date_str,
            "Location": str(session_meta.get("location", "")),
            "Country": str(session_meta.get("country_name", "")),
        }
        self.f1_api_support = True
        self.results = results_df
        self.weather_data = weather_df
        self.laps = OpenF1Laps(laps_df, self)
        self._circuit_info_cache: Any = None
        self._circuit_info_loaded = False
        self._lap_tel_mem_cache: dict[tuple[int, int], pd.DataFrame] = {}

    def get_circuit_info(self) -> Any:
        if not self._circuit_info_loaded:
            self._circuit_info_loaded = True
            if self.circuit_key > 0:
                try:
                    self._circuit_info_cache = get_circuit_info(
                        year=self.year, circuit_key=self.circuit_key
                    )
                except Exception as exc:
                    logger.debug("MultiViewer circuit_info non disponibile: %s", exc)
        return self._circuit_info_cache

    def fetch_lap_telemetry(self, lap_row: pd.Series) -> pd.DataFrame:
        """Fetch & align 3.7 Hz car_data and GPS location for a single driver lap."""
        drv_num = int(lap_row["DriverNumber"])
        lap_num = int(lap_row["LapNumber"])
        cache_key = (drv_num, lap_num)
        if cache_key in self._lap_tel_mem_cache:
            return self._lap_tel_mem_cache[cache_key]

        t0_raw = lap_row.get("LapStartDateUtc")
        lt_td = lap_row.get("LapTime")
        if t0_raw is None or pd.isna(t0_raw):
            raise ValueError(
                f"Timestamp di inizio giro non disponibile per Giro {lap_num} (scegli un giro cronometrato)."
            )

        t0 = pd.Timestamp(t0_raw)
        if t0.tzinfo is None:
            t0 = t0.tz_localize("UTC")
        else:
            t0 = t0.tz_convert("UTC")

        dur_s = float(lt_td.total_seconds()) if (lt_td is not None and not pd.isna(lt_td)) else 95.0
        q_start = _fmt_utc_z(t0 - pd.Timedelta(milliseconds=450))
        q_end = _fmt_utc_z(t0 + pd.Timedelta(seconds=dur_s + 0.55))

        url_cd = (
            f"{OPENF1_BASE}/car_data?session_key={self.session_key}"
            f"&driver_number={drv_num}&date>={q_start}&date<={q_end}"
        )
        url_loc = (
            f"{OPENF1_BASE}/location?session_key={self.session_key}"
            f"&driver_number={drv_num}&date>={q_start}&date<={q_end}"
        )

        cd_list = _cached_get_json(url_cd)
        loc_list = _cached_get_json(url_loc)

        if len(cd_list) < 5:
            raise ValueError(f"Telemetria vettura non presente su OpenF1 per il Giro {lap_num}.")

        cd_df = pd.DataFrame(cd_list)
        cd_ts = pd.to_datetime(cd_df["date"], utc=True, format="ISO8601")
        cd_df["t_sec"] = (cd_ts - t0).dt.total_seconds()
        cd_df = cd_df.sort_values("t_sec").drop_duplicates(subset=["t_sec"])

        # Keep samples within [-0.3, dur_s + 0.3], then interpolate onto clean [0.0 .. dur_s] grid
        t_car = cd_df["t_sec"].to_numpy(dtype=float)
        # Create sample grid anchored strictly at 0.0 and dur_s (~4 Hz native density)
        inner_mask = (t_car > 0.02) & (t_car < dur_s - 0.02)
        t_grid = np.concatenate(([0.0], t_car[inner_mask], [dur_s]))

        def _interp_car(col: str, nearest: bool = False) -> np.ndarray:
            vals = pd.to_numeric(cd_df[col], errors="coerce").ffill().bfill().fillna(0.0).to_numpy(dtype=float)
            if nearest:
                idxs = np.clip(np.searchsorted(t_car, t_grid, side="right") - 1, 0, len(vals) - 1)
                return vals[idxs]
            return np.interp(t_grid, t_car, vals)

        speed = np.clip(_interp_car("speed"), 0.0, 400.0)
        rpm = np.clip(_interp_car("rpm"), 0.0, 20000.0)
        throttle = np.clip(_interp_car("throttle"), 0.0, 100.0)
        brake = np.clip(_interp_car("brake"), 0.0, 100.0)
        n_gear = np.rint(_interp_car("n_gear", nearest=True)).astype(int)
        drs = np.rint(_interp_car("drs", nearest=True)).astype(int)

        if len(loc_list) >= 5:
            loc_df = pd.DataFrame(loc_list)
            loc_ts = pd.to_datetime(loc_df["date"], utc=True, format="ISO8601")
            loc_df["t_sec"] = (loc_ts - t0).dt.total_seconds()
            loc_df = loc_df.sort_values("t_sec").drop_duplicates(subset=["t_sec"])
            t_loc = loc_df["t_sec"].to_numpy(dtype=float)
            x_vals = np.interp(t_grid, t_loc, pd.to_numeric(loc_df["x"], errors="coerce").ffill().bfill().fillna(0.0).to_numpy(dtype=float))
            y_vals = np.interp(t_grid, t_loc, pd.to_numeric(loc_df["y"], errors="coerce").ffill().bfill().fillna(0.0).to_numpy(dtype=float))
            z_vals = np.interp(t_grid, t_loc, pd.to_numeric(loc_df["z"], errors="coerce").ffill().bfill().fillna(0.0).to_numpy(dtype=float))
        else:
            x_vals = np.zeros_like(t_grid)
            y_vals = np.zeros_like(t_grid)
            z_vals = np.zeros_like(t_grid)

        # Integrate Distance [m] via trapezoidal rule: ds = 0.5 * (v_i + v_{i-1}) * dt
        v_ms = speed / 3.6
        dt = np.diff(t_grid, prepend=0.0)
        v_avg = 0.5 * (v_ms + np.roll(v_ms, 1))
        v_avg[0] = 0.0
        distance = np.cumsum(v_avg * dt)

        tel_df = OpenF1TelemetryDF(
            {
                "Time": pd.to_timedelta(t_grid, unit="s"),
                "Distance": distance,
                "Speed": speed,
                "RPM": rpm,
                "nGear": n_gear,
                "Throttle": throttle,
                "Brake": brake,
                "DRS": drs,
                "X": x_vals,
                "Y": y_vals,
                "Z": z_vals,
            }
        )
        self._lap_tel_mem_cache[cache_key] = tel_df
        return tel_df


def load_openf1_session(
    year: int,
    fastf1_session_stub: Any,
    session_identifier: str,
    progress_cb: Callable[[str], None] | None = None,
) -> OpenF1Session:
    """Resolve and load a complete session from OpenF1 matching FastF1's event & session date."""
    if year < 2023:
        raise ValueError(
            f"La stagione {year} precede l'archivio gratuito OpenF1 (disponibile dal 2023 a oggi).\n"
            "Per le stagioni storiche 2018-2022, Formula 1 richiede il login con un account F1 TV "
            "tramite il pulsante '🔑 F1 TV' in alto a destra."
        )

    if progress_cb:
        progress_cb(f"Connessione a OpenF1 ({year}) — ricerca sessione...")

    all_sessions = _cached_get_json(f"{OPENF1_BASE}/sessions?year={year}")
    if not all_sessions:
        raise RuntimeError(f"Nessuna sessione restituita da OpenF1 per la stagione {year}.")

    allowed_names = SESSION_KEY_ALIASES.get(
        session_identifier,
        SESSION_KEY_ALIASES.get(getattr(fastf1_session_stub, "name", ""), {session_identifier}),
    )
    candidates = [s for s in all_sessions if s.get("session_name") in allowed_names]
    if not candidates:
        candidates = all_sessions

    # Match closest session by UTC timestamp from FastF1's schedule
    target_date = getattr(fastf1_session_stub, "date", None)
    ev_name = str(fastf1_session_stub.event.get("EventName", f"GP {year}"))
    ev_loc = str(fastf1_session_stub.event.get("Location", "")).lower()
    ev_country = str(fastf1_session_stub.event.get("Country", "")).lower()

    chosen: dict[str, Any] | None = None
    if target_date is not None and not pd.isna(target_date):
        t_ref = pd.Timestamp(target_date)
        if t_ref.tzinfo is None:
            t_ref = t_ref.tz_localize("UTC")
        else:
            t_ref = t_ref.tz_convert("UTC")

        best_diff = pd.Timedelta(days=999)
        for s in candidates:
            ds = s.get("date_start")
            if not ds:
                continue
            ts = pd.Timestamp(ds)
            if ts.tzinfo is None:
                ts = ts.tz_localize("UTC")
            diff = abs(ts - t_ref)
            if diff < best_diff:
                best_diff = diff
                chosen = s
        if best_diff > pd.Timedelta(days=4):
            chosen = None

    if chosen is None:
        for s in candidates:
            s_loc = str(s.get("location", "")).lower()
            s_cnt = str(s.get("country_name", "")).lower()
            if (ev_loc and ev_loc in s_loc) or (ev_country and ev_country in s_cnt):
                chosen = s
                break

    if chosen is None:
        raise RuntimeError(f"Impossibile trovare '{ev_name} - {session_identifier}' su OpenF1.")

    sk = int(chosen["session_key"])

    if progress_cb:
        progress_cb(f"Scaricamento piloti, giri, gomme e meteo da OpenF1 (session_key={sk})...")

    raw_drivers = _cached_get_json(f"{OPENF1_BASE}/drivers?session_key={sk}")
    raw_laps = _cached_get_json(f"{OPENF1_BASE}/laps?session_key={sk}")
    raw_stints = _cached_get_json(f"{OPENF1_BASE}/stints?session_key={sk}")
    try:
        raw_weather = _cached_get_json(f"{OPENF1_BASE}/weather?session_key={sk}")
    except Exception:
        raw_weather = []

    if not raw_laps or not raw_drivers:
        raise RuntimeError("Dati giri o piloti non ancora pubblicati per questa sessione.")

    # Build drivers lookup
    drv_by_num: dict[int, dict[str, Any]] = {}
    for d in raw_drivers:
        dn = d.get("driver_number")
        if dn is not None:
            drv_by_num[int(dn)] = d

    # Build stint lookup: (driver_number, lap_number) -> (stint_number, compound, tyre_life)
    stint_lookup: dict[tuple[int, int], tuple[int, str, int]] = {}
    for st in raw_stints:
        dn = st.get("driver_number")
        l_start = st.get("lap_start")
        l_end = st.get("lap_end")
        if dn is None or l_start is None or l_end is None:
            continue
        st_num = int(st.get("stint_number", 1) or 1)
        comp = str(st.get("compound", "UNKNOWN") or "UNKNOWN").upper()
        age0 = int(st.get("tyre_age_at_start", 0) or 0)
        for lap_i in range(int(l_start), int(l_end) + 1):
            stint_lookup[(int(dn), lap_i)] = (st_num, comp, age0 + (lap_i - int(l_start)) + 1)

    # Index raw laps by (driver_number, lap_number) so missing Lap 1 date_start can be inferred from Lap 2
    next_lap_start: dict[tuple[int, int], str] = {}
    for lp in raw_laps:
        dn, ln, ds = lp.get("driver_number"), lp.get("lap_number"), lp.get("date_start")
        if dn is not None and ln is not None and ds:
            next_lap_start[(int(dn), int(ln))] = str(ds)

    lap_rows: list[dict[str, Any]] = []
    best_by_driver: dict[int, float] = {}

    for lp in raw_laps:
        dn_raw, ln_raw = lp.get("driver_number"), lp.get("lap_number")
        if dn_raw is None or ln_raw is None:
            continue
        dn = int(dn_raw)
        ln = int(ln_raw)
        d_meta = drv_by_num.get(dn, {})
        abbr = str(d_meta.get("name_acronym") or f"D{dn}")
        team = str(d_meta.get("team_name") or "")

        dur = lp.get("lap_duration")
        dur_f = float(dur) if (dur is not None and dur > 0) else None
        if dur_f is not None:
            if dn not in best_by_driver or dur_f < best_by_driver[dn]:
                best_by_driver[dn] = dur_f

        ds_str = lp.get("date_start")
        if not ds_str and dur_f is not None and (dn, ln + 1) in next_lap_start:
            t_next = pd.Timestamp(next_lap_start[(dn, ln + 1)])
            ds_str = (t_next - pd.Timedelta(seconds=dur_f)).isoformat()
        elif not ds_str and ln == 1 and chosen.get("date_start"):
            ds_str = str(chosen["date_start"])

        st_num, comp, t_life = stint_lookup.get((dn, ln), (1, "UNKNOWN", ln))
        is_pit_out = bool(lp.get("is_pit_out_lap"))

        def _opt_td(key: str):
            v = lp.get(key)
            return pd.Timedelta(seconds=float(v)) if (v is not None and v > 0) else pd.NaT

        lap_rows.append(
            {
                "Driver": abbr,
                "DriverNumber": dn,
                "Team": team,
                "LapNumber": ln,
                "LapTime": pd.Timedelta(seconds=dur_f) if dur_f is not None else pd.NaT,
                "Sector1Time": _opt_td("duration_sector_1"),
                "Sector2Time": _opt_td("duration_sector_2"),
                "Sector3Time": _opt_td("duration_sector_3"),
                "SpeedI1": lp.get("i1_speed"),
                "SpeedI2": lp.get("i2_speed"),
                "SpeedST": lp.get("st_speed"),
                "Compound": comp,
                "TyreLife": t_life,
                "Stint": st_num,
                "PitOutTime": pd.Timedelta(seconds=1) if is_pit_out else pd.NaT,
                "PitInTime": pd.NaT,
                "LapStartDateUtc": ds_str,
            }
        )

    laps_df = pd.DataFrame(lap_rows)

    # Sort drivers by fastest lap time (clean qualifying/practice order, and natural pace order)
    sorted_dns = sorted(
        drv_by_num.keys(),
        key=lambda num: best_by_driver.get(num, 999999.0),
    )
    results_rows = []
    for dn in sorted_dns:
        dm = drv_by_num[dn]
        tc = str(dm.get("team_colour") or "").strip().lstrip("#")
        results_rows.append(
            {
                "DriverNumber": str(dn),
                "Abbreviation": str(dm.get("name_acronym") or f"D{dn}"),
                "FullName": str(dm.get("full_name") or dm.get("broadcast_name") or f"#{dn}"),
                "TeamName": str(dm.get("team_name") or ""),
                "TeamColor": f"#{tc.upper()}" if len(tc) == 6 else "",
            }
        )
    results_df = pd.DataFrame(results_rows)

    if raw_weather:
        w_raw = pd.DataFrame(raw_weather)
        weather_df = pd.DataFrame(
            {
                "AirTemp": pd.to_numeric(w_raw.get("air_temperature"), errors="coerce"),
                "TrackTemp": pd.to_numeric(w_raw.get("track_temperature"), errors="coerce"),
                "Humidity": pd.to_numeric(w_raw.get("humidity"), errors="coerce"),
                "Rainfall": w_raw.get("rainfall", pd.Series(dtype=float)).fillna(0).astype(float) > 0,
            }
        )
    else:
        weather_df = pd.DataFrame()

    return OpenF1Session(
        year=year,
        session_meta=chosen,
        event_name=ev_name,
        results_df=results_df,
        laps_df=laps_df,
        weather_df=weather_df,
    )
