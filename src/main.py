from __future__ import annotations

import json
import os
from datetime import datetime, timezone
from pathlib import Path

from lib.charts import create_charts
from lib.gemini_agent import RESORTS, generate_ski_brief
from lib.noaa import coastal_wave_heights, hourly_forecast

OUTPUT_DIR = Path(__file__).resolve().parents[1] / "output"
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
        if not path.is_file():
            continue
        blob = bucket.blob(path.name)
        content_type = "application/json" if path.suffix == ".json" else "image/svg+xml" if path.suffix == ".svg" else "image/png"
        blob.upload_from_filename(path, content_type=content_type)
        uploaded.append(path.name)
    return uploaded


def build_report() -> dict:
    cities = [hourly_forecast(name, latitude, longitude) for name, (latitude, longitude) in CITIES.items()]
    resorts = [
        hourly_forecast(resort["name"], resort["latitude"], resort["longitude"])
        for resort in RESORTS
    ]
    return {
        "region": "Northeast United States",
        "generated_at": datetime.now(timezone.utc).isoformat(),
        "source": "NOAA National Weather Service",
        "source_url": "https://api.weather.gov",
        "forecast_horizon_hours": 72,
        "cities": cities,
        "vermont_resorts": resorts,
        "coastal_waves": coastal_wave_heights(),
    }


def main() -> None:
    OUTPUT_DIR.mkdir(parents=True, exist_ok=True)
    report = build_report()
    report["ski_brief"] = generate_ski_brief(report)
    charts = create_charts(report, OUTPUT_DIR)
    report["charts"] = charts
    (OUTPUT_DIR / "northeast-report.json").write_text(json.dumps(report, indent=2), encoding="utf-8")
    uploaded = upload_output(OUTPUT_DIR)
    print(f"Wrote report and {len(charts)} charts to {OUTPUT_DIR}; uploaded {len(uploaded)} artifacts")


if __name__ == "__main__":
    main()
