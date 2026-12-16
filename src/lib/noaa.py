"""Small client for the NOAA National Weather Service API."""

from __future__ import annotations

import copy
import math
import os
import re
import threading
import time
from datetime import datetime, timedelta, timezone

import requests

API_ROOT = "https://api.weather.gov"
USER_AGENT = os.getenv(
    "NOAA_USER_AGENT",
    "Data Evolution northeast weather report (https://dataevolution.com)",
)
REQUEST_TIMEOUT = float(os.getenv("NOAA_REQUEST_TIMEOUT", "30"))
CACHE_TTL_SECONDS = int(os.getenv("NOAA_CACHE_TTL_SECONDS", "900"))
_CACHE: dict[str, tuple[float, dict]] = {}
_CACHE_LOCK = threading.Lock()
DURATION_PATTERN = re.compile(
    r"^P(?:(?P<days>\d+(?:\.\d+)?)D)?"
    r"(?:T(?:(?P<hours>\d+(?:\.\d+)?)H)?"
    r"(?:(?P<minutes>\d+(?:\.\d+)?)M)?"
    r"(?:(?P<seconds>\d+(?:\.\d+)?)S)?)?$"
)


def _request(url: str, *, accept: str = "application/geo+json") -> requests.Response:
    """Request a NOAA resource with bounded retries for transient failures."""
    for attempt in range(3):
        try:
            response = requests.get(
                url,
                headers={"Accept": accept, "User-Agent": USER_AGENT},
                timeout=REQUEST_TIMEOUT,
            )
            if response.status_code not in {429, 500, 502, 503, 504}:
                response.raise_for_status()
                return response
            response.raise_for_status()
        except requests.RequestException:
            if attempt == 2:
                raise
            time.sleep(min(2**attempt, 4))
    raise RuntimeError(f"Unable to retrieve NOAA resource: {url}")


def _get(url: str) -> dict:
    """Fetch and briefly cache NOAA JSON; returned data is isolated from callers."""
    now = time.monotonic()
    with _CACHE_LOCK:
        cached = _CACHE.get(url)
        if cached and now - cached[0] < CACHE_TTL_SECONDS:
            return copy.deepcopy(cached[1])

    data = _request(url).json()
    with _CACHE_LOCK:
        _CACHE[url] = (time.monotonic(), data)
    return copy.deepcopy(data)


def _freshness_status(updated_at: str | None) -> str:
    if not updated_at:
        return "freshness_unknown"
    try:
        updated = datetime.fromisoformat(updated_at.replace("Z", "+00:00"))
    except ValueError:
        return "freshness_unknown"
    if updated.tzinfo is None:
        updated = updated.replace(tzinfo=timezone.utc)
    age = datetime.now(timezone.utc) - updated
    return "stale" if age.total_seconds() > 24 * 60 * 60 else "available"


def _grid_total(
    values: list[dict], conversion: float, start_time: str, hours: int
) -> float | None:
    start = datetime.fromisoformat(start_time.replace("Z", "+00:00"))
    end = start + timedelta(hours=hours)
    total = 0.0
    found = False
    for item in values:
        value = item.get("value")
        valid_time = item.get("validTime", "")
        try:
            interval_start, duration_value = valid_time.split("/", 1)
            interval_start = datetime.fromisoformat(interval_start.replace("Z", "+00:00"))
        except (ValueError, TypeError):
            continue
        duration_match = DURATION_PATTERN.fullmatch(duration_value)
        if not duration_match:
            continue
        duration = timedelta(
            days=float(duration_match.group("days") or 0),
            hours=float(duration_match.group("hours") or 0),
            minutes=float(duration_match.group("minutes") or 0),
            seconds=float(duration_match.group("seconds") or 0),
        )
        interval_end = interval_start + duration
        if value is None or interval_start < start or interval_end > end:
            continue
        total += float(value) * conversion
        found = True
    return round(total, 2) if found else None


