"""Learning from the installation's own production, and the evaluation log.

Every night:
  1. download the archived AROME, ICON-D2 and multi-model forecasts (latest
     and previous-day runs) and the Meteosat observations of the last
     HISTORY_DAYS days, and read the hourly production statistics;
  2. replay each method on the days not yet evaluated, with models trained
     only on the days before (walk-forward), and keep the result;
  3. train the models on all the days up to yesterday;
  4. pick, for today and for tomorrow, the method with the lowest hourly
     error over the last SCORE_DAYS days.

During the day, the latest forecast is converted with the chosen method and
the predictions of every method are saved twice a day (today at 07:00, and
tomorrow at 20:00): once the production is known, they are scored the same
way, which checks the replay against what was really announced. Every hour,
what each method announces for the rest of today also goes to a journal, one
small Store per month, so a day can be followed run after run. It also gives
the satellite a real score: the replay can only estimate it afterwards. The
journal keeps the raw inputs too: the latest satellite observation every hour
and the weather of every model every three hours, to test new methods on what
was really known at the time.

Everything is kept in a Store and returned by the get_history action, so
methods can be compared again later from the accumulated data
(tools/replay.py).
"""

from __future__ import annotations

import asyncio
import hashlib
import json
import logging
import time
from dataclasses import asdict
from datetime import date, datetime, timedelta
from typing import Any

import aiohttp
import numpy as np
from homeassistant.core import HomeAssistant
from homeassistant.helpers import entity_registry as er
from homeassistant.helpers.storage import Store
from homeassistant.util import dt as dt_util

from .const import DOMAIN, VERSION
from .correction import _actual_kwh
from .forecast import PvSystem, Slot
from . import model as M

_LOGGER = logging.getLogger(__name__)

HISTORY_DAYS = 60  # training window
REPLAY_DAYS = 14  # days replayed when the log is empty
KEEP_DAYS = 400  # evaluation log length
SATELLITE_KEEP_HOURS = 72  # hours corrected by the satellite, kept for the charts
JOURNAL_KEEP_MONTHS = 14  # hourly journal length, one Store per month
JOURNAL_SAVE_DELAY = 300  # seconds, so that a power cut loses little
JOURNAL_WEATHER_HOURS = (1, 4, 7, 10, 13, 16)  # local hours: raw weather of every model, runs change slowly
SNAPSHOT_TODAY = 7  # local hour: predictions for today are saved
SNAPSHOT_TOMORROW = 20  # local hour: predictions for tomorrow are saved
RESCALED = ("physical", "ml", "ml_sat", "multi")  # methods that reshape the curve


def journal_months(today: date, count: int) -> list[str]:
    """The last months, newest first, as they name the journal files."""
    index = today.year * 12 + today.month - 1
    return [f"{(index - i) // 12}-{(index - i) % 12 + 1:02d}" for i in range(count)]


def journal_key(entry_id: str, month: str) -> str:
    return f"{DOMAIN}.{entry_id}.journal.{month}"


async def fetch_json(session: aiohttp.ClientSession, request: M.Request) -> dict:
    headers = {"User-Agent": f"HomeAssistant-AromeSolarForecast/{VERSION}"}
    async with asyncio.timeout(60):
        async with session.get(request.url, params=request.params, headers=headers) as response:
            data = await response.json(content_type=None)
            if response.status != 200 or data.get("error"):
                raise ValueError(f"Open-Meteo: {data.get('reason', response.status)}")
            return data


def main_array(system: PvSystem):
    return max(system.arrays, key=lambda a: a.kwp)


def signature(system: PvSystem, entity: str | None) -> str:
    """Models are dropped when the installation or the production sensor changes."""
    data = {"arrays": [asdict(a) for a in system.arrays], "inverter": system.inverter_kw,
            "eff": [system.system_efficiency, system.inverter_efficiency, system.temp_coefficient,
                    system.cell_heating], "entity": entity}
    return hashlib.sha1(json.dumps(data, sort_keys=True).encode()).hexdigest()[:12]


async def history_table(hass: HomeAssistant, session: aiohttp.ClientSession, latitude: float, longitude: float,
                        system: PvSystem, entity: str, first: date, last: date) -> M.Table:
    """Hourly archive + satellite + production for local days first..last."""
    tz = dt_util.get_default_time_zone()
    start = datetime.combine(first, datetime.min.time(), tz)
    end = datetime.combine(last + timedelta(days=1), datetime.min.time(), tz)
    table = M.empty_table(start, end)
    requests = M.history_requests(latitude, longitude, main_array(system), first, last)
    results = await asyncio.gather(*(fetch_json(session, r) for r in requests), return_exceptions=True)
    for request, result in zip(requests, results):
        if isinstance(result, BaseException):
            if request.optional:  # only the nowcast and the multi method need it
                _LOGGER.info("Optional archive unavailable: %s", result)
                continue
            raise result
        M.add_open_meteo(table, result.get("hourly") or {}, request.columns)
    actual = await _actual_kwh(hass, entity, start, end, 60)
    M.add_series(table, "actual", actual)  # kWh in one hour = mean kW
    return table


class Learner:
    """Models, chosen methods and evaluation log of one config entry."""

    def __init__(self, hass: HomeAssistant, entry_id: str, latitude: float, longitude: float,
                 system: PvSystem, entity: str, forced: str | None, compare: list[str] | None = None) -> None:
        self.hass = hass
        self.latitude, self.longitude = latitude, longitude
        self.system = system
        self.entity = entity
        self.forced = forced if forced and forced != "auto" else None
        self.compare = list(compare or [])  # other forecast sensors saved in the live log
        self.signature = signature(system, entity)
        self.models: M.Models | None = None
        self.records: dict[str, dict] = {}
        self.live: dict[str, dict] = {}  # day -> horizon -> {"ts", "issued", method: values}
        self.chosen = {"same_day": "correction", "day_ahead": "correction"}
        self.nowcast = False
        self.multi_curve: list[Slot] = []  # the multi method, published next to the chosen one
        self.satellite: dict[str, list[float]] = {}  # hour ts -> kW without and with the satellite
        self.updated: datetime | None = None
        self.duration: float | None = None
        self.error: str | None = None
        self.live_error: str | None = None
        self._store: Store = Store(hass, 1, f"{DOMAIN}.{entry_id}.learning")
        self._entry_id = entry_id
        self.journal: dict[str, list[dict]] = {}  # day -> hourly entries of the current month
        self._journal_month: str | None = None
        self._journal_file: Store | None = None

    # ------------------------------------------------------------ storage

    async def async_load(self) -> None:
        saved = await self._store.async_load() or {}
        if saved.get("signature") != self.signature:
            return
        self.records = saved.get("records", {})
        self.live = saved.get("live", {})
        self.satellite = saved.get("satellite", {})
        if saved.get("models"):
            self.models = M.Models.from_dict(saved["models"])
            self.updated = dt_util.parse_datetime(saved.get("updated") or "")
            self._choose()

    def _data(self) -> dict:
        return {"signature": self.signature, "version": VERSION, "updated": self.updated and self.updated.isoformat(),
                "models": self.models.to_dict() if self.models else None, "records": self.records, "live": self.live,
                "satellite": self.satellite}

    async def async_save(self) -> None:
        await self._store.async_save(self._data())

    # ------------------------------------------------------------ journal

    def _journal_store(self, month: str) -> Store:
        return Store(self.hass, 1, journal_key(self._entry_id, month))

    async def _journal_days(self, month: str) -> dict[str, list[dict]]:
        if month == self._journal_month:
            return self.journal
        try:
            return await self._journal_store(month).async_load() or {}
        except Exception as err:  # a damaged file must not stop the learning
            _LOGGER.warning("Journal of %s unreadable: %s", month, err)
            return {}

    async def _journal_open(self, month: str) -> None:
        """Older months stay untouched on disk: only the current one is rewritten."""
        if month == self._journal_month:
            return
        if self._journal_file:
            await self._journal_file.async_save(self.journal)  # also cancels the delayed save
        self.journal = await self._journal_days(month)  # a damaged file restarts the month
        self._journal_month, self._journal_file = month, self._journal_store(month)

    async def _journal_prune(self, today: date) -> None:
        # A few months past the limit: a stopped system may have missed a change of month.
        for month in journal_months(today, JOURNAL_KEEP_MONTHS + 3)[JOURNAL_KEEP_MONTHS:]:
            await self._journal_store(month).async_remove()

    async def async_journal(self, days: int) -> dict[str, list[dict]]:
        """The journal of the last days, oldest first."""
        today = dt_util.now().date()
        first = today - timedelta(days=days - 1)
        months = sorted({(first + timedelta(days=i)).isoformat()[:7] for i in range(days)})
        result: dict[str, list[dict]] = {}
        for month in months:
            result.update(await self._journal_days(month))
        return {d: v for d, v in sorted(result.items()) if d >= first.isoformat()}

    async def _journal_note(self, now: datetime, table: M.Table, days: np.ndarray, feats: M.Table,
                            preds: dict[str, np.ndarray]) -> None:
        """One entry per hour, from the first refresh of that hour. Never stops the forecast."""
        try:
            day = now.date().isoformat()
            await self._journal_open(day[:7])
            hour = int(now.timestamp()) // M.HOUR * M.HOUR
            entries = self.journal.get(day, [])
            if "ml_sat" in preds:
                preds = {**preds, "ml_sat": np.where(np.isnan(feats["clear_s_lag1"]), np.nan, preds["ml_sat"])}
            if entries and entries[-1]["hour"] == hour:
                # The observation of the previous hour comes out during the hour: the satellite
                # value and the latest observation are updated until the hour ends.
                if self._journal_update_hour(entries[-1], table, preds.get("ml_sat"), hour) and self._journal_file:
                    self._journal_file.async_delay_save(lambda: self.journal, JOURNAL_SAVE_DELAY)
                return
            daylight = feats["sun_elev"] > M.DAYLIGHT_ELEVATION
            today = now.date().toordinal()
            entry = M.journal_entry(table["ts"], days, daylight, preds, today, hour,
                                    now.isoformat(timespec="minutes"))
            if entry and self._journal_file:
                if satellite := M.journal_satellite(table, hour):
                    entry["satellite"] = satellite
                if now.hour in JOURNAL_WEATHER_HOURS:
                    entry["weather"] = M.journal_weather(table, days, daylight, today, hour)
                self.journal.setdefault(day, []).append(entry)
                self._journal_file.async_delay_save(lambda: self.journal, JOURNAL_SAVE_DELAY)
        except Exception as err:
            _LOGGER.warning("Forecast journal not updated: %s", err)

    @staticmethod
    def _journal_update_hour(entry: dict, table: M.Table, satellite: np.ndarray | None, hour: int) -> bool:
        changed = False
        if satellite is not None and entry.get("first") == hour:
            rows = np.flatnonzero(table["ts"] == hour)
            if len(rows) and not np.isnan(satellite[rows[0]]):
                value = [round(float(satellite[rows[0]]), 3)]
                changed = entry.get("ml_sat") != value
                entry["ml_sat"] = value
        observed = M.journal_satellite(table, hour)
        if observed and observed != entry.get("satellite"):
            entry["satellite"] = observed
            changed = True
        return changed

    # ----------------------------------------------------------- learning

    @property
    def needs_run(self) -> bool:
        return (self.models is None or self.updated is None or self.models.multi is None
                or dt_util.utcnow() - self.updated > timedelta(hours=30))

    async def async_run(self, session: aiohttp.ClientSession) -> None:
        tz = dt_util.get_default_time_zone()
        today = dt_util.now().date()
        yesterday = today - timedelta(days=1)
        table = await history_table(self.hass, session, self.latitude, self.longitude, self.system, self.entity,
                                    today - timedelta(days=HISTORY_DAYS), yesterday)
        # A record kept from before the multi method gets its replay too.
        ensemble = M.has_ensemble(table)
        todo = [d for d in (yesterday - timedelta(days=i) for i in range(REPLAY_DAYS - 1, -1, -1))
                if d.isoformat() not in self.records
                or (ensemble and "multi" not in self.records[d.isoformat()]["replay"].get("same_day", {}))]

        def work() -> tuple[list[dict], M.Models, float]:
            began = time.monotonic()
            records = M.walk_forward(table, self.system, self.latitude, self.longitude, tz, todo)
            feats = M.features(table, self.system, self.latitude, self.longitude)
            models = M.train(table, self.system, self.latitude, self.longitude, tz, today, feats)
            return records, models, time.monotonic() - began

        records, models, self.duration = await self.hass.async_add_executor_job(work)
        for record in records:
            if record["day"] in self.records:
                self.records[record["day"]]["replay"] = record["replay"]
                continue
            self._attach_live(record, (await self._journal_days(record["day"][:7])).get(record["day"], []))
            self.records[record["day"]] = record
        # A day left out then repaired (production sensor down) finds its announcements in the journal.
        for day in (yesterday - timedelta(days=i) for i in range(REPLAY_DAYS)):
            record = self.records.get(day.isoformat())
            if record and M.USED not in record.get("live", {}).get("same_day", {}):
                self._attach_live(record, (await self._journal_days(record["day"][:7])).get(record["day"], []))
        oldest = (today - timedelta(days=KEEP_DAYS)).isoformat()
        self.records = {d: r for d, r in sorted(self.records.items()) if d >= oldest}
        # Kept as long as a day can still be replayed, not only until the next night.
        self.live = {d: v for d, v in self.live.items() if d >= (today - timedelta(days=REPLAY_DAYS)).isoformat()}
        await self._journal_prune(today)
        M.keep_multi(models, self.models)
        self.models = models
        self.updated = dt_util.utcnow()
        self.error = None
        self._choose()
        await self.async_save()
        _LOGGER.debug("Learning done in %.1f s: %s days, %s replayed, methods %s", self.duration, models.days,
                      len(records), self.chosen)

    def _attach_live(self, record: dict, journal: list[dict]) -> None:
        """Predictions announced in real time for that day, aligned on the replay hours."""
        live: dict[str, dict] = {h: dict(v) for h, v in record.get("live", {}).items()}
        for horizon, snap in self.live.get(record["day"], {}).items():
            index = {t: i for i, t in enumerate(snap["ts"])}
            live[horizon] = {m: [v[index[t]] if t in index else None for t in record["ts"]]
                             for m, v in snap.items() if m not in ("ts", "issued")}
        if M.USED not in live.get("same_day", {}):
            if morning := M.journal_morning(journal, SNAPSHOT_TODAY, record["ts"]):
                live.setdefault("same_day", {}).update(morning)
        satellite = M.journal_current(journal, "ml_sat", record["ts"])
        if any(v is not None for v in satellite):
            live.setdefault("same_day", {})["ml_sat"] = satellite
        if live:
            record["live"] = live

    def _choose(self) -> None:
        available = self.models.available() if self.models else ["raw"]
        table = M.scores(self.records.values())
        self.chosen = {h: M.choose(table, h, available, self.forced) for h in M.HORIZONS}
        self.nowcast = self.forced in (None, "ml_sat") and M.use_nowcast(table, self.chosen["same_day"], available)

    def score_tables(self) -> dict[str, Any]:
        records = list(self.records.values())
        return {"replay_14d": M.scores(records), "replay_all": M.scores(records, last=None),
                "live_all": M.scores(records, source="live", last=None)}

    # -------------------------------------------------------------- live

    async def async_live(self, session: aiohttp.ClientSession, curve: list[Slot]) -> list[Slot]:
        """Latest forecast converted with the chosen methods; snapshots for the log."""
        if not self.models:
            return curve
        tz = dt_util.get_default_time_zone()
        now = dt_util.now()
        today = now.date()
        start = datetime.combine(today - timedelta(days=1), datetime.min.time(), tz)
        table = M.empty_table(start, start + timedelta(days=3, hours=2))
        need_sat = self.nowcast or self.models.ml_sat is not None
        requests = M.live_requests(self.latitude, self.longitude, main_array(self.system), need_sat)
        results = await asyncio.gather(*(fetch_json(session, r) for r in requests), return_exceptions=True)
        if isinstance(results[0], BaseException):
            raise results[0]
        for request, result in zip(requests, results):
            if not isinstance(result, BaseException):
                M.add_open_meteo(table, result.get("hourly") or {}, request.columns)
        M.copy_day_ahead(table)
        feats = {h: M.features(table, self.system, self.latitude, self.longitude, h) for h in M.HORIZONS}
        days = M.local_days(table["ts"], tz)
        preds = {h: {m: M.predict(self.models, feats[h], m, self.system) for m in self.models.available()
                     if not (h == "day_ahead" and m == "ml_sat") and m != "multi"} for h in M.HORIZONS}
        ens = M.ensemble_features(table, self.system, self.latitude, self.longitude) if self.models.multi else {}
        for horizon, f in ens.items():
            preds[horizon]["multi"] = M.predict_multi(self.models, f, horizon, self.system)
        multi: dict[int, float] = {}
        target: dict[int, float] = {}
        hour_now = int(now.timestamp()) // M.HOUR * M.HOUR
        for i, ts in enumerate(table["ts"]):
            horizon = "same_day" if days[i] <= today.toordinal() else "day_ahead"
            if ens and not np.isnan(preds[horizon]["multi"][i]):
                multi[int(ts)] = float(preds[horizon]["multi"][i])
            method = self.chosen[horizon]
            if horizon == "same_day" and self.nowcast and ts == hour_now and not np.isnan(feats["same_day"]["clear_s_lag1"][i]):
                method = "ml_sat"
            if method not in RESCALED:
                continue
            value = preds[horizon].get(method, table["ts"] * np.nan)[i]
            if not np.isnan(value):
                target[int(ts)] = float(value)
                if method == "ml_sat":
                    # The chosen method is missing when its weather models did not answer.
                    without = preds[horizon].get(self.chosen[horizon], table["ts"] * np.nan)[i]
                    self._note_satellite(int(ts), float(without), float(value))
        result = M.rescale(curve, target, self.system.inverter_kw)
        self.multi_curve = M.rescale(curve, multi, self.system.inverter_kw) if multi else []
        used: dict[int, list[float]] = {}
        for s in result:
            used.setdefault(int(s.start.timestamp()) // M.HOUR * M.HOUR, []).append(s.kw)
        published = np.array([np.mean(used[int(t)]) if int(t) in used else np.nan for t in table["ts"]])
        for horizon in M.HORIZONS:
            preds[horizon][M.USED] = published
        for label, values in self._external(table["ts"]).items():
            for horizon in M.HORIZONS:
                preds[horizon][M.EXTERNAL + label] = values
        self._snapshot(now, table["ts"], days, feats["same_day"], preds)
        await self._journal_note(now, table, days, feats["same_day"], preds["same_day"])
        return result

    def _note_satellite(self, ts: int, without: float, used: float) -> None:
        """Keep the last value of an hour corrected by the satellite; past hours go back to the chosen method."""
        if np.isnan(without):
            return
        new = str(ts) not in self.satellite
        self.satellite[str(ts)] = [round(without, 3), round(used, 3)]
        if new:
            oldest = ts - SATELLITE_KEEP_HOURS * M.HOUR
            self.satellite = {t: v for t, v in self.satellite.items() if int(t) >= oldest}
            self._store.async_delay_save(self._data, 60)

    def _external(self, ts: np.ndarray) -> dict[str, np.ndarray]:
        """Hourly kW of the comparison forecasts, one series per integration (Solcast, Helios...).

        The sensors of one integration (for example Solcast today and tomorrow) are merged.
        """
        registry = er.async_get(self.hass)
        merged: dict[str, dict[int, float]] = {}
        for entity_id in self.compare:
            state = self.hass.states.get(entity_id)
            if state is None:
                continue
            items = state.attributes.get("detailedForecast") or state.attributes.get("forecast")
            hourly = M.hourly_from_items(items if isinstance(items, list) else [])
            if not hourly:
                continue
            entry = registry.async_get(entity_id)
            label = entry.platform if entry else entity_id
            merged.setdefault(label, {}).update(hourly)
        return {label: np.array([hourly.get(int(t), np.nan) for t in ts]) for label, hourly in merged.items()}

    def _snapshot(self, now: datetime, ts: np.ndarray, days: np.ndarray, feats: M.Table,
                  preds: dict[str, dict[str, np.ndarray]]) -> None:
        daylight = feats["sun_elev"] > M.DAYLIGHT_ELEVATION
        jobs = []
        if now.hour >= SNAPSHOT_TODAY:
            jobs.append((now.date(), "same_day"))
        if now.hour >= SNAPSHOT_TOMORROW:
            jobs.append((now.date() + timedelta(days=1), "day_ahead"))
        changed = False
        for day, horizon in jobs:
            entry = self.live.setdefault(day.isoformat(), {})
            if horizon in entry:
                continue
            rows = np.flatnonzero((days == day.toordinal()) & daylight)
            snap: dict[str, Any] = {"ts": [int(t) for t in ts[rows]], "issued": now.isoformat(timespec="minutes")}
            for method, values in preds[horizon].items():
                if method == "ml_sat":
                    continue  # only meaningful one hour ahead
                snap[method] = [None if np.isnan(v) else round(float(v), 4) for v in values[rows]]
            entry[horizon] = snap
            changed = True
        if changed:
            self._store.async_delay_save(self._data, 60)

    def history(self) -> dict[str, Any]:
        """Everything needed to compare the methods again later."""
        return {
            "version": VERSION,
            "signature": self.signature,
            "updated": self.updated and self.updated.isoformat(),
            "training_seconds": self.duration and round(self.duration, 1),
            "chosen": self.chosen,
            "nowcast": self.nowcast,
            "forced": self.forced,
            "models": {"days": self.models.days, "until": self.models.until, "available": self.models.available(),
                       "physical": self.models.physical, "correction": self.models.correction} if self.models else None,
            "scores": self.score_tables(),
            "records": [self.records[d] for d in sorted(self.records)],
            "live_pending": self.live,
        }

