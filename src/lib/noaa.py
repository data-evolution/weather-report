"""Small client for the NOAA National Weather Service API."""

from __future__ import annotations

import os
from datetime import datetime

import requests

API_ROOT = "https://api.weather.gov"
NDBC_STATIONS = {
    "Boston": (42.346, -70.651, "44013"),
    "Cape Cod": (41.773, -69.566, "44008"),
    "Long Island": (40.251, -73.164, "44025"),
    "New Jersey": (39.584, -73.650, "44065"),
    "Delaware Bay": (38.461, -74.703, "44009"),
}
USER_AGENT = os.getenv(
    "NOAA_USER_AGENT",
    "Data Evolution northeast weather report (https://dataevolution.com)",
)


def _get(url: str) -> dict:
    response = requests.get(
        url,
        headers={"Accept": "application/geo+json", "User-Agent": USER_AGENT},
        timeout=30,
    )
    response.raise_for_status()
    return response.json()


def hourly_forecast(city: str, latitude: float, longitude: float, hours: int = 72) -> dict:
    """Resolve a location through NWS and return its first forecast hours."""
    points = _get(f"{API_ROOT}/points/{latitude},{longitude}")
    properties = points["properties"]
    forecast = _get(properties["forecastHourly"])
    grid = _get(properties["forecastGridData"])
    pressure_values = grid["properties"].get("pressure", {}).get("values", [])
    pressure_pa = pressure_values[0]["value"] if pressure_values else None
    pressure_hpa = pressure_pa * 33.8639 if pressure_pa is not None else None
    if pressure_hpa is None:
        stations = _get(properties["observationStations"])["observationStations"]
        if stations:
            observation = _get(f"{stations[0]}/observations/latest")["properties"]
            observed_pressure = observation.get("barometricPressure", {}).get("value")
            pressure_hpa = observed_pressure / 100 if observed_pressure is not None else None

    periods = []
    for period in forecast["properties"]["periods"][:hours]:
        periods.append(
            {
                "time": period["startTime"],
                "temperature_f": period["temperature"],
                "temperature_unit": period["temperatureUnit"],
                "precipitation_probability": period.get("probabilityOfPrecipitation", {}).get("value"),
                "short_forecast": period["shortForecast"],
                "wind_speed": period["windSpeed"],
                "wind_direction": period["windDirection"],
            }
        )

    def grid_total(name: str, conversion: float) -> float | None:
        values = grid["properties"].get(name, {}).get("values", [])
        total = 0.0
        found = False
        for item in values[:hours]:
            value = item.get("value")
            if value is None:
                continue
            found = True
            total += float(value) * conversion
        return round(total, 2) if found else None

    return {
        "city": city,
        "latitude": latitude,
        "longitude": longitude,
        "forecast_office": properties.get("cwa"),
        "barometric_pressure_hpa": round(pressure_hpa, 1) if pressure_hpa is not None else None,
        "retrieved_at": datetime.now().astimezone().isoformat(),
        "periods": periods,
        # NWS grid QPF is kg/m² (equivalent to mm); snowfall is metres.
        "rain_total_in": grid_total("quantitativePrecipitation", 0.0393701),
        "snowfall_total_in": grid_total("snowfallAmount", 39.3701),
    }


def coastal_wave_heights() -> list[dict]:
    """Read the latest significant wave height from selected NOAA buoys."""
    observations = []
    for name, (latitude, longitude, station) in NDBC_STATIONS.items():
        url = f"https://www.ndbc.noaa.gov/data/realtime2/{station}.txt"
        response = requests.get(url, headers={"User-Agent": USER_AGENT}, timeout=30)
        if response.status_code != 200:
            continue
        lines = [line for line in response.text.splitlines() if line and not line.startswith("#")]
        if not lines:
            continue
        headers = response.text.splitlines()[0].split()
        try:
            wave_index = headers.index("WVHT")
        except ValueError:
            continue
        for line in lines:
            fields = line.split()
            if len(fields) <= wave_index or fields[wave_index] in {"MM", "99.0"}:
                continue
            observations.append({
                "name": name,
                "station": station,
                "latitude": latitude,
                "longitude": longitude,
                "wave_height_m": float(fields[wave_index]),
                "wave_height_ft": round(float(fields[wave_index]) * 3.28084, 1),
            })
            break
    return observations
