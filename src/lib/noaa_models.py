"""Regional GFS and GEFS point forecasts from NOAA's NOMADS GRIB filters."""

from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor, as_completed
import math
import threading
from datetime import datetime, timedelta, timezone
from typing import Any
from urllib.parse import urlencode

from lib.noaa import _request

NOMADS_ROOT = "https://nomads.ncep.noaa.gov/cgi-bin"
MODEL_VARIABLES = {
    "var_TMP": "on",
    "lev_2_m_above_ground": "on",
    "var_APCP": "on",
    "lev_surface": "on",
    "var_WEASD": "on",
    "var_UGRD": "on",
    "lev_10_m_above_ground": "on",
    "var_VGRD": "on",
    "var_PRMSL": "on",
    "lev_mean_sea_level": "on",
    "subregion": "",
}
SHORT_NAMES = {
    "temperature_c": {"2t"},
    "precipitation_mm": {"tp", "apcp"},
    "snow_water_equivalent_mm": {"weasd", "sdwe"},
    "u_wind_m_s": {"10u"},
    "v_wind_m_s": {"10v"},
    "pressure_hpa": {"prmsl", "msl"},
}
GFS_FILTER = f"{NOMADS_ROOT}/filter_gfs_0p25.pl"
GEFS_FILTER = f"{NOMADS_ROOT}/filter_gefs_atmos_0p50a.pl"
MAX_MODEL_WORKERS = 4
_ECCODES_LOCK = threading.Lock()


def _validate_location(latitude: float, longitude: float) -> None:
    if not math.isfinite(latitude) or not math.isfinite(longitude):
        raise ValueError("Coordinates must be finite numbers")
    if not -90 <= latitude <= 90 or not -180 <= longitude <= 180:
        raise ValueError("Latitude and longitude are outside valid geographic ranges")


