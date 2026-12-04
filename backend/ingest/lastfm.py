"""Last.fm genre tags + EDM subgenre normalization."""

from __future__ import annotations

import os
from typing import Iterable

import httpx

# Map messy Last.fm tags → clean EDM / music subgenres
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


def fetch_artist_tags(
    artist: str,
    api_key: str | None = None,
    *,
    client: httpx.Client | None = None,
) -> list[tuple[str, float]]:
    key = api_key or os.getenv("LASTFM_API_KEY")
    if not key or not artist:
        return []

    owns = client is None
    http = client or httpx.Client(timeout=20.0)
    try:
        resp = http.get(
            "https://ws.audioscrobbler.com/2.0/",
            params={
                "method": "artist.gettoptags",
                "artist": artist,
                "api_key": key,
                "format": "json",
            },
        )
        resp.raise_for_status()
        raw_tags = (
            ((resp.json().get("toptags") or {}).get("tag")) or []
        )
        pairs: list[tuple[str, float]] = []
        for t in raw_tags:
            name = t.get("name") or ""
            count = float(t.get("count") or 0)
            pairs.append((name, count))
        return normalize_tags(pairs)
    except Exception:
        return []
    finally:
        if owns:
            http.close()


def fetch_track_tags(
    artist: str,
    track: str,
    api_key: str | None = None,
    *,
    client: httpx.Client | None = None,
) -> list[tuple[str, float]]:
    key = api_key or os.getenv("LASTFM_API_KEY")
    if not key or not artist or not track:
        return []

    owns = client is None
    http = client or httpx.Client(timeout=20.0)
    try:
        resp = http.get(
            "https://ws.audioscrobbler.com/2.0/",
            params={
                "method": "track.gettoptags",
                "artist": artist,
                "track": track,
                "api_key": key,
                "format": "json",
            },
        )
        resp.raise_for_status()
        raw_tags = ((resp.json().get("toptags") or {}).get("tag")) or []
        pairs = [(t.get("name") or "", float(t.get("count") or 0)) for t in raw_tags]
        return normalize_tags(pairs)
    except Exception:
        return []
    finally:
        if owns:
            http.close()
