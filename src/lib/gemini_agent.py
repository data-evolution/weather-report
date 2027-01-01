"""Gemini agent for ski-focused Northeast weather briefings."""

from __future__ import annotations

import json
import os
from collections import Counter
from typing import Any


RESORTS = [
    {"name": "Killington Resort", "state": "VT", "latitude": 43.6045, "longitude": -72.8201},
    {"name": "Stowe Mountain Resort", "state": "VT", "latitude": 44.5303, "longitude": -72.7814},
    {"name": "Sugarbush Resort", "state": "VT", "latitude": 44.1350, "longitude": -72.8940},
    {"name": "Jay Peak Resort", "state": "VT", "latitude": 44.9378, "longitude": -72.5049},
    {"name": "Stratton Mountain Resort", "state": "VT", "latitude": 43.1134, "longitude": -72.9082},
    {"name": "Mount Snow", "state": "VT", "latitude": 42.9605, "longitude": -72.9220},
]


def _fallback(report: dict[str, Any]) -> dict[str, Any]:
    """Return a transparent local result when Vertex credentials are unavailable."""
    return {
        "title": "Northeast Snow Report",
        "markdown": (
            "A Northeast weather briefing was not generated because Gemini credentials "
            "are not configured. The collected report includes regional city and resort "
            "conditions and short- and longer-range forecasts.\n\n"
            f"Sources: {report.get('source', 'NOAA National Weather Service')}"
        ),
        "report": (
            "A Northeast weather briefing was not generated because Gemini credentials "
            "are not configured. The collected report includes regional city and resort "
            "conditions and short- and longer-range forecasts.\n\n"
            f"Sources: {report.get('source', 'NOAA National Weather Service')}"
        )
    }


