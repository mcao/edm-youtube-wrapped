"""Aggregate wrapped stats from SQLite, filtered by listening mode."""

from __future__ import annotations

import json
import sqlite3
from collections import defaultdict

from .models import (
    GenreSlice,
    Mode,
    SummaryStats,
    TopArtist,
    TopDJ,
    TopSet,
    TopSong,
    WrappedResponse,
)


def _mode_clause(mode: Mode) -> tuple[str, list[str]]:
    if mode == "live_sets":
        return "v.classification = ?", ["live_set"]
    return "v.classification IN (?, ?)", ["live_set", "yt_music"]


def _parse_djs(raw: str | None) -> list[str]:
    if not raw:
        return []
    try:
        data = json.loads(raw)
    except json.JSONDecodeError:
        return []
    if isinstance(data, list):
        return [str(x) for x in data if x]
    return []


def _genre_slices(
    conn: sqlite3.Connection, artist_play_counts: dict[str, int]
) -> list[GenreSlice]:
    genre_weights: dict[str, float] = defaultdict(float)
    for g in conn.execute("SELECT artist, track_title, tag, weight FROM genres"):
        artist_key = (g["artist"] or "").lower()
        if artist_key not in artist_play_counts:
            continue
        weight = float(g["weight"] or 1.0) * artist_play_counts[artist_key]
        genre_weights[g["tag"]] += weight

    total_w = sum(genre_weights.values()) or 1.0
    return sorted(
        [
            GenreSlice(genre=name, weight=round(w, 2), share=round(w / total_w, 4))
            for name, w in genre_weights.items()
        ],
        key=lambda g: g.weight,
        reverse=True,
    )[:12]


def _build_spotify_wrapped(conn: sqlite3.Connection) -> WrappedResponse:
    summary_row = conn.execute(
        """
        SELECT
            COALESCE(SUM(l.duration_seconds), 0) AS total_seconds,
            COUNT(l.id) AS total_listens,
            COUNT(DISTINCT l.spotify_track_id) AS tracks_played
        FROM spotify_listens l
        """
    ).fetchone()

    total_seconds = int(summary_row["total_seconds"] or 0)
    total_listens = int(summary_row["total_listens"] or 0)
    tracks_played = int(summary_row["tracks_played"] or 0)

    song_rows = conn.execute(
        """
        SELECT
            t.artist_name AS artist,
            t.track_name AS title,
            t.remix_artist,
            COUNT(l.id) AS play_count,
            SUM(l.duration_seconds) AS total_seconds
        FROM spotify_listens l
        JOIN spotify_tracks t ON t.spotify_track_id = l.spotify_track_id
        GROUP BY t.artist_name, t.track_name, t.remix_artist
        """
    ).fetchall()

    song_agg: dict[tuple[str, str, str | None], dict] = {}
    artist_agg: dict[str, dict] = {}

    for row in song_rows:
        artist = (row["artist"] or "Unknown").strip()
        title = (row["title"] or "Unknown").strip()
        remix = row["remix_artist"]
        key = (artist.lower(), title.lower(), (remix or "").lower() or None)
        bucket = song_agg.setdefault(
            key,
            {
                "artist": artist,
                "title": title,
                "remix_artist": remix,
                "play_count": 0,
                "total_seconds": 0,
            },
        )
        bucket["play_count"] += int(row["play_count"] or 0)
        bucket["total_seconds"] += int(row["total_seconds"] or 0)

        ab = artist_agg.setdefault(
            artist.lower(),
            {"name": artist, "play_count": 0, "total_seconds": 0},
        )
        ab["play_count"] += int(row["play_count"] or 0)
        ab["total_seconds"] += int(row["total_seconds"] or 0)

    summary = SummaryStats(
        mode="spotify",
        total_hours=round(total_seconds / 3600, 1),
        total_listens=total_listens,
        sets_played=0,
        tracks_played=tracks_played or len(song_agg),
        unique_artists=len(artist_agg),
        unique_songs=len(song_agg),
    )

    top_artists = sorted(
        [
            TopArtist(
                name=data["name"],
                play_count=data["play_count"],
                total_seconds=data["total_seconds"],
                sources=["spotify"],
            )
            for data in artist_agg.values()
        ],
        key=lambda a: (a.play_count, a.total_seconds),
        reverse=True,
    )[:10]

    top_songs = sorted(
        [
            TopSong(
                artist=data["artist"],
                title=data["title"],
                remix_artist=data["remix_artist"],
                play_count=data["play_count"],
                total_seconds=data["total_seconds"],
                badge="spotify",
            )
            for data in song_agg.values()
        ],
        key=lambda s: (s.play_count, s.total_seconds),
        reverse=True,
    )[:10]

    artist_names = {a["name"].lower(): a["play_count"] for a in artist_agg.values()}
    top_genres = _genre_slices(conn, artist_names)

    return WrappedResponse(
        summary=summary,
        top_sets=[],
        top_djs=[],
        top_artists=top_artists,
        top_songs=top_songs,
        top_genres=top_genres,
    )