def _model_cycle(now: datetime | None = None) -> datetime:
    """Choose a conservative cycle that should have completed NOAA publication."""
    current = now or datetime.now(timezone.utc)
    if current.tzinfo is None:
        current = current.replace(tzinfo=timezone.utc)
    current = current.astimezone(timezone.utc) - timedelta(hours=7)
    return current.replace(hour=(current.hour // 6) * 6, minute=0, second=0, microsecond=0)


def _cycle_is_fresh(cycle: datetime, now: datetime | None = None) -> bool:
    current = now or datetime.now(timezone.utc)
    if current.tzinfo is None:
        current = current.replace(tzinfo=timezone.utc)
    return current.astimezone(timezone.utc) - cycle <= timedelta(hours=13)


def _subset_url(
    endpoint: str,
    filename: str,
    directory: str,
    latitude: float,
    longitude: float,
    margin: float,
) -> str:
    values = {
        **MODEL_VARIABLES,
        "file": filename,
        "dir": directory,
        "leftlon": f"{max(-180, longitude - margin):.3f}",
        "rightlon": f"{min(180, longitude + margin):.3f}",
        "toplat": f"{min(90, latitude + margin):.3f}",
        "bottomlat": f"{max(-90, latitude - margin):.3f}",
    }
    return f"{endpoint}?{urlencode(values)}"


def _request_grib(url: str) -> bytes:
    response = _request(url, accept="application/octet-stream")
    if not response.content.startswith(b"GRIB"):
        raise ValueError("NOAA NOMADS response was not a GRIB message")
    return response.content


def _nearest_grib_values(payload: bytes, latitude: float, longitude: float) -> dict[str, float]:
    try:
        import eccodes
    except ImportError as exc:
        raise RuntimeError(
            "GRIB decoding requires the eccodes package; install requirements.txt"
        ) from exc

    values: dict[str, float] = {}
    offset = 0
    while offset < len(payload):
        if payload[offset : offset + 4] != b"GRIB" or len(payload) - offset < 16:
            raise ValueError("Malformed GRIB message in NOAA NOMADS response")
        edition = payload[offset + 7]
        if edition == 2:
            message_size = int.from_bytes(payload[offset + 8 : offset + 16], "big")
        elif edition == 1:
            message_size = int.from_bytes(payload[offset + 4 : offset + 7], "big")
        else:
            raise ValueError(f"Unsupported GRIB edition: {edition}")
        if message_size <= 0 or offset + message_size > len(payload):
            raise ValueError("Incomplete GRIB message in NOAA NOMADS response")
        handle = eccodes.codes_new_from_message(payload[offset : offset + message_size])
        try:
            short_name = str(eccodes.codes_get(handle, "shortName")).lower()
            field_name = next(
                (name for name, aliases in SHORT_NAMES.items() if short_name in aliases),
                None,
            )
            if field_name is None:
                continue
            latitudes = eccodes.codes_get_array(handle, "latitudes")
            longitudes = eccodes.codes_get_array(handle, "longitudes")
            field_values = eccodes.codes_get_array(handle, "values")
            if not len(field_values):
                continue
            nearest = min(
                range(len(field_values)),
                key=lambda index: (latitudes[index] - latitude) ** 2
                + ((longitudes[index] - longitude + 180) % 360 - 180) ** 2,
            )
            value = float(field_values[nearest])
            if math.isfinite(value) and abs(value) < 1e20:
                if field_name == "temperature_c" and value > 150:
                    value -= 273.15
                values[field_name] = round(value, 2)
        finally:
            eccodes.codes_release(handle)
            offset += message_size
    if "u_wind_m_s" in values and "v_wind_m_s" in values:
        u_wind, v_wind = values["u_wind_m_s"], values["v_wind_m_s"]
        values["wind_speed_m_s"] = round(math.hypot(u_wind, v_wind), 2)
        values["wind_direction_degrees"] = round(
            (270 - math.degrees(math.atan2(v_wind, u_wind))) % 360, 1
        )
    if "pressure_hpa" in values:
        values["pressure_hpa"] = round(values["pressure_hpa"] / 100, 2)
    return values


def _decode_grib_values(payload: bytes, latitude: float, longitude: float) -> dict[str, float]:
    """Serialize ecCodes access; the Windows build is not thread-safe."""
    with _ECCODES_LOCK:
        return _nearest_grib_values(payload, latitude, longitude)


def _empty_result(
    name: str, latitude: float, longitude: float, source: str, source_url: str, error: str
) -> dict[str, Any]:
    return {
        "name": name,
        "latitude": latitude,
        "longitude": longitude,
        "forecast_type": "deterministic" if source == "GFS" else "ensemble",
        "source": f"NOAA {source}",
        "source_url": source_url,
        "model_initialization_time": None,
        "retrieved_at": datetime.now(timezone.utc).isoformat(),
        "last_update": None,
        "confidence": None,
        "status": "unavailable",
        "error": error,
        "periods": [],
    }


def gfs_forecast(
    name: str,
    latitude: float,
    longitude: float,
    *,
    now: datetime | None = None,
    leads: range = range(168, 385, 6),
) -> dict[str, Any]:
    """Fetch the days 8–16 six-hourly regional GFS subsets for one point."""
    _validate_location(latitude, longitude)
    cycle = _model_cycle(now)
    if not _cycle_is_fresh(cycle, now):
        return _empty_result(
            name, latitude, longitude, "GFS", GFS_FILTER, "Latest available model cycle is stale."
        )
    directory = f"/gfs.{cycle:%Y%m%d}/{cycle:%H}/atmos"
    def fetch_lead(lead: int) -> dict[str, Any]:
        filename = f"gfs.t{cycle:%H}z.pgrb2.0p25.f{lead:03d}"
        url = _subset_url(
            GFS_FILTER, filename, directory, latitude, longitude, margin=0.5
        )
        fields = _decode_grib_values(_request_grib(url), latitude, longitude)
        if not fields:
            raise ValueError("GRIB subset contained no requested weather fields")
        return {
            "valid_time": (cycle + timedelta(hours=lead)).isoformat(),
            "lead_hours": lead,
            "status": "available",
            **fields,
        }

    periods_by_lead = {}
    leads = list(leads)
    try:
        with ThreadPoolExecutor(max_workers=MAX_MODEL_WORKERS) as executor:
            futures = {executor.submit(fetch_lead, lead): lead for lead in leads}
            for future in as_completed(futures):
                lead = futures[future]
                try:
                    periods_by_lead[lead] = future.result()
                except Exception as exc:
                    periods_by_lead[lead] = {
                        "valid_time": (cycle + timedelta(hours=lead)).isoformat(),
                        "lead_hours": lead,
                        "status": "unavailable",
                        "error": str(exc),
                    }
    except Exception as exc:
        return _empty_result(name, latitude, longitude, "GFS", GFS_FILTER, str(exc))

    periods = [periods_by_lead[lead] for lead in sorted(periods_by_lead)]
    available_periods = sum(period["status"] == "available" for period in periods)
    status = (
        "available"
        if periods and available_periods == len(periods)
        else "partial"
        if available_periods
        else "unavailable"
    )

    return {
        "name": name,
        "latitude": latitude,
        "longitude": longitude,
        "forecast_type": "deterministic",
        "source": "NOAA Global Forecast System (GFS)",
        "source_url": "https://nomads.ncep.noaa.gov/",
        "model_initialization_time": cycle.isoformat(),
        "retrieved_at": datetime.now(timezone.utc).isoformat(),
        "last_update": datetime.now(timezone.utc).isoformat(),
        "confidence": None,
        "status": status,
        **(
            {"error": "One or more GFS forecast leads were unavailable."}
            if status != "available"
            else {}
        ),
        "periods": periods,
    }


def _member_name(member: int) -> str:
    return "gec00" if member == 0 else f"gep{member:02d}"


def gefs_forecast(
    name: str,
    latitude: float,
    longitude: float,
    *,
    now: datetime | None = None,
    leads: tuple[int, ...] = (192, 288, 384),
    members: range = range(31),
    minimum_members: int = 16,
) -> dict[str, Any]:
    """Retrieve regional GEFS members at selected lead times and summarize spread."""
    _validate_location(latitude, longitude)
    cycle = _model_cycle(now)
    if not _cycle_is_fresh(cycle, now):
        return _empty_result(
            name, latitude, longitude, "GEFS", GEFS_FILTER, "Latest available model cycle is stale."
        )
    directory = f"/gefs.{cycle:%Y%m%d}/{cycle:%H}/atmos/pgrb2ap5"
    samples: dict[int, list[dict[str, float]]] = {lead: [] for lead in leads}
    member_ids = list(members)
    if not member_ids or minimum_members < 1:
        return _empty_result(
            name, latitude, longitude, "GEFS", GEFS_FILTER, "GEFS requires at least one member."
        )
    required_members = min(minimum_members, len(member_ids))
    failed_member_requests = 0
    try:
        for lead in leads:
            def fetch_member(member: int) -> dict[str, float]:
                filename = (
                    f"{_member_name(member)}.t{cycle:%H}z.pgrb2a.0p50.f{lead:03d}"
                )
                url = _subset_url(
                    GEFS_FILTER, filename, directory, latitude, longitude, margin=1.0
                )
                fields = _decode_grib_values(_request_grib(url), latitude, longitude)
                if not fields:
                    raise ValueError("GRIB subset contained no requested weather fields")
                return fields

            with ThreadPoolExecutor(max_workers=MAX_MODEL_WORKERS) as executor:
                futures = {}
                for member in member_ids:
                    futures[executor.submit(fetch_member, member)] = member
                for future in as_completed(futures):
                    try:
                        samples[lead].append(future.result())
                    except Exception:
                        failed_member_requests += 1
    except Exception as exc:
        return _empty_result(name, latitude, longitude, "GEFS", GEFS_FILTER, str(exc))

    def summary(values: list[float]) -> dict[str, float | None]:
        if not values:
            return {"mean": None, "p10": None, "p90": None}
        ordered = sorted(values)
        return {
            "mean": round(sum(ordered) / len(ordered), 2),
            "p10": round(ordered[round((len(ordered) - 1) * 0.1)], 2),
            "p90": round(ordered[round((len(ordered) - 1) * 0.9)], 2),
        }

    periods = []
    for lead, member_fields in samples.items():
        metrics = set().union(*(fields.keys() for fields in member_fields)) if member_fields else set()
        metrics.discard("wind_direction_degrees")
        has_values = bool(metrics)
        lead_status = (
            "available"
            if has_values and len(member_fields) == len(member_ids)
            else "partial"
            if has_values and len(member_fields) >= required_members
            else "unavailable"
        )
        periods.append(
            {
                "valid_time": (cycle + timedelta(hours=lead)).isoformat(),
                "lead_hours": lead,
                "member_count": len(member_fields),
                "requested_member_count": len(member_ids),
                "status": lead_status,
                "uncertainty": {
                    metric: (
                        summary([fields[metric] for fields in member_fields if metric in fields])
                        if sum(metric in fields for fields in member_fields) >= required_members
                        else None
                    )
                    for metric in sorted(metrics)
                } if lead_status != "unavailable" else None,
            }
        )
    available_periods = sum(period["status"] != "unavailable" for period in periods)
    status = (
        "available"
        if periods and all(period["status"] == "available" for period in periods)
        else "partial"
        if available_periods
        else "unavailable"
    )
    return {
        "name": name,
        "latitude": latitude,
        "longitude": longitude,
        "forecast_type": "ensemble",
        "source": "NOAA Global Ensemble Forecast System (GEFS)",
        "source_url": "https://nomads.ncep.noaa.gov/",
        "model_initialization_time": cycle.isoformat(),
        "retrieved_at": datetime.now(timezone.utc).isoformat(),
        "last_update": datetime.now(timezone.utc).isoformat(),
        "confidence": "Ensemble spread is summarized by member mean and 10th–90th percentiles.",
        "status": status,
        "failed_member_requests": failed_member_requests,
        **(
            {"error": "Insufficient ensemble members for one or more requested lead times."}
            if status == "unavailable"
            else {}
        ),
        "periods": periods,
    }
