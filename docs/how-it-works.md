# How it works

## Data flow

```
Open-Meteo API (AROME, every 15 min)          one REST call per roof plane
   └─ sensor.pv_forecast_arome_raw_data       time, irradiance on the panel plane, air temperature
        └─ sensor.pv_forecast_arome_curve     192 quarter hours of AC power (kW), attribute detailedForecast15
             ├─ ..._today / ..._tomorrow      kWh + half-hour detailedForecast (Solcast format)
             ├─ ..._remaining_today           kWh from now to midnight
             ├─ ..._power_now / ..._in_1_hour W (long-term statistics)
             └─ ..._peak_today                W + peak_time
```

With the YAML package, everything runs inside Home Assistant: one `rest`
sensor and `template` sensors, no custom component, no cloud account, no API
key. The integration (`custom_components/arome_solar_forecast`) implements the
same model in Python (`forecast.py`) and adds the Energy dashboard forecast.

## Weather input

- **Model**: `meteofrance_arome_france` (Météo-France AROME, 0.025°, about
  2.5 km), refreshed hourly by Météo-France, served by
  [Open-Meteo](https://open-meteo.com/en/docs/meteofrance-api).
- **Variables**: `global_tilted_irradiance` (GTI, W/m² on the plane of the
  panels, computed by Open-Meteo from direct and diffuse radiation) and
  `temperature_2m`, both at 15-minute resolution (`minutely_15`).
- **Timing**: radiation values are the mean of the *preceding* 15 minutes. The
  package shifts them so that `period_start` is the start of the quarter hour,
  in local time.
- **Horizon**: AROME runs about 42 hours ahead, enough for today and
  tomorrow. For a longer horizon use `--model meteofrance_seamless` (AROME,
  then ARPEGE) with `--forecast-days 3` or more.
- **Coverage**: France and neighbouring areas (roughly 37.5–55.4° N,
  12° W–16° E). Elsewhere, use `--model best_match` or a regional model, and
  check the choice with the benchmark tool.

## PV model

For each quarter hour and each roof plane:

```
cell temperature = air temperature + cell_heating × G
DC power         = kWp × G / 1000 × (1 + temp_coefficient × (cell temperature − 25))
                   × system_efficiency × shading[local hour]
AC power         = min(inverter AC limit, Σ DC power × inverter_efficiency)
```

| Parameter | Default | Meaning |
|---|---|---|
| `kwp` | - | peak power of the modules of that plane (DC) |
| `tilt` | 30 | tilt from horizontal, degrees |
| `azimuth` | 180 | compass direction the panels face (see below) |
| `--inverter-kw` | none | AC limit of the inverter(s): clipping |
| `--system-efficiency` | 0.98 | soiling, wiring, mismatch, degradation |
| `--inverter-efficiency` | 0.96 | DC to AC conversion |
| `--temp-coefficient` | −0.004 /°C | power loss per degree above 25 °C (datasheet "Pmax") |
| `--cell-heating` | 0.03 °C per W/m² | 0.025 open rack, 0.03 roof mounted, 0.035 integrated |
| `--shading` | 1 for every hour | per local hour factor, e.g. `16=0.5,17=0.4` |

Shading is applied before clipping. The factors are static: measure them with
the benchmark tool or from a few clear days (actual ÷ forecast per hour), and
redo it twice a year, since the sun path changes with the seasons.

## Azimuth conventions

The same roof is written three different ways depending on the tool. Getting
it wrong mirrors the forecast curve around solar noon.

| Panels facing | Compass (this package) | Open-Meteo | Solcast |
|---|---|---|---|
| North | 0 | 180 | 0 |
| East | 90 | −90 | −90 |
| South-east | 135 | −45 | −135 |
| South | 180 | 0 | 180 (or −180) |
| South-south-west | 195 | 15 | 165 |
| West | 270 | 90 | 90 |

The generator takes a compass value and converts it. Solcast counts
counter-clockwise from north: a roof facing 165° on a compass (towards the
south-east) is **−165** in Solcast, not 165.

A phone compass laid flat against a wall reads the direction *along* the wall;
the panels face 90° from it. Enable "true north" in the compass settings.

## Update cadence and load

- One HTTP request every 15 minutes per roof plane, about 5 kB each: 96
  requests a day, far below Open-Meteo's free limit (10,000 per day,
  non-commercial use).