def _grid_value_at(values: list[dict], valid_time: str) -> float | None:
    """Return the grid value whose validity interval contains a forecast time."""
    try:
        target = datetime.fromisoformat(valid_time.replace("Z", "+00:00"))
    except (TypeError, ValueError):
        return None
    for item in values:
        value = item.get("value")
        interval = item.get("validTime", "")
        try:
            interval_start, duration_value = interval.split("/", 1)
            interval_start = datetime.fromisoformat(interval_start.replace("Z", "+00:00"))
        except (TypeError, ValueError):
            continue
        duration_match = DURATION_PATTERN.fullmatch(duration_value)
        if not duration_match or value is None:
            continue
        duration = timedelta(
            days=float(duration_match.group("days") or 0),
            hours=float(duration_match.group("hours") or 0),
            minutes=float(duration_match.group("minutes") or 0),
            seconds=float(duration_match.group("seconds") or 0),
        )
        if interval_start <= target < interval_start + duration:
            return float(value)
    return None


def _wet_bulb_temperature_c(temperature_c: float | None, dewpoint_c: float | None) -> float | None:
    """Estimate wet-bulb temperature from air temperature and dew point.

    Stull's approximation is accurate for ordinary near-surface conditions and
    avoids introducing a psychrometric dependency into the report pipeline.
    """
    if temperature_c is None or dewpoint_c is None:
        return None
    relative_humidity = 100 * math.exp(
        17.625 * dewpoint_c / (243.04 + dewpoint_c)
        - 17.625 * temperature_c / (243.04 + temperature_c)
    )
    relative_humidity = max(1.0, min(100.0, relative_humidity))
    wet_bulb = (
        temperature_c * math.atan(0.151977 * math.sqrt(relative_humidity + 8.313659))
        + math.atan(temperature_c + relative_humidity)
        - math.atan(relative_humidity - 1.676331)
        + 0.00391838 * relative_humidity ** 1.5 * math.atan(0.023101 * relative_humidity)
        - 4.686035
    )
    return round(wet_bulb, 1)


def _snowmaking_guidance(periods: list[dict]) -> dict:
    """Summarize forecast periods favorable for snowmaking."""
    threshold_c = -2.2
    windows = []
    current = []
    for period in periods + [{}]:
        wet_bulb_c = period.get("wet_bulb_temperature_c")
        if wet_bulb_c is not None and wet_bulb_c <= threshold_c:
            current.append(period)
            continue
        if not current:
            continue
        values = [item["wet_bulb_temperature_c"] for item in current]
        windows.append(
            {
                "start_time": current[0]["time"],
                "end_time": current[-1]["time"],
                "duration_hours": len(current),
                "minimum_wet_bulb_c": min(values),
                "mean_wet_bulb_c": round(sum(values) / len(values), 1),
                "minimum_wet_bulb_f": round(min(values) * 9 / 5 + 32, 1),
            }
        )
        current = []
    windows.sort(key=lambda window: (-window["duration_hours"], window["mean_wet_bulb_c"]))
    return {
        "threshold_wet_bulb_c": threshold_c,
        "threshold_wet_bulb_f": 28.0,
        "status": "available" if windows else "none",
        "best_window": windows[0] if windows else None,
        "windows": windows,
    }