def _compact_periods(periods: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Summarize hourly periods by day before sending them to the language model."""
    by_day: dict[str, list[dict[str, Any]]] = {}
    for period in periods:
        timestamp = period.get("time") or period.get("valid_time")
        day = str(timestamp)[:10] if timestamp else "unknown"
        by_day.setdefault(day, []).append(period)

    compact = []
    for day, entries in by_day.items():
        temperatures = [
            item["temperature_f"]
            for item in entries
            if isinstance(item.get("temperature_f"), (int, float))
        ]
        precipitation = [
            item["precipitation_probability"]
            for item in entries
            if isinstance(item.get("precipitation_probability"), (int, float))
        ]
        conditions = [item.get("short_forecast") for item in entries if item.get("short_forecast")]
        summary: dict[str, Any] = {"date": day}
        if temperatures:
            summary.update(low_f=min(temperatures), high_f=max(temperatures))
        for key in ("temperature_c", "precipitation_mm", "snow_water_equivalent_mm"):
            values = [
                item[key]
                for item in entries
                if isinstance(item.get(key), (int, float))
            ]
            if not values:
                continue
            if key == "temperature_c":
                summary["low_c"] = min(values)
                summary["high_c"] = max(values)
            else:
                summary[f"total_{key}"] = round(sum(values), 2)
        wind = [
            item["wind_speed_m_s"]
            for item in entries
            if isinstance(item.get("wind_speed_m_s"), (int, float))
        ]
        if wind:
            summary["max_wind_m_s"] = max(wind)
        if precipitation:
            summary["max_precipitation_probability"] = max(precipitation)
        if conditions:
            summary["conditions"] = Counter(conditions).most_common(1)[0][0]
        compact.append(summary)
    return compact


def _compact_location(forecast: dict[str, Any]) -> dict[str, Any]:
    """Keep editorially useful location data while dropping repeated hourly detail."""
    compact: dict[str, Any] = {
        key: forecast[key]
        for key in ("city", "name", "status", "snowfall_total_in", "rain_total_in")
        if key in forecast
    }
    if forecast.get("snowmaking_guidance"):
        guidance = forecast["snowmaking_guidance"]
        compact["snowmaking_guidance"] = {
            key: guidance[key]
            for key in ("status", "threshold_wet_bulb_f", "best_window", "windows")
            if key in guidance
        }
    if forecast.get("periods"):
        compact["daily_forecast"] = _compact_periods(forecast["periods"])
    if forecast.get("error"):
        compact["error"] = forecast["error"]
    return compact


def _compact_report(report: dict[str, Any]) -> dict[str, Any]:
    """Create a small editorial payload without changing the stored raw report."""
    forecast = report.get("forecast", {})
    compact_forecast = {}
    for section_name, section in forecast.items():
        if not isinstance(section, dict):
            compact_forecast[section_name] = section
            continue
        compact_section = {
            key: section[key]
            for key in ("label", "forecast_type", "source", "status", "confidence")
            if key in section
        }
        if isinstance(section.get("forecast"), dict):
            compact_section["forecast"] = _compact_location(section["forecast"])
        if section.get("ensemble_uncertainty"):
            ensemble = section["ensemble_uncertainty"]
            compact_section["ensemble_uncertainty"] = {
                **{
                    key: ensemble[key]
                    for key in ("status", "confidence")
                    if key in ensemble
                },
                "periods": ensemble.get("periods", []),
            }
        if section.get("cpc_outlooks"):
            compact_section["cpc_outlooks"] = section["cpc_outlooks"]
        compact_forecast[section_name] = compact_section

    events = report.get("events", {})
    compact_events = {
        key: events[key]
        for key in ("status", "events")
        if key in events
    }
    if isinstance(compact_events.get("events"), list):
        compact_events["events"] = [
            {
                key: event[key]
                for key in ("title", "start", "end", "location", "category", "url", "forecast_window")
                if key in event
            }
            for event in compact_events["events"]
            if isinstance(event, dict)
        ]

    return {
        "region": report.get("region"),
        "location": report.get("location"),
        "source": report.get("source"),
        "forecast": compact_forecast,
        "snowmaking": report.get("snowmaking"),
        "events": compact_events,
        "cities": [_compact_location(city) for city in report.get("cities", [])],
        "vermont_resorts": [
            _compact_location(resort) for resort in report.get("vermont_resorts", [])
        ],
    }


def generate_ski_brief(report: dict[str, Any]) -> dict[str, Any]:
    """Generate a structured resort briefing with Gemini on Vertex AI."""
    project = os.getenv("GOOGLE_CLOUD_PROJECT")
    if not project and not os.getenv("GEMINI_API_KEY"):
        return _fallback(report)

    from google import genai
    from google.genai.types import GenerateContentConfig, HttpOptions

    if project:
        client = genai.Client(
            vertexai=True,
            project=project,
            location=os.getenv("GOOGLE_CLOUD_LOCATION", "global"),
            http_options=HttpOptions(api_version="v1"),
        )
    else:
        client = genai.Client(api_key=os.environ["GEMINI_API_KEY"])

    editorial_report = _compact_report(report)
    prompt = f"""
You are a careful Northeast weather reporter writing a publishable regional news
article. Use
only the supplied weather and event data and keep the entire article focused on the Northeast
United States. Cover the regional outlook, using the city and resort reports,
the days 1–7 forecast, days 8–16 model forecasts, and any available CPC outlooks.
Discuss Vermont ski resorts as one part of the regional picture, not as the sole
focus. Emphasize meaningful regional differences, storm timing, precipitation
and snowfall, temperatures (including wet-bulb temperature when supplied), wind,
hazards, and travel impacts. Never invent a
value; say 'not available' when needed.
When snowmaking guidance is supplied, identify the best forecast snowmaking
window for the representative location or resorts when relevant. Use the
provided best window and wet-bulb threshold; do not calculate or invent a
different window.

When a source is unavailable, use clear reader-facing language such as "GFS and
GEFS guidance for Days 8–16 is not available." Do not mention internal decoding,
member-request, API, stack-trace, or processing errors unless they are directly
important to public safety.

Use plain, familiar language for a general audience. Prefer short, direct words
over jargon or corporate phrasing. For example, write "planning" instead of
"strategic planning." Define technical weather terms briefly when they are
necessary.

If the supplied Killington events section has available events, make them part of
the story and place each event in the forecast section matching its supplied
`forecast_window`: `next_3_days`, `days_4_7`, `days_8_14`, or `weeks_3_4`.
Do not put every event into one separate list. Mention immediate events near the
top when useful, but avoid duplicating them. Include event dates, venues, and
categories when supplied. Include each event's supplied URL as a Markdown link,
preserving the URL exactly. Do not invent or alter event links.
Do not link or display the event-feed URL itself; use only the individual event
URLs.
If it is unavailable or empty, say that Killington event information is not
available rather than inventing events.

Write a 400-to-500-word, readable Markdown report suitable for direct rendering
on a webpage, using exactly three paragraphs: a lede, a paragraph covering the
next seven days, and a paragraph covering next week through weeks three and
four. Use the generated title as the
only article headline. Prioritize regional impacts and omit exhaustive
city-by-city figures; include only the most meaningful representative values.
Group the next three days and days 4-7 in the second paragraph, and group days
8-14 and weeks 3-4 in the third paragraph. Write the
forecast as connected paragraphs without headings such as "Next 3 Days" or
"Days 4–7." Put each event in the matching forecast paragraph, with immediate
events surfaced near the top when useful. Do not use separate event subheadings,
bullet lists, or tables in the forecast sections. Cover
Keep the opening news lede as its own paragraph, then begin the detailed
seven-day forecast in a new paragraph.
the four horizons: Next 3 Days, Days 4–7, Days 8–14, and Weeks 3–4, but write
them as connected prose without forecast-section headings. Distinguish
Use natural reader language for the longer range: say "next week" or "the
following week" instead of repeatedly writing "Days 8 through 14."
near-term weather from model and climate outlooks, avoid repeating hourly
values. Lead with the most newsworthy development, explain what is happening,
where it matters, when it will matter, and how it affects travel, residents,
skiers, or families. Use active voice, concrete transitions, and attribution such
as "NOAA data show" when appropriate. Write like a reporter, not a data dump or
promotional resort advertisement. Do not overstate long-range certainty. Do not
include a Sources section in the article.

The opening lede must give readers a direct planning recommendation for the
next two weeks: say whether they should go, avoid going, or go only during a
specific window, and name the best timing when the supplied data support it.
Base this recommendation on weather, snow, hazards, travel conditions, and
resort conditions in the supplied data. If the two-week signal is too uncertain
for a firm recommendation, say so plainly and give the safest practical choice.
Keep this recommendation in the first paragraph rather than leaving it for the
forecast paragraphs.

Begin the article with the standard `PRINCETON, N.J.` dateline, then continue
with the news lede. Do not include a byline or publication date in the article body.

Fold matching Killington events into the appropriate paragraph. Do not create
forecast-window or event subheadings.

Return JSON with exactly two fields: `title` and `markdown`. The `title` should
a concise, accurate headline for the supplied conditions, ideally ех 8 to 14 words,
Keep the title to 4–8 words despite any other length guidance above. It must
not include a date, clickbait, or unsupported claims. The `markdown` value must
contain only the renderable Markdown report and must not repeat the title as a
heading. Do not return arrays, objects,
metadata, or any other fields.

Resorts: {json.dumps(RESORTS)}
NOAA report: {json.dumps(editorial_report, separators=(',', ':'))}
"""
    try:
        response = client.models.generate_content(
            model=os.getenv("GEMINI_MODEL", "gemini-3.8-flash"),
            contents=prompt,
            config=GenerateContentConfig(
                response_mime_type="application/json",
                response_schema={
                    "type": "OBJECT",
                    "properties": {
                        "title": {"type": "STRING"},
                        "markdown": {"type": "STRING"},
                    },
                    "required": ["title", "markdown"],
                },
            ),
        )
        return json.loads(response.text)
    except Exception:
        # Keep data collection usable when credentials, quota, or the model API
        # is unavailable; the raw weather report is still valuable locally.
        return _fallback(report)
