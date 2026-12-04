"""Artist genre tags: MusicBrainz primary, Gemini allowlist fallback."""

from __future__ import annotations

import json
import os
import threading
import time
from typing import Any, Iterable

import httpx

# Map messy folksonomy / catalog tags → clean EDM / music subgenres
GENRE_ALIASES: dict[str, str] = {
    "edm": "EDM",
    "electronic": "Electronic",
    "electronica": "Electronic",
    "dance": "Dance",
    "house": "House",
    "tech house": "Tech House",
    "tech-house": "Tech House",
    "deep house": "Deep House",
    "progressive house": "Progressive House",
    "future house": "Future House",
    "electro house": "Electro House",
    "bass house": "Bass House",
    "afro house": "Afro House",
    "techno": "Techno",
    "melodic techno": "Melodic Techno",
    "hard techno": "Hard Techno",
    "trance": "Trance",
    "psytrance": "Psytrance",
    "psy-trance": "Psytrance",
    "uplifting trance": "Trance",
    "dubstep": "Dubstep",
    "riddim": "Riddim",
    "drum and bass": "Drum & Bass",
    "drum & bass": "Drum & Bass",
    "dnb": "Drum & Bass",
    "dnB": "Drum & Bass",
    "jungle": "Jungle",
    "garage": "UK Garage",
    "uk garage": "UK Garage",
    "ukg": "UK Garage",
    "bass": "Bass",
    "bass music": "Bass",
    "future bass": "Future Bass",
    "trap": "Trap",
    "hybrid trap": "Hybrid Trap",
    "hardstyle": "Hardstyle",
    "hardcore": "Hardcore",
    "gabber": "Gabber",
    "drumstep": "Drumstep",
    "breaks": "Breaks",
    "breakbeat": "Breakbeat",
    "ambient": "Ambient",
    "downtempo": "Downtempo",
    "synthwave": "Synthwave",
    "melodic bass": "Melodic Bass",
    "colour bass": "Colour Bass",
    "wave": "Wave",
    "phonk": "Phonk",
    "hyperpop": "Hyperpop",
    "pop": "Pop",
    "indie": "Indie",
    "hip-hop": "Hip-Hop",
    "hip hop": "Hip-Hop",
    "rap": "Hip-Hop",
    "rnb": "R&B",
    "r&b": "R&B",
}

SKIP_TAGS = {
    "seen live",
    "favorites",
    "favourite",
    "beautiful",
    "awesome",
    "love",
    "under 2000 listeners",
    "check out",
}

CANONICAL_GENRES: list[str] = sorted(set(GENRE_ALIASES.values()))

MB_BASE = "https://musicbrainz.org/ws/2"
MB_MIN_INTERVAL_S = 1.05  # MusicBrainz asks for ~1 req/s
MB_USER_AGENT_DEFAULT = (
    "edm-youtube-wrapped/0.1 "
    "(https://github.com/mcao/edm-youtube-wrapped; local personal use)"
)

# Treat MusicBrainz results as weak when fewer than this many canonical tags remain.
MB_MIN_USEFUL_TAGS = 2

_mb_lock = threading.Lock()
_last_mb_request_at = 0.0


def normalize_tag(tag: str) -> str | None:
    cleaned = (tag or "").strip().lower()
    if not cleaned or cleaned in SKIP_TAGS:
        return None
    if cleaned in GENRE_ALIASES:
        return GENRE_ALIASES[cleaned]
    # Soft match: contain known keys
    for key, value in GENRE_ALIASES.items():
        if key in cleaned:
            return value
    # Title-case unknown but plausible genre-like short tags
    if len(cleaned) <= 24 and cleaned.replace(" ", "").isalpha():
        return cleaned.title()
    return None


def normalize_tags(tags: Iterable[tuple[str, float]]) -> list[tuple[str, float]]:
    merged: dict[str, float] = {}
    for tag, weight in tags:
        norm = normalize_tag(tag)
        if not norm:
            continue
        merged[norm] = merged.get(norm, 0.0) + float(weight)
    return sorted(merged.items(), key=lambda x: x[1], reverse=True)


def _mb_user_agent() -> str:
    return (os.getenv("MUSICBRAINZ_USER_AGENT") or MB_USER_AGENT_DEFAULT).strip()


def _mb_throttle() -> None:
    """Ensure ~1 MusicBrainz request per second from this process."""
    global _last_mb_request_at
    with _mb_lock:
        now = time.monotonic()
        wait = MB_MIN_INTERVAL_S - (now - _last_mb_request_at)
        if wait > 0:
            time.sleep(wait)
        _last_mb_request_at = time.monotonic()


def _mb_get(
    http: httpx.Client,
    path: str,
    *,
    params: dict[str, Any],
) -> dict[str, Any] | None:
    headers = {
        "User-Agent": _mb_user_agent(),
        "Accept": "application/json",
    }
    for attempt in range(3):
        _mb_throttle()
        try:
            resp = http.get(f"{MB_BASE}{path}", params=params, headers=headers)
            if resp.status_code == 503:
                time.sleep(1.5 * (attempt + 1))
                continue
            resp.raise_for_status()
            data = resp.json()
            return data if isinstance(data, dict) else None
        except Exception:
            if attempt >= 2:
                return None
            time.sleep(1.0 * (attempt + 1))
    return None


