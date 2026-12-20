"""Tests of the learned methods: solar geometry, boosting, training, scoring (no Home Assistant needed)."""

from __future__ import annotations

import importlib
import json
import sys
import types
import unittest
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from zoneinfo import ZoneInfo

import numpy as np

ROOT = Path(__file__).resolve().parents[1]
# Load the pure modules as a package without running __init__.py (which needs Home Assistant).
_pkg = types.ModuleType("arome_core")
_pkg.__path__ = [str(ROOT / "custom_components" / "arome_solar_forecast")]
sys.modules["arome_core"] = _pkg
solar = importlib.import_module("arome_core.solar")
gbrt = importlib.import_module("arome_core.gbrt")
fc = importlib.import_module("arome_core.forecast")
M = importlib.import_module("arome_core.model")

PARIS = ZoneInfo("Europe/Paris")
LAT, LON = 45.0, 4.8


def ts_of(text: str) -> int:
    return int(datetime.fromisoformat(text).replace(tzinfo=timezone.utc).timestamp())


class SolarTest(unittest.TestCase):
    def test_position_matches_pvlib(self) -> None:
        # Reference values from pvlib 0.16 (NREL SPA, Hay-Davies).
        cases = [("2026-06-21T11:30", 21.716, 172.16), ("2026-10-15T07:30", 75.33, 118.642),
                 ("2026-12-21T15:00", 82.334, 225.395)]
        zenith, azimuth, _ = solar.solar_position(np.array([ts_of(t) for t, _, _ in cases]), LAT, LON)
        for (_, z, a), zz, aa in zip(cases, zenith, azimuth):
            self.assertAlmostEqual(zz, z, delta=0.03)
            self.assertAlmostEqual(aa, a, delta=0.05)

    def test_hay_davies_matches_pvlib(self) -> None:
        t = np.array([ts_of("2026-06-21T11:30")])
        zenith, azimuth, extra = solar.solar_position(t, LAT, LON)
        self.assertAlmostEqual(extra[0], 1321.6, delta=6)
        beam, diffuse = solar.plane_of_array(np.array([900.0]), np.array([700.0]), np.array([150.0]), zenith,
                                             azimuth, np.array([1321.6]), 30, 180)
        self.assertAlmostEqual(beam[0], 691.49, delta=0.5)
        self.assertAlmostEqual(diffuse[0], 150.30 + 12.06, delta=0.2)  # sky (pvlib haydavies) + ground, albedo 0.2

    def test_night_is_zero(self) -> None:
        t = np.array([ts_of("2026-06-21T23:30")])
        zenith, azimuth, extra = solar.solar_position(t, LAT, LON)
        beam, diffuse = solar.plane_of_array(np.array([0.0]), np.array([0.0]), np.array([0.0]), zenith, azimuth,
                                             extra, 30, 180)
        self.assertEqual(beam[0], 0)
        self.assertEqual(diffuse[0], 0)
        self.assertEqual(solar.clear_sky_ghi(zenith)[0], 0)


class BoostingTest(unittest.TestCase):
    def setUp(self) -> None:
        rng = np.random.default_rng(0)
        self.x = rng.uniform(0, 1, (600, 3))
        self.y = np.sin(3 * self.x[:, 0]) + 0.5 * (self.x[:, 1] > 0.5) + rng.normal(0, 0.05, 600)

    def test_learns_a_function(self) -> None:
        model = gbrt.GradientBoosting(max_iter=150).fit(self.x[:500], self.y[:500])
        error = np.abs(model.predict(self.x[500:]) - self.y[500:]).mean()
        self.assertLess(error, 0.1)

    def test_round_trip_through_json(self) -> None:
        model = gbrt.GradientBoosting(max_iter=20).fit(self.x, self.y)
        again = gbrt.GradientBoosting.from_dict(json.loads(json.dumps(model.to_dict())))
        np.testing.assert_allclose(again.predict(self.x), model.predict(self.x))

    def test_missing_values_learn_their_side(self) -> None:
        # The target is high exactly where the feature is missing.
        x = self.x.copy()
        y = np.where(x[:, 0] > 0.7, 1.0, 0.0)
        x[x[:, 0] > 0.7, 0] = np.nan
        model = gbrt.GradientBoosting(max_iter=50, learning_rate=0.3).fit(x, y)
        pred = model.predict(np.array([[np.nan, 0.5, 0.5], [0.2, 0.5, 0.5]]))
        self.assertGreater(pred[0], 0.8)
        self.assertLess(pred[1], 0.2)


