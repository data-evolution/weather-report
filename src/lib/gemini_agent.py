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
NOAA report: {json.dumps(report, separators=(',', ':'))}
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
