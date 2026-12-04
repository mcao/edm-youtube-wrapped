"""Aggregate wrapped stats from SQLite, filtered by listening mode."""

from __future__ import annotations

import json
import re
import sqlite3
from collections import defaultdict

from ingest.gemini import clean_dj_name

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

DEFAULT_WRAPPED_YEAR = 2026
_TOPIC_SUFFIX_RE = re.compile(r"\s*-\s*topic$", re.IGNORECASE)
_PLACEHOLDER_RE = re.compile(
    r"^(?:id(?:\s*[-–—/]\s*id)*|unknown(?:\s+artist)?|tbd|n/a|unreleased)$",
    re.IGNORECASE,
)
_NON_ALNUM_EDGE_RE = re.compile(r"^[^\w]+|[^\w]+$", re.UNICODE)


def _is_placeholder_name(name: str | None) -> bool:
    """Return True for placeholder artist/track names like ID, ID-ID, Unknown, TBD."""
    raw = re.sub(r"\s+", " ", (name or "").strip())
    if not raw:
        return True
    if _PLACEHOLDER_RE.match(raw):
        return True
    trimmed = _NON_ALNUM_EDGE_RE.sub("", raw).strip()
    if not trimmed:
        return False
    return bool(_PLACEHOLDER_RE.match(trimmed))


def _pick_best_display_name(display_counts: dict[str, int]) -> str:
    """Prefer mixed-case display spelling over ALL-CAPS/all-lower, then highest frequency."""

    def _score(item: tuple[str, int]) -> tuple[int, int, str]:
        name, count = item
        has_upper = any(c.isupper() for c in name)
        has_lower = any(c.islower() for c in name)
        mixed_case = 1 if (has_upper and has_lower) else 0
        return (mixed_case, count, name)

    return max(display_counts.items(), key=_score)[0]

_SUMMARY_LIVE_SQL = """
SELECT
    COALESCE(SUM(l.estimated_seconds), 0) AS total_seconds,
    COUNT(l.id) AS total_listens,
    COUNT(DISTINCT CASE WHEN v.classification = 'live_set' THEN v.video_id END) AS sets_played
FROM listens l
JOIN videos v ON v.video_id = l.video_id
WHERE v.classification = 'live_set'
"""

_SUMMARY_COMBINED_SQL = """
SELECT
    COALESCE(SUM(l.estimated_seconds), 0) AS total_seconds,
    COUNT(l.id) AS total_listens,
    COUNT(DISTINCT CASE WHEN v.classification = 'live_set' THEN v.video_id END) AS sets_played
FROM listens l
JOIN videos v ON v.video_id = l.video_id
WHERE v.classification IN ('live_set', 'yt_music')
"""

_TRACKS_LIVE_SQL = """
SELECT
    t.video_id,
    t.start_seconds,
    t.artist,
    t.title,
    t.remix_artist
FROM tracks t
JOIN videos v ON v.video_id = t.video_id
WHERE v.classification = 'live_set'
ORDER BY t.video_id, t.start_seconds, t.id
"""

_TRACKS_COMBINED_SQL = """
SELECT
    t.video_id,
    t.start_seconds,
    t.artist,
    t.title,
    t.remix_artist
FROM tracks t
JOIN videos v ON v.video_id = t.video_id
WHERE v.classification IN ('live_set', 'yt_music')
ORDER BY t.video_id, t.start_seconds, t.id
"""

_LISTENS_LIVE_SQL = """
SELECT
    l.video_id,
    l.estimated_seconds,
    v.classification
FROM listens l
JOIN videos v ON v.video_id = l.video_id
WHERE v.classification = 'live_set'
"""

_LISTENS_COMBINED_SQL = """
SELECT
    l.video_id,
    l.estimated_seconds,
    v.classification
FROM listens l
JOIN videos v ON v.video_id = l.video_id
WHERE v.classification IN ('live_set', 'yt_music')
"""

