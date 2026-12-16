# Data Evolution Weather Report

The report combines NOAA National Weather Service (NWS) hourly forecasts, regional
Global Forecast System (GFS) output, Global Ensemble Forecast System (GEFS)
uncertainty summaries, and Climate Prediction Center (CPC) outlook products. NWS,
GFS, and GEFS output is labeled deterministic or ensemble; CPC is labeled as a
probabilistic climate outlook. The existing Northeast city, Vermont resort, and
resort and event summaries remain available.

## Installation

```sh
python -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
python src/main.py
```

The GFS and GEFS readers use ecCodes to decode regional GRIB subsets. On
platforms where the ecCodes binary library is not available from the package
manager, install the platform's ecCodes runtime before installing requirements.

## Configuration

The primary multi-horizon forecast location defaults to Boston. Set coordinates
to report another Northeast location:

```sh
export WEATHER_LOCATION_NAME="Burlington"
export WEATHER_LATITUDE="44.4759"
export WEATHER_LONGITUDE="-73.2121"
```

Optional NOAA request settings:

| Variable | Default | Description |
| --- | --- | --- |
| `NOAA_USER_AGENT` | Data Evolution project identifier | User-Agent sent to NOAA services |
| `NOAA_REQUEST_TIMEOUT` | `30` | Per-request timeout in seconds |
| `NOAA_CACHE_TTL_SECONDS` | `900` | In-process cache lifetime for JSON responses |

The full Northeast report—including city, resort, event, 1–7 day, 8–16 day,
and available CPC outlook data—is sent to Gemini for a regional briefing.
Vermont resorts are covered as part of the Northeast rather than as the
briefing's sole focus. The JSON artifact still contains only the `report` field.

For generated editorial commentary, configure `GOOGLE_CLOUD_PROJECT` and
`GOOGLE_CLOUD_LOCATION` and authenticate with Google Application Default
Credentials, or use `GEMINI_API_KEY`. Without credentials, a transparent
Northeast-focused fallback is written. Cloud Storage upload remains optional via
`REPORT_BUCKET`.

## Data sources and report structure

- **Short-term, days 1–7:** [NWS hourly forecast API](https://api.weather.gov),
  including
  air temperature, estimated wet-bulb temperature, precipitation probability,
  wind, pressure, and precipitation and snowfall totals where NWS grid data
  provides them. Wet-bulb temperature is estimated from NWS temperature and dew
  point using Stull's approximation.
  The report also identifies contiguous snowmaking windows at or below 28 °F
  wet-bulb temperature and ranks the longest sustained window first, with colder
  windows preferred when durations are equal.
- **Medium-term, days 8–16:** regional [GFS 0.25-degree](https://nomads.ncep.noaa.gov/cgi-bin/filter_gfs_0p25.pl)
  and [GEFS 0.5-degree](https://nomads.ncep.noaa.gov/cgi-bin/filter_gefs_atmos_0p50a.pl)
  subsets from NOAA NOMADS. GFS is sampled every six hours; GEFS summarizes up
  to 31 members at days 8, 12, and 16 using the member mean and 10th–90th
  percentiles. GFS/GEFS snow is reported as snow-water equivalent, not snow
  depth.
- **Extended, monthly, and seasonal outlooks:** CPC ArcGIS probability layers
  for temperature and precipitation and Week 3–4 KML outlook polygons. The
  configured point is tested against those polygons. Output includes the
  favored above-, near-, or below-normal category and its published probability;
  other category probabilities remain `null` because the source does not publish
  them for the selected polygon. When NWS confirms the location is in U.S.
  coverage, areas with no favored polygon are represented as equal chances
  (33.3% for each tercile); otherwise the outlook is marked `no_data`.

**Events:** Killington's event-calendar JSON feed is normalized into an optional
`events` section. Feed failures are marked unavailable without suppressing the
weather report.

Two JSON artifacts are written: `northeast-report.json` contains the complete raw
collected data, while `northeast-article.json` contains the single LLM-generated
article with `title`, `date`, and `report` fields. The website displays the
pipeline-provided date. The LLM receives the complete dataset
and is instructed to put Events first, followed by the four forecast horizons. A
failed source is represented as unavailable without suppressing results from the
other providers.

The report JSON exposes snowmaking windows at the top-level `snowmaking` key.
Each location includes `best_window` and all qualifying `windows`, with ISO
timestamps, duration, and wet-bulb temperatures.

## Forecast limitations

- NOAA endpoints and formats are accessed directly without a paid weather API.
  GFS and GEFS requests use NOMADS regional filters rather than downloading
  global grids. Each report samples a single configured location for these
  models; the Northeast overview still includes its existing city/resort NWS
  samples.
- CPC outlooks cover the United States; locations outside product coverage can
  receive no CPC forecast data. A CPC issue date older than the product's expected
  update interval is marked stale, and missing issue dates are marked
  `freshness_unknown`.
- The GFS/GEFS provider depends on NOMADS cycle and member availability. Missing
  or stale products are marked unavailable; partial GEFS results require at least
  half the requested members for an uncertainty summary. Ensemble percentiles
  describe member spread and are not calibrated probabilities of particular
  impacts.
- Only the GFS model's supported forecast lead times are included. No daily
  conditions are fabricated beyond its forecast horizon. CPC outlooks cover
  longer periods but do not imply daily weather detail.
- Live checks confirmed the NWS OpenAPI, representative regional GFS and GEFS
  filtered GRIB files, CPC ArcGIS outlook layers (including seasonal lead 13),
  a location-specific CPC probability query, and the Week 3–4 KML format.
  Individual model files and outlooks remain cycle-dependent; the report marks
  unavailable products rather than substituting stale or extrapolated values.

Official CPC sources used: [CPC outlook GIS layers](https://mapservices.weather.noaa.gov/vector/rest/services/outlooks)
and [CPC Week 3–4 GIS products](https://ftp.cpc.ncep.noaa.gov/GIS/us_tempprcpfcst/).

## Tests

Run the offline unit tests from the repository root:

```sh
PYTHONPATH=src python -m unittest discover -s tests
```
