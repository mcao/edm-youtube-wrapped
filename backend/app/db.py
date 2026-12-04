"""SQLite helpers for wrapped.db."""

from __future__ import annotations

import os
import sqlite3
from contextlib import contextmanager
from pathlib import Path
from typing import Iterator

REPO_ROOT = Path(__file__).resolve().parents[2]
DEFAULT_DB_PATH = REPO_ROOT / "wrapped.db"
MIN_TRACKLIST_MINUTES_PER_TRACK = 4
MIN_EXPECTED_SET_TRACKS = 3


def expected_min_tracks(duration_seconds: int | None) -> int:
    """Expected minimum tracks for a complete live-set tracklist (~1 track / 4 min)."""
    if duration_seconds is None or duration_seconds <= 0:
        return MIN_EXPECTED_SET_TRACKS
    return max(
        MIN_EXPECTED_SET_TRACKS,
        int(duration_seconds) // (MIN_TRACKLIST_MINUTES_PER_TRACK * 60),
    )


def db_path() -> Path:
    override = os.getenv("WRAPPED_DB_PATH")
    if override:
        return Path(override).expanduser().resolve()
    return DEFAULT_DB_PATH


def connect(path: Path | None = None) -> sqlite3.Connection:
    target = path or db_path()
    target.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(str(target), timeout=5.0, check_same_thread=False)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA journal_mode = WAL")
    conn.execute("PRAGMA busy_timeout = 5000")
    conn.execute("PRAGMA foreign_keys = ON")
    return conn


@contextmanager
def get_connection(path: Path | None = None) -> Iterator[sqlite3.Connection]:
    conn = connect(path)
    try:
        yield conn
        conn.commit()
    except Exception:
        conn.rollback()
        raise
    finally:
        conn.close()


SCHEMA_SQL = """
CREATE TABLE IF NOT EXISTS videos (
    video_id TEXT PRIMARY KEY,
    title TEXT NOT NULL,
    description TEXT,
    channel_title TEXT,
    category_id TEXT,
    duration_seconds INTEGER,
    thumbnail_url TEXT,
    classification TEXT NOT NULL CHECK (classification IN ('live_set', 'yt_music', 'other')),
    event_name TEXT,
    performing_djs_json TEXT,
    enriched_at TEXT,
    youtube_fetched INTEGER NOT NULL DEFAULT 0,
    gemini_fetched INTEGER NOT NULL DEFAULT 0
);

CREATE INDEX IF NOT EXISTS idx_videos_classification ON videos(classification);

CREATE TABLE IF NOT EXISTS listens (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    video_id TEXT NOT NULL REFERENCES videos(video_id) ON DELETE CASCADE,
    listened_at TEXT NOT NULL,
    estimated_seconds INTEGER NOT NULL,
    source_header TEXT,
    UNIQUE(video_id, listened_at)
);

CREATE TABLE IF NOT EXISTS tracks (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    video_id TEXT NOT NULL REFERENCES videos(video_id) ON DELETE CASCADE,
    start_seconds INTEGER NOT NULL DEFAULT 0,
    artist TEXT NOT NULL,
    title TEXT NOT NULL,
    remix_artist TEXT,
    UNIQUE(video_id, start_seconds, artist, title)
);

CREATE TABLE IF NOT EXISTS genres (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    artist TEXT NOT NULL COLLATE NOCASE,
    track_title TEXT,
    tag TEXT NOT NULL COLLATE NOCASE,
    weight REAL NOT NULL DEFAULT 1.0,
    UNIQUE(artist, track_title, tag)
);

CREATE TABLE IF NOT EXISTS artist_genre_lookups (
    artist_key TEXT PRIMARY KEY,
    looked_up_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS comments_cache (
    video_id TEXT PRIMARY KEY,
    comments_json TEXT NOT NULL,
    fetched_at TEXT NOT NULL
);

-- Spotify privacy export
CREATE TABLE IF NOT EXISTS spotify_tracks (
    spotify_track_id TEXT PRIMARY KEY,
    track_uri TEXT,
    track_name TEXT NOT NULL,
    artist_name TEXT NOT NULL,
    album_name TEXT,
    remix_artist TEXT
);

CREATE TABLE IF NOT EXISTS spotify_listens (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    spotify_track_id TEXT NOT NULL REFERENCES spotify_tracks(spotify_track_id) ON DELETE CASCADE,
    listened_at TEXT NOT NULL,
    duration_seconds INTEGER NOT NULL,
    ms_played INTEGER NOT NULL,
    skipped INTEGER,
    platform TEXT,
    source_file TEXT,
    UNIQUE(spotify_track_id, listened_at)
);

-- Cross-platform canonical recordings & reviewable links (Phase 2)
CREATE TABLE IF NOT EXISTS recordings (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    isrc TEXT,
    mbid TEXT,
    primary_artist TEXT NOT NULL,
    title TEXT NOT NULL,
    remix_artist TEXT,
    duration_ms INTEGER,
    canonical_key TEXT NOT NULL UNIQUE
);

CREATE TABLE IF NOT EXISTS recording_links (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    recording_id INTEGER NOT NULL REFERENCES recordings(id) ON DELETE CASCADE,
    source TEXT NOT NULL,              -- 'youtube_track' | 'spotify'
    source_item_id TEXT NOT NULL,      -- str(tracks.id) or spotify_track_id
    confidence REAL NOT NULL,
    match_method TEXT NOT NULL,        -- 'isrc' | 'mb_url' | 'normalized' | 'fuzzy' | 'manual'
    reviewed INTEGER NOT NULL DEFAULT 0,
    rejected INTEGER NOT NULL DEFAULT 0,
    UNIQUE(source, source_item_id)
);

CREATE INDEX IF NOT EXISTS idx_recording_links_recording_id
    ON recording_links(recording_id);

CREATE TABLE IF NOT EXISTS meta (
    key TEXT PRIMARY KEY,
    value TEXT NOT NULL
);
"""


