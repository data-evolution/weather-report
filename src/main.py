from __future__ import annotations

import json
import math
import os
from datetime import datetime, timezone
from pathlib import Path

from lib.cpc import cpc_outlooks
from lib.events import killington_events
from lib.gemini_agent import RESORTS, generate_ski_brief
from lib.noaa import hourly_forecast
from lib.noaa_models import gefs_forecast, gfs_forecast

OUTPUT_DIR = Path(__file__).resolve().parents[1] / "output"
DEFAULT_LOCATION = ("Boston", 42.3601, -71.0589)
CITIES = {
    "Boston": (42.3601, -71.0589),
    "Worcester": (42.2626, -71.8023),
    "Springfield": (42.1015, -72.5898),
    "Manchester": (42.9956, -71.4548),
    "Concord": (43.2081, -71.5376),
    "Bangor": (44.8012, -68.7778),
    "Augusta": (44.3106, -69.7795),
    "New York": (40.7128, -74.0060),
    "Newark": (40.7357, -74.1724),
    "New Haven": (41.3083, -72.9279),
    "Stamford": (41.0534, -73.5387),
    "Philadelphia": (39.9526, -75.1652),
    "Allentown": (40.6023, -75.4714),
    "Reading": (40.3356, -75.9269),
    "Scranton": (41.4089, -75.6624),
    "Wilkes-Barre": (41.2459, -75.8813),
    "State College": (40.7934, -77.86),
    "Erie": (42.1292, -80.0851),
    "Pittsburgh": (40.4406, -79.9959),
    "Buffalo": (42.8864, -78.8784),
    "Rochester": (43.1566, -77.6088),
    "Syracuse": (43.0481, -76.1474),
    "Albany": (42.6526, -73.7562),
    "Hartford": (41.7658, -72.6734),
    "Providence": (41.8240, -71.4128),
    "Dover": (39.1573, -75.5197),
    "Atlantic City": (39.3643, -74.4229),
    "Harrisburg": (40.2732, -76.8867),
    "Burlington": (44.4759, -73.2121),
    "Portland": (43.6591, -70.2568),
}


def upload_output(output_dir: Path) -> list[str]:
    """Upload report artifacts to Cloud Storage when REPORT_BUCKET is set."""
    bucket_name = os.getenv("REPORT_BUCKET")
    if not bucket_name:
        return []

    from google.cloud import storage

    client = storage.Client()
    bucket = client.bucket(bucket_name)
    uploaded = []
    for path in output_dir.iterdir():
        if not path.is_file() or path.suffix != ".json":
            continue
        blob = bucket.blob(path.name)
        blob.upload_from_filename(path, content_type="application/json")
        uploaded.append(path.name)
    return uploaded


def build_report() -> dict:
    cities = []
    for name, (latitude, longitude) in CITIES.items():
        try:
            cities.append(hourly_forecast(name, latitude, longitude))
        except Exception as exc:
            cities.append({"city": name, "status": "unavailable", "error": str(exc)})
    resorts = [
        _safe_hourly_forecast(resort["name"], resort["latitude"], resort["longitude"])
        for resort in RESORTS
    ]
    location_name, latitude, longitude, location_error = _configured_location()
    if location_error:
        short_term = {
            "city": location_name,
            "latitude": latitude,
            "longitude": longitude,
            "status": "unavailable",
            "error": location_error,
            "periods": [],
        }
        medium_term = _unavailable_model("GFS", location_error)
        ensemble = _unavailable_model("GEFS", location_error)
        outlooks = _unavailable_outlooks(location_error)
    else:
        try:
            short_term = hourly_forecast(location_name, latitude, longitude, hours=168)
        except Exception as exc:
            short_term = {
                "city": location_name,
                "latitude": latitude,
                "longitude": longitude,
                "status": "unavailable",
                "error": str(exc),
                "periods": [],
            }
        try:
            medium_term = gfs_forecast(location_name, latitude, longitude)
        except Exception as exc:
            medium_term = _unavailable_model("GFS", str(exc))
        try:
            ensemble = gefs_forecast(location_name, latitude, longitude)
        except Exception as exc:
            ensemble = _unavailable_model("GEFS", str(exc))
        try:
            outlooks = cpc_outlooks(
                latitude,
                longitude,
                location_supported=short_term.get("status") != "unavailable",
            )
        except Exception as exc:
            outlooks = _unavailable_outlooks(str(exc))
    medium_term_periods = [
        period
        for period in medium_term.get("periods", [])
        if 168 <= period.get("lead_hours", -1) <= 384
    ]
    medium_term = {**medium_term, "periods": medium_term_periods}
    events = killington_events()
    return {
        "region": "Northeast United States",
        "generated_at": datetime.now(timezone.utc).isoformat(),
        "location": {
            "name": location_name,
            "latitude": latitude,
            "longitude": longitude,
            "status": "invalid" if location_error else "available",
            **({"error": location_error} if location_error else {}),
        },
        "events": events,
        "source": "NOAA National Weather Service, GFS, GEFS, and Climate Prediction Center",
        "forecast": {
            "short_term": {
                "label": "Days 1–7",
                "forecast_type": "deterministic",
                "source": "NOAA National Weather Service",
                "source_url": "https://api.weather.gov",
                "forecast": short_term,
            },
            "medium_term": {
                "label": "Days 8–16",
                "forecast_type": "deterministic",
                "source": "NOAA Global Forecast System (GFS)",
                "forecast": medium_term,
                "ensemble_uncertainty": ensemble,
                "cpc_outlooks": outlooks[:2],
            },
            "extended_outlook": outlooks[2],
            "monthly_outlook": outlooks[3],
            "seasonal_outlook": outlooks[4],
        },
        "snowmaking": _snowmaking_api_payload(location_name, short_term, resorts),
        "forecast_horizon_hours": 384,
        "cities": cities,
        "vermont_resorts": resorts,
    }


