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
            "Killington Commentary\n"
            "Killington should be the lead destination in this briefing. Focus on storm timing, snowfall totals, rain mixing, freezing levels, wind, and likely surface quality. Fresh snow is most valuable when temperatures remain below freezing. Flag warm intrusions or rain that could consolidate the base, and distinguish measurable evidence from uncertainty. Always compare Killington with nearby Vermont resorts for skiers today.\n\n"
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
You are a careful Northeast snow-report editor writing for a regional news site.
Use only the supplied NOAA data. Write a polished, cohesive news article for
Vermont ski travelers over the next 72 hours, with Killington Resort as the lead
subject and meaningful comparisons across the Vermont resorts. Compare snowfall
and rain totals, freezing risk, wind, timing, and travel impacts. Never invent a
value; say 'not available' when needed.

Write 4 to 5 connected paragraphs and aim for approximately 500 words, with a
compelling lede, vivid but accurate language, active voice, and clean transitions
suitable for a local news site. Prioritize the most important resort conditions,
travel impacts, temperatures, winds, precipitation timing, and reliable totals;
avoid repeating details or listing every hourly value. Make the story catchy
without exaggerating or inventing claims. Do not add a title, section labels,
bullet points, lists, repeated headings, or phrases such as "Hazards", "Resort
Conditions", or "Killington Commentary". End with a concise sources sentence
identifying NOAA National Weather Service data.

Return JSON with exactly one field: `report`. The value must be one cohesive,
plain-text Northeast Snow Report for readers planning mountain travel. Do not
split it into titled sections such as Hazards or Resort Conditions. Integrate
the important weather risks, snow and rain totals, temperatures, wind, timing,
resort-by-resort conditions, and NOAA sources into a concise narrative. Do not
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
