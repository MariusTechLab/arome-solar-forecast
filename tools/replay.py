#!/usr/bin/env python3
"""Replay the forecast methods on your own history, with the integration's code.

Gets the production history and the installation settings from Home
Assistant (get_history action), downloads the archived AROME / ICON-D2
forecasts and Meteosat observations for the same days, then replays every
method day by day with models trained only on the days before
(walk-forward), exactly as the integration does every night.

    export HA_TOKEN=...   # long-lived access token
    python tools/replay.py --ha http://homeassistant.local:8123 --days 30

Use it to check a change to custom_components/arome_solar_forecast/model.py
(a new feature, a new method in METHODS/train/predict, other parameters)
before installing it: the scores printed are directly comparable with the
ones of the "Forecast method" sensor. --history reads a saved get_history
response instead of calling Home Assistant; --save-csv writes the hourly
table for your own experiments.

Needs numpy (pip install numpy tzdata).
"""

from __future__ import annotations

import argparse
import csv
import importlib
import json
import os
import sys
import time
import types
import urllib.parse
import urllib.request
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from zoneinfo import ZoneInfo

ROOT = Path(__file__).resolve().parents[1]
_pkg = types.ModuleType("arome_core")
_pkg.__path__ = [str(ROOT / "custom_components" / "arome_solar_forecast")]
sys.modules["arome_core"] = _pkg
fc = importlib.import_module("arome_core.forecast")
M = importlib.import_module("arome_core.model")
VERSION = json.loads((ROOT / "custom_components" / "arome_solar_forecast" / "manifest.json").read_text())["version"]


def ha_history(url: str, token: str, days: int) -> dict:
    request = urllib.request.Request(
        url.rstrip("/") + "/api/services/arome_solar_forecast/get_history?return_response",
        data=json.dumps({"actual_days": days}).encode(), method="POST",
        headers={"Authorization": f"Bearer {token}", "Content-Type": "application/json"})
    with urllib.request.urlopen(request, timeout=120) as response:
        return json.loads(response.read())["service_response"]


def fetch(request) -> dict:
    query = urllib.parse.urlencode(request.params)
    headers = {"User-Agent": f"AromeSolarForecast-replay/{VERSION}"}
    with urllib.request.urlopen(urllib.request.Request(f"{request.url}?{query}", headers=headers), timeout=120) as r:
        return json.loads(r.read())


def system_of(cfg: dict) -> fc.PvSystem:
    return fc.PvSystem(
        arrays=tuple(fc.PvArray(a["kwp"], a["tilt"], a["azimuth"]) for a in cfg["arrays"]),
        inverter_kw=cfg.get("inverter_kw"),
        system_efficiency=cfg["system_efficiency"], inverter_efficiency=cfg["inverter_efficiency"],
        temp_coefficient=cfg["temp_coefficient"], cell_heating=cfg["cell_heating"],
        shading=tuple(cfg.get("shading") or (1.0,) * 24))


def build_table(history: dict, tz) -> tuple[M.Table, fc.PvSystem, float, float]:
    cfg = history["system"]
    system = system_of(cfg)
    lat, lon = cfg["latitude"], cfg["longitude"]
    actual = {datetime.fromtimestamp(int(t), timezone.utc): v for t, v in history["actual"].items()}
    first = min(actual).astimezone(tz).date()
    last = max(actual).astimezone(tz).date()
    start = datetime.combine(first, datetime.min.time(), tz)
    table = M.empty_table(start, datetime.combine(last + timedelta(days=1), datetime.min.time(), tz))
    for request in M.history_requests(lat, lon, max(system.arrays, key=lambda a: a.kwp), first, last):
        for attempt in range(3):
            try:
                M.add_open_meteo(table, fetch(request).get("hourly") or {}, request.columns)
                break
            except OSError as err:
                print(f"warning: {request.url} failed ({err}), attempt {attempt + 1}/3", file=sys.stderr)
                time.sleep(10)
    M.add_series(table, "actual", actual)
    return table, system, lat, lon


def print_scores(title: str, table: dict) -> None:
    print(f"\n{title}")
    if not table:
        print("  none yet")
    for horizon, methods in table.items():
        print(f"  {horizon}")
        for method, s in sorted(methods.items(), key=lambda item: item[1]["mae_kw"]):
            print(f"    {method:11} hourly {s['mae_kw']:.3f} kW   daily {s['day_error_pct']:5.1f} %   "
                  f"bias {s['bias_pct']:+6.1f} %   {s['days']} days")


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    source = parser.add_mutually_exclusive_group(required=True)
    source.add_argument("--ha", help="Home Assistant URL (token in the HA_TOKEN environment variable)")
    source.add_argument("--history", type=Path, help="saved get_history response (JSON)")
    parser.add_argument("--days", type=int, default=30, help="days replayed (the most recent ones)")
    parser.add_argument("--train-days", type=int, default=60, help="history before the replayed days")
    parser.add_argument("--save-history", type=Path, help="save the get_history response")
    parser.add_argument("--save-csv", type=Path, help="write the hourly table (inputs and production)")
    args = parser.parse_args()

    if args.ha:
        history = ha_history(args.ha, os.environ["HA_TOKEN"], args.days + args.train_days)
        if args.save_history:
            args.save_history.write_text(json.dumps(history), encoding="utf-8")
    else:
        history = json.loads(args.history.read_text(encoding="utf-8"))
    if not history.get("actual"):
        sys.exit("the history has no production data: call get_history with actual_days > 0")
    tz = ZoneInfo(history["system"]["time_zone"])
    table, system, lat, lon = build_table(history, tz)
    if args.save_csv:
        with args.save_csv.open("w", newline="", encoding="utf-8") as f:
            writer = csv.writer(f)
            names = list(table)
            writer.writerow(names)
            for i in range(len(table["ts"])):
                writer.writerow([table[n][i] for n in names])

    yesterday = datetime.now(tz).date() - timedelta(days=1)
    days = [yesterday - timedelta(days=i) for i in range(args.days - 1, -1, -1)]
    began = time.monotonic()
    records = M.walk_forward(table, system, lat, lon, tz, days,
                             progress=lambda d: print(f"\r  replayed {d}", end="", file=sys.stderr))
    print(f"\r{len(records)} days replayed in {time.monotonic() - began:.0f} s "
          f"(days with missing data or outages are skipped)", file=sys.stderr)
    print_scores(f"Replay, {date.today()} (this code)", M.scores(records, last=None))
    print_scores("Replay, last 14 days (what the automatic choice uses)", M.scores(records))
    print_scores("Announced in real time by the installed version (07:00 for today, 20:00 for tomorrow)",
                 M.scores(history.get("records", []), source="live", last=None))


if __name__ == "__main__":
    main()