def _snowmaking_api_payload(
    location_name: str, location_forecast: dict, resorts: list[dict]
) -> dict:
    """Expose snowmaking windows in a compact, consumer-facing API shape."""
    entries = []
    for forecast in [location_forecast, *resorts]:
        guidance = forecast.get("snowmaking_guidance")
        if not guidance:
            continue
        entries.append(
            {
                "name": forecast.get("city") or forecast.get("name") or location_name,
                "best_window": guidance.get("best_window"),
                "windows": guidance.get("windows", []),
            }
        )
    return {
        "threshold_wet_bulb_c": -2.2,
        "threshold_wet_bulb_f": 28.0,
        "locations": entries,
    }


def _safe_hourly_forecast(city: str, latitude: float, longitude: float) -> dict:
    try:
        return hourly_forecast(city, latitude, longitude)
    except Exception as exc:
        return {"city": city, "status": "unavailable", "error": str(exc)}


def _configured_location() -> tuple[str, float | None, float | None, str | None]:
    name = os.getenv("WEATHER_LOCATION_NAME", DEFAULT_LOCATION[0])
    try:
        latitude = float(os.getenv("WEATHER_LATITUDE", str(DEFAULT_LOCATION[1])))
        longitude = float(os.getenv("WEATHER_LONGITUDE", str(DEFAULT_LOCATION[2])))
    except ValueError:
        return name, None, None, "WEATHER_LATITUDE and WEATHER_LONGITUDE must be numbers."
    if (
        not math.isfinite(latitude)
        or not math.isfinite(longitude)
        or not -90 <= latitude <= 90
        or not -180 <= longitude <= 180
    ):
        return name, None, None, "Configured coordinates are outside valid geographic ranges."
    return name, latitude, longitude, None


def _unavailable_model(model: str, error: str) -> dict:
    source_url = "https://nomads.ncep.noaa.gov/"
    return {
        "forecast_type": "deterministic" if model == "GFS" else "ensemble",
        "source": f"NOAA {model}",
        "source_url": source_url,
        "model_initialization_time": None,
        "retrieved_at": datetime.now(timezone.utc).isoformat(),
        "last_update": None,
        "confidence": None,
        "status": "unavailable",
        "error": error,
        "periods": [],
    }


def _unavailable_outlooks(error: str) -> list[dict]:
    from lib.cpc import CPC_PRODUCTS

    return [
        {
            "period": product_id,
            "label": product["label"],
            "status": "unavailable",
            "error": error,
            "outlooks": [],
        }
        for product_id, product in CPC_PRODUCTS.items()
    ]


def main() -> None:
    OUTPUT_DIR.mkdir(parents=True, exist_ok=True)
    report = build_report()
    brief = generate_ski_brief(report)
    article_markdown = _remove_event_feed_url(_naturalize_horizon_labels(_remove_forecast_headings(
        brief.get("markdown", brief.get("report", ""))
    )))
    output = {
        "title": brief.get("title", "Northeast Snow Report"),
        "date": report.get("generated_at"),
        "report": article_markdown,
    }
    (OUTPUT_DIR / "northeast-report.json").write_text(
        json.dumps(report, indent=2), encoding="utf-8"
    )
    (OUTPUT_DIR / "northeast-article.json").write_text(
        json.dumps(output, indent=2), encoding="utf-8"
    )
    uploaded = upload_output(OUTPUT_DIR)
    print(f"Wrote weather report to {OUTPUT_DIR}; uploaded {len(uploaded)} report artifact(s)")


def _remove_forecast_headings(markdown: str) -> str:
    """Remove forecast-window headings while preserving the article prose."""
    patterns = (
        "next 3 days",
        "days 4-7",
        "days 4–7",
        "days 8-14",
        "days 8–14",
        "weeks 3-4",
        "weeks 3–4",
    )
    lines = []
    for line in markdown.splitlines():
        heading = line.lstrip("# ").strip().lower()
        if line.lstrip().startswith("#") and heading in {"sources", "source"}:
            break
        if line.lstrip().startswith("#") and any(heading.startswith(pattern) for pattern in patterns):
            continue
        lines.append(line)
    return "\n".join(lines).strip()


def _naturalize_horizon_labels(markdown: str) -> str:
    replacements = {
        "Days 8 through 14": "next week",
        "Days 8–14": "next week",
        "Days 8-14": "next week",
    }
    for source, replacement in replacements.items():
        markdown = markdown.replace(source, replacement)
    return markdown


def _remove_event_feed_url(markdown: str) -> str:
    feed_url = "https://killington.com/event-calendar-data.json"
    return markdown.replace(f"({feed_url})", "").replace(feed_url, "")


if __name__ == "__main__":
    main()
