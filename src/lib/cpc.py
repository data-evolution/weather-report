"""Location-specific probabilities from NOAA CPC outlook GIS products."""

from __future__ import annotations

import html
import json
import re
import xml.etree.ElementTree as ET
from datetime import datetime, timedelta, timezone
from typing import Any
from urllib.parse import urlencode

import requests

from lib.noaa import _request

ARCGIS_ROOT = "https://mapservices.weather.noaa.gov/vector/rest/services/outlooks"
CPC_GIS_ROOT = "https://ftp.cpc.ncep.noaa.gov/GIS/us_tempprcpfcst"
CPC_PRODUCTS = {
    "6-10_day": {
        "label": "6–10-day outlook",
        "services": {"temperature": ("cpc_6_10_day_outlk", 0), "precipitation": ("cpc_6_10_day_outlk", 1)},
    },
    "8-14_day": {
        "label": "8–14-day outlook",
        "services": {"temperature": ("cpc_8_14_day_outlk", 0), "precipitation": ("cpc_8_14_day_outlk", 1)},
    },
    "week_3_4": {
        "label": "Week 3–4 outlook",
        "kml": {"temperature": "wk34temp_latest.kml", "precipitation": "wk34prcp_latest.kml"},
    },
    "monthly": {
        "label": "Monthly outlook",
        "services": {"temperature": ("cpc_mthly_temp_outlk", 0), "precipitation": ("cpc_mthly_precip_outlk", 0)},
    },
    "seasonal": {
        "label": "Seasonal outlook (up to 13 months)",
        "services": {"temperature": ("cpc_sea_temp_outlk", None), "precipitation": ("cpc_sea_precip_outlk", None)},
    },
}
CATEGORY_KEYS = {
    "above": "above_normal",
    "a": "above_normal",
    "below": "below_normal",
    "b": "below_normal",
    "normal": "near_normal",
    "near": "near_normal",
    "n": "near_normal",
}


def _probabilities(category: str | None, probability: float | None) -> dict[str, float | None]:
    result: dict[str, float | None] = {
        "above_normal": None,
        "near_normal": None,
        "below_normal": None,
    }
    if category and category.lower().startswith(("ec", "equal")):
        return {key: 33.3 for key in result}
    key = CATEGORY_KEYS.get((category or "").strip().lower())
    if key and probability is not None:
        result[key] = round(probability, 1)
    return result


def _normalize_record(
    category: str | None,
    probability: Any,
    *,
    source: str,
    period: str,
    variable: str,
    issued: Any = None,
    valid_start: Any = None,
    valid_end: Any = None,
    valid_season: Any = None,
) -> dict[str, Any]:
    try:
        probability_value = float(str(probability).strip().rstrip("%")) if probability is not None else None
    except (TypeError, ValueError):
        probability_value = None
    if probability_value is not None and not 0 <= probability_value <= 100:
        probability_value = None
    favored_category = category or "not reported"
    category_value = str(favored_category).strip().lower()
    if category_value.startswith(("ec", "equal")):
        favored_category = "Equal Chances"
    elif category_value in {"normal", "near", "n"}:
        favored_category = "Near Normal"
    elif category_value == "a":
        favored_category = "Above"
    elif category_value == "b":
        favored_category = "Below"
    else:
        favored_category = str(favored_category).title()
    issued_value = _date_value(issued)
    return {
        "period": period,
        "variable": variable,
        "forecast_type": "probabilistic_climate_outlook",
        "source": "NOAA Climate Prediction Center",
        "source_url": source,
        "issued_at": issued_value,
        "valid_start": _date_value(valid_start),
        "valid_end": _date_value(valid_end),
        "valid_season": valid_season,
        "favored_category": favored_category,
        "favored_category_probability_percent": probability_value,
        "probabilities": _probabilities(category, probability_value),
        "confidence": (
            f"{probability_value:g}% probability for the favored category"
            if probability_value is not None
            else "Equal tercile chances"
            if favored_category == "Equal Chances"
            else None
        ),
        "last_update": None,
        "retrieved_at": datetime.now(timezone.utc).isoformat(),
        "status": _freshness_status(period, issued_value),
    }


def _date_value(value: Any) -> str | None:
    if value is None or value == "":
        return None
    if isinstance(value, (int, float)):
        return datetime.fromtimestamp(value / 1000, timezone.utc).date().isoformat()
    value = str(value)
    try:
        return datetime.strptime(value, "%m/%d/%Y").date().isoformat()
    except ValueError:
        pass
    return value


