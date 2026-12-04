"""Ingest Spotify privacy streaming history into wrapped.db (source=spotify)."""

from __future__ import annotations

import json
import os
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from app.db import get_connection, init_db
from ingest.genres import fetch_artist_tags, normalize_tags
from ingest.parse_spotify import load_spotify_export
from ingest.pipeline import load_enrichment_fixture

REPO_ROOT = Path(__file__).resolve().parents[2]
DEFAULT_SPOTIFY_DIR = REPO_ROOT / "data" / "spotify"
FIXTURE_SPOTIFY_DIR = REPO_ROOT / "data" / "fixtures" / "spotify"


def _now() -> str:
    return datetime.now(timezone.utc).isoformat()


def run_spotify_ingest(
    *,
    input_path: Path | None = None,
    db_path: Path | None = None,
    year: int = 2026,
    offline: bool = False,
    use_fixture: bool = False,
) -> dict[str, Any]:
    """
    Parse Spotify Account / Extended streaming-history JSON into
    spotify_tracks + spotify_listens. Does not merge with YouTube charts.
    """
    if use_fixture:
        history_path = FIXTURE_SPOTIFY_DIR
    else:
        history_path = input_path or DEFAULT_SPOTIFY_DIR

    if not history_path.exists():
        raise FileNotFoundError(
            f"Spotify export not found at {history_path}. "
            "Drop Streaming_History_Audio_*.json (or StreamingHistory*.json) "
            f"under {DEFAULT_SPOTIFY_DIR} (see data/spotify/README.md), "
            "pass --spotify /path, or run with --fixture."
        )

    gemini_key = os.getenv("GEMINI_API_KEY") or ""
    offline = offline or use_fixture or not gemini_key

    enrichment = (
        load_enrichment_fixture()
        if (offline or use_fixture)
        else {"videos": {}, "comments": {}, "genres": {}}
    )
    fixture_genres: dict[str, list[dict[str, Any]]] = enrichment.get("genres") or {}

    listens = load_spotify_export(history_path, year=year)
    target = init_db(db_path)

    stats: dict[str, Any] = {
        "spotify_listens_kept": len(listens),
        "spotify_tracks_upserted": 0,
        "spotify_listens_upserted": 0,
        "genres_written": 0,
        "offline": offline,
        "input": str(history_path),
        "db": str(target),
        "year": year,
        "source": "spotify",
    }

    with get_connection(target) as conn:
        track_seen: set[str] = set()
        for listen in listens:
            if listen.spotify_track_id not in track_seen:
                conn.execute(
                    """
                    INSERT INTO spotify_tracks (
                        spotify_track_id, track_uri, track_name, artist_name, album_name
                    ) VALUES (?, ?, ?, ?, ?)
                    ON CONFLICT(spotify_track_id) DO UPDATE SET
                        track_uri=COALESCE(excluded.track_uri, spotify_tracks.track_uri),
                        track_name=excluded.track_name,
                        artist_name=excluded.artist_name,
                        album_name=COALESCE(excluded.album_name, spotify_tracks.album_name)
                    """,
                    (
                        listen.spotify_track_id,
                        listen.track_uri,
                        listen.track_name,
                        listen.artist_name,
                        listen.album_name,
                    ),
                )
                track_seen.add(listen.spotify_track_id)
                stats["spotify_tracks_upserted"] += 1

            skipped_int: int | None
            if listen.skipped is None:
                skipped_int = None
            else:
                skipped_int = 1 if listen.skipped else 0

            conn.execute(
                """
                INSERT INTO spotify_listens (
                    spotify_track_id, listened_at, duration_seconds, ms_played,
                    skipped, platform, source_file
                ) VALUES (?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT(spotify_track_id, listened_at) DO UPDATE SET
                    duration_seconds=excluded.duration_seconds,
                    ms_played=excluded.ms_played,
                    skipped=excluded.skipped,
                    platform=excluded.platform,
                    source_file=excluded.source_file
                """,
                (
                    listen.spotify_track_id,
                    listen.listened_at.isoformat(),
                    listen.duration_seconds,
                    listen.ms_played,
                    skipped_int,
                    listen.platform,
                    listen.source_file,
                ),
            )
            stats["spotify_listens_upserted"] += 1

        # Genres for Spotify artists (same MusicBrainz → Gemini → fixture path)
        artists = {
            r["artist_name"]
            for r in conn.execute("SELECT DISTINCT artist_name FROM spotify_tracks")
            if r["artist_name"]
        }
        for artist in sorted(artists):
            existing = conn.execute(
                "SELECT 1 FROM genres WHERE artist = ? LIMIT 1", (artist,)
            ).fetchone()
            if existing:
                continue

            tags: list[tuple[str, float]] = []
            if offline:
                raw = fixture_genres.get(artist) or fixture_genres.get(artist.lower()) or []
                tags = normalize_tags([(t["tag"], float(t.get("weight", 1))) for t in raw])
            else:
                tags = fetch_artist_tags(
                    artist,
                    gemini_api_key=gemini_key or None,
                    use_gemini=bool(gemini_key),
                )

            if not tags:
                raw = (
                    fixture_genres.get(artist)
                    or fixture_genres.get(artist.lower())
                    or []
                )
                if raw:
                    tags = normalize_tags(
                        [(t["tag"], float(t.get("weight", 1))) for t in raw]
                    )

            for tag, weight in tags[:8]:
                conn.execute(
                    """
                    INSERT INTO genres (artist, track_title, tag, weight)
                    VALUES (?, '', ?, ?)
                    ON CONFLICT(artist, track_title, tag) DO UPDATE SET
                        weight=excluded.weight
                    """,
                    (artist, tag, weight),
                )
                stats["genres_written"] += 1

        conn.execute(
            """
            INSERT INTO meta (key, value) VALUES ('last_spotify_ingest_at', ?)
            ON CONFLICT(key) DO UPDATE SET value=excluded.value
            """,
            (_now(),),
        )
        conn.execute(
            """
            INSERT INTO meta (key, value) VALUES ('spotify_year', ?)
            ON CONFLICT(key) DO UPDATE SET value=excluded.value
            """,
            (str(year),),
        )

    return stats
