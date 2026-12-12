"""Gemini agent for ski-focused Northeast weather briefings."""

from __future__ import annotations

import json
import os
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
        "report": (
            "A Northeast weather briefing was not generated because Gemini credentials "
            "are not configured. The collected report includes regional city and resort "
            "conditions, coastal observations, and short- and longer-range forecasts.\n\n"
            f"Sources: {report.get('source', 'NOAA National Weather Service')}"
        )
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

    prompt = f"""
You are a careful Northeast weather editor writing for a regional news site. Use
only the supplied NOAA data and keep the entire article focused on the Northeast
United States. Cover the regional outlook, using the city and coastal reports,
the days 1–7 forecast, days 8–16 model forecasts, and any available CPC outlooks.
Discuss Vermont ski resorts as one part of the regional picture, not as the sole
focus. Emphasize meaningful regional differences, storm timing, precipitation
and snowfall, temperatures, wind, hazards, and travel impacts. Never invent a
value; say 'not available' when needed.

Write 2 to 3 concise connected paragraphs with a compelling lede, vivid but
accurate language, active voice, and clean transitions suitable for a local news
site. Prioritize the most important Northeast conditions across the available
forecast horizons; distinguish near-term weather from model and climate
outlooks, avoid repeating details or listing every hourly value, and do not
overstate long-range certainty. Do not add a title, section labels, bullet
points, lists, or claims outside the Northeast. End with a concise sources
sentence identifying the supplied NOAA data sources.

Return JSON with exactly one field: `report`. The value must be one cohesive,
plain-text Northeast weather report. Integrate relevant regional city, resort,
coastal, forecast, and outlook information into a concise narrative. Do not
return arrays, objects, metadata, or any other fields.

Resorts: {json.dumps(RESORTS)}
NOAA report: {json.dumps(report, separators=(',', ':'))}
"""
    response = client.models.generate_content(
        model=os.getenv("GEMINI_MODEL", "gemini-3.8-flash"),
        contents=prompt,
        config=GenerateContentConfig(
            response_mime_type="application/json",
            response_schema={
                "type": "OBJECT",
                "properties": {
                    "report": {"type": "STRING"},
                },
                "required": ["report"],
            },
        ),
    )
    return json.loads(response.text)