def _freshness_status(period: str, issued_at: str | None) -> str:
    if not issued_at:
        return "freshness_unknown"
    try:
        issued = datetime.fromisoformat(issued_at.replace("Z", "+00:00"))
    except ValueError:
        return "freshness_unknown"
    if issued.tzinfo is None:
        issued = issued.replace(tzinfo=timezone.utc)
    label = period.lower()
    max_age = (
        4
        if "6–10" in label or "8–14" in label
        else 14
        if "week 3" in label
        else 45
    )
    age = datetime.now(timezone.utc) - issued
    return "stale" if age > timedelta(days=max_age) else "available"


def _point_in_ring(longitude: float, latitude: float, ring: list[tuple[float, float]]) -> bool:
    inside = False
    for (x1, y1), (x2, y2) in zip(ring, ring[1:] + ring[:1]):
        if (y1 > latitude) != (y2 > latitude) and longitude < (
            (x2 - x1) * (latitude - y1) / (y2 - y1) + x1
        ):
            inside = not inside
    return inside


def _xml_local_name(tag: str) -> str:
    return tag.rsplit("}", 1)[-1]


def _coordinates(text: str | None) -> list[tuple[float, float]]:
    if not text:
        return []
    result = []
    for point in text.split():
        try:
            longitude, latitude, *_ = (float(value) for value in point.split(","))
        except (ValueError, TypeError):
            continue
        result.append((longitude, latitude))
    return result


def _description_value(description: str, field: str) -> str | None:
    text = html.unescape(description)
    match = re.search(
        rf"<td[^>]*>\s*{re.escape(field)}\s*</td>\s*<td[^>]*>\s*(.*?)\s*</td>",
        text,
        flags=re.I | re.S,
    )
    if match:
        return re.sub(r"<[^>]+>", "", match.group(1)).strip()
    match = re.search(rf"{re.escape(field)}\s*:\s*([^\r\n<]+)", text, flags=re.I)
    return match.group(1).strip() if match else None


def _kml_record(
    document: str,
    longitude: float,
    latitude: float,
    period: str,
    variable: str,
    source: str,
) -> dict[str, Any] | None:
    root = ET.fromstring(document)
    candidates = []
    for placemark in root.iter():
        if _xml_local_name(placemark.tag) != "Placemark":
            continue
        description = next(
            (node.text or "" for node in placemark if _xml_local_name(node.tag) == "description"),
            "",
        )
        category = _description_value(description, "Category")
        probability = _description_value(description, "Probability")
        if not category:
            continue
        for polygon in placemark.iter():
            if _xml_local_name(polygon.tag) != "Polygon":
                continue
            rings = [
                _coordinates(node.text)
                for node in polygon.iter()
                if _xml_local_name(node.tag) == "coordinates"
            ]
            if rings and len(rings[0]) >= 3 and _point_in_ring(longitude, latitude, rings[0]):
                if not any(_point_in_ring(longitude, latitude, ring) for ring in rings[1:]):
                    candidates.append((float(probability or 0), category, probability, description))
    if not candidates:
        return None
    _, category, probability, description = max(candidates, key=lambda match: match[0])
    return _normalize_record(
        category,
        probability,
        source=source,
        period=period,
        variable=variable,
        issued=_description_value(description, "Fcst Date"),
        valid_start=_description_value(description, "Start Date"),
        valid_end=_description_value(description, "End Date"),
    )


def _arcgis_outlook(
    product_id: str,
    variable: str,
    service: str,
    layer: int,
    latitude: float,
    longitude: float,
    location_supported: bool | None,
) -> dict[str, Any]:
    product = CPC_PRODUCTS[product_id]
    source = f"{ARCGIS_ROOT}/{service}/MapServer/{layer}"
    geometry = json.dumps(
        {"x": longitude, "y": latitude, "spatialReference": {"wkid": 4326}},
        separators=(",", ":"),
    )
    query = urlencode(
        {
            "geometry": geometry,
            "geometryType": "esriGeometryPoint",
            "inSR": "4326",
            "spatialRel": "esriSpatialRelIntersects",
            "outFields": "*",
            "returnGeometry": "false",
            "f": "json",
        }
    )
    try:
        response = _request(f"{source}/query?{query}", accept="application/json")
        data = response.json()
        if data.get("error"):
            raise ValueError(data["error"].get("message", "CPC ArcGIS query failed"))
        features = data.get("features", [])
        if not features:
            if location_supported is not True:
                return _no_data(
                    product_id,
                    variable,
                    source,
                    "No CPC probability polygon was returned and NWS coverage was not confirmed.",
                )
            record = _normalize_record(
                "EC",
                None,
                source=source,
                period=product["label"],
                variable=variable,
            )
        else:
            attributes = max(
                (feature.get("attributes", {}) for feature in features),
                key=lambda fields: float(fields.get("prob") or 0),
            )
            record = _normalize_record(
                attributes.get("cat"),
                attributes.get("prob"),
                source=source,
                period=product["label"],
                variable=variable,
                issued=attributes.get("fcst_date"),
                valid_start=attributes.get("start_date"),
                valid_end=attributes.get("end_date"),
                valid_season=attributes.get("valid_seas"),
            )
            record["last_update"] = _date_value(attributes.get("idp_filedate"))
        record["last_update"] = record["last_update"] or response.headers.get("Last-Modified")
        return record
    except (requests.RequestException, ValueError, KeyError, TypeError) as exc:
        return _unavailable(product_id, variable, source, str(exc))