_TOP_SETS_SQL = """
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
GROUP BY v.video_id
ORDER BY listen_count DESC, total_seconds DESC
LIMIT 5
"""


def _read_wrapped_year(conn: sqlite3.Connection, *, mode: Mode) -> int:
    keys = ("spotify_year", "wrapped_year") if mode == "spotify" else ("wrapped_year",)
    for key in keys:
        try:
            row = conn.execute(
                "SELECT value FROM meta WHERE key = ?", (key,)
            ).fetchone()
        except sqlite3.OperationalError:
            return DEFAULT_WRAPPED_YEAR
        if row and row["value"]:
            try:
                return int(str(row["value"]).strip())
            except ValueError:
                continue
    return DEFAULT_WRAPPED_YEAR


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
    # Defensively deduplicate mixed-case artist/tag rows so older DBs without
    # COLLATE NOCASE constraints cannot double-count an artist's genre weight.
    artist_tag_weights: dict[str, dict[str, tuple[str, float]]] = defaultdict(dict)
    for g in conn.execute("SELECT artist, track_title, tag, weight FROM genres ORDER BY id"):
        artist_key = (g["artist"] or "").strip().lower()
        if artist_key not in artist_play_counts:
            continue
        tag = (g["tag"] or "").strip()
        if not tag:
            continue
        raw_weight = 1.0 if g["weight"] is None else float(g["weight"])
        if raw_weight <= 0:
            continue
        tag_key = tag.lower()
        existing = artist_tag_weights[artist_key].get(tag_key)
        if existing is None:
            artist_tag_weights[artist_key][tag_key] = (tag, raw_weight)
        else:
            artist_tag_weights[artist_key][tag_key] = (
                existing[0],
                max(existing[1], raw_weight),
            )

    genre_weights: dict[str, float] = defaultdict(float)
    genre_display: dict[str, str] = {}
    for artist_key, tag_map in artist_tag_weights.items():
        sum_weights = sum(weight for _, weight in tag_map.values())
        if sum_weights <= 0:
            continue
        plays = artist_play_counts[artist_key]
        if plays <= 0:
            continue
        for tag_key, (display_tag, raw_weight) in tag_map.items():
            genre_display.setdefault(tag_key, display_tag)
            normalized_weight = raw_weight / sum_weights
            genre_weights[tag_key] += normalized_weight * plays

    total_w = sum(genre_weights.values()) or 1.0
    ranked = sorted(
        genre_weights.items(),
        key=lambda item: (-item[1], genre_display[item[0]]),
    )[:12]
    return [
        GenreSlice(
            genre=genre_display[tag_key],
            weight=round(w, 2),
            share=round(w / total_w, 4),
        )
        for tag_key, w in ranked
    ]


def _estimate_listen_track_durations(
    tracks: list[sqlite3.Row], estimated_seconds: int
) -> list[tuple[sqlite3.Row, int]]:
    """Return ``(track_row, played_seconds)`` for tracks heard during one listen.

    - Timestamped tracks are included only when ``start_seconds < estimated_seconds``.
    - Each timestamped track runs until ``min(next_start_seconds, estimated_seconds)``,
      or until ``estimated_seconds`` for the final timestamp group. If multiple tracks
      share the same ``start_seconds``, their shared interval is split evenly so
      durations are non-negative and never double-counted.
    - Untimestamped tracks (``start_seconds IS NULL``) are included when
      ``estimated_seconds > 0``: if a video has only untimestamped tracks, listen
      time is split evenly across them; if mixed with timestamped tracks, they get 0s
      so timestamped durations are not double-counted.
    """
    listen_secs = max(0, int(estimated_seconds or 0))
    if listen_secs <= 0 or not tracks:
        return []

    timestamped_by_start: dict[int, list[sqlite3.Row]] = defaultdict(list)
    untimestamped: list[sqlite3.Row] = []
    for track in tracks:
        raw_start = track["start_seconds"]
        if raw_start is None:
            untimestamped.append(track)
        else:
            start = max(0, int(raw_start))
            if start < listen_secs:
                timestamped_by_start[start].append(track)

    results: list[tuple[sqlite3.Row, int]] = []
    sorted_starts = sorted(timestamped_by_start.keys())
    for idx, start in enumerate(sorted_starts):
        group = timestamped_by_start[start]
        next_start = (
            sorted_starts[idx + 1] if idx + 1 < len(sorted_starts) else listen_secs
        )
        end = min(next_start, listen_secs)
        span = max(0, end - start)
        per_track = span // len(group)
        for track in group:
            results.append((track, per_track))

    if untimestamped:
        per_untimestamped = (
            listen_secs // len(untimestamped) if not sorted_starts else 0
        )
        for track in untimestamped:
            results.append((track, per_untimestamped))

    return results


