"""Ingest Spotify privacy streaming history into wrapped.db (source=spotify)."""

from __future__ import annotations

from contextlib import ExitStack
from datetime import datetime, timezone
import logging
import os
from pathlib import Path
from typing import Any

import httpx

from app.db import get_connection, init_db
from ingest.gemini import create_genai_client
from ingest.genres import fetch_artist_tags, normalize_tags
from ingest.parse_spotify import load_spotify_export
from ingest.pipeline import load_enrichment_fixture

logger = logging.getLogger(__name__)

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

    # Phase 1: Commit Spotify tracks and listens before genre network I/O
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

        # Preload existing genre artists + negative-cached artists in bulk
        known_genre_artists = {
            (r["artist"] or "").strip().lower()
            for r in conn.execute("SELECT DISTINCT artist FROM genres")
            if r["artist"]
        }
        negative_cached_artists = {
            (r["artist_key"] or "").strip().lower()
            for r in conn.execute("SELECT artist_key FROM artist_genre_lookups")
            if r["artist_key"]
        }
        skip_artist_keys = known_genre_artists | negative_cached_artists
        raw_artists = [
            r["artist_name"]
            for r in conn.execute(
                """
                SELECT DISTINCT artist_name
                FROM spotify_tracks
                WHERE artist_name IS NOT NULL AND artist_name != ''
                ORDER BY artist_name
                """
            ).fetchall()
        ]

    pending_artists: list[str] = []
    seen_pending_keys: set[str] = set()
    for artist in raw_artists:
        artist_key = artist.strip().lower()
        if not artist_key or artist_key in skip_artist_keys or artist_key in seen_pending_keys:
            continue
        seen_pending_keys.add(artist_key)
        pending_artists.append(artist)

    logger.info(
        "Spotify Phase 1 committed: %d listens across %d tracks (%d artist(s) queued for genre lookup)",
        stats["spotify_listens_upserted"],
        stats["spotify_tracks_upserted"],
        len(pending_artists),
    )

    # Phase 2: Genres for Spotify artists (reusing single httpx.Client + genai.Client)
    total_artists = len(pending_artists)
    with ExitStack() as stack:
        http_client: httpx.Client | None = None
        genai_client: Any = None
        if not offline and pending_artists:
            http_client = stack.enter_context(httpx.Client(timeout=30.0))
            if gemini_key:
                try:
                    genai_client = create_genai_client(gemini_key)
                except Exception as exc:
                    logger.warning(
                        "Failed to initialize Gemini client for Spotify genres (%s: %s)",
                        type(exc).__name__,
                        exc,
                    )

        for idx, artist in enumerate(pending_artists, start=1):
            artist_key = artist.strip().lower()
            tags: list[tuple[str, float]] = []
            lookup_status: dict[str, bool] = {"ok": True}
            if offline:
                raw = fixture_genres.get(artist) or fixture_genres.get(artist_key) or []
                tags = normalize_tags([(t["tag"], float(t.get("weight", 1))) for t in raw])
            else:
                tags = fetch_artist_tags(
                    artist,
                    client=http_client,
                    gemini_api_key=gemini_key or None,
                    use_gemini=bool(gemini_key),
                    gemini_client=genai_client,
                    status=lookup_status,
                )

            if not tags:
                raw = (
                    fixture_genres.get(artist)
                    or fixture_genres.get(artist_key)
                    or []
                )
                if raw:
                    tags = normalize_tags(
                        [(t["tag"], float(t.get("weight", 1))) for t in raw]
                    )

            if not tags:
                if not offline and lookup_status.get("ok"):
                    with get_connection(target) as conn:
                        conn.execute(
                            """
                            INSERT INTO artist_genre_lookups (artist_key, looked_up_at)
                            VALUES (?, ?)
                            ON CONFLICT(artist_key) DO UPDATE SET
                                looked_up_at=excluded.looked_up_at
                            """,
                            (artist_key, _now()),
                        )
                logger.info(
                    "[%d/%d] Spotify genre lookup: %s -> no tags",
                    idx,
                    total_artists,
                    artist,
                )
                continue

            with get_connection(target) as conn:
                conn.execute(
                    "DELETE FROM artist_genre_lookups WHERE artist_key = ?",
                    (artist_key,),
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
            logger.info(
                "[%d/%d] Spotify genre lookup: %s -> %s",
                idx,
                total_artists,
                artist,
                ", ".join(tag for tag, _ in tags[:5]),
            )

    with get_connection(target) as conn:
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
        conn.execute(
            """
            INSERT OR IGNORE INTO meta (key, value) VALUES ('wrapped_year', ?)
            """,
            (str(year),),
        )

    return stats