def _pick_artist_mbid(artist: str, payload: dict[str, Any]) -> str | None:
    artists = payload.get("artists") or []
    if not artists:
        return None
    needle = artist.strip().lower()
    exact = [
        a
        for a in artists
        if isinstance(a, dict) and (a.get("name") or "").strip().lower() == needle
    ]
    pool = exact or [a for a in artists if isinstance(a, dict)]
    if not pool:
        return None
    best = max(pool, key=lambda a: float(a.get("score") or 0))
    mbid = best.get("id")
    return str(mbid) if mbid else None


def fetch_musicbrainz_artist_tags(
    artist: str,
    *,
    client: httpx.Client | None = None,
) -> list[tuple[str, float]]:
    """Lookup MusicBrainz genres+tags for an artist name; normalize to canonical labels."""
    if not artist or not artist.strip():
        return []

    owns = client is None
    http = client or httpx.Client(timeout=20.0)
    try:
        search = _mb_get(
            http,
            "/artist",
            params={
                "query": f'artist:"{artist.strip()}"',
                "fmt": "json",
                "limit": 5,
            },
        )
        if not search or not (search.get("artists") or []):
            # Broader search without Lucene field quoting
            search = _mb_get(
                http,
                "/artist",
                params={"query": artist.strip(), "fmt": "json", "limit": 5},
            )
        if not search:
            return []

        mbid = _pick_artist_mbid(artist, search)
        if not mbid:
            return []

        detail = _mb_get(
            http,
            f"/artist/{mbid}",
            params={"inc": "genres+tags", "fmt": "json"},
        )
        if not detail:
            return []

        pairs: list[tuple[str, float]] = []
        for bucket in ("genres", "tags"):
            for item in detail.get(bucket) or []:
                if not isinstance(item, dict):
                    continue
                name = item.get("name") or ""
                count = float(item.get("count") or 0)
                # Prefer positive counts; treat missing/zero as a weak vote
                pairs.append((name, count if count > 0 else 1.0))
        return normalize_tags(pairs)
    except Exception:
        return []
    finally:
        if owns:
            http.close()


def _genre_response_schema() -> dict[str, Any]:
    allowlist = [*CANONICAL_GENRES, "Unknown"]
    return {
        "type": "object",
        "properties": {
            "tags": {
                "type": "array",
                "maxItems": 5,
                "items": {
                    "type": "object",
                    "properties": {
                        "tag": {"type": "string", "enum": allowlist},
                        "weight": {
                            "type": "number",
                            "description": "Relative confidence / prominence, higher is better",
                        },
                    },
                    "required": ["tag", "weight"],
                },
            }
        },
        "required": ["tags"],
    }


def fetch_gemini_artist_tags(
    artist: str,
    api_key: str | None = None,
    *,
    hints: dict[str, Any] | None = None,
) -> list[tuple[str, float]]:
    """Classify an artist into allowlisted genres via Gemini structured output."""
    key = api_key or os.getenv("GEMINI_API_KEY")
    if not key or not artist or not artist.strip():
        return []

    hint_bits: list[str] = []
    if hints:
        for label, value in hints.items():
            if value:
                hint_bits.append(f"{label}: {value}")
    hint_block = ("\n".join(hint_bits) + "\n") if hint_bits else ""

    try:
        from google import genai
        from google.genai import types

        from ingest.gemini import DEFAULT_GEMINI_LITE_MODEL, resolve_gemini_model

        client = genai.Client(api_key=key)
        prompt = (
            "Pick up to 5 music genre labels for this artist from the allowlist only.\n"
            "Prefer specific EDM subgenres over generic Electronic/EDM when evidence supports it.\n"
            "If unsure, return fewer tags or Unknown. Never invent labels outside the enum.\n"
            f"ARTIST: {artist.strip()}\n"
            f"{hint_block}"
        )
        response = client.models.generate_content(
            # Lite default for cheap allowlist classification; GEMINI_MODEL overrides both paths.
            model=resolve_gemini_model(DEFAULT_GEMINI_LITE_MODEL),
            contents=prompt,
            config=types.GenerateContentConfig(
                response_mime_type="application/json",
                response_schema=_genre_response_schema(),
            ),
        )
        text = response.text or "{}"
        data = json.loads(text)
        raw = data.get("tags") or []
        pairs: list[tuple[str, float]] = []
        allow = set(CANONICAL_GENRES)
        for item in raw:
            if not isinstance(item, dict):
                continue
            tag = (item.get("tag") or "").strip()
            if not tag or tag == "Unknown" or tag not in allow:
                continue
            weight = float(item.get("weight") or 0)
            pairs.append((tag, weight if weight > 0 else 1.0))
        # Already constrained to canonical values; still merge/sort via normalize_tags
        return normalize_tags(pairs)
    except Exception:
        return []


def fetch_artist_tags(
    artist: str,
    *,
    client: httpx.Client | None = None,
    gemini_api_key: str | None = None,
    use_gemini: bool = True,
    hints: dict[str, Any] | None = None,
) -> list[tuple[str, float]]:
    """
    Hybrid genre fetch: MusicBrainz primary, Gemini allowlist when MB is empty/weak.

    Weak = fewer than MB_MIN_USEFUL_TAGS normalized tags.
    """
    mb_tags = fetch_musicbrainz_artist_tags(artist, client=client)
    if len(mb_tags) >= MB_MIN_USEFUL_TAGS:
        return mb_tags

    if use_gemini:
        gemini_tags = fetch_gemini_artist_tags(
            artist, api_key=gemini_api_key, hints=hints
        )
        if gemini_tags:
            return gemini_tags

    return mb_tags
