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
            "Northeast weather report\n\n"
            "Hazards: not available\n\n"
            "Resort conditions: not available\n\n"
            f"Sources: {report.get('source_url', 'https://api.weather.gov')}"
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
You are a careful Northeast ski-weather editor. Use only the supplied NOAA data.
Write a concise, newsroom-style briefing for Vermont ski travelers, with special
attention to Killington Resort. Compare snowfall and rain totals, freezing risk,
wind, and timing. Never invent a value; say 'not available' when needed.

Return JSON with exactly one field: `report`. The value must be one concise,
plain-text final weather report with these titled sections: Hazards, Resort
Conditions, and Sources. Include all relevant resort conditions in the prose.
Do not return arrays, objects, metadata, or any other fields.

Resorts: {json.dumps(RESORTS)}
NOAA report: {json.dumps(report, separators=(',', ':'))}
"""
    response = client.models.generate_content(
        model=os.getenv("GEMINI_MODEL", "gemini-2.5-flash"),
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