def synthetic(days: int = 40, shade_hour: int = 15, shade: float = 0.4) -> tuple[dict, fc.PvSystem]:
    """Cloudy and sunny days; the panels lose part of the direct sun at one UTC hour."""
    rng = np.random.default_rng(1)
    start = datetime(2026, 9, 1, tzinfo=timezone.utc)
    table = M.empty_table(start, start + timedelta(days=days))
    ts = table["ts"]
    zenith, _, _ = solar.solar_position(ts + 1800, LAT, LON)
    cs = solar.clear_sky_ghi(zenith)
    k = np.repeat(rng.uniform(0.2, 1.0, days), 24) * rng.uniform(0.85, 1.0, len(ts))
    ghi = cs * k
    dhi = ghi * (1 - 0.75 * k)
    dni = np.where(cs > 0, (ghi - dhi) / np.maximum(np.cos(np.radians(zenith)), 0.05), 0)
    for name, values in (("shortwave_radiation", ghi), ("diffuse_radiation", dhi), ("direct_normal_irradiance", dni),
                         ("direct_radiation", ghi - dhi), ("global_tilted_irradiance", ghi * 1.1),
                         ("cloud_cover", 100 * (1 - k)), ("temperature_2m", np.full(len(ts), 15.0))):
        table["a0_" + name] = values
        table["a1_" + name] = values * rng.uniform(0.8, 1.2, len(ts))
    table["s_ghi"] = ghi * rng.uniform(0.95, 1.05, len(ts))
    table["s_gti"] = table["s_ghi"] * 1.1
    system = fc.PvSystem(arrays=(fc.PvArray(3.0, 30, 180),), inverter_kw=2.5)
    feats = M.features(table, system, LAT, LON)
    a = np.ones(24)
    a[shade_hour] = shade
    table["actual"] = np.clip(a[M.utc_hours(ts)] * feats["beam"] + 0.9 * feats["diff"], 0, 2.5)
    return table, system


class TableTest(unittest.TestCase):
    def test_open_meteo_values_move_to_the_hour_they_describe(self) -> None:
        start = datetime(2026, 10, 1, tzinfo=timezone.utc)
        table = M.empty_table(start, start + timedelta(hours=4))
        M.add_open_meteo(table, {"time": ["2026-10-01T01:00", "2026-10-01T02:00"], "cloud_cover": [10, None]},
                         {"cloud_cover": "a0_cloud_cover"})
        self.assertEqual(table["a0_cloud_cover"][0], 10)  # 00:00-01:00
        self.assertTrue(np.isnan(table["a0_cloud_cover"][1]))

    def test_live_request_fills_day_ahead_columns_like_the_archive(self) -> None:
        table = {"ts": np.arange(3), "a0_cloud_cover_low": np.ones(3), "a0_cloud_cover": np.ones(3),
                 "i0_gti": np.ones(3)}
        M.copy_day_ahead(table)
        self.assertIn("a1_cloud_cover", table)
        self.assertIn("i1_gti", table)
        self.assertNotIn("a1_cloud_cover_low", table)  # not archived for the previous day

    def test_requests(self) -> None:
        array = fc.PvArray(3, 30, 135)
        history = M.history_requests(LAT, LON, array, date(2026, 9, 1), date(2026, 9, 30))
        self.assertEqual([r.url for r in history[:3]], [M.ARCHIVE_URL, M.ARCHIVE_URL, M.SATELLITE_URL])
        self.assertEqual([r.params["models"] for r in history[3:]], list(M.ENSEMBLE))
        self.assertTrue(all(r.optional for r in history[2:]))
        self.assertEqual(history[0].params["azimuth"], "-45")
        self.assertIn("shortwave_radiation_previous_day1", history[0].params["hourly"])
        live = M.live_requests(LAT, LON, array, satellite=False)
        self.assertEqual(len(live), 2)
        self.assertIn("shortwave_radiation_meteofrance_arome_france", live[0].columns)
        self.assertIn("shortwave_radiation_icon_eu", live[1].columns)
        self.assertFalse(live[0].optional)
        self.assertTrue(live[1].optional)


class TrainingTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.table, cls.system = synthetic()
        cls.models = M.train(cls.table, cls.system, LAT, LON, timezone.utc, date(2026, 10, 11))

    def test_physical_model_finds_the_shade_on_the_direct_sun(self) -> None:
        self.assertEqual(self.models.days, 40)
        self.assertAlmostEqual(self.models.physical["a"][15], 0.4, delta=0.03)
        self.assertAlmostEqual(self.models.physical["a"][11], 1.0, delta=0.03)
        self.assertAlmostEqual(self.models.physical["b"], 0.9, delta=0.03)

    def test_all_methods_available_and_serialisable(self) -> None:
        self.assertEqual(self.models.available(), ["raw", "correction", "physical", "ml", "ml_sat"])  # no other models here
        again = M.Models.from_dict(json.loads(json.dumps(self.models.to_dict())))
        feats = M.features(self.table, self.system, LAT, LON)
        np.testing.assert_allclose(M.predict(again, feats, "ml", self.system), M.predict(self.models, feats, "ml", self.system))

    def test_no_learning_before_enough_days(self) -> None:
        models = M.train(self.table, self.system, LAT, LON, timezone.utc, date(2026, 9, 6))
        self.assertEqual(models.days, 5)
        self.assertEqual(models.available(), ["raw", "correction"])

    def test_outage_day_is_skipped(self) -> None:
        table = {k: v.copy() for k, v in self.table.items()}
        days = M.local_days(table["ts"], timezone.utc)
        table["actual"][days == date(2026, 9, 3).toordinal()] = 0.0
        feats = M.features(table, self.system, LAT, LON)
        good = M.good_days(feats, table["actual"], days, M.check_hours(feats, table["actual"], self.system))
        self.assertNotIn(date(2026, 9, 3).toordinal(), good)
        self.assertIn(date(2026, 9, 4).toordinal(), good)

    def _noon_rows(self, day: date, hours: list[int]) -> list[int]:
        start = int(datetime(day.year, day.month, day.day, tzinfo=timezone.utc).timestamp())
        return [int(np.flatnonzero(self.table["ts"] == start + h * 3600)[0]) for h in hours]

    def test_bad_hours_are_left_out_but_the_day_is_kept(self) -> None:
        table = {k: v.copy() for k, v in self.table.items()}
        sunny = date(2026, 9, 10)
        gap = self._noon_rows(sunny, [10, 11])
        after = self._noon_rows(sunny, [12])[0]
        table["actual"][gap] = np.nan  # monitoring gateway unavailable for two hours
        table["actual"][after] += 1.0  # the counter catches up
        cut = self._noon_rows(date(2026, 9, 11), [12])[0]
        table["s_gti"][cut] = 800.0
        table["actual"][cut] = 0.0  # power cut under a clear sky
        spike = self._noon_rows(date(2026, 9, 12), [12])[0]
        table["actual"][spike] = 9.0  # more than the inverter
        feats = M.features(table, self.system, LAT, LON)
        reasons = M.check_hours(feats, table["actual"], self.system)
        self.assertEqual(list(reasons[gap]), ["missing", "missing"])
        self.assertEqual(reasons[after], "catch_up")
        self.assertEqual(reasons[cut], "outage")
        self.assertEqual(reasons[spike], "spike")
        days = M.local_days(table["ts"], timezone.utc)
        good = M.good_days(feats, table["actual"], days, reasons)
        self.assertIn(sunny.toordinal(), good)
        models = M.train(table, self.system, LAT, LON, timezone.utc, date(2026, 10, 11), feats)
        self.assertEqual(models.excluded["missing"], 2)
        self.assertEqual(models.excluded["outage"], 1)
        self.assertAlmostEqual(models.physical["a"][12], 1.0, delta=0.03)  # not pulled by the bad hours
        record = M.walk_forward(table, self.system, LAT, LON, timezone.utc, [sunny])[0]
        self.assertEqual(sorted(record["excluded"].values()), ["catch_up", "missing", "missing"])
        self.assertEqual(sum(a is None for a in record["actual"]), 3)

    def test_cloudy_hour_is_not_an_outage(self) -> None:
        table = {k: v.copy() for k, v in self.table.items()}
        row = self._noon_rows(date(2026, 9, 11), [12])[0]
        table["s_gti"][row] = 40.0  # thick clouds seen by the satellite
        table["actual"][row] = 0.03
        feats = M.features(table, self.system, LAT, LON)
        self.assertEqual(M.check_hours(feats, table["actual"], self.system)[row], "")

    def test_walk_forward_scores_and_choice(self) -> None:
        records = M.walk_forward(self.table, self.system, LAT, LON, timezone.utc,
                                 [date(2026, 10, 5) + timedelta(days=i) for i in range(5)])
        self.assertEqual(len(records), 5)
        table = M.scores(records)
        same = table["same_day"]
        self.assertLess(same["physical"]["mae_kw"], same["raw"]["mae_kw"] / 2)
        self.assertNotIn("ml_sat", table["day_ahead"])
        chosen = M.choose(table, "same_day", ["raw", "correction", "physical", "ml", "ml_sat"])
        self.assertIn(chosen, ("physical", "ml"))
        self.assertEqual(M.choose(table, "same_day", ["raw", "correction"], forced="ml"), "correction")
        self.assertEqual(M.choose(table, "same_day", ["raw", "physical"], forced="physical"), "physical")