def _build_spotify_wrapped(conn: sqlite3.Connection) -> WrappedResponse:
    summary_row = conn.execute(
        """
        SELECT
            COALESCE(SUM(l.duration_seconds), 0) AS total_seconds,
            COUNT(l.id) AS total_listens
        FROM spotify_listens l
        """
    ).fetchone()

    total_seconds = int(summary_row["total_seconds"] or 0)
    total_listens = int(summary_row["total_listens"] or 0)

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

    tracks_played = sum(bucket["play_count"] for bucket in song_agg.values())

    summary = SummaryStats(
        mode="spotify",
        year=_read_wrapped_year(conn, mode="spotify"),
        total_hours=round(total_seconds / 3600, 1),
        total_listens=total_listens,
        sets_played=0,
        tracks_played=tracks_played,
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
            if not _is_placeholder_name(data["name"])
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
            if not (
                _is_placeholder_name(data["title"])
                or (
                    _is_placeholder_name(data["artist"])
                    and _is_placeholder_name(data["title"])
                )
            )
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

    summary_sql = _SUMMARY_LIVE_SQL if mode == "live_sets" else _SUMMARY_COMBINED_SQL
    tracks_sql = _TRACKS_LIVE_SQL if mode == "live_sets" else _TRACKS_COMBINED_SQL
    listens_sql = _LISTENS_LIVE_SQL if mode == "live_sets" else _LISTENS_COMBINED_SQL

    summary_row = conn.execute(summary_sql).fetchone()

    total_seconds = int(summary_row["total_seconds"] or 0)
    total_listens = int(summary_row["total_listens"] or 0)
    sets_played = int(summary_row["sets_played"] or 0)

    # Load parsed tracks per video so each listen filters tracks by start_seconds < estimated_seconds
    # and estimates per-track duration from consecutive start_seconds deltas.
    tracks_by_video: dict[str, list[sqlite3.Row]] = defaultdict(list)
    for row in conn.execute(tracks_sql):
        tracks_by_video[row["video_id"]].append(row)

    listen_rows = conn.execute(listens_sql).fetchall()

    song_agg: dict[tuple[str, str, str | None], dict] = {}
    artist_agg: dict[str, dict] = {}

    def _record_play(
        artist_raw: str | None,
        title_raw: str | None,
        remix: str | None,
        classification: str,
        plays: int,
        seconds: int,
    ) -> None:
        artist = (
            _TOPIC_SUFFIX_RE.sub("", (artist_raw or "").strip()).strip() or "Unknown"
        )
        title = (title_raw or "Unknown").strip()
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
        bucket["play_count"] += plays
        bucket["total_seconds"] += seconds
        bucket["sources"].add(classification)

        ab = artist_agg.setdefault(
            artist.lower(),
            {"name": artist, "play_count": 0, "total_seconds": 0, "sources": set()},
        )
        ab["play_count"] += plays
        ab["total_seconds"] += seconds
        ab["sources"].add(classification)

    for listen in listen_rows:
        video_tracks = tracks_by_video.get(listen["video_id"])
        if not video_tracks:
            continue
        for track, played_seconds in _estimate_listen_track_durations(
            video_tracks, int(listen["estimated_seconds"] or 0)
        ):
            _record_play(
                track["artist"],
                track["title"],
                track["remix_artist"],
                listen["classification"],
                1,
                played_seconds,
            )

    # For yt_music without parsed tracks, fall back to video title/channel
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
              AND l.estimated_seconds > 0
              AND NOT EXISTS (SELECT 1 FROM tracks t WHERE t.video_id = v.video_id)
            GROUP BY v.video_id
            """
        ).fetchall()
        for row in yt_fallback:
            cleaned_artist = (
                _TOPIC_SUFFIX_RE.sub("", (row["artist"] or "").strip()).strip()
                or "Unknown"
            )
            _record_play(
                cleaned_artist,
                row["title"],
                row["remix_artist"],
                row["classification"],
                int(row["play_count"] or 0),
                int(row["total_seconds"] or 0),
            )

    tracks_played = sum(bucket["play_count"] for bucket in song_agg.values())

    summary = SummaryStats(
        mode=mode,
        year=_read_wrapped_year(conn, mode=mode),
        total_hours=round(total_seconds / 3600, 1),
        total_listens=total_listens,
        sets_played=sets_played,
        tracks_played=tracks_played,
        unique_artists=len(artist_agg),
        unique_songs=len(song_agg),
    )

    set_rows = conn.execute(_TOP_SETS_SQL).fetchall()

    def _cleaned_set_djs(raw: str | None) -> list[str]:
        cleaned_list: list[str] = []
        seen: set[str] = set()
        for raw_dj in _parse_djs(raw):
            dj = clean_dj_name(raw_dj)
            if not dj or _is_placeholder_name(dj):
                continue
            key = dj.lower()
            if key in seen:
                continue
            seen.add(key)
            cleaned_list.append(dj)
        return cleaned_list

    top_sets = [
        TopSet(
            video_id=r["video_id"],
            title=r["title"],
            event_name=r["event_name"],
            channel_title=r["channel_title"],
            thumbnail_url=r["thumbnail_url"],
            listen_count=int(r["listen_count"]),
            total_seconds=int(r["total_seconds"] or 0),
            performing_djs=_cleaned_set_djs(r["performing_djs_json"]),
        )
        for r in set_rows
    ]

    dj_agg: dict[str, dict] = {}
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
        ORDER BY v.video_id
        """
    ):
        seen_in_set: set[str] = set()
        listen_count = int(r["listen_count"])
        secs = int(r["total_seconds"] or 0)
        for raw_dj in _parse_djs(r["performing_djs_json"]):
            dj = clean_dj_name(raw_dj)
            if not dj or _is_placeholder_name(dj):
                continue
            dj_key = dj.lower()
            if dj_key in seen_in_set:
                continue
            seen_in_set.add(dj_key)
            bucket = dj_agg.setdefault(
                dj_key,
                {
                    "display_counts": defaultdict(int),
                    "set_ids": set(),
                    "listen_count": 0,
                    "total_seconds": 0,
                },
            )
            bucket["display_counts"][dj] += listen_count
            bucket["set_ids"].add(r["video_id"])
            bucket["listen_count"] += listen_count
            bucket["total_seconds"] += secs

    top_djs = sorted(
        [
            TopDJ(
                name=_pick_best_display_name(data["display_counts"]),
                set_count=len(data["set_ids"]),
                listen_count=data["listen_count"],
                total_seconds=data["total_seconds"],
            )
            for data in dj_agg.values()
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
            if not _is_placeholder_name(data["name"])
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
            if not (
                _is_placeholder_name(data["title"])
                or (
                    _is_placeholder_name(data["artist"])
                    and _is_placeholder_name(data["title"])
                )
            )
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
