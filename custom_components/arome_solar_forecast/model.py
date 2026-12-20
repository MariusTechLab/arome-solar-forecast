"""Learned forecast methods, scored on the installation's own history.

Pure numpy, no Home Assistant import: the integration and tools/replay.py
use the same code, so a method compared offline behaves the same once
installed.

Data are hourly, keyed by the start of the UTC hour (POSIX seconds). A table
is a dict of numpy arrays sharing the "ts" column:

  a0_*   latest AROME run (what the forecast API returns for today)
  a1_*   AROME run of the previous day (planning the next day)
  i0_*, i1_*   ICON-D2, same two horizons (second opinion on clouds)
  e0_<model>_*, e1_<model>_*   the other weather models of the multi method
  s_*    Meteosat observation (Open-Meteo satellite archive, ~20 min latency)
  actual measured production, mean kW over the hour

Methods, all returning kW per hour:

  raw        irradiance -> PV model, no learning
  correction factors by UTC hour learned from actual/forecast (the 1.x rule)
  physical   actual ~ a[UTC hour] * direct beam + b * diffuse; shade only
             acts on the beam, so a cloudy day does not distort it
  ml         gradient boosting on weather, sun position and physics
  ml_sat     ml + the satellite observation of the previous hour (nowcast)
  multi      median weather of five models, then the mean of a physical fit
             and of the ratios measured in the most similar past hours

Each night every method is replayed on the last days with models trained
only on the days before (walk-forward), and the best recent score is used.
"""

from __future__ import annotations

from collections.abc import Callable, Iterable, Sequence
from dataclasses import dataclass, field
from datetime import date, datetime, timedelta, timezone

import numpy as np

from .forecast import PvArray, PvSystem, Slot, auto_correction
from .gbrt import GradientBoosting
from .solar import clear_sky_ghi, plane_of_array, solar_position

HOUR = 3600

# Open-Meteo hourly variables. AROME is asked for both horizons where the
# archive has them; low/mid/high clouds and humidity have no day-1 archive.
AROME_VARS = ("shortwave_radiation", "direct_radiation", "diffuse_radiation", "direct_normal_irradiance",
              "global_tilted_irradiance", "cloud_cover", "cloud_cover_low", "cloud_cover_mid",
              "cloud_cover_high", "temperature_2m", "wind_speed_10m", "relative_humidity_2m")
AROME_DAY1_VARS = ("shortwave_radiation", "direct_radiation", "diffuse_radiation", "direct_normal_irradiance",
                   "global_tilted_irradiance", "cloud_cover", "temperature_2m", "wind_speed_10m")
ICON_VARS = {"global_tilted_irradiance": "gti", "cloud_cover": "cloud"}
SAT_VARS = {"shortwave_radiation": "ghi", "global_tilted_irradiance": "gti"}
ENSEMBLE = ("ecmwf_ifs", "ukmo_global_deterministic_10km", "meteoswiss_icon_seamless", "icon_eu")
ENSEMBLE_VARS = ("shortwave_radiation", "direct_normal_irradiance", "diffuse_radiation", "temperature_2m",
                 "cloud_cover", "cloud_cover_low", "cloud_cover_mid", "cloud_cover_high")
ENSEMBLE_DAY1_VARS = ENSEMBLE_VARS[:5]
MEDIAN_VARS = ENSEMBLE_VARS[:4]  # replace the AROME values in the physics

FEATURES = ("shortwave_radiation", "direct_radiation", "diffuse_radiation", "direct_normal_irradiance",
            "global_tilted_irradiance", "cloud_cover", "cloud_cover_low", "cloud_cover_mid", "cloud_cover_high",
            "temperature_2m", "wind_speed_10m", "relative_humidity_2m", "raw", "beam", "diff", "clear",
            "icon_gti", "icon_cloud", "sun_elev", "sun_az", "cs_ghi")
SAT_FEATURES = FEATURES + ("clear_s_lag1", "clear_lag1", "sat_ratio_lag1")

METHODS = ("raw", "correction", "physical", "ml", "ml_sat", "multi")
CURRENT_HOUR_ONLY = ("ml_sat",)  # needs the last observed hour: never picked for the whole curve
USED = "used"  # live log only: the forecast actually published (chosen methods)
EXTERNAL = "ext:"  # live log only: prefix of other forecast integrations kept for comparison
HORIZONS = ("same_day", "day_ahead")  # latest run / previous-day run

DAYLIGHT_ELEVATION = 2.0
MIN_VALID_SHARE = 0.5  # a day is used when at least half of its daylight hours are valid
RECENT_EXCLUDED_DAYS = 14
PHYSICAL_DAYS = 21  # window of the physical fit
PHYSICAL_MIN_DAYS = 7
ML_MIN_DAYS = 21
CORRECTION_DAYS = 14
MULTI_HALF_LIFE = {"same_day": None, "day_ahead": 7.0}  # days; recent weather runs matter more for tomorrow
ANALOG_COUNT = 60
ANALOG_BANDWIDTH = 0.04  # on the squared distance
ANALOG_CLOSE = 0.04  # squared distance of a close hour
ANALOG_FULL = 25  # close hours for full confidence
ANALOG_CEILING = 1.25  # margin over the 90th percentile of the ratios
SCORE_DAYS = 14  # rolling window used to choose the method
SCORE_MIN_DAYS = 5
GBRT_PARAMS = {"max_iter": 300, "learning_rate": 0.05, "max_leaf_nodes": 15, "min_samples_leaf": 20,
               "l2_regularization": 1.0}

