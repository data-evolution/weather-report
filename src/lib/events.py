"""Killington event-calendar data for the Northeast report."""

from __future__ import annotations

from datetime import datetime, timezone
from typing import Any

import requests

EVENTS_URL = "https://killington.com/event-calendar-data.json"
EVENTS_TIMEOUT = 20


def _first(item: dict[str, Any], *keys: str) -> Any:
    for key in keys:
        value = item.get(key)
        if value not in (None, ""):
            return value
    return None


def _event_list(payload: Any) -> list[Any]:
    if isinstance(payload, list):
        return payload
    if isinstance(payload, dict):
        for key in ("events", "items", "results", "data"):
            value = payload.get(key)
            if isinstance(value, list):
                return value
    return []


def _normalize_event(item: Any) -> dict[str, Any] | None:
    if not isinstance(item, dict):
        return None
    title = _first(item, "title", "name", "eventTitle")
    if not title:
        return None
    start = _first(item, "start", "startDate", "start_date", "date")
    event = {
        "title": str(title),
        "start": start,
        "end": _first(item, "end", "endDate", "end_date"),
        "location": _first(item, "location", "loc", "venue", "place"),
        "category": _first(item, "category", "categories", "type"),
        "is_recurring": item.get("is_recurring"),
        "is_multi_day": item.get("is_multi_day"),
        "url": _first(item, "url", "link", "eventUrl"),
        "description": _first(item, "description", "summary", "excerpt"),
    }
    horizon = _event_horizon(start)
    if horizon:
        event["forecast_window"] = horizon
    return {key: value for key, value in event.items() if value not in (None, "")}


def _event_horizon(start: Any, now: datetime | None = None) -> str | None:
    if not start:
        return None
    try:
        event_time = datetime.fromisoformat(str(start).replace("Z", "+00:00"))
    except ValueError:
        return None
    if event_time.tzinfo is None:
        event_time = event_time.replace(tzinfo=timezone.utc)
    reference = now or datetime.now(timezone.utc)
    days = (event_time - reference).total_seconds() / 86400
    if days < 0:
        return "past_or_in_progress"
    if days <= 3:
        return "next_3_days"
    if days <= 7:
        return "days_4_7"
    if days <= 14:
        return "days_8_14"
    if days <= 28:
        return "weeks_3_4"
    return "later"


def killington_events() -> dict[str, Any]:
    """Fetch and normalize upcoming Killington events without failing the report."""
    retrieved_at = datetime.now(timezone.utc).isoformat()
    try:
        response = requests.get(
            EVENTS_URL,
            headers={"Accept": "application/json", "User-Agent": "Northeast weather report"},
            timeout=EVENTS_TIMEOUT,
        )
        response.raise_for_status()
        events = [event for item in _event_list(response.json()) if (event := _normalize_event(item))]
        return {
            "source": "Killington event calendar",
            "source_url": EVENTS_URL,
            "retrieved_at": retrieved_at,
            "status": "available",
            "events": events,
        }
    except (requests.RequestException, ValueError, TypeError) as exc:
        return {
            "source": "Killington event calendar",
            "source_url": EVENTS_URL,
            "retrieved_at": retrieved_at,
            "status": "unavailable",
            "error": str(exc),
            "events": [],
        }