- Template rendering: the curve (192 points) is recomputed when the data
  change; the other sensors read the curve. The power and remaining sensors use
  `now()` and are refreshed every minute by Home Assistant.

## Entity ids

Entity ids are derived from the names. With the default English names:

| Entity | Unit | Notes |
|---|---|---|
| `sensor.pv_forecast_arome_today` | kWh | attribute `detailedForecast` (30 min, kW) |
| `sensor.pv_forecast_arome_tomorrow` | kWh | attribute `detailedForecast` |
| `sensor.pv_forecast_arome_remaining_today` | kWh | |
| `sensor.pv_forecast_arome_power_now` | W | `state_class: measurement` |
| `sensor.pv_forecast_arome_power_in_1_hour` | W | `state_class: measurement` |
| `sensor.pv_forecast_arome_peak_today` | W | attribute `peak_time` |
| `sensor.pv_forecast_arome_curve` | points | attribute `detailedForecast15` (15 min, kW) |
| `sensor.pv_forecast_arome_raw_data` | points | API response |

With `--lang fr`: `sensor.prevision_pv_arome_aujourd_hui`, `..._demain`,
`..._restante_aujourd_hui`, `..._puissance_maintenant`,
`..._puissance_dans_1_heure`, `..._pic_aujourd_hui`, `..._courbe`.

The `detailedForecast` attribute uses the same keys as the Solcast
integration (`period_start`, `pv_estimate` in kW, half hours), so templates
written for Solcast can switch source by changing the entity id. AROME is
deterministic: there are no `pv_estimate10` / `pv_estimate90` percentiles.

## Forecast check (optional)

With `--actual-entity` (and optionally `--compare LABEL=sensor.x`), the
package also records, every day:

| Time | Entities | Content |
|---|---|---|
| 00:05 | `..._check_previous_day_<source>` | the forecast for today, as known before midnight |
| 06:30 | `..._check_morning_<source>` | the forecast for today at decision time |
| 23:55 | `..._check_actual_production_today` | the actual energy of the day |
| 23:55 | `..._check_error_<horizon>_<source>` | (forecast − actual) / actual in %, attribute `error_kwh` |

All have `state_class: measurement`, so long-term statistics keep them
beyond the recorder retention.

## Learned methods (integration, 2.0)

With a production sensor and the automatic correction, the integration learns
from the installation's own history. Files:

| File | Role |
|---|---|
| `solar.py` | sun position (NOAA), clear-sky GHI (Haurwitz), Hay-Davies transposition split into direct beam and diffuse on each roof plane; checked against pvlib |
| `gbrt.py` | histogram gradient boosting in numpy (leaf-wise trees, learned side for missing values), serialised to plain lists; checked against scikit-learn |
| `model.py` | data table, features, training, prediction of each method, walk-forward replay, scores, choice. No Home Assistant import |
| `learning.py` | Home Assistant side: downloads, recorder statistics, nightly run, live use, snapshots, hourly journal (one Store per month), Store |
| `tools/replay.py` | the same replay outside Home Assistant, on data from the `get_history` action |

### Data

Hourly rows, keyed by the start of the UTC hour:

- `a0_*`: latest AROME run, from the Previous Runs API (the value without
  suffix is the most recent run before each hour): shortwave, direct, diffuse
  and direct normal irradiance, tilted irradiance of the main roof plane,
  total, low, mid and high clouds, temperature, wind, humidity;
- `a1_*`: run of the previous day (`_previous_day1`), for tomorrow's forecast;
  low, mid and high clouds and humidity have no previous-day archive and stay
  empty, in training, replay and live use alike;
- `i0_*`, `i1_*`: ICON-D2 tilted irradiance and clouds, same two horizons;
- `s_*`: Meteosat GHI and tilted irradiance (Open-Meteo satellite archive,
  `satellite_radiation_seamless`);
- `actual`: hourly production from the recorder (energy change, or mean of a
  power sensor), in kWh per hour = mean kW.