def _week34_outlook(
    product_id: str,
    variable: str,
    filename: str,
    latitude: float,
    longitude: float,
    location_supported: bool | None,
) -> dict[str, Any]:
    source = f"{CPC_GIS_ROOT}/{filename}"
    try:
        response = _request(source, accept="application/vnd.google-earth.kml+xml")
        record = _kml_record(
            response.text,
            longitude,
            latitude,
            CPC_PRODUCTS[product_id]["label"],
            variable,
            source,
        )
        if record:
            record["last_update"] = response.headers.get("Last-Modified")
            return record
        if location_supported is not True:
            return _no_data(
                product_id,
                variable,
                source,
                "No CPC probability polygon was returned and NWS coverage was not confirmed.",
            )
        return _normalize_record(
            "EC",
            None,
            source=source,
            period=CPC_PRODUCTS[product_id]["label"],
            variable=variable,
        )
    except (requests.RequestException, ValueError, ET.ParseError) as exc:
        return _unavailable(product_id, variable, source, str(exc))


def _unavailable(product_id: str, variable: str, source: str, error: str) -> dict[str, Any]:
    return {
        "period": CPC_PRODUCTS[product_id]["label"],
        "variable": variable,
        "forecast_type": "probabilistic_climate_outlook",
        "source": "NOAA Climate Prediction Center",
        "source_url": source,
        "issued_at": None,
        "valid_start": None,
        "valid_end": None,
        "valid_season": None,
        "favored_category": None,
        "favored_category_probability_percent": None,
        "probabilities": {
            "above_normal": None,
            "near_normal": None,
            "below_normal": None,
        },
        "confidence": None,
        "last_update": None,
        "retrieved_at": datetime.now(timezone.utc).isoformat(),
        "status": "unavailable",
        "error": error,
    }


def _no_data(product_id: str, variable: str, source: str, error: str) -> dict[str, Any]:
    result = _unavailable(product_id, variable, source, error)
    result["status"] = "no_data"
    return result


def cpc_outlook(
    product_id: str,
    latitude: float,
    longitude: float,
    *,
    location_supported: bool | None = None,
) -> dict[str, Any]:
    """Fetch location-specific CPC category probabilities for a forecast period."""
    if product_id not in CPC_PRODUCTS:
        raise ValueError(f"Unknown CPC outlook: {product_id}")
    if not -90 <= latitude <= 90 or not -180 <= longitude <= 180:
        raise ValueError("Latitude and longitude are outside valid geographic ranges")
    product = CPC_PRODUCTS[product_id]
    if product_id == "seasonal":
        outlooks = []
        for variable, (service, _) in product["services"].items():
            for lead in range(13):
                outlook = _arcgis_outlook(
                    product_id,
                    variable,
                    service,
                    lead,
                    latitude,
                    longitude,
                    location_supported,
                )
                outlook["lead_months"] = lead + 1
                outlooks.append(outlook)
        return {"label": product["label"], "outlooks": outlooks}
    if "kml" in product:
        forecasts = [
            _week34_outlook(
                product_id, variable, filename, latitude, longitude, location_supported
            )
            for variable, filename in product["kml"].items()
        ]
    else:
        forecasts = [
            _arcgis_outlook(
                product_id, variable, service, layer, latitude, longitude, location_supported
            )
            for variable, (service, layer) in product["services"].items()
        ]
    return {"label": product["label"], "outlooks": forecasts}


def cpc_outlooks(
    latitude: float,
    longitude: float,
    *,
    location_supported: bool | None = None,
) -> list[dict[str, Any]]:
    """Retrieve all CPC outlook horizons, isolating errors by product and variable."""
    return [
        {
            "period": product_id,
            **cpc_outlook(
                product_id,
                latitude,
                longitude,
                location_supported=location_supported,
            ),
        }
        for product_id in CPC_PRODUCTS
    ]