def build_wrapped(conn: sqlite3.Connection, mode: Mode) -> WrappedResponse:
    if mode == "spotify":
        return _build_spotify_wrapped(conn)

    where, params = _mode_clause(mode)

    summary_row = conn.execute(
        f"""
        SELECT
            COALESCE(SUM(l.estimated_seconds), 0) AS total_seconds,
            COUNT(l.id) AS total_listens,
            COUNT(DISTINCT CASE WHEN v.classification = 'live_set' THEN v.video_id END) AS sets_played,
            COUNT(DISTINCT CASE WHEN v.classification = 'yt_music' THEN v.video_id END) AS yt_tracks
        FROM listens l
        JOIN videos v ON v.video_id = l.video_id
        WHERE {where}
        """,
        params,
    ).fetchone()

    total_seconds = int(summary_row["total_seconds"] or 0)
    total_listens = int(summary_row["total_listens"] or 0)
    sets_played = int(summary_row["sets_played"] or 0)
    yt_tracks = int(summary_row["yt_tracks"] or 0)

    # Track plays from set tracklists (weighted by listens of the parent set)
    # plus yt_music videos treated as single tracks.
    track_rows = conn.execute(
        f"""
        SELECT
            t.artist,
            t.title,
            t.remix_artist,
            v.classification,
            COUNT(l.id) AS play_count,
            SUM(l.estimated_seconds) AS total_seconds
        FROM tracks t
        JOIN videos v ON v.video_id = t.video_id
        JOIN listens l ON l.video_id = v.video_id
        WHERE {where}
        GROUP BY t.artist, t.title, t.remix_artist, v.classification
        """,
        params,
    ).fetchall()

    # For yt_music without parsed tracks, fall back to video title/channel
    yt_fallback = []
    if mode == "combined":
        yt_fallback = conn.execute(
            """
            SELECT
                COALESCE(NULLIF(v.channel_title, ''), 'Unknown') AS artist,
                v.title,
                NULL AS remix_artist,
                'yt_music' AS classification,
                COUNT(l.id) AS play_count,
                SUM(l.estimated_seconds) AS total_seconds
            FROM videos v
            JOIN listens l ON l.video_id = v.video_id
            WHERE v.classification = 'yt_music'
              AND NOT EXISTS (SELECT 1 FROM tracks t WHERE t.video_id = v.video_id)
            GROUP BY v.video_id
            """
        ).fetchall()

    song_agg: dict[tuple[str, str, str | None], dict] = {}
    artist_agg: dict[str, dict] = {}

    for row in list(track_rows) + list(yt_fallback):
        artist = (row["artist"] or "Unknown").strip()
        title = (row["title"] or "Unknown").strip()
        remix = row["remix_artist"]
        key = (artist.lower(), title.lower(), (remix or "").lower() or None)
        bucket = song_agg.setdefault(
            key,
            {
                "artist": artist,
                "title": title,
                "remix_artist": remix,
                "play_count": 0,
                "total_seconds": 0,
                "sources": set(),
            },
        )
        bucket["play_count"] += int(row["play_count"] or 0)
        bucket["total_seconds"] += int(row["total_seconds"] or 0)
        bucket["sources"].add(row["classification"])

        ab = artist_agg.setdefault(
            artist.lower(),
            {"name": artist, "play_count": 0, "total_seconds": 0, "sources": set()},
        )
        ab["play_count"] += int(row["play_count"] or 0)
        ab["total_seconds"] += int(row["total_seconds"] or 0)
        ab["sources"].add(row["classification"])

    tracks_played = len(song_agg) if song_agg else (sets_played + yt_tracks)

    summary = SummaryStats(
        mode=mode,
        total_hours=round(total_seconds / 3600, 1),
        total_listens=total_listens,
        sets_played=sets_played,
        tracks_played=tracks_played,
        unique_artists=len(artist_agg),
        unique_songs=len(song_agg),
    )

    set_rows = conn.execute(
        f"""
        SELECT
            v.video_id,
            v.title,
            v.event_name,
            v.channel_title,
            v.thumbnail_url,
            v.performing_djs_json,
            COUNT(l.id) AS listen_count,
            SUM(l.estimated_seconds) AS total_seconds
        FROM videos v
        JOIN listens l ON l.video_id = v.video_id
        WHERE v.classification = 'live_set'
          AND ({where if mode == 'live_sets' else '1=1'})
        GROUP BY v.video_id
        ORDER BY listen_count DESC, total_seconds DESC
        LIMIT 5
        """,
        params if mode == "live_sets" else [],
    ).fetchall()

    top_sets = [
        TopSet(
            video_id=r["video_id"],
            title=r["title"],
            event_name=r["event_name"],
            channel_title=r["channel_title"],
            thumbnail_url=r["thumbnail_url"],
            listen_count=int(r["listen_count"]),
            total_seconds=int(r["total_seconds"] or 0),
            performing_djs=_parse_djs(r["performing_djs_json"]),
        )
        for r in set_rows
    ]

    dj_agg: dict[str, dict] = defaultdict(
        lambda: {"set_ids": set(), "listen_count": 0, "total_seconds": 0}
    )
    for r in conn.execute(
        """
        SELECT
            v.video_id,
            v.performing_djs_json,
            COUNT(l.id) AS listen_count,
            SUM(l.estimated_seconds) AS total_seconds
        FROM videos v
        JOIN listens l ON l.video_id = v.video_id
        WHERE v.classification = 'live_set'
        GROUP BY v.video_id
        """
    ):
        for dj in _parse_djs(r["performing_djs_json"]):
            bucket = dj_agg[dj]
            bucket["set_ids"].add(r["video_id"])
            bucket["listen_count"] += int(r["listen_count"])
            bucket["total_seconds"] += int(r["total_seconds"] or 0)

    top_djs = sorted(
        [
            TopDJ(
                name=name,
                set_count=len(data["set_ids"]),
                listen_count=data["listen_count"],
                total_seconds=data["total_seconds"],
            )
            for name, data in dj_agg.items()
        ],
        key=lambda d: (d.listen_count, d.total_seconds),
        reverse=True,
    )[:5]

    top_artists = sorted(
        [
            TopArtist(
                name=data["name"],
                play_count=data["play_count"],
                total_seconds=data["total_seconds"],
                sources=sorted(data["sources"]),
            )
            for data in artist_agg.values()
        ],
        key=lambda a: (a.play_count, a.total_seconds),
        reverse=True,
    )[:10]

    def badge_for(sources: set[str]) -> str:
        has_live = "live_set" in sources
        has_yt = "yt_music" in sources
        if has_live and has_yt:
            return "both"
        if has_yt:
            return "yt_music"
        return "live_sets"

    top_songs = sorted(
        [
            TopSong(
                artist=data["artist"],
                title=data["title"],
                remix_artist=data["remix_artist"],
                play_count=data["play_count"],
                total_seconds=data["total_seconds"],
                badge=badge_for(data["sources"]),  # type: ignore[arg-type]
            )
            for data in song_agg.values()
        ],
        key=lambda s: (s.play_count, s.total_seconds),
        reverse=True,
    )[:10]

    artist_names = {a["name"].lower(): a["play_count"] for a in artist_agg.values()}
    top_genres = _genre_slices(conn, artist_names)

    return WrappedResponse(
        summary=summary,
        top_sets=top_sets,
        top_djs=top_djs,
        top_artists=top_artists,
        top_songs=top_songs,
        top_genres=top_genres,
    )