Training uses the last 60 days. Each daylight hour is checked first, and left
out of training and scoring when:

- `missing`: no production statistics (sensor unavailable, recorder gap) or
  no forecast;
- `catch_up`: it follows a gap (an energy counter adds the missed energy to
  the first hour back);
- `spike`: more than 1.1 x the inverter limit (or the peak power);
- `outage`: under 2 % of the peak power while the satellite saw sun (expected
  over 20 % of the peak power), or, without satellite data, while AROME
  forecast a clear sky: power cut, inverter or monitoring gateway off.

A day is used when at least half of its daylight hours are valid and its
valid hours produced at least 5 % of the forecast (otherwise the whole day is
an outage). The counts by reason, and the list for the last 14 days, are in
the attributes of the **Forecast method** sensor (`excluded_hours`,
`excluded_recent`) and in each day of the log (`excluded`).

### Methods

| Name | Formula | Starts after |
|---|---|---|
| `raw` | PV model on GHI/DNI/DHI transposed to each roof plane | |
| `correction` | `raw` x factor by UTC hour (the 1.x rule, 14 days) | 3 days |
| `physical` | `a[UTC hour] x direct + b x diffuse`, alternating least squares over 21 days, `a` in 0..1.3, `b` in 0.4..1.4 | 7 days |
| `ml` | gradient boosting (300 trees, 15 leaves, learning rate 0.05, 20 samples per leaf, L2 1.0) on 21 weather, geometry and physics features | 21 days |
| `ml_sat` | `ml` plus the satellite clear-sky index of the previous hour, the forecast one, and observed / forecast tilted irradiance | 21 days |
| `multi` | hourly median of AROME, ECMWF IFS, UK Met Office, MeteoSwiss and ICON-EU, mean of a `physical` fit on it and of that fit refined by the median actual/model ratio of the 60 closest past hours (cloud, sun, temperature), capped at 1.25 x their 90th percentile. Trained on each horizon, with a 7-day half-life for tomorrow. Never chosen automatically | 7 days |

Tomorrow's forecast applies the same models to the previous-day run inputs (`multi` has its own fit for each horizon).

### Choice and evaluation

Every night at 03:17:

1. the days not yet in the log (14 when it is empty) are replayed, each with
   models trained only on the days before;
2. the models are trained on every day up to yesterday;
3. for today and for tomorrow, the method with the lowest hourly mean
   absolute error over the last 14 replayed days is chosen (at least 5 days of
   scores); the satellite model is used for the current hour when it scores
   better than the chosen method and the previous hour has been observed.

The published 15-minute curve is the corrected curve, scaled hour by hour to
the chosen method's value (kept below the inverter limit).

During the day, the forecasts of every method and the published one (`used`)
are saved at 07:00 for today and at 20:00 for tomorrow. At night they are
attached to the day's record as `live`, next to the `replay`: the scores of
`live` show what was really announced, with real lead times; the scores of
`replay` are what the automatic choice uses.

The log keeps 400 days (about 1 kB per day) in
`.storage/arome_solar_forecast.<entry_id>.learning`, with the models (under
1 MB). Changing the roof planes, the PV parameters or the production sensor
starts a new log.

### Adding or changing a method

1. Get the data once:
   `python tools/replay.py --ha http://homeassistant.local:8123 --days 30 --save-history history.json`.
2. Change `model.py`: a new name in `METHODS`, its training in `train()`
   (stored in `Models`), its formula in `predict()`; or new features in
   `features()` and `FEATURES`.
3. Replay offline: `python tools/replay.py --history history.json --days 30`
   and compare with the scores of the current methods, printed the same way.
4. Run the tests, install, and follow the sensor attributes: the new method is
   scored every night next to the others, in replay and in live, and only
   used once it is better.

## Limitations

- Package: no shading model, use the static hourly factors. The integration
  learns shading from the production (automatic correction, physical model).
- No snow cover, no soiling dynamics, no inverter derating with heat.
- The YAML package cannot feed the Energy dashboard "forecast" line, which
  only accepts integrations: use the integration for that.
- The REST call fails if Open-Meteo is unreachable: the sensors become
  unavailable until the next successful call (automations should have a
  fallback, as for any cloud forecast).
