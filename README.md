# AROME Solar Forecast: a free solar forecast for Home Assistant that learns your roof

[![Validate](https://github.com/MariusTechLab/arome-solar-forecast/actions/workflows/validate.yml/badge.svg)](https://github.com/MariusTechLab/arome-solar-forecast/actions/workflows/validate.yml)
[![Release](https://img.shields.io/github/v/release/MariusTechLab/arome-solar-forecast)](https://github.com/MariusTechLab/arome-solar-forecast/releases)
[![HACS](https://img.shields.io/badge/HACS-Default-41BDF5.svg)](https://github.com/hacs/default)
[![License: MIT](https://img.shields.io/badge/License-MIT-yellow.svg)](LICENSE)

*[Version française](README.fr.md)*

**How much will my solar panels produce today and tomorrow, and when should I
start the washing machine?** This integration answers with a forecast for each
quarter hour, corrected every night with what your panels really produced.

- **Made for France and its neighbours**: built on Météo-France's AROME model
  (2.5 km grid), with five other weather models as a second opinion.
- **It learns your roof**: trees, buildings, dirt, real panel output. Several
  methods compete every night on your own data, and the best recent one is
  used.
- **It shows its own errors**: the forecasts really announced are saved, then
  scored. Add Solcast, Helios Forecast or another forecast sensor, and see
  which one does best **on your home**.
- **Free, no account, no API key.** Your production stays in Home Assistant:
  the [Open-Meteo](https://open-meteo.com/) weather service only receives the
  location and the orientation of the panels.

![Error of the forecasts announced in the morning, over 36 days: 57 % for AROME without learning, 44 % with correction factors, 43 % with the physical model or machine learning, 36 % with the multi-model method](https://raw.githubusercontent.com/MariusTechLab/arome-solar-forecast/main/docs/img/learning-en.svg)

*Forecasts announced at 07:00, 36 days from 13 November to 19 December 2026, on
one home in France. Hourly error as a share of the production. Winter days
produce little, so percentages are high: over 91 days from September, the
replayed error goes from 44 % to 22 %. Your result will differ.
[Method, full results and limits](docs/benchmark.md).*

**[Install](#installation)** · **[Compare with other forecasts](#which-solar-forecast-to-choose)** · **[Find the best time for an appliance](#best-time-to-run-an-appliance)** · **[FAQ](#faq)**

## Features

- **Quarter-hour forecast** for today and tomorrow, in kW, from irradiance on
  the plane of your panels and air temperature.
- **Physical PV model**: cell temperature, temperature coefficient, system and
  inverter efficiency, **inverter clipping**, **several roof planes**
  (east/west...), optional **hourly shading factors**.
- **Ready-to-use sensors**: energy today, tomorrow, remaining today, current
  and next hour; power now, in 30 minutes and in one hour; peak power and peak
  time today and tomorrow.
- **Learns from your production** (integration, optional): correction factors,
  a physical direct/diffuse model, machine learning, a multi-model method and a
  satellite nowcast, scored every night on your own data; the best recent one
  is used.
- **Best time to run an appliance**: one action returns the best start time
  today or tomorrow, for a given duration and power.
- **Energy dashboard forecast** (integration): the expected production is
  drawn next to the actual one.
- **Solcast-compatible attribute**: `detailedForecast` with `period_start` and
  `pv_estimate` (kW, half hours) on the today and tomorrow sensors, so
  templates written for Solcast work by changing the entity id. The
  `arome_solar_forecast.get_forecast` action returns the same list.
- **Robust**: the integration keeps the last forecast for up to 6 hours if
  Open-Meteo is unreachable, and keeps the large forecast attributes out of the
  history database.
- **Built-in forecast check** (package): records the previous-day and
  morning forecasts, the actual production and the daily error, for AROME and
  for any other forecast you want to compare (Solcast, Forecast.Solar...).
- **Benchmark tool**: ranks 8+ weather models against your own production
  history, using archived forecasts.
- **English and French** user interface and entity names.
- **Tested**: the integration's model and every package template are checked
  against an independent implementation of the formula, in CI; hassfest and
  HACS validation on every commit.

## Which solar forecast to choose?

Checked in December 2026 in the documentation of each project. All of them feed
the Energy dashboard.

| | AROME Solar Forecast | [Solcast](https://github.com/BJReplay/ha-solcast-solar) | [Forecast.Solar](https://www.home-assistant.io/integrations/forecast_solar/) | [Open-Meteo Solar Forecast](https://github.com/rany2/ha-open-meteo-solar-forecast) | [Helios Forecast](https://github.com/ReikanYsora/Helios-Forecast) |
|---|---|---|---|---|---|
| Works without an account | yes | no, API key and daily call limit | yes, for one roof plane | yes | yes |
| Shading | learned, or entered by hand | learned, or entered by hand | morning and evening damping by hand | horizon file or damping by hand | learned |
| Weather source | AROME and 5 other models | its own satellite service | its own service | Open-Meteo, model of your choice | Open-Meteo |
| Scores other forecasts on your home | yes | no | no | no | no |
| Low / high estimate (P10/P90) | no | yes | no | no | yes |
| Days ahead | today and tomorrow | up to 14 days | today and tomorrow | 7 days | 7 days |

**Choose this one** if you live in or near France, want to see how accurate the
forecast really is at your home, or want to plan appliances for today and
tomorrow. **Choose another one** if you need a week ahead, a P10/P90 range or a
battery charge forecast. You can also install two and let this integration
score both.

## Requirements

- A location covered by AROME: France and neighbouring areas, roughly
  37.5–55.4° N and 12° W–16° E. Elsewhere, choose another weather model
  (Open-Meteo best match, ICON-D2, ICON-EU, Harmonie, ECMWF); check with the
  benchmark which one fits your site.
- Integration: Home Assistant 2025.2 or newer. The Marketplace (HACS) is built
  into Home Assistant since 2026.11; install HACS on older versions.
- Package: Home Assistant 2024.10 or newer, and Python 3.10+ on any computer
  to run the generator (optional: the package can also be edited by hand).

## Installation

In one click, from a browser where your Home Assistant is open:

[![Open your Home Assistant instance and open this repository in the Marketplace.](https://my.home-assistant.io/badges/hacs_repository.svg)](https://my.home-assistant.io/redirect/hacs_repository/?owner=MariusTechLab&repository=arome-solar-forecast&category=integration)

Then, after downloading and restarting:

[![Open your Home Assistant instance and start setting up AROME Solar Forecast.](https://my.home-assistant.io/badges/config_flow_start.svg)](https://my.home-assistant.io/redirect/config_flow_start/?domain=arome_solar_forecast)

Or by hand:

1. Open **Settings → Marketplace** (Home Assistant 2026.11 or newer) or
   **HACS** (older versions). No custom repository to add: the integration is
   in the default list.
2. Search for **AROME Solar Forecast**, install it and restart Home Assistant
   if asked.
3. **Settings → Devices & services → Add integration → AROME Solar
   Forecast.** Enter the peak power, tilt and azimuth of your panels (compass:
   180 = south) and the inverter limit. The location defaults to your home.
4. Optional, in the integration's **Configure** menu: second and third roof
   planes, efficiencies, temperature coefficient, hourly shading factors,
   weather model, update interval.
5. Recommended: in **Configure**, tick **Automatic correction** and choose your
   production sensor, so the forecast learns your roof.
6. Energy dashboard: **Settings → Dashboards → Energy → Solar panels →
   your production sensor → Solar production forecast → AROME Solar
   Forecast.**

Several installations (houses, roofs) can be added as separate entries.

## Installation as a YAML package

### 1. Generate the package

```bash
python tools/generate_package.py \
    --latitude 45.76 --longitude 4.84 \
    --array kwp=3.0,tilt=30,azimuth=180 \
    --inverter-kw 2.5 \
    --output arome_solar_forecast.yaml
```

- `azimuth` is the compass direction the panels face: 180 = south,
  90 = east, 270 = west. See the [conventions table](docs/how-it-works.md#azimuth-conventions):
  Open-Meteo and Solcast use other conventions.
- Repeat `--array` for each roof plane, for example
  `--array kwp=2,tilt=20,azimuth=90 --array kwp=2,tilt=20,azimuth=270`.
- `--lang fr` for French entity names. All options:
  `python tools/generate_package.py --help` and the
  [configuration reference](#configuration-reference).

Two decimals of latitude and longitude (about 1 km) are enough: the AROME grid
is 0.025° (about 2.5 km).

### 2. Add it to Home Assistant

1. Copy the file into your configuration folder, for example
   `config/packages/arome_solar_forecast.yaml`.
2. Enable packages in `configuration.yaml` if not done yet:

   ```yaml
   homeassistant:
     packages: !include_dir_named packages
   ```

3. Check the configuration (**Developer tools → YAML → Check configuration**)
   and **restart** Home Assistant. A restart is required the first time,
   because it loads the `rest` integration.
4. Optional: exclude the two bulky technical sensors from the history database
   ([examples/recorder.yaml](examples/recorder.yaml)).

The sensors are available within a minute of the restart.

### Without Python

Copy [packages/arome_solar_forecast.yaml](packages/arome_solar_forecast.yaml)
and edit:

- in the `resource:` URL: `latitude`, `longitude`, `tilt` and `azimuth`
  (**Open-Meteo convention**: 0 = south, −90 = east, 90 = west);
- at the top of the `detailedForecast15` template: `kwp` in `arrays`,
  `ac_limit` (kW, or `none`), the efficiencies and the 24 `shading` factors
  (index = local hour).

## Sensors

### Integration

Entity ids follow the entry name and the language of Home Assistant; with the
default name and English: `sensor.arome_solar_forecast_energy_today`...

| Sensor | Unit | Description |
|---|---|---|
| Energy today / tomorrow | kWh | attributes `detailedForecast` (30 min), `detailedForecast15` (15 min), `complete` |
| Energy remaining today | kWh | from now to midnight |
| Energy current hour / next hour | kWh | |
| Power now / in 30 minutes / in 1 hour | W | long-term statistics |
| Peak power today / tomorrow | W | |
| Peak time today / tomorrow | timestamp | |
| Last update | timestamp | diagnostic; attribute `stale` when the last call failed |
| Correction factor | | diagnostic, with the automatic correction |
| Forecast method | | diagnostic, with the automatic correction: method used today, scores |
| Multi-model forecast | kWh | with the automatic correction: today, attributes `energy_tomorrow`, `detailedForecast15`, `detailedForecast15_tomorrow` |

Action `arome_solar_forecast.get_forecast` (`days`, `resolution`: `30min` or
`15min`) returns `{model, updated, forecast: [{period_start, pv_estimate}]}`.

### Automatic correction

In **Configure**, tick **Automatic correction** and pick your PV production
sensor (energy in kWh, total or daily, or power in W or kW, with long-term
statistics). Every night at 03:17 (or as soon as internet is back if it was down), and at startup, the integration compares
the archived AROME forecasts of the last 14 days with your actual production,
hour by hour, and learns a correction factor for each time slot of the day: 30 minutes by
default, or 15 minutes or 1 hour (option **Correction resolution**; below one
hour it uses the 5-minute statistics, kept 10 days by default by the recorder). It
captures shading (trees, buildings), soiling or a capacity lower than
declared, as Solcast's automated dampening does, without using any API quota.

It is careful while data is scarce:

- the starting point is your manual shading factors (1 by default);
- no change for an hour until 3 days of data exist for it;
- then a gradual move towards the measured value: weight = days / (days + 7),
  about half way after 7 days and two thirds after 14;
- the median of the daily ratios is used, so an inverter outage or one
  unexpectedly sunny day does not pull the factor;
- days producing almost nothing while sun was forecast are treated as outages
  and skipped; hours forecast below 5 % of the peak power are ignored;
- factors stay between 0.3 and 1.2;
- hours are counted in solar time (UTC), so the factors stay right across
  daylight saving time changes; the sensor shows them with local hours.

The diagnostic sensor **Correction factor** shows the mean factor; its
attributes give the factor, number of days, median ratio and weight for each
hour. The factors are saved and survive a restart.

### Learned forecast

With the automatic correction enabled, the integration also learns from your
production with more methods, every night after the correction:

- **Physical model**: the forecast is split into direct sun and diffuse light
  on the plane of the panels. One factor is learned for the direct part for
  each hour of the day (trees and buildings only block the direct sun) and one
  for the diffuse part, so a cloudy day does not distort the shading.
- **Machine learning**: gradient boosting (plain numpy, nothing to install) on
  the AROME variables (direct and diffuse irradiance, low, mid and high clouds,
  temperature, wind, humidity), a second opinion from DWD ICON-D2, the sun
  position and the physical model.
- **Satellite nowcast**: the same, plus the Meteosat observation of the
  previous hour (Open-Meteo satellite archive, available about 20 minutes
  after the hour), for the current hour.
- **Multi-model**: the median of five weather models (AROME, ECMWF IFS 9 km, UK
  Met Office, MeteoSwiss, ICON-EU) feeds a physical fit, averaged with the same
  fit refined by the ratios measured in the 60 most similar past hours. It also
  has its own sensor.

Every night each method is replayed on the last 14 days with models trained
only on the days before (walk-forward), and the one with the lowest hourly
error is used, separately for today and for tomorrow. The physical model needs
7 days of production, machine learning 21; until then the correction factors
are used. The option **Forecast method** can force one method. The published
curve keeps the 15-minute shape of the correction inside each hour, scaled to
the hourly value of the chosen method.

On the test installation, hourly error as a share of the production:

| Method | Today, announced (36 days) | Tomorrow, announced (36 days) | Today, replayed (91 days) |
|---|---|---|---|
| AROME, no learning | 57 % | 58 % | 44 % |
| Correction factors (1.x) | 44 % | 45 % | 29 % |
| Physical model | 43 % | 43 % | 26 % |
| Machine learning | 43 % | 48 % | 25 % |
| **Multi-model** | **36 %** | **41 %** | **22 %** |

Announced: saved in advance, at 07:00 for today and 20:00 for tomorrow, from 13
November to 19 December. Replayed: each day computed with the days before only,
from 17 September to 19 December. Details in the
[benchmark](docs/benchmark.md).

The first training replays 14 days and takes a few minutes on a small machine
(about 8 minutes on a Raspberry Pi 4); the nightly run then takes one to two minutes.

The diagnostic sensor **Forecast method** shows the method used today; its
attributes give the method for tomorrow, whether the satellite nowcast is on,
the hours it really corrected over the last three days (`satellite_hours`),
and the scores of every method over the last 14 days. The forecasts of every
method are also saved at 07:00 for today and at 20:00 for tomorrow, and scored
once the production is known (`scores_live`): this checks the replay against
what was really announced. With the option **Forecasts to compare**, other
forecast sensors (Solcast, Helios Forecast...) are saved and scored the same
way, so you see on your own installation which one does best.

Action `arome_solar_forecast.get_history` returns the whole evaluation log
(hourly forecast of each method and actual production, day by day), the scores
and the learned parameters; with `actual_days`, also the hourly production of
the last days; with `journal_days`, the hourly journal: what each method
announced for the rest of the day, hour after hour, with the raw satellite and
weather data known at that time, kept 14 months.
`tools/replay.py` uses it to compare methods on your data (see below).

### Best time to run an appliance

Action `arome_solar_forecast.find_best_window` finds the run of consecutive
quarter hours with the most usable solar energy, today (from now on) or
tomorrow:

```yaml
action: arome_solar_forecast.find_best_window
data:
  duration: 75          # minutes, rounded up to a quarter hour
  day: tomorrow         # today or tomorrow
  power_kw: 2.0         # optional: solar above the appliance power is not counted
  base_load_kw: 0.35    # optional: house consumption subtracted first
  after: "10:00:00"     # optional bounds
  before: "17:00:00"
response_variable: window
```

It returns `found`, `start`, `end`, `duration_minutes`, `usable_energy_kwh`
and `solar_energy_kwh`. The earliest window wins a tie. Example automation:
plan the dishwasher in the evening for tomorrow's best window, then start it
with a time trigger on `window.start`.

### YAML package

| Entity | Unit | Description |
|---|---|---|
| `sensor.pv_forecast_arome_today` | kWh | forecast energy today; attribute `detailedForecast` |
| `sensor.pv_forecast_arome_tomorrow` | kWh | forecast energy tomorrow; attribute `detailedForecast` |
| `sensor.pv_forecast_arome_remaining_today` | kWh | from now to midnight |
| `sensor.pv_forecast_arome_power_now` | W | forecast power for the current quarter hour |
| `sensor.pv_forecast_arome_power_in_1_hour` | W | forecast power one hour from now |
| `sensor.pv_forecast_arome_peak_today` | W | highest quarter hour; attribute `peak_time` |
| `sensor.pv_forecast_arome_curve` | - | attribute `detailedForecast15`: 192 quarter hours |
| `sensor.pv_forecast_arome_raw_data` | - | Open-Meteo response (technical) |

Details: [how it works](docs/how-it-works.md).

## Using the forecast

Energy expected for the rest of the day:

```yaml
condition: numeric_state
entity_id: sensor.pv_forecast_arome_remaining_today
above: 3
```

Forecast power of each half hour, like Solcast:

```jinja
{% for x in state_attr('sensor.pv_forecast_arome_today', 'detailedForecast') %}
  {{ x.period_start }}: {{ x.pv_estimate }} kW
{% endfor %}
```

Ready-made examples:

- [examples/best_window.yaml](examples/best_window.yaml): best start time
  today for an appliance of a given power and duration;
- [examples/dashboard.yaml](examples/dashboard.yaml): entities card, forecast
  vs actual graph, daily errors, and an ApexCharts curve;
- [examples/east_west_fr_with_check.yaml](examples/east_west_fr_with_check.yaml):
  a generated package with two roof planes, French names, shading factors and
  a daily comparison with Solcast.

A forecast is never perfect. In automations, keep a fallback for when the
sensors are unavailable, and prefer real-time measurements (grid export) for
short-term decisions.

## Comparing forecasts on your installation

### Live, from now on

Add the forecast check when generating the package:

```bash
python tools/generate_package.py ... \
    --actual-entity sensor.solar_energy_today \
    --compare Solcast=sensor.solcast_pv_forecast_forecast_today
```

`--actual-entity` is a sensor of the day's actual PV energy (kWh, reset at
midnight; a `utility_meter` with a daily cycle on your production counter
works). Every day the package records the forecasts at 00:05 and 06:30, then
the actual production and the error of each source at 23:55.

### On past data

```bash
python tools/benchmark.py --csv history.csv --entity sensor.pv_power \
    --latitude 45.76 --longitude 4.84 --array kwp=3,tilt=30,azimuth=180
```

The CSV is the **Download data** export of the Home Assistant History page for
your PV power sensor. See the [benchmark guide](docs/benchmark.md).

With the integration and its automatic correction, replay the learned methods
on your own history, with the same code as the integration:

```bash
export HA_TOKEN=...   # long-lived access token
python tools/replay.py --ha http://homeassistant.local:8123 --days 30
```

## Configuration reference

| Option | Default | Description |
|---|---|---|
| `--latitude`, `--longitude` | required | location |
| `--array kwp=,tilt=,azimuth=` | `kwp=3,tilt=30,azimuth=180` | one per roof plane; compass azimuth |
| `--inverter-kw` | none | inverter AC limit in kW (clipping) |
| `--system-efficiency` | 0.98 | soiling, wiring, mismatch |
| `--inverter-efficiency` | 0.96 | DC to AC |
| `--temp-coefficient` | −0.004 | power change per °C above 25 °C |
| `--cell-heating` | 0.03 | °C of cell heating per W/m² |
| `--shading` | none | factors per local hour, e.g. `8=0.7,16=0.5,17=0.4` |
| `--model` | `meteofrance_arome_france` | any Open-Meteo model |
| `--forecast-days` | 2 | 2 for AROME; up to 7 with `meteofrance_seamless` |
| `--scan-interval` | 900 | seconds between API calls (minimum 600) |
| `--lang` | `en` | `en` or `fr` entity names |
| `--title` | per language | name prefix of the entities |
| `--actual-entity` | none | enables the daily forecast check |
| `--compare LABEL=entity` | none | other forecasts to check (repeatable) |
| `--morning-time` | `06:30:00` | time of the morning snapshot |
| `--output` | stdout | file to write |

## FAQ

**Is there a free alternative to Solcast for Home Assistant?** Yes, this
integration is one: no account, no API key. Its `detailedForecast` attribute has
the Solcast format, so most templates only need another entity id.

**How does it handle shading from trees or buildings?** Tick **Automatic
correction** and choose your production sensor. The forecast then learns, hour
by hour, what your roof really produces.

**How long before it has learned my roof?** The first corrections come after 3
days of data, the physical model after 7 and machine learning after 21. If Home
Assistant already has the history of your production sensor, it is used at once.

**Is my data sent anywhere?** Your production is not: the learning runs in Home
Assistant. Open-Meteo receives the location and the orientation of the panels,
which it needs to compute the weather.

**The sensors stay unavailable.** Check that Home Assistant was restarted
(not only reloaded) after adding the first `rest` sensor, and look for
`rest` errors in the log. Open the `resource` URL in a browser: it must
return JSON with a `minutely_15` block.

**The forecast is constantly too high.** Compare kWp and inverter limit with
your installation, then run the benchmark: the fitted scale shows the
systematic gap. A gap concentrated in the morning or late afternoon is
shading: use `--shading`.

**The curve is shifted in time.** Most often the azimuth sign: see the
[conventions table](docs/how-it-works.md#azimuth-conventions).

**Can it feed the Energy dashboard forecast?** Yes, with the integration
(see the installation steps). The YAML package cannot: that line only accepts
integrations.

**Integration or package?** The integration for a setup in the user
interface, the Energy dashboard and resilience to API outages. The package for
an installation without custom component, or to adapt the templates.

**Can I use it outside France?** Yes, with another model (`--model
best_match`, `icon_d2`, `knmi_harmonie_arome_europe`...). Run the benchmark to
choose.

**Is there a P10/P90?** No: AROME is a deterministic model.

## Data sources and terms

- Weather data by [Open-Meteo.com](https://open-meteo.com/), licensed under
  [CC BY 4.0](https://creativecommons.org/licenses/by/4.0/). The free API is
  for non-commercial use, up to 10,000 calls a day; the package makes 96 per
  roof plane, the integration a few hundred with the learning.
- AROME and ARPEGE models by [Météo-France](https://meteofrance.com/), open
  data under the Etalab Open Licence 2.0.

This project is not affiliated with Open-Meteo, Météo-France or Solcast.

## Related project

[Solar surplus climate control](https://github.com/MariusTechLab/solar-surplus-climate-control):
a blueprint that runs a reversible air conditioner on PV surplus, with
optional pre-cooling based on a remaining-production forecast such as
`sensor.pv_forecast_arome_remaining_today`.

## Contributing

Results from other roofs and regions are the most useful contribution: after two
weeks, [share your scores](https://github.com/MariusTechLab/arome-solar-forecast/issues/new?template=results.yml).
Never post the output of `get_history`: it contains your location. If the
forecast helps you, a star on GitHub helps others find it.

## Development

```bash
python -m pip install -r requirements-dev.txt
python -m unittest discover -s tests -v
python tools/validate_repo.py
```

After changing the generator, regenerate the reference package with the
command in [CHANGELOG.md](CHANGELOG.md); a test checks that it is up to date.

## License

[MIT](LICENSE)
