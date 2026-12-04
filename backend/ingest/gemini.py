"""Gemini structured outputs for live-set tracklist parsing."""

from __future__ import annotations

import json
import os
import re
from typing import Any

# gemini-2.0-flash / gemini-2.0-flash-lite are shut down; use current Flash family.
DEFAULT_GEMINI_MODEL = "gemini-3.8-flash"
DEFAULT_GEMINI_LITE_MODEL = "gemini-3.5-flash-lite"


def resolve_gemini_model(default: str = DEFAULT_GEMINI_MODEL) -> str:
    """Model id from GEMINI_MODEL env, else *default* (Flash or Flash-Lite)."""
    return (os.getenv("GEMINI_MODEL") or "").strip() or default


LIVE_SET_SCHEMA: dict[str, Any] = {
    "type": "object",
    "properties": {
        "performing_djs": {
            "type": "array",
            "items": {"type": "string"},
            "description": "DJ / artist names performing in the set",
        },
        "event_name": {
            "type": "string",
            "description": "Festival, club, or event name if known",
        },
        "tracks": {
            "type": "array",
            "items": {
                "type": "object",
                "properties": {
                    "start_seconds": {"type": "integer"},
                    "artist": {"type": "string"},
                    "title": {"type": "string"},
                    "remix_artist": {
                        "type": ["string", "null"],
                        "description": "Remixer if present, else null",
                    },
                },
                "required": ["start_seconds", "artist", "title", "remix_artist"],
            },
        },
    },
    "required": ["performing_djs", "event_name", "tracks"],
}


def _heuristic_parse(
    *,
    title: str,
    description: str,
    timestamp_text: str,
) -> dict[str, Any]:
    """Offline / fallback parser when Gemini is unavailable."""
    performing_djs: list[str] = []
    event_name = ""

    # Common patterns: "ARTIST @ EVENT" or "ARTIST - EVENT Live Set"
    at_match = re.search(r"(.+?)\s+@\s+(.+)", title)
    if at_match:
        left = at_match.group(1).strip()
        event_name = at_match.group(2).strip()
        for part in re.split(r"\s+(?:b2b|B2B|&|,)\s+", left):
            if part.strip():
                performing_djs.append(part.strip())
    else:
        dash = re.split(r"\s+[-–—]\s+", title, maxsplit=1)
        if dash:
            performing_djs.append(re.sub(r"\s+(Live Set|DJ Set|Mix).*$", "", dash[0], flags=re.I).strip())
            if len(dash) > 1:
                event_name = re.sub(
                    r"\s*(Live Set|DJ Set|Full Set|Mix).*$",
                    "",
                    dash[1],
                    flags=re.I,
                ).strip()

    tracks: list[dict[str, Any]] = []
    line_re = re.compile(
        r"^(?:\[)?(?P<h>\d{1,2}):(?P<m>\d{2})(?::(?P<s>\d{2}))?(?:\])?\s+"
        r"(?P<body>.+)$"
    )
    for raw_line in (timestamp_text or description or "").splitlines():
        line = raw_line.strip()
        m = line_re.match(line)
        if not m:
            continue
        h, mi, s = int(m.group("h")), int(m.group("m")), int(m.group("s") or 0)
        if m.group("s") is None:
            start = h * 60 + mi
        else:
            start = h * 3600 + mi * 60 + s
        body = m.group("body").strip()
        remix_artist = None
        remix_m = re.search(r"\(([^)]*remix[^)]*)\)", body, re.I)
        if remix_m:
            remix_artist = remix_m.group(1).replace("Remix", "").replace("remix", "").strip(" -")
            body = (body[: remix_m.start()] + body[remix_m.end() :]).strip(" -–—")

        if " - " in body:
            artist, track_title = body.split(" - ", 1)
        elif " – " in body:
            artist, track_title = body.split(" – ", 1)
        else:
            artist, track_title = (performing_djs[0] if performing_djs else "Unknown"), body

        tracks.append(
            {
                "start_seconds": start,
                "artist": artist.strip(),
                "title": track_title.strip(),
                "remix_artist": remix_artist or None,
            }
        )

    return {
        "performing_djs": performing_djs or ["Unknown"],
        "event_name": event_name or title,
        "tracks": tracks,
    }


def parse_live_set(
    *,
    title: str,
    description: str,
    timestamp_text: str,
    api_key: str | None = None,
) -> dict[str, Any]:
    key = api_key or os.getenv("GEMINI_API_KEY")
    if not key:
        return _heuristic_parse(
            title=title, description=description, timestamp_text=timestamp_text
        )

    try:
        from google import genai
        from google.genai import types

        client = genai.Client(api_key=key)
        prompt = (
            "Extract performing DJs, event name, and tracklist from this YouTube live set.\n"
            "Convert timestamps to start_seconds integers.\n"
            f"TITLE: {title}\n\nDESCRIPTION:\n{description[:6000]}\n\n"
            f"TIMESTAMP SOURCE:\n{(timestamp_text or '')[:6000]}"
        )
        response = client.models.generate_content(
            model=resolve_gemini_model(DEFAULT_GEMINI_MODEL),
            contents=prompt,
            config=types.GenerateContentConfig(
                response_mime_type="application/json",
                response_schema=LIVE_SET_SCHEMA,
            ),
        )
        text = response.text or "{}"
        data = json.loads(text)
        # Normalize
        data.setdefault("performing_djs", [])
        data.setdefault("event_name", title)
        data.setdefault("tracks", [])
        return data
    except Exception:
        return _heuristic_parse(
            title=title, description=description, timestamp_text=timestamp_text
        )