class RescaleTest(unittest.TestCase):
    def test_hour_mean_matches_target_and_keeps_its_shape(self) -> None:
        start = datetime(2026, 10, 1, 10, tzinfo=timezone.utc)
        curve = [fc.Slot(start + timedelta(minutes=15 * i), kw) for i, kw in enumerate([1.0, 1.0, 0.5, 0.5, 0.0])]
        hour = int(start.timestamp())
        out = M.rescale(curve, {hour: 1.5, hour + 3600: 0.3}, limit_kw=1.9)
        self.assertEqual([s.kw for s in out[:4]], [1.9, 1.9, 1.0, 1.0])  # 2.0 capped by the inverter
        self.assertEqual(out[4].kw, 0.3)  # forecast near zero: flat value
        self.assertEqual(M.rescale(curve, {}), curve)


class ExternalForecastTest(unittest.TestCase):
    def test_solcast_and_helios_formats(self) -> None:
        solcast = [{"period_start": "2026-11-03T12:00:00+01:00", "pv_estimate": 1.0},
                   {"period_start": "2026-11-03T12:30:00+01:00", "pv_estimate": 2.0}]
        helios = [{"datetime": f"2026-11-03T12:{m:02d}:00+01:00", "watts": w, "p10": None, "p90": None}
                  for m, w in ((0, 1000.0), (15, 1200.0), (30, 1400.0), (45, 1600.0))]
        hour = ts_of("2026-11-03T11:00")  # 12:00 local is 11:00 UTC
        self.assertEqual(M.hourly_from_items(solcast), {hour: 1.5})
        self.assertAlmostEqual(M.hourly_from_items(helios)[hour], 1.3)
        self.assertEqual(M.hourly_from_items([{"datetime": "bad", "watts": 1}, "x", {"foo": 1}]), {})

    def test_external_forecast_is_scored(self) -> None:
        record = {"day": "2026-11-03", "ts": [1, 2, 3, 4], "actual": [1.0, 2.0, 2.0, 1.0],
                  "live": {"same_day": {"used": [1.0, 2.0, 2.0, 1.0], "ext:solcast_solar": [1.5, 2.5, 2.5, 1.5]}}}
        same = M.scores([record], source="live", last=None)["same_day"]
        self.assertEqual(same["used"]["mae_kw"], 0.0)
        self.assertEqual(same["ext:solcast_solar"]["mae_kw"], 0.5)