def _migrate_videos(conn: sqlite3.Connection) -> None:
    """Additive migrations for existing wrapped.db files."""
    cols = {row[1] for row in conn.execute("PRAGMA table_info(videos)")}
    if cols and "category_id" not in cols:
        conn.execute("ALTER TABLE videos ADD COLUMN category_id TEXT")


def init_db(path: Path | None = None) -> Path:
    target = path or db_path()
    with get_connection(target) as conn:
        conn.executescript(SCHEMA_SQL)
        _migrate_videos(conn)
    return target


def count_youtube_listens(conn: sqlite3.Connection) -> int:
    row = conn.execute("SELECT COUNT(*) AS c FROM listens").fetchone()
    return int(row["c"] if row else 0)


def count_spotify_listens(conn: sqlite3.Connection) -> int:
    try:
        row = conn.execute("SELECT COUNT(*) AS c FROM spotify_listens").fetchone()
    except sqlite3.OperationalError:
        return 0
    return int(row["c"] if row else 0)


def available_modes(conn: sqlite3.Connection) -> list[str]:
    """Modes the API/UI can offer based on what is in the DB."""
    modes: list[str] = []
    has_yt = count_youtube_listens(conn) > 0
    has_sp = count_spotify_listens(conn) > 0
    if has_yt:
        modes.extend(["live_sets", "combined"])
    if has_sp:
        modes.append("spotify")
    if has_yt and has_sp:
        modes.append("all")
    return modes


def available_years(conn: sqlite3.Connection) -> list[int]:
    """Distinct 4-digit listening years across YouTube & Spotify, sorted descending."""
    years: set[int] = set()
    for table in ("listens", "spotify_listens"):
        try:
            rows = conn.execute(
                f"""
                SELECT DISTINCT substr(listened_at, 1, 4) AS y
                FROM {table}
                WHERE substr(listened_at, 1, 4) GLOB '[0-9][0-9][0-9][0-9]'
                """
            ).fetchall()
        except sqlite3.OperationalError:
            continue
        for row in rows:
            raw_y = row["y"]
            if raw_y:
                try:
                    years.add(int(raw_y))
                except ValueError:
                    continue
    return sorted(years, reverse=True)