Table = dict[str, np.ndarray]

FORECAST_URL = "https://api.open-meteo.com/v1/forecast"
ARCHIVE_URL = "https://previous-runs-api.open-meteo.com/v1/forecast"
SATELLITE_URL = "https://satellite-api.open-meteo.com/v1/archive"
AROME = "meteofrance_arome_france"
ICON = "icon_d2"
SATELLITE = "satellite_radiation_seamless"


@dataclass(frozen=True)
class Request:
    """One Open-Meteo call and where its hourly variables go in the table."""

    url: str
    params: dict[str, str]
    columns: dict[str, str]
    optional: bool = False  # the forecast works without it


def _base(latitude: float, longitude: float, array: PvArray) -> dict[str, str]:
    # Tilted irradiance is only a model input (for the main roof plane): the
    # PV power itself is computed from GHI/DNI/DHI for every plane.
    return {"latitude": f"{latitude:.4f}", "longitude": f"{longitude:.4f}", "tilt": f"{array.tilt:g}",
            "azimuth": f"{array.openmeteo_azimuth:g}", "timezone": "UTC"}


def history_requests(latitude: float, longitude: float, array: PvArray, start: date, end: date) -> list[Request]:
    """Archived forecasts (both horizons) and satellite observations, for training and replay."""
    span = {"start_date": start.isoformat(), "end_date": end.isoformat()}
    base = {**_base(latitude, longitude, array), **span}
    arome = {v: "a0_" + v for v in AROME_VARS} | {v + "_previous_day1": "a1_" + v for v in AROME_DAY1_VARS}
    icon = {v: "i0_" + c for v, c in ICON_VARS.items()} | {v + "_previous_day1": "i1_" + c for v, c in ICON_VARS.items()}
    requests = [
        Request(ARCHIVE_URL, {**base, "models": AROME, "hourly": ",".join(arome)}, arome),
        Request(ARCHIVE_URL, {**base, "models": ICON, "hourly": ",".join(icon)}, icon),
        Request(SATELLITE_URL, {**base, "models": SATELLITE, "hourly": ",".join(SAT_VARS)},
                {v: "s_" + c for v, c in SAT_VARS.items()}, optional=True),
    ]
    for model in ENSEMBLE:
        columns = {v: f"e0_{model}_{v}" for v in ENSEMBLE_VARS}
        columns |= {v + "_previous_day1": f"e1_{model}_{v}" for v in ENSEMBLE_DAY1_VARS}
        requests.append(Request(ARCHIVE_URL, {**base, "models": model, "hourly": ",".join(columns)}, columns,
                                optional=True))
    return requests


def live_requests(latitude: float, longitude: float, array: PvArray, satellite: bool) -> list[Request]:
    """Latest AROME and ICON-D2 runs (yesterday to tomorrow) and the recent satellite hours.

    The latest run fills both horizons, except the variables the day-1
    archive does not have: they stay empty for the day-ahead inputs, as in
    training and replay.
    """
    base = _base(latitude, longitude, array)
    names = list(AROME_VARS) + list(ICON_VARS)
    columns = {f"{v}_{AROME}": "a0_" + v for v in AROME_VARS}
    columns |= {f"{v}_{ICON}": "i0_" + c for v, c in ICON_VARS.items()}
    requests = [Request(FORECAST_URL, {**base, "models": f"{AROME},{ICON}", "hourly": ",".join(names),
                                       "past_days": "1", "forecast_days": "2"}, columns)]
    ensemble = {f"{v}_{model}": f"e0_{model}_{v}" for model in ENSEMBLE for v in ENSEMBLE_VARS}
    requests.append(Request(FORECAST_URL, {**base, "models": ",".join(ENSEMBLE), "hourly": ",".join(ENSEMBLE_VARS),
                                           "past_days": "1", "forecast_days": "2"}, ensemble, optional=True))
    if satellite:
        today = datetime.now(timezone.utc).date()
        requests.append(Request(SATELLITE_URL, {**base, "models": SATELLITE, "hourly": ",".join(SAT_VARS),
                                                "start_date": (today - timedelta(days=1)).isoformat(),
                                                "end_date": today.isoformat()},
                                {v: "s_" + c for v, c in SAT_VARS.items()}, optional=True))
    return requests


def copy_day_ahead(table: Table) -> None:
    """Live table: the latest run also serves as day-ahead input (same columns as the archive)."""
    for v in AROME_DAY1_VARS:
        if "a0_" + v in table:
            table["a1_" + v] = table["a0_" + v].copy()
    for c in ICON_VARS.values():
        if "i0_" + c in table:
            table["i1_" + c] = table["i0_" + c].copy()
    for model in ENSEMBLE:
        for v in ENSEMBLE_DAY1_VARS:
            if f"e0_{model}_{v}" in table:
                table[f"e1_{model}_{v}"] = table[f"e0_{model}_{v}"].copy()


# ---------------------------------------------------------------- data table

def empty_table(start: datetime, end: datetime) -> Table:
    """Hourly rows from `start` (included) to `end` (excluded), UTC."""
    first = int(start.timestamp()) // HOUR * HOUR
    last = int(end.timestamp()) // HOUR * HOUR
    return {"ts": np.arange(first, last, HOUR, dtype=np.int64)}


def _column(table: Table, name: str) -> np.ndarray:
    if name not in table:
        table[name] = np.full(len(table["ts"]), np.nan)
    return table[name]


def add_open_meteo(table: Table, block: dict, columns: dict[str, str]) -> None:
    """Copy an Open-Meteo hourly block into the table.

    columns maps the API variable name to the table column. Radiation is the
    mean of the preceding hour, so a value stamped T goes to the row T - 1 h
    (the other variables are moved the same way, a negligible shift).
    """
    times = block.get("time") or []
    if not times:
        return
    ts = np.array([int(datetime.fromisoformat(t).replace(tzinfo=timezone.utc).timestamp()) - HOUR for t in times])
    index = (ts - table["ts"][0]) // HOUR
    ok = (index >= 0) & (index < len(table["ts"]))
    for api_name, col in columns.items():
        values = block.get(api_name)
        if values is None:
            continue
        arr = np.array([np.nan if v is None else float(v) for v in values])
        _column(table, col)[index[ok]] = arr[ok]


def add_series(table: Table, column: str, values: dict[datetime, float]) -> None:
    """Values keyed by the start of the UTC hour (e.g. measured production)."""
    col = _column(table, column)
    first, n = table["ts"][0], len(table["ts"])
    for when, value in values.items():
        i = (int(when.timestamp()) - first) // HOUR
        if 0 <= i < n and value is not None:
            col[i] = float(value)


def local_days(ts: np.ndarray, tz) -> np.ndarray:
    """Local date of each row, as an ordinal (int)."""
    return np.array([datetime.fromtimestamp(int(t), tz).date().toordinal() for t in ts])


def utc_hours(ts: np.ndarray) -> np.ndarray:
    return (ts // HOUR) % 24


# ------------------------------------------------------------------ features

def _pv(system: PvSystem, kwp: float, poa: np.ndarray, temp: np.ndarray) -> np.ndarray:
    cell = temp + system.cell_heating * poa
    dc = kwp * poa / 1000 * (1 + system.temp_coefficient * (cell - 25)) * system.system_efficiency
    return np.maximum(dc * system.inverter_efficiency, 0)


def _lag(values: np.ndarray, ts: np.ndarray) -> np.ndarray:
    out = np.full(len(values), np.nan)
    out[1:] = values[:-1]
    out[1:][np.diff(ts) != HOUR] = np.nan
    return out


def features(table: Table, system: PvSystem, latitude: float, longitude: float, horizon: str = "same_day") -> Table:
    """Model inputs for each row. `horizon` picks the AROME/ICON run (a0/i0 or a1/i1)."""
    ts = table["ts"]
    n = len(ts)
    w, ic = ("a0_", "i0_") if horizon == "same_day" else ("a1_", "i1_")
    get = lambda name: table.get(name, np.full(n, np.nan))  # noqa: E731
    zenith, azimuth, dni_extra = solar_position(ts + HOUR / 2, latitude, longitude)
    temp = np.nan_to_num(get(w + "temperature_2m"), nan=15.0)
    ghi, dni, dhi = get(w + "shortwave_radiation"), get(w + "direct_normal_irradiance"), get(w + "diffuse_radiation")
    beam, diff = np.zeros(n), np.zeros(n)
    for array in system.arrays:
        b, d = plane_of_array(ghi, dni, dhi, zenith, azimuth, dni_extra, array.tilt, array.azimuth)
        beam += _pv(system, array.kwp, b, temp)
        diff += _pv(system, array.kwp, d, temp)
    ac = system.inverter_kw or np.inf
    missing = np.isnan(ghi)
    out: Table = {"ts": ts}
    for name in FEATURES[:12]:
        out[name] = get(w + name)
    out["raw"] = np.where(missing, np.nan, np.minimum(beam + diff, ac))
    out["beam"] = np.where(missing, np.nan, beam)
    out["diff"] = np.where(missing, np.nan, diff)
    cs = clear_sky_ghi(zenith)
    out["cs_ghi"] = cs
    out["clear"] = np.clip(ghi / np.where(cs > 20, cs, np.nan), 0, 1.5)
    out["icon_gti"] = get(ic + "gti")
    out["icon_cloud"] = get(ic + "cloud")
    out["sun_elev"] = 90 - zenith
    out["sun_az"] = azimuth
    # Satellite: what was observed in the previous hour, against what AROME had forecast.
    clear_s = np.clip(get("s_ghi") / np.where(cs > 20, cs, np.nan), 0, 1.5)
    gti = get(w + "global_tilted_irradiance")
    ratio = np.clip(get("s_gti") / np.where(gti > 30, gti, np.nan), 0.2, 2)
    out["clear_s_lag1"] = _lag(clear_s, ts)
    out["clear_lag1"] = _lag(out["clear"], ts)
    out["sat_ratio_lag1"] = _lag(ratio, ts)
    out["sat_gti"] = get("s_gti")  # same hour; only used to check the measurements
    return out


def _median(table: Table, horizon: str, name: str) -> np.ndarray:
    """Median of AROME and the ensemble models for one variable, NaN where they are all missing."""
    n = len(table["ts"])
    p = horizon_prefix(horizon)
    columns = [table.get(f"a{p}_{name}", np.full(n, np.nan))]
    columns += [table.get(f"e{p}_{model}_{name}", np.full(n, np.nan)) for model in ENSEMBLE]
    stack = np.vstack(columns)
    out = np.full(n, np.nan)
    some = ~np.isnan(stack).all(axis=0)
    out[some] = np.nanmedian(stack[:, some], axis=0)
    return out


def horizon_prefix(horizon: str) -> str:
    return "0" if horizon == "same_day" else "1"


def keep_multi(new: "Models", previous: "Models | None") -> None:
    """One night without the other weather models must not lose the multi method: keep the last one trained."""
    if new.multi is None and previous is not None:
        new.multi = previous.multi


def has_ensemble(table: Table) -> bool:
    return any(f"e0_{model}_shortwave_radiation" in table for model in ENSEMBLE)


def ensemble_features(table: Table, system: PvSystem, latitude: float, longitude: float) -> dict[str, Table]:
    """Model inputs on the median weather, by horizon; empty without the other models."""
    if not has_ensemble(table):
        return {}
    out = {}
    for horizon in HORIZONS:
        p = horizon_prefix(horizon)
        median = dict(table)
        for name in MEDIAN_VARS:
            median[f"a{p}_{name}"] = _median(table, horizon, name)
        feats = features(median, system, latitude, longitude, horizon)
        low, mid, high = (_median(table, horizon, f"cloud_cover_{layer}") for layer in ("low", "mid", "high"))
        layered = np.minimum(100, np.nan_to_num(low) + 0.6 * np.nan_to_num(mid) + 0.2 * np.nan_to_num(high))
        feats["cloud_eff"] = np.where(np.isnan(low), _median(table, horizon, "cloud_cover"), layered)
        out[horizon] = feats
    return out


def matrix(feats: Table, names: Sequence[str]) -> np.ndarray:
    return np.column_stack([feats[name] for name in names])


# ------------------------------------------------------------------ training

@dataclass
class Models:
    """Everything learned from the history, serialisable to JSON."""

    physical: dict | None = None  # {"a": 24 factors by UTC hour, "b": diffuse factor}
    correction: list[float] | None = None  # 24 factors by UTC hour
    ml: dict | None = None
    ml_sat: dict | None = None
    multi: dict | None = None  # by horizon: physical factors and the library of past hours
    days: int = 0  # good days used
    until: str | None = None  # last day used (ISO)
    excluded: dict[str, int] = field(default_factory=dict)  # daylight hours left out, by reason
    excluded_recent: list[list] = field(default_factory=list)  # [ts, reason] of the last days
    _cache: dict = field(default_factory=dict, repr=False)

    def to_dict(self) -> dict:
        return {"physical": self.physical, "correction": self.correction, "ml": self.ml, "ml_sat": self.ml_sat,
                "multi": self.multi, "days": self.days, "until": self.until, "excluded": self.excluded,
                "excluded_recent": self.excluded_recent}

    @classmethod
    def from_dict(cls, data: dict) -> Models:
        return cls(data.get("physical"), data.get("correction"), data.get("ml"), data.get("ml_sat"),
                   data.get("multi"), int(data.get("days", 0)), data.get("until"), data.get("excluded") or {},
                   data.get("excluded_recent") or [])

    def booster(self, name: str) -> GradientBoosting | None:
        if name not in self._cache and getattr(self, name):
            self._cache[name] = GradientBoosting.from_dict(getattr(self, name))
        return self._cache.get(name)

    def available(self) -> list[str]:
        out = ["raw"]
        if self.correction:
            out.append("correction")
        if self.physical:
            out.append("physical")
        if self.ml:
            out.append("ml")
        if self.ml_sat:
            out.append("ml_sat")
        if self.multi:
            out.append("multi")
        return out


def check_hours(feats: Table, actual: np.ndarray, system: PvSystem) -> np.ndarray:
    """Why each daylight hour must be left out ("" = valid).

    missing   no production statistics (sensor unavailable, recorder gap) or no forecast
    catch_up  first hour after a gap: an energy counter adds the missed energy to it
    spike     more than the installation can produce
    outage    almost nothing while the satellite saw sun (or, without satellite,
              while a clear sky was forecast): power cut, inverter or monitoring gateway off
    """
    n = len(actual)
    kwp = sum(a.kwp for a in system.arrays)
    limit = 1.1 * (system.inverter_kw or kwp)
    daylight = feats["sun_elev"] > DAYLIGHT_ELEVATION
    reason = np.full(n, "", dtype=object)
    with np.errstate(invalid="ignore"):
        expected_sat = kwp * feats["sat_gti"] / 1000 * 0.85
        sunny = np.where(np.isnan(expected_sat), (feats["raw"] > 0.3 * kwp) & (feats["clear"] > 0.7),
                         expected_sat > 0.2 * kwp)
        reason[(actual < 0.02 * kwp) & sunny] = "outage"
        reason[actual > limit] = "spike"
    gap = np.zeros(n, dtype=bool)
    gap[1:] = np.isnan(actual[:-1]) & (np.diff(feats["ts"]) == HOUR)
    reason[gap & ~np.isnan(actual)] = "catch_up"
    reason[np.isnan(actual) | np.isnan(feats["raw"])] = "missing"
    reason[~daylight] = ""
    return reason


def good_days(feats: Table, actual: np.ndarray, days: np.ndarray, reasons: np.ndarray) -> set[int]:
    """Days with enough valid daylight hours, and no outage of the whole day."""
    daylight = feats["sun_elev"] > DAYLIGHT_ELEVATION
    valid = daylight & (reasons == "")
    out = set()
    for d in np.unique(days):
        day = (days == d) & daylight
        m = (days == d) & valid
        if not day.any() or m.sum() < MIN_VALID_SHARE * day.sum():
            continue
        if np.nansum(actual[m]) >= 0.05 * np.nansum(feats["raw"][m]) and np.nansum(feats["raw"][m]) > 0:
            out.add(int(d))
    return out


def fit_physical(beam: np.ndarray, diff: np.ndarray, hours: np.ndarray, actual: np.ndarray, kwp: float,
                 weights: np.ndarray | None = None) -> dict:
    """Alternating least squares: a per UTC hour (beam, i.e. shade) and one b (diffuse)."""
    keep = (beam + diff) > 0.05 * kwp
    beam, diff, hours, actual = beam[keep], diff[keep], hours[keep], actual[keep]
    if weights is not None:
        root = np.sqrt(weights[keep])
        beam, diff, actual = beam * root, diff * root, actual * root
    a, b = np.ones(24), 1.0
    for _ in range(8):
        for h in np.unique(hours):
            m = hours == h
            bb = beam[m]
            if (bb ** 2).sum() > 0.05:
                a[h] = np.clip((bb * (actual[m] - b * diff[m])).sum() / (bb ** 2).sum(), 0, 1.3)
        rest = actual - a[hours] * beam
        if (diff ** 2).sum() > 0:
            b = float(np.clip((diff * rest).sum() / (diff ** 2).sum(), 0.4, 1.4))
    return {"a": [round(float(x), 4) for x in a], "b": round(b, 4)}


def fit_correction(feats: Table, actual: np.ndarray, rows: np.ndarray, system: PvSystem, tz) -> list[float]:
    """The 1.x automatic correction, by UTC hour, on the given rows."""
    ts = feats["ts"][rows]
    when = [datetime.fromtimestamp(int(t), timezone.utc) for t in ts]
    forecast = {w: float(v) for w, v in zip(when, feats["raw"][rows]) if not np.isnan(v)}
    measured = {w: float(v) for w, v in zip(when, actual[rows]) if not np.isnan(v)}
    kwp = sum(a.kwp for a in system.arrays)
    return list(auto_correction(forecast, measured, system.shading, kwp, tz, 60).factors)


def fit_multi(ens: dict[str, Table], actual: np.ndarray, hours: np.ndarray, days: np.ndarray, use: np.ndarray,
              limit: int, system: PvSystem) -> dict:
    """Physical factors and the library of past hours, on the median weather, by horizon."""
    kwp = sum(a.kwp for a in system.arrays)
    floor = max(0.03, 0.02 * kwp)
    out = {}
    for horizon, f in ens.items():
        ok = use & ~np.isnan(f["beam"])
        m = ok & (days >= limit - PHYSICAL_DAYS)
        half = MULTI_HALF_LIFE[horizon]
        weights = 0.5 ** ((limit - days[m]) / half) if half else None
        fitted = fit_physical(f["beam"][m], f["diff"][m], hours[m], actual[m], kwp, weights)
        lib = ok & (f["raw"] >= floor)
        temp = np.nan_to_num(f["temperature_2m"], nan=15.0)
        out[horizon] = {**fitted, "library": {
            "elev": np.round(f["sun_elev"][lib], 2).tolist(), "az": np.round(f["sun_az"][lib], 2).tolist(),
            "cloud": np.round(np.nan_to_num(f["cloud_eff"][lib]), 1).tolist(), "temp": np.round(temp[lib], 1).tolist(),
            "ratio": np.round(actual[lib] / f["raw"][lib], 4).tolist()}}
    return out


def train(table: Table, system: PvSystem, latitude: float, longitude: float, tz, before: date,
          feats: Table | None = None, ens: dict[str, Table] | None = None) -> Models:
    """Learn every method from the good days strictly before `before`."""
    feats = feats if feats is not None else features(table, system, latitude, longitude)
    actual = table.get("actual", np.full(len(table["ts"]), np.nan))
    days = local_days(table["ts"], tz)
    limit = before.toordinal()
    reasons = check_hours(feats, actual, system)
    good = sorted(d for d in good_days(feats, actual, days, reasons) if d < limit)
    models = Models(days=len(good), until=date.fromordinal(good[-1]).isoformat() if good else None)
    past = days < limit
    for r in ("missing", "catch_up", "spike", "outage"):
        if count := int(((reasons == r) & past).sum()):
            models.excluded[r] = count
    recent = np.flatnonzero((reasons != "") & past & (days >= limit - RECENT_EXCLUDED_DAYS))
    models.excluded_recent = [[int(feats["ts"][i]), str(reasons[i])] for i in recent]
    if not good:
        return models
    use = np.isin(days, good) & (reasons == "") & (feats["sun_elev"] > DAYLIGHT_ELEVATION)
    hours = utc_hours(table["ts"])
    kwp = sum(a.kwp for a in system.arrays)
    recent = use & (days >= limit - CORRECTION_DAYS)
    models.correction = [round(x, 3) for x in fit_correction(feats, actual, np.flatnonzero(recent), system, tz)]
    if len(good) >= PHYSICAL_MIN_DAYS:
        m = use & (days >= limit - PHYSICAL_DAYS)
        models.physical = fit_physical(feats["beam"][m], feats["diff"][m], hours[m], actual[m], kwp)
    if len(good) >= ML_MIN_DAYS:
        models.ml = GradientBoosting(**GBRT_PARAMS).fit(matrix(feats, FEATURES)[use], actual[use]).to_dict()
        models.ml_sat = GradientBoosting(**GBRT_PARAMS).fit(matrix(feats, SAT_FEATURES)[use], actual[use]).to_dict()
    ens = ensemble_features(table, system, latitude, longitude) if ens is None else ens
    if ens and len(good) >= PHYSICAL_MIN_DAYS:
        models.multi = fit_multi(ens, actual, hours, days, use, limit, system)
    return models


# ---------------------------------------------------------------- prediction

def analog_ratios(library: dict, elev: float, az: float, cloud: float, temp: float) -> tuple[float, float, float]:
    """Median and 90th percentile of the actual/model ratio in the closest past hours, and the confidence."""
    daz = np.abs(library["az"] - az) % 360
    daz = np.minimum(daz, 360 - daz)
    d2 = (0.7 * ((library["elev"] - elev) / 90) ** 2 + 0.3 * (daz / 180) ** 2
          + ((library["cloud"] - cloud) / 100) ** 2 + 0.3 * ((library["temp"] - temp) / 15) ** 2)
    top = np.argsort(d2)[:ANALOG_COUNT]
    order = top[np.argsort(library["ratio"][top])]
    weights = np.exp(-d2[order] / ANALOG_BANDWIDTH)
    total = weights.sum()
    if total <= 0:
        return 1.0, np.inf, 0.0
    at = np.searchsorted(np.cumsum(weights), np.array([0.5, 0.9]) * total)
    p50, p90 = library["ratio"][order][np.minimum(at, len(order) - 1)]
    close = int((d2[top] <= ANALOG_CLOSE).sum())
    return float(p50), float(p90) if close >= 5 else np.inf, min(1.0, close / ANALOG_FULL)


def predict_multi(models: Models, ens: Table, horizon: str, system: PvSystem) -> np.ndarray:
    """Mean of the physical fit and of the same fit refined by the most similar past hours."""
    learned = models.multi[horizon]
    library = {k: np.asarray(v, dtype=float) for k, v in learned["library"].items()}
    hours = utc_hours(ens["ts"])
    physical = np.asarray(learned["a"])[hours] * ens["beam"] + learned["b"] * ens["diff"]
    ac = system.inverter_kw or np.inf
    physical = np.clip(physical, 0, ac)
    refined = physical.copy()
    temp = np.nan_to_num(ens["temperature_2m"], nan=15.0)
    cloud = np.nan_to_num(ens["cloud_eff"])
    if len(library["ratio"]):
        for i in np.flatnonzero((ens["sun_elev"] > 0) & ~np.isnan(ens["raw"])):
            p50, p90, confidence = analog_ratios(library, ens["sun_elev"][i], ens["sun_az"][i], cloud[i], temp[i])
            value = confidence * p50 * ens["raw"][i] + (1 - confidence) * physical[i]
            refined[i] = min(value, ANALOG_CEILING * p90 * ens["raw"][i])
    out = np.clip((physical + refined) / 2, 0, ac)
    out = np.where(np.isnan(ens["raw"]), np.nan, out)
    return np.where(ens["sun_elev"] > 0, out, 0.0)


def predict(models: Models, feats: Table, method: str, system: PvSystem) -> np.ndarray:
    """kW per row; NaN when the method is not available or inputs are missing."""
    n = len(feats["ts"])
    ac = system.inverter_kw or np.inf
    hours = utc_hours(feats["ts"])
    if method == "raw":
        out = feats["raw"]
    elif method == "correction" and models.correction:
        out = feats["raw"] * np.asarray(models.correction)[hours]
    elif method == "physical" and models.physical:
        a = np.asarray(models.physical["a"])
        out = a[hours] * feats["beam"] + models.physical["b"] * feats["diff"]
    elif method in ("ml", "ml_sat") and models.booster(method):
        names = FEATURES if method == "ml" else SAT_FEATURES
        out = models.booster(method).predict(matrix(feats, names))
        out = np.where(np.isnan(feats["raw"]), np.nan, out)
    else:
        return np.full(n, np.nan)
    out = np.clip(out, 0, ac)
    return np.where(feats["sun_elev"] > 0, out, 0.0)


# -------------------------------------------------------- evaluation records

def day_record(day: date, feats_by_horizon: dict[str, Table], actual: np.ndarray, rows: np.ndarray,
               models: Models, system: PvSystem, reasons: np.ndarray, ens: dict[str, Table] | None = None) -> dict:
    """Replay of every method on one day with models trained before it.

    Hours left out by check_hours have no actual value, so they are not scored.
    """
    ts = feats_by_horizon["same_day"]["ts"][rows]
    bad = reasons[rows]
    record = {"day": day.isoformat(), "ts": [int(t) for t in ts],
              "actual": [None if b or np.isnan(v) else round(float(v), 4) for v, b in zip(actual[rows], bad)],
              "replay": {}}
    if any(bad):
        record["excluded"] = {str(int(t)): str(b) for t, b in zip(ts, bad) if b}
    for horizon, feats in feats_by_horizon.items():
        preds = {}
        sub = {k: v[rows] if k != "ts" else v[rows] for k, v in feats.items()}
        for method in models.available():
            if horizon == "day_ahead" and method == "ml_sat":
                continue  # no satellite observation ahead of time
            if method == "multi":
                if not ens:
                    continue
                values = predict_multi(models, {k: v[rows] for k, v in ens[horizon].items()}, horizon, system)
            else:
                values = predict(models, sub, method, system)
            if not np.isnan(values).all():
                preds[method] = [None if np.isnan(v) else round(float(v), 4) for v in values]
        record["replay"][horizon] = preds
    return record


def _day_errors(record: dict, source: str, horizon: str, method: str) -> tuple[float, float, int, float, float] | None:
    preds = record.get(source, {}).get(horizon, {}).get(method)
    if not preds:
        return None
    pairs = [(p, a) for p, a in zip(preds, record["actual"]) if p is not None and a is not None]
    if len(pairs) < 4:
        return None
    pred_sum = sum(p for p, _ in pairs)
    act_sum = sum(a for _, a in pairs)
    return sum(abs(p - a) for p, a in pairs), abs(pred_sum - act_sum), len(pairs), pred_sum, act_sum


def missed_night(updated: datetime | None, now: datetime, run_time: tuple[int, int]) -> bool:
    """True when tonight's run should have happened and did not (both datetimes in local time)."""
    if updated is None:
        return True
    return updated.date() < now.date() and (now.hour, now.minute) >= run_time


def journal_entry(ts: np.ndarray, days: np.ndarray, daylight: np.ndarray, preds: dict[str, np.ndarray], today: int,
                  hour: int, issued: str) -> dict | None:
    """What every method announces now for the rest of today; the satellite speaks for the current hour only."""
    rows = np.flatnonzero((days == today) & daylight & (ts >= hour))
    if not len(rows):
        return None
    entry: dict = {"hour": hour, "issued": issued, "first": int(ts[rows[0]])}
    for method, values in preds.items():
        part = values[rows]
        if method == "ml_sat":
            if entry["first"] != hour or np.isnan(part[0]):
                continue
            part = part[:1]
        entry[method] = [None if np.isnan(v) else round(float(v), 3) for v in part]
    return entry


def journal_weather(table: Table, days: np.ndarray, daylight: np.ndarray, today: int, hour: int) -> dict:
    """Raw weather of every model for the rest of today, so that new methods can be tested on what was known."""
    rows = np.flatnonzero((days == today) & daylight & (table["ts"] >= hour))
    sources = {"a0_": AROME, "i0_": ICON} | {f"e0_{model}_": model for model in ENSEMBLE}
    out: dict[str, dict] = {}
    for column, values in table.items():
        prefix = next((p for p in sources if column.startswith(p)), None)
        if prefix is None or np.isnan(values[rows]).all():
            continue
        name = column[len(prefix):]
        digits = 1 if name in ("temperature_2m", "wind_speed_10m") else None
        out.setdefault(sources[prefix], {})[name] = [None if np.isnan(v) else round(float(v), digits)
                                                     for v in values[rows]]
    return out


def journal_satellite(table: Table, hour: int) -> dict | None:
    """Latest Meteosat observation available now, and the hour it describes."""
    ghi, gti = table.get("s_ghi"), table.get("s_gti")
    if ghi is None:
        return None
    seen = np.flatnonzero((table["ts"] <= hour) & ~np.isnan(ghi))
    if not len(seen):
        return None
    i = seen[-1]
    return {"hour": int(table["ts"][i]), "ghi": round(float(ghi[i])),
            "gti": None if gti is None or np.isnan(gti[i]) else round(float(gti[i]))}


def journal_morning(entries: Iterable[dict], local_hour: int, ts: Sequence[int]) -> dict[str, list[float | None]]:
    """What was announced for the day at this local hour, aligned on ts: replaces a lost snapshot."""
    entry = next((e for e in entries if e.get("issued", "")[11:13] == f"{local_hour:02d}"), None)
    if not entry:
        return {}
    out = {}
    for method, values in entry.items():
        if method in METHODS + (USED,) and method != "ml_sat" or method.startswith(EXTERNAL):
            at = {entry["first"] + HOUR * i: v for i, v in enumerate(values)}
            out[method] = [at.get(int(t)) for t in ts]
    return out


def journal_current(entries: Iterable[dict], method: str, ts: Iterable[int]) -> list[float | None]:
    """For each hour, the last value of a method announced during that very hour."""
    found = {e["hour"]: e[method][0] for e in entries if e.get("first") == e["hour"] and e.get(method)}
    return [found.get(int(t)) for t in ts]


def scores(records: Iterable[dict], source: str = "replay", last: int | None = SCORE_DAYS,
           until: date | None = None) -> dict[str, dict[str, dict]]:
    """Per horizon and method: hourly MAE (kW), mean daily error (%), bias (%), days."""
    records = sorted(records, key=lambda r: r["day"])
    if until is not None:
        records = [r for r in records if r["day"] <= until.isoformat()]
    if last:
        records = records[-last:]
    out: dict[str, dict[str, dict]] = {}
    external = sorted({m for r in records for preds in r.get(source, {}).values() for m in preds
                       if m.startswith(EXTERNAL)})
    for horizon in HORIZONS:
        for method in (*METHODS, USED, *external):
            abs_sum = hours = 0.0
            day_pcts, pred_tot, act_tot = [], 0.0, 0.0
            for r in records:
                e = _day_errors(r, source, horizon, method)
                if e is None:
                    continue
                abs_sum += e[0]
                hours += e[2]
                pred_tot += e[3]
                act_tot += e[4]
                if e[4] > 0.2:
                    day_pcts.append(100 * e[1] / e[4])
            if not day_pcts:
                continue
            out.setdefault(horizon, {})[method] = {
                "mae_kw": round(abs_sum / hours, 3),
                "day_error_pct": round(sum(day_pcts) / len(day_pcts), 1),
                "bias_pct": round(100 * (pred_tot / act_tot - 1), 1) if act_tot else None,
                "days": len(day_pcts),
            }
    return out


FALLBACK = {"same_day": ("ml", "physical", "correction", "raw"), "day_ahead": ("physical", "correction", "raw")}


def choose(score_table: dict, horizon: str, available: Sequence[str], forced: str | None = None) -> str:
    """Method to use: the forced one if available, else the best recent hourly MAE."""
    if forced and forced in available and forced != "ml_sat":
        return forced
    candidates = {m: s for m, s in score_table.get(horizon, {}).items()
                  if m in available and m not in CURRENT_HOUR_ONLY and s["days"] >= SCORE_MIN_DAYS}
    if candidates:
        return min(candidates, key=lambda m: candidates[m]["mae_kw"])
    return next(m for m in FALLBACK[horizon] + ("raw",) if m in available)


def use_nowcast(score_table: dict, chosen: str, available: Sequence[str]) -> bool:
    """Use the satellite model for the current hour when it beats the chosen method."""
    same = score_table.get("same_day", {})
    sat, base = same.get("ml_sat"), same.get(chosen)
    return ("ml_sat" in available and sat is not None and base is not None
            and sat["days"] >= SCORE_MIN_DAYS and sat["mae_kw"] < base["mae_kw"])



def walk_forward(table: Table, system: PvSystem, latitude: float, longitude: float, tz,
                 days: Iterable[date], progress: Callable[[date], None] | None = None) -> list[dict]:
    """Replay records for `days`, each with models trained on the days before it."""
    feats = {h: features(table, system, latitude, longitude, h) for h in HORIZONS}
    ens = ensemble_features(table, system, latitude, longitude)
    actual = table.get("actual", np.full(len(table["ts"]), np.nan))
    local = local_days(table["ts"], tz)
    daylight = feats["same_day"]["sun_elev"] > DAYLIGHT_ELEVATION
    reasons = check_hours(feats["same_day"], actual, system)
    good = good_days(feats["same_day"], actual, local, reasons)
    records = []
    for day in days:
        if day.toordinal() not in good:
            continue
        models = train(table, system, latitude, longitude, tz, day, feats["same_day"], ens)
        rows = np.flatnonzero((local == day.toordinal()) & daylight)
        records.append(day_record(day, feats, actual, rows, models, system, reasons, ens))
        if progress:
            progress(day)
    return records


def hourly_from_items(items: Iterable[dict]) -> dict[int, float]:
    """Mean kW per UTC hour (ts) from another integration's forecast list.

    Accepts the Solcast format (period_start, pv_estimate in kW) and the
    Helios Forecast / Home Assistant style (datetime, watts in W). The periods
    are assumed to be equal and to cover the hour (15 or 30 minutes).
    """
    sums: dict[int, list[float]] = {}
    for item in items or []:
        if not isinstance(item, dict):
            continue
        when = item.get("period_start") or item.get("datetime")
        if "pv_estimate" in item:
            value = item["pv_estimate"]
        elif "watts" in item:
            value = None if item["watts"] is None else float(item["watts"]) / 1000
        else:
            continue
        if when is None or value is None:
            continue
        try:
            ts = int(datetime.fromisoformat(str(when)).timestamp())
        except ValueError:
            continue
        sums.setdefault(ts // HOUR * HOUR, []).append(float(value))
    return {ts: sum(v) / len(v) for ts, v in sums.items()}


def rescale(curve: list[Slot], target: dict[int, float], limit_kw: float | None = None) -> list[Slot]:
    """Scale each hour of the 15-minute curve so that its mean matches the target (kW).

    The curve keeps its shape inside the hour (fine-grained shading of the
    1.x correction); an hour forecast near zero but expected to produce gets
    a flat value.
    """
    if not target:
        return curve
    sums: dict[int, list[float]] = {}
    for s in curve:
        hour = int(s.start.timestamp()) // HOUR * HOUR
        sums.setdefault(hour, []).append(s.kw)
    out = []
    for s in curve:
        hour = int(s.start.timestamp()) // HOUR * HOUR
        goal = target.get(hour)
        if goal is None:
            out.append(s)
            continue
        values = sums[hour]
        mean = sum(values) / len(values)
        kw = s.kw * goal / mean if mean > 0.02 else goal
        if limit_kw:
            kw = min(kw, limit_kw)
        out.append(Slot(s.start, round(max(kw, 0.0), 4)))
    return out