class ChoiceTest(unittest.TestCase):
    def test_fallback_without_scores(self) -> None:
        self.assertEqual(M.choose({}, "same_day", ["raw", "correction", "physical", "ml"]), "ml")
        self.assertEqual(M.choose({}, "day_ahead", ["raw", "correction", "physical", "ml"]), "physical")
        self.assertEqual(M.choose({}, "same_day", ["raw"]), "raw")

    def test_too_few_days_are_not_trusted(self) -> None:
        table = {"same_day": {"physical": {"mae_kw": 0.1, "days": 2}, "ml": {"mae_kw": 0.2, "days": 10}}}
        self.assertEqual(M.choose(table, "same_day", ["raw", "physical", "ml"]), "ml")

    def test_nowcast_only_when_better(self) -> None:
        table = {"same_day": {"ml": {"mae_kw": 0.16, "days": 10}, "ml_sat": {"mae_kw": 0.15, "days": 10}}}
        self.assertTrue(M.use_nowcast(table, "ml", ["ml", "ml_sat"]))
        table["same_day"]["ml_sat"]["mae_kw"] = 0.17
        self.assertFalse(M.use_nowcast(table, "ml", ["ml", "ml_sat"]))



def with_ensemble(table: dict, seed: int = 2) -> dict:
    """The same weather seen by the other models, each with its own error."""
    rng = np.random.default_rng(seed)
    out = dict(table)
    for model in M.ENSEMBLE:
        for p in "01":
            for name in M.MEDIAN_VARS + ("cloud_cover",):
                noise = rng.uniform(0.7, 1.3, len(table["ts"]))
                out[f"e{p}_{model}_{name}"] = table[f"a{p}_{name}"] * (1 if name == "temperature_2m" else noise)
    return out


class KeepMultiTest(unittest.TestCase):
    """The archive of the other weather models may be unavailable one night."""

    def test_previous_multi_is_kept(self) -> None:
        new, old = M.Models(), M.Models(multi={"same_day": {"b": 1.0}})
        M.keep_multi(new, old)
        self.assertEqual(new.multi, old.multi)

    def test_new_multi_wins(self) -> None:
        new, old = M.Models(multi={"same_day": {"b": 2.0}}), M.Models(multi={"same_day": {"b": 1.0}})
        M.keep_multi(new, old)
        self.assertEqual(new.multi["same_day"]["b"], 2.0)

    def test_first_training(self) -> None:
        new = M.Models()
        M.keep_multi(new, None)
        self.assertIsNone(new.multi)


class MissedNightTest(unittest.TestCase):
    RUN = (3, 17)

    def at(self, text: str) -> datetime:
        return datetime.fromisoformat(text).replace(tzinfo=PARIS)

    def test_run_tonight_is_not_late(self) -> None:
        self.assertFalse(M.missed_night(self.at("2026-11-12T03:20"), self.at("2026-11-12T15:00"), self.RUN))

    def test_before_the_run_time_yesterday_is_fine(self) -> None:
        self.assertFalse(M.missed_night(self.at("2026-11-11T03:20"), self.at("2026-11-12T02:00"), self.RUN))

    def test_missed_night(self) -> None:
        self.assertTrue(M.missed_night(self.at("2026-11-11T03:20"), self.at("2026-11-12T03:17"), self.RUN))
        self.assertTrue(M.missed_night(self.at("2026-11-05T13:00"), self.at("2026-11-12T15:47"), self.RUN))

    def test_never_learned(self) -> None:
        self.assertTrue(M.missed_night(None, self.at("2026-11-12T01:00"), self.RUN))