def hourly_forecast(city: str, latitude: float, longitude: float, hours: int = 72) -> dict:
    """Resolve a location through NWS and return its first forecast hours."""
    if not -90 <= latitude <= 90 or not -180 <= longitude <= 180:
        raise ValueError("Latitude and longitude are outside valid geographic ranges")
    points = _get(f"{API_ROOT}/points/{latitude},{longitude}")
    properties = points["properties"]
    forecast = _get(properties["forecastHourly"])
    grid = _get(properties["forecastGridData"])
    dewpoint_values = (grid["properties"].get("dewpoint") or {}).get("values") or []
    pressure_values = (grid["properties"].get("pressure") or {}).get("values") or []
    pressure_pa = pressure_values[0].get("value") if pressure_values else None
    pressure_hpa = pressure_pa / 100 if pressure_pa is not None else None
    if pressure_hpa is None:
        stations = _get(properties["observationStations"]).get("observationStations") or []
        if stations:
            observation = _get(f"{stations[0]}/observations/latest")["properties"]
            observed_pressure = (observation.get("barometricPressure") or {}).get("value")
            pressure_hpa = observed_pressure / 100 if observed_pressure is not None else None

    periods = []
    for period in forecast["properties"]["periods"][:hours]:
        temperature = period.get("temperature")
        temperature_unit = period.get("temperatureUnit")
        if temperature is None:
            temperature_c = temperature_f = None
        elif temperature_unit == "F":
            temperature_c = (temperature - 32) * 5 / 9
            temperature_f = temperature
        elif temperature_unit == "C":
            temperature_c = temperature
            temperature_f = temperature * 9 / 5 + 32
        else:
            temperature_c = temperature_f = None
        dewpoint_c = _grid_value_at(dewpoint_values, period.get("startTime"))
        wet_bulb_c = _wet_bulb_temperature_c(temperature_c, dewpoint_c)
        wind_speed = period.get("windSpeed")
        wind_speed_pattern = r"(\d+(?:\.\d+)?)\s*(mph|km/h|kph|knots?)"
        wind_range_match = re.search(
            rf"(\d+(?:\.\d+)?)\s*(?:to|-)\s*{wind_speed_pattern}", wind_speed or "", re.I
        )
        wind_match = re.search(wind_speed_pattern, wind_speed or "", re.I)

        def speed_to_m_s(speed: float, unit: str) -> float:
            unit = unit.lower()
            return speed * (
                0.44704 if unit == "mph" else 0.514444 if unit.startswith("knot") else 1 / 3.6
            )

        wind_speed_m_s = None
        wind_speed_range_m_s = None
        if wind_range_match:
            unit = wind_range_match.group(3)
            wind_speed_range_m_s = {
                "minimum": round(speed_to_m_s(float(wind_range_match.group(1)), unit), 2),
                "maximum": round(speed_to_m_s(float(wind_range_match.group(2)), unit), 2),
            }
        elif wind_match:
            wind_speed_m_s = speed_to_m_s(float(wind_match.group(1)), wind_match.group(2))
        cardinal_directions = {
            "N": 0, "NNE": 22.5, "NE": 45, "ENE": 67.5,
            "E": 90, "ESE": 112.5, "SE": 135, "SSE": 157.5,
            "S": 180, "SSW": 202.5, "SW": 225, "WSW": 247.5,
            "W": 270, "WNW": 292.5, "NW": 315, "NNW": 337.5,
        }
        wind_direction = period.get("windDirection")
        periods.append(
            {
                "time": period["startTime"],
                "temperature_c": round(temperature_c, 1) if temperature_c is not None else None,
                "temperature_f": round(temperature_f, 1) if temperature_f is not None else None,
                "temperature_unit": temperature_unit,
                "wet_bulb_temperature_c": wet_bulb_c,
                "wet_bulb_temperature_f": (
                    round(wet_bulb_c * 9 / 5 + 32, 1) if wet_bulb_c is not None else None
                ),
                "precipitation_probability": (
                    period.get("probabilityOfPrecipitation") or {}
                ).get("value"),
                "wind_speed": wind_speed,
                "wind_speed_m_s": round(wind_speed_m_s, 2) if wind_speed_m_s is not None else None,
                "wind_speed_range_m_s": wind_speed_range_m_s,
                "short_forecast": period["shortForecast"],
                "wind_direction": wind_direction,
                "wind_direction_degrees": cardinal_directions.get(wind_direction),
            }
        )

    last_update = forecast["properties"].get("updateTime")
    forecast_start = forecast["properties"]["periods"][0]["startTime"]
    qpf = (grid["properties"].get("quantitativePrecipitation") or {}).get("values") or []
    snowfall = (grid["properties"].get("snowfallAmount") or {}).get("values") or []
    return {
        "city": city,
        "latitude": latitude,
        "longitude": longitude,
        "forecast_office": properties.get("cwa"),
        "barometric_pressure_hpa": round(pressure_hpa, 1) if pressure_hpa is not None else None,
        "retrieved_at": datetime.now(timezone.utc).isoformat(),
        "last_update": last_update,
        "status": _freshness_status(last_update),
        "model_initialization_time": None,
        "forecast_type": "deterministic",
        "source": "NOAA National Weather Service",
        "source_url": API_ROOT,
        "confidence": None,
        "periods": periods,
        "snowmaking_guidance": _snowmaking_guidance(periods),
        # NWS grid QPF is kg/m² (equivalent to mm); snowfall is metres.
        "rain_total_in": _grid_total(qpf, 0.0393701, forecast_start, hours),
        "snowfall_total_in": _grid_total(snowfall, 39.3701, forecast_start, hours),
    }