class JournalTest(unittest.TestCase):
    """Hourly journal: rest of today for each method, satellite for the current hour."""

    def setUp(self) -> None:
        self.ts = np.array([ts_of(f"2026-11-05T{h:02d}:00:00+00:00") for h in range(6, 18)])
        self.days = np.full(12, 10)
        self.days[-1] = 11  # the last hour belongs to the next day
        self.light = np.array([False] + [True] * 10 + [False])
        self.ml = np.arange(12) / 10
        self.sat = self.ml + 0.05

    def entry(self, hour: int, **preds: np.ndarray) -> dict | None:
        return M.journal_entry(self.ts, self.days, self.light, preds or {"ml": self.ml, "ml_sat": self.sat}, 10,
                               int(self.ts[hour]), "issued")

    def test_keeps_the_rest_of_today_only(self) -> None:
        entry = self.entry(4)
        self.assertEqual(entry["first"], int(self.ts[4]))
        self.assertEqual(len(entry["ml"]), 7)
        self.assertEqual(entry["ml"][0], 0.4)

    def test_satellite_only_for_the_current_hour(self) -> None:
        self.assertEqual(self.entry(4)["ml_sat"], [0.45])

    def test_no_satellite_before_sunrise(self) -> None:
        entry = self.entry(0)
        self.assertEqual(entry["first"], int(self.ts[1]))
        self.assertNotIn("ml_sat", entry)

    def test_missing_satellite_is_left_out(self) -> None:
        self.assertNotIn("ml_sat", self.entry(4, ml=self.ml, ml_sat=self.sat * np.nan))

    def test_missing_value_is_json_safe(self) -> None:
        values = self.ml.copy()
        values[5] = np.nan
        entry = self.entry(4, ml=values)
        self.assertIsNone(entry["ml"][1])
        json.dumps(entry, allow_nan=False)

    def test_nothing_after_sunset(self) -> None:
        self.assertIsNone(self.entry(11))

    def test_raw_weather_of_each_model(self) -> None:
        table = {"ts": self.ts, "a0_shortwave_radiation": self.ml * 100, "a0_temperature_2m": self.ml * 10.04,
                 f"e0_{M.ENSEMBLE[0]}_cloud_cover": self.ml * 50, "i0_gti": self.ml * np.nan,
                 "s_ghi": self.ml, "actual": self.ml}
        out = M.journal_weather(table, self.days, self.light, 10, int(self.ts[4]))
        self.assertEqual(set(out), {M.AROME, M.ENSEMBLE[0]})  # empty columns and non-weather ones are left out
        self.assertEqual(out[M.AROME]["shortwave_radiation"][0], 40)
        self.assertEqual(len(out[M.AROME]["shortwave_radiation"]), 7)
        self.assertEqual(out[M.AROME]["temperature_2m"][0], 4.0)
        json.dumps(out, allow_nan=False)

    def test_latest_satellite_observation(self) -> None:
        ghi = self.ml * 100
        ghi[4:] = np.nan
        table = {"ts": self.ts, "s_ghi": ghi, "s_gti": ghi * 1.2}
        self.assertEqual(M.journal_satellite(table, int(self.ts[6])),
                         {"hour": int(self.ts[3]), "ghi": 30, "gti": 36})
        self.assertIsNone(M.journal_satellite({"ts": self.ts}, int(self.ts[6])))
        self.assertIsNone(M.journal_satellite({"ts": self.ts, "s_ghi": ghi * np.nan}, int(self.ts[6])))

    def test_lost_morning_snapshot(self) -> None:
        entries = [{"issued": "2026-12-16T06:04+01:00", "first": 7200, "ml": [9, 9]},
                   {"hour": 3600, "issued": "2026-12-16T07:04+01:00", "first": 7200, "used": [0.1, 0.2],
                    "ext:helios": [0.3, None], "ml_sat": [0.5], "weather": {}, "satellite": {}}]
        self.assertEqual(M.journal_morning(entries, 7, [3600, 7200, 10800]),
                         {"used": [None, 0.1, 0.2], "ext:helios": [None, 0.3, None]})
        self.assertEqual(M.journal_morning(entries, 8, [7200]), {})

    def test_hour_values_for_the_live_score(self) -> None:
        entries = [self.entry(h) for h in (0, 3, 4)]
        self.assertEqual(M.journal_current(entries, "ml_sat", self.ts[2:5]), [None, 0.35, 0.45])


class MultiModelTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        table, cls.system = synthetic()
        cls.plain = table
        cls.table = with_ensemble(table)
        cls.ens = M.ensemble_features(cls.table, cls.system, LAT, LON)
        cls.models = M.train(cls.table, cls.system, LAT, LON, timezone.utc, date(2026, 10, 11))

    def test_median_ignores_one_wrong_model(self) -> None:
        table = {"ts": np.arange(2), "a0_x": np.array([1.0, np.nan])}
        for i, model in enumerate(M.ENSEMBLE):
            table[f"e0_{model}_x"] = np.array([2.0, np.nan]) if i else np.array([900.0, np.nan])
        out = M._median(table, "same_day", "x")
        self.assertEqual(out[0], 2.0)
        self.assertTrue(np.isnan(out[1]))

    def test_needs_the_other_models(self) -> None:
        self.assertEqual(M.ensemble_features(self.plain, self.system, LAT, LON), {})
        self.assertIsNone(M.train(self.plain, self.system, LAT, LON, timezone.utc, date(2026, 10, 11)).multi)

    def test_learned_for_both_horizons_and_serialisable(self) -> None:
        self.assertIn("multi", self.models.available())
        again = M.Models.from_dict(json.loads(json.dumps(self.models.to_dict())))
        for horizon, f in self.ens.items():
            one = M.predict_multi(again, f, horizon, self.system)
            np.testing.assert_allclose(one, M.predict_multi(self.models, f, horizon, self.system))
            self.assertGreater(len(self.models.multi[horizon]["library"]["ratio"]), 100)

    def test_stays_within_the_inverter_and_dark_at_night(self) -> None:
        for horizon, f in self.ens.items():
            out = M.predict_multi(self.models, f, horizon, self.system)
            self.assertLessEqual(np.nanmax(out), self.system.inverter_kw)
            self.assertTrue((out[f["sun_elev"] <= 0] == 0).all())

    def test_close_hours_decide_and_are_capped(self) -> None:
        library = {k: np.full(60, v) for k, v in {"elev": 30.0, "az": 180.0, "cloud": 50.0, "temp": 15.0}.items()}
        library["ratio"] = np.linspace(0.5, 0.9, 60)
        p50, p90, confidence = M.analog_ratios(library, 30, 180, 50, 15)
        self.assertEqual(confidence, 1.0)
        self.assertAlmostEqual(p50, 0.7, delta=0.01)
        self.assertAlmostEqual(p90, 0.86, delta=0.01)
        self.assertEqual(M.analog_ratios(library, 80, 0, 100, 40)[2], 0.0)
        self.assertEqual(M.analog_ratios(library, 80, 0, 100, 40)[1], np.inf)

    def test_replayed_and_chosen_automatically_when_best(self) -> None:
        records = M.walk_forward(self.table, self.system, LAT, LON, timezone.utc,
                                 [date(2026, 10, d) for d in range(6, 11)])
        table = M.scores(records)
        self.assertIn("multi", table["same_day"])
        self.assertIn("multi", table["day_ahead"])
        table["same_day"]["multi"]["mae_kw"] = 0.001
        available = ["raw", "physical", "ml", "multi"]
        self.assertEqual(M.choose(table, "same_day", available), "multi")
        self.assertNotEqual(M.choose(table, "same_day", available[:-1]), "multi")
        table["same_day"]["multi"]["mae_kw"] = 9.0
        self.assertNotEqual(M.choose(table, "same_day", available), "multi")
        self.assertEqual(M.choose(table, "same_day", available, forced="multi"), "multi")

    def test_satellite_is_never_chosen_for_the_whole_curve(self) -> None:
        table = {"same_day": {"ml_sat": {"mae_kw": 0.01, "days": 14}, "multi": {"mae_kw": 0.1, "days": 14}}}
        self.assertEqual(M.choose(table, "same_day", ["raw", "ml_sat", "multi"]), "multi")


if __name__ == "__main__":
    unittest.main()