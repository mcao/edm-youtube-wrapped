"""Tests for DJ name cleaning, placeholder filtering, --reclassify, and --reparse-sets."""

from __future__ import annotations

import json
import logging
import sqlite3
from pathlib import Path
from typing import Any

from click.testing import CliRunner
import pytest

from app.db import get_connection, init_db
from app.stats import _is_placeholder_name, build_wrapped
from ingest import __main__ as cli_mod
from ingest import gemini as gemini_mod
from ingest import pipeline as pipeline_mod
from ingest.gemini import _heuristic_parse, _sanitize_live_set_output, clean_dj_name


# ---------------------------------------------------------------------------
# 1. clean_dj_name(), _heuristic_parse(), and _sanitize_live_set_output()
# ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    "raw,expected",
    [
        ("MARTIN GARRIX LIVE", "MARTIN GARRIX"),
        ("JOHN SUMMIT LIVE", "JOHN SUMMIT"),
        ("ZEDD (Full Set)", "ZEDD"),
        ("Subtronics Live at EDC Las Vegas 2026 (Official Full Set)", "Subtronics"),
        ("MARTIN GARRIX (Full Set) - Americas Tour", "MARTIN GARRIX"),
        ("Martin Garrix - Americas Tour (FULL SET)", "Martin Garrix"),
        ("Martin Garrix - Live", "Martin Garrix"),
        ("4K Martin Garrix Live", "Martin Garrix"),
        ("ALLEYCVT FULL SET", "ALLEYCVT"),
        ("ALLEYCVT at The Concourse Project | Full Set (07 Mar 2026)", "ALLEYCVT"),
        ("Alesso | Tomorrowland 2018 Weekend 2 (Full Set LIVE)", "Alesso"),
        ("Martin Garrix WE2 | Tomorrowland 2026", "Martin Garrix"),
        ("Swedish House Mafia WE2 | Tomorrowland 2024", "Swedish House Mafia"),
        ("Axwell Λ Ingrosso | Live at Heineken Music Hall (ADE) 2016", "Axwell Λ Ingrosso"),
        ("Chase & Status | Boiler Room: London", "Chase & Status"),
        ("MARTIN GARRIX LIVE ON DUTCH WATERS 🇳🇱", "MARTIN GARRIX"),
        ("Zedd Live at EDC México 2026 (Full set 4k)", "Zedd"),
        ("KNOCK2 (Full Set)", "KNOCK2"),
        ("GRYFFIN - TEN YEARS OF MUSIC LIVE", "GRYFFIN"),
        ("Fred again..", "Fred again.."),
        ("BUNT.", "BUNT."),
        ("Tiësto [4K] Official Video", "Tiësto"),
    ],
)
def test_clean_dj_name_strips_set_noise_and_preserves_artist(
    raw: str, expected: str
) -> None:
    assert clean_dj_name(raw) == expected


def test_heuristic_parse_extracts_clean_djs_for_real_titles() -> None:
    p1 = _heuristic_parse(
        title="MARTIN GARRIX LIVE @ RED ROCKS 2025",
        description="",
        timestamp_text="",
    )
    assert p1["performing_djs"] == ["MARTIN GARRIX"]
    assert p1["event_name"] == "RED ROCKS 2025"

    p2 = _heuristic_parse(
        title="Subtronics Live at EDC Las Vegas 2026 (Official Full Set)",
        description="",
        timestamp_text="",
    )
    assert p2["performing_djs"] == ["Subtronics"]
    assert p2["event_name"] == "EDC Las Vegas 2026"

    p3 = _heuristic_parse(
        title="MARTIN GARRIX B2B ALESSO LIVE @ RED ROCKS 2025",
        description="",
        timestamp_text="",
    )
    assert p3["performing_djs"] == ["MARTIN GARRIX", "ALESSO"]

    p4 = _heuristic_parse(
        title="Armin van Buuren F2F Maddix live at A State of Trance 2025 (Friday | Area 1)",
        description="",
        timestamp_text="",
    )
    assert p4["performing_djs"] == ["Armin van Buuren", "Maddix"]


def test_sanitize_live_set_output_cleans_and_dedups_djs() -> None:
    sanitized = _sanitize_live_set_output(
        {
            "performing_djs": [
                "MARTIN GARRIX LIVE",
                "Martin Garrix (Full Set)",
                "ALESSO (Official Full Set) [4K]",
            ],
            "event_name": "Red Rocks 2025",
            "tracks": [],
        },
        fallback_title="Fallback",
    )
    assert sanitized["performing_djs"] == ["MARTIN GARRIX", "ALESSO"]


# ---------------------------------------------------------------------------
# 2. stats.py: defensive DJ merging & placeholder ID filtering
# ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    "name,expected",
    [
        ("", True),
        ("   ", True),
        ("ID", True),
        ("id", True),
        ("ID-ID", True),
        ("ID - ID", True),
        ("ID – ID", True),
        ("ID🐘⚙️", True),
        ("Unknown", True),
        ("unknown artist", True),
        ("TBD", True),
        ("N/A", True),
        ("Unreleased", True),
        ("Idol", False),
        ("IDEM", False),
        ("ALLEYCVT", False),
        ("Martin Garrix", False),
        ("Fred again..", False),
    ],
)
def test_is_placeholder_name(name: str, expected: bool) -> None:
    assert _is_placeholder_name(name) is expected


def test_stats_merges_noisy_dj_names_and_filters_placeholder_tracks(
    tmp_path: Path,
) -> None:
    db = tmp_path / "stats_clean.db"
    init_db(db)

    with get_connection(db) as conn:
        # Three sets with noisy/mixed-case Martin Garrix DJ names
        conn.execute(
            """
            INSERT INTO videos (
                video_id, title, classification, duration_seconds,
                event_name, performing_djs_json
            ) VALUES
                ('SetMG000001', 'MARTIN GARRIX LIVE @ RED ROCKS 2025', 'live_set', 3600,
                 'Red Rocks 2025', '["MARTIN GARRIX LIVE"]'),
                ('SetMG000002', 'Martin Garrix - Americas Tour (FULL SET)', 'live_set', 3600,
                 'Americas Tour', '["Martin Garrix - Americas Tour (FULL SET)"]'),
                ('SetMG000003', 'MARTIN GARRIX LIVE @ ULTRA 2026', 'live_set', 3600,
                 'Ultra 2026', '["MARTIN GARRIX"]')
            """
        )
        conn.execute(
            """
            INSERT INTO listens (video_id, listened_at, estimated_seconds, source_header)
            VALUES
                ('SetMG000001', '2026-03-01T10:00:00+00:00', 3600, 'YouTube'),
                ('SetMG000001', '2026-03-02T10:00:00+00:00', 3600, 'YouTube'),
                ('SetMG000002', '2026-03-03T10:00:00+00:00', 3600, 'YouTube'),
                ('SetMG000003', '2026-03-04T10:00:00+00:00', 3600, 'YouTube')
            """
        )
        # Mix of placeholder tracks and real tracks inside SetMG000001 (listened 2x)
        conn.execute(
            """
            INSERT INTO tracks (video_id, start_seconds, artist, title, remix_artist)
            VALUES
                ('SetMG000001', 0, 'ID', 'ID', NULL),
                ('SetMG000001', 300, 'ALLEYCVT', 'ID-ID', NULL),
                ('SetMG000001', 600, 'Unknown Artist', 'Unreleased', NULL),
                ('SetMG000001', 900, 'Martin Garrix', 'High On Life', NULL)
            """
        )

        wrapped = build_wrapped(conn, "live_sets")

        # All 3 sets merge under one DJ, picking mixed-case "Martin Garrix"
        assert len(wrapped.top_djs) == 1
        assert wrapped.top_djs[0].name == "Martin Garrix"
        assert wrapped.top_djs[0].set_count == 3
        assert wrapped.top_djs[0].listen_count == 4

        # summary.tracks_played still counts all 4 tracks * 2 listens = 8
        assert wrapped.summary.tracks_played == 8

        # Placeholder artists ("ID", "Unknown Artist") excluded from top_artists
        top_artist_names = [a.name for a in wrapped.top_artists]
        assert "ID" not in top_artist_names
        assert "Unknown Artist" not in top_artist_names
        assert "ALLEYCVT" in top_artist_names
        assert "Martin Garrix" in top_artist_names

        # Placeholder titles ("ID", "ID-ID", "Unreleased") excluded from top_songs
        assert len(wrapped.top_songs) == 1
        assert wrapped.top_songs[0].artist == "Martin Garrix"
        assert wrapped.top_songs[0].title == "High On Life"


# ---------------------------------------------------------------------------
# 3. --reclassify (offline & mocked online)
# ---------------------------------------------------------------------------


def _create_legacy_db_with_case_dup_genres(db_path: Path) -> None:
    """Create a DB mimicking pre-PR#5 / pre-PR#10 wrapped.db (no COLLATE NOCASE on genres)."""
    conn = sqlite3.connect(str(db_path))
    conn.executescript(
        """
        CREATE TABLE videos (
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
        CREATE TABLE listens (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            video_id TEXT NOT NULL REFERENCES videos(video_id) ON DELETE CASCADE,
            listened_at TEXT NOT NULL,
            estimated_seconds INTEGER NOT NULL,
            source_header TEXT,
            UNIQUE(video_id, listened_at)
        );
        CREATE TABLE tracks (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            video_id TEXT NOT NULL REFERENCES videos(video_id) ON DELETE CASCADE,
            start_seconds INTEGER NOT NULL DEFAULT 0,
            artist TEXT NOT NULL,
            title TEXT NOT NULL,
            remix_artist TEXT,
            UNIQUE(video_id, start_seconds, artist, title)
        );
        CREATE TABLE genres (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            artist TEXT NOT NULL,
            track_title TEXT,
            tag TEXT NOT NULL,
            weight REAL NOT NULL DEFAULT 1.0,
            UNIQUE(artist, track_title, tag)
        );
        CREATE TABLE artist_genre_lookups (
            artist_key TEXT PRIMARY KEY,
            looked_up_at TEXT NOT NULL
        );
        CREATE TABLE comments_cache (
            video_id TEXT PRIMARY KEY,
            comments_json TEXT NOT NULL,
            fetched_at TEXT NOT NULL
        );
        CREATE TABLE meta (
            key TEXT PRIMARY KEY,
            value TEXT NOT NULL
        );
        """
    )
    conn.commit()
    conn.close()


def test_reclassify_offline_demotes_false_positives_cleans_topic_and_dedups_genres(
    tmp_path: Path,
) -> None:
    db = tmp_path / "legacy_offline.db"
    _create_legacy_db_with_case_dup_genres(db)

    with get_connection(db) as conn:
        # 1) False positive live_set (MrBeast with "mix" in description)
        conn.execute(
            """
            INSERT INTO videos (
                video_id, title, description, channel_title, category_id,
                duration_seconds, classification, event_name, performing_djs_json,
                youtube_fetched, gemini_fetched
            ) VALUES (
                'FpMrBeast01', '$250,000 Hunger Games In Real Life',
                'A wild mix recorded live for our festival challenge!',
                'MrBeast', NULL, 2400, 'live_set',
                '$250,000 Hunger Games', '["MrBeast"]', 1, 1
            )
            """
        )
        conn.execute(
            """
            INSERT INTO tracks (video_id, start_seconds, artist, title, remix_artist)
            VALUES ('FpMrBeast01', 0, 'MrBeast', 'Challenge 1', NULL)
            """
        )

        # 2) Valid live_set already gemini_fetched=1 (must stay preserved!)
        conn.execute(
            """
            INSERT INTO videos (
                video_id, title, description, channel_title, category_id,
                duration_seconds, classification, event_name, performing_djs_json,
                youtube_fetched, gemini_fetched
            ) VALUES (
                'ValidSet001', 'MARTIN GARRIX LIVE @ RED ROCKS 2025',
                'Official full set', 'Martin Garrix', NULL, 7175, 'live_set',
                'Red Rocks 2025', '["Martin Garrix"]', 1, 1
            )
            """
        )
        conn.execute(
            """
            INSERT INTO tracks (video_id, start_seconds, artist, title, remix_artist)
            VALUES ('ValidSet001', 0, 'Martin Garrix', 'Carry You', NULL)
            """
        )

        # 3) Missed live_set currently 'other' -> should be promoted to 'live_set'
        conn.execute(
            """
            INSERT INTO videos (
                video_id, title, description, channel_title, category_id,
                duration_seconds, classification, youtube_fetched, gemini_fetched
            ) VALUES (
                'MissedSet01', 'The Chainsmokers - Live at Lost Lands 2026',
                '', 'The Chainsmokers', NULL, 3265, 'other', 1, 0
            )
            """
        )

        # 4) Existing yt_music with " - Topic" in tracks + UNIQUE collision pair
        conn.execute(
            """
            INSERT INTO videos (
                video_id, title, description, channel_title, category_id,
                duration_seconds, classification, youtube_fetched, gemini_fetched
            ) VALUES
                ('TopicVid001', 'Animals', '', 'Martin Garrix - Topic', NULL, 210, 'yt_music', 1, 0),
                ('TopicCol001', 'Levels', '', 'Avicii - Topic', NULL, 200, 'yt_music', 1, 0),
                ('PromoteYt01', 'Gold Skies', '', 'Sander van Doorn - Topic', NULL, 220, 'other', 1, 0)
            """
        )
        conn.execute(
            """
            INSERT INTO tracks (video_id, start_seconds, artist, title, remix_artist)
            VALUES
                ('TopicVid001', 0, 'Martin Garrix - Topic', 'Animals', NULL),
                ('TopicCol001', 0, 'Avicii - Topic', 'Levels', NULL),
                ('TopicCol001', 0, 'Avicii', 'Levels', NULL)
            """
        )

        # 5) Case-variant duplicate genres (pre-M2 table without COLLATE NOCASE)
        conn.execute(
            """
            INSERT INTO genres (artist, track_title, tag, weight) VALUES
                ('Martin Garrix', '', 'Progressive House', 0.4),
                ('MARTIN GARRIX', '', 'progressive house', 0.9),
                ('martin garrix', '', 'PROGRESSIVE HOUSE', 0.6),
                ('Martin Garrix', '', 'Electro House', 0.7)
            """
        )
        conn.execute(
            """
            INSERT INTO listens (video_id, listened_at, estimated_seconds, source_header)
            VALUES
                ('FpMrBeast01', '2026-04-01T10:00:00+00:00', 2400, 'YouTube'),
                ('ValidSet001', '2026-04-02T10:00:00+00:00', 3600, 'YouTube'),
                ('TopicVid001', '2026-04-03T10:00:00+00:00', 210, 'YouTube Music')
            """
        )

    stats = pipeline_mod.run_ingest(db_path=db, offline=True, reclassify=True)

    assert stats["offline"] is True
    assert stats["reclassified"] == 3  # FpMrBeast01, MissedSet01, PromoteYt01
    assert stats["topic_tracks_cleaned"] == 2  # TopicVid001 updated, TopicCol001 dup deleted
    assert stats["genre_dups_removed"] == 2  # 3 variants -> 1 kept

    with get_connection(db) as conn:
        # False positive demoted, stale tracks deleted, gemini_fetched cleared
        fp = conn.execute(
            "SELECT classification, gemini_fetched, performing_djs_json FROM videos WHERE video_id = 'FpMrBeast01'"
        ).fetchone()
        assert fp["classification"] == "other"
        assert fp["gemini_fetched"] == 0
        assert fp["performing_djs_json"] is None
        assert (
            conn.execute(
                "SELECT COUNT(*) FROM tracks WHERE video_id = 'FpMrBeast01'"
            ).fetchone()[0]
            == 0
        )

        # Valid live set untouched (preserved gemini_fetched=1, event_name, tracks)
        valid = conn.execute(
            "SELECT classification, gemini_fetched, event_name, performing_djs_json FROM videos WHERE video_id = 'ValidSet001'"
        ).fetchone()
        assert valid["classification"] == "live_set"
        assert valid["gemini_fetched"] == 1
        assert valid["event_name"] == "Red Rocks 2025"
        assert json.loads(valid["performing_djs_json"]) == ["Martin Garrix"]

        # Missed live set promoted
        missed = conn.execute(
            "SELECT classification, gemini_fetched, performing_djs_json FROM videos WHERE video_id = 'MissedSet01'"
        ).fetchone()
        assert missed["classification"] == "live_set"
        assert missed["gemini_fetched"] == 0
        assert json.loads(missed["performing_djs_json"]) == ["The Chainsmokers"]

        # Topic tracks cleaned & promoted yt_music has clean single-track row
        assert (
            conn.execute(
                "SELECT artist FROM tracks WHERE video_id = 'TopicVid001'"
            ).fetchone()["artist"]
            == "Martin Garrix"
        )
        avicii_rows = conn.execute(
            "SELECT artist FROM tracks WHERE video_id = 'TopicCol001'"
        ).fetchall()
        assert [r["artist"] for r in avicii_rows] == ["Avicii"]
        assert (
            conn.execute(
                "SELECT artist FROM tracks WHERE video_id = 'PromoteYt01'"
            ).fetchone()["artist"]
            == "Sander van Doorn"
        )

        # Genre duplicates removed, keeping highest weight (0.9)
        mg_prog = conn.execute(
            "SELECT artist, tag, weight FROM genres WHERE lower(artist) = 'martin garrix' AND lower(tag) = 'progressive house'"
        ).fetchall()
        assert len(mg_prog) == 1
        assert mg_prog[0]["weight"] == pytest.approx(0.9)


def test_reclassify_online_backfills_category_and_poisoned_stubs_preserving_gemini_and_genres(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    db = tmp_path / "reclassify_online.db"
    init_db(db)

    with get_connection(db) as conn:
        # 1) Pre-PR#5 live_set with category_id IS NULL (stays live_set, gemini_fetched=1 preserved)
        conn.execute(
            """
            INSERT INTO videos (
                video_id, title, description, channel_title, category_id,
                duration_seconds, classification, event_name, performing_djs_json,
                youtube_fetched, gemini_fetched
            ) VALUES (
                'KeepSet0001', 'ALESSO LIVE @ ULTRA EUROPE 2025',
                'Full set', 'Alesso', NULL, 5400, 'live_set',
                'Ultra Europe 2025', '["Alesso"]', 1, 1
            )
            """
        )
        # 2) Pre-PR#5 description-only match that turns out to be Science & Tech (category 28) -> demoted!
        conn.execute(
            """
            INSERT INTO videos (
                video_id, title, description, channel_title, category_id,
                duration_seconds, classification, event_name, performing_djs_json,
                youtube_fetched, gemini_fetched
            ) VALUES (
                'TechDesc001', 'Audio Engineering Deep Dive',
                'Analyzing Tomorrowland mainstage speaker arrays',
                'TechChannel', NULL, 3000, 'live_set',
                'Deep Dive', '["TechChannel"]', 1, 1
            )
            """
        )
        conn.execute(
            "INSERT INTO tracks (video_id, start_seconds, artist, title) VALUES ('TechDesc001', 0, 'TechChannel', 'Segment 1')"
        )
        # 3) Pre-C2 poisoned stub (youtube_fetched=1, duration=180, channel='Unknown') -> retried!
        conn.execute(
            """
            INSERT INTO videos (
                video_id, title, description, channel_title, category_id,
                duration_seconds, classification, youtube_fetched, gemini_fetched
            ) VALUES (
                'PoisonStb01', 'PoisonStb01', '', 'Unknown', '10',
                180, 'other', 1, 0
            )
            """
        )
        # 4) Already has valid category_id and real metadata -> should NOT be refetched
        conn.execute(
            """
            INSERT INTO videos (
                video_id, title, description, channel_title, category_id,
                duration_seconds, classification, youtube_fetched, gemini_fetched
            ) VALUES (
                'Healthy0001', 'Normal Vlog', '', 'Vlogger', '22',
                600, 'other', 1, 0
            )
            """
        )
        # Cached genre must be preserved
        conn.execute(
            "INSERT INTO genres (artist, track_title, tag, weight) VALUES ('Alesso', '', 'Progressive House', 1.0)"
        )

    fetched_ids_seen: list[str] = []

    def fake_fetch_videos(video_ids: list[str], api_key: str, **kw: Any) -> dict[str, dict[str, Any]]:
        fetched_ids_seen.extend(video_ids)
        return {
            "KeepSet0001": {
                "title": "ALESSO LIVE @ ULTRA EUROPE 2025",
                "description": "Full set",
                "channel_title": "Alesso",
                "category_id": "10",
                "duration_seconds": 5400,
                "thumbnail_url": None,
            },
            "TechDesc001": {
                "title": "Audio Engineering Deep Dive",
                "description": "Analyzing Tomorrowland mainstage speaker arrays",
                "channel_title": "TechChannel",
                "category_id": "28",
                "duration_seconds": 3000,
                "thumbnail_url": None,
            },
            "PoisonStb01": {
                "title": "Tiësto - Adagio For Strings",
                "description": "",
                "channel_title": "Tiësto - Topic",
                "category_id": "10",
                "duration_seconds": 225,
                "thumbnail_url": None,
            },
        }

    genre_calls: list[str] = []
    monkeypatch.setenv("YOUTUBE_API_KEY", "fake-yt-key")
    monkeypatch.delenv("GEMINI_API_KEY", raising=False)
    monkeypatch.setattr(pipeline_mod, "fetch_videos", fake_fetch_videos)
    monkeypatch.setattr(pipeline_mod, "fetch_top_comments", lambda vid, key, **kw: [])
    monkeypatch.setattr(
        pipeline_mod,
        "fetch_artist_tags",
        lambda artist, **kw: (genre_calls.append(artist), [])[1],
    )

    stats = pipeline_mod.run_ingest(db_path=db, offline=False, reclassify=True)

    # Backfilled NULL category_id rows + poisoned stub, skipped Healthy0001
    assert sorted(fetched_ids_seen) == ["KeepSet0001", "PoisonStb01", "TechDesc001"]
    assert stats["youtube_fetched"] == 3
    assert stats["reclassified"] == 2  # TechDesc001 -> other, PoisonStb01 -> yt_music

    with get_connection(db) as conn:
        # KeepSet0001 backfilled category_id='10' while preserving gemini_fetched=1 & event_name
        keep = conn.execute(
            "SELECT category_id, classification, gemini_fetched, event_name, performing_djs_json FROM videos WHERE video_id = 'KeepSet0001'"
        ).fetchone()
        assert keep["category_id"] == "10"
        assert keep["classification"] == "live_set"
        assert keep["gemini_fetched"] == 1
        assert keep["event_name"] == "Ultra Europe 2025"
        assert json.loads(keep["performing_djs_json"]) == ["Alesso"]

        # TechDesc001 demoted via category_id='28', stale tracks removed
        tech = conn.execute(
            "SELECT category_id, classification, gemini_fetched FROM videos WHERE video_id = 'TechDesc001'"
        ).fetchone()
        assert tech["category_id"] == "28"
        assert tech["classification"] == "other"
        assert tech["gemini_fetched"] == 0
        assert (
            conn.execute(
                "SELECT COUNT(*) FROM tracks WHERE video_id = 'TechDesc001'"
            ).fetchone()[0]
            == 0
        )

        # PoisonStb01 recovered -> yt_music with clean track row
        stub = conn.execute(
            "SELECT classification, duration_seconds, channel_title FROM videos WHERE video_id = 'PoisonStb01'"
        ).fetchone()
        assert stub["classification"] == "yt_music"
        assert stub["duration_seconds"] == 225
        assert (
            conn.execute(
                "SELECT artist, title FROM tracks WHERE video_id = 'PoisonStb01'"
            ).fetchone()["artist"]
            == "Tiësto"
        )

        # Cached Alesso genre preserved & not re-fetched
        assert "Alesso" not in genre_calls
        assert (
            conn.execute(
                "SELECT COUNT(*) FROM genres WHERE artist = 'Alesso'"
            ).fetchone()[0]
            == 1
        )


# ---------------------------------------------------------------------------
# 4. --reparse-sets (online success, Gemini failure safety, offline safety)
# ---------------------------------------------------------------------------


def test_reparse_sets_replaces_heuristic_tracks_preserves_genres_and_survives_errors(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    db = tmp_path / "reparse.db"
    init_db(db)

    with get_connection(db) as conn:
        # Two live sets previously marked gemini_fetched=1 with noisy heuristic parses
        conn.execute(
            """
            INSERT INTO videos (
                video_id, title, description, channel_title, category_id,
                duration_seconds, classification, event_name, performing_djs_json,
                youtube_fetched, gemini_fetched
            ) VALUES
                ('ReparseOk01', 'MARTIN GARRIX LIVE @ RED ROCKS 2025',
                 '00:00 Intro\n05:00 Carry You', 'Martin Garrix', '10',
                 7175, 'live_set', 'Old Event', '["MARTIN GARRIX LIVE"]', 1, 1),
                ('ReparseErr1', 'JOHN SUMMIT LIVE @ LOLLAPALOOZA CHICAGO 2026',
                 '00:00 Where You Are', 'John Summit', '10',
                 5424, 'live_set', 'Keep Me Intact', '["John Summit"]', 1, 1)
            """
        )
        conn.execute(
            """
            INSERT INTO tracks (video_id, start_seconds, artist, title) VALUES
                ('ReparseOk01', 0, 'MARTIN GARRIX LIVE', 'Old Heuristic Junk'),
                ('ReparseErr1', 0, 'John Summit', 'Existing Track')
            """
        )
        # Cached genre for Martin Garrix (must NOT be re-queried!)
        conn.execute(
            "INSERT INTO genres (artist, track_title, tag, weight) VALUES ('Martin Garrix', '', 'Progressive House', 1.0)"
        )

    def fake_parse_live_set(**kw: Any) -> dict[str, Any]:
        vid = kw.get("video_id")
        if vid == "ReparseOk01":
            return {
                "performing_djs": ["Martin Garrix"],
                "event_name": "Red Rocks 2025",
                "tracks": [
                    {
                        "start_seconds": 0,
                        "artist": "Martin Garrix",
                        "title": "Carry You",
                        "remix_artist": None,
                    },
                    {
                        "start_seconds": 300,
                        "artist": "Third Party",
                        "title": "Free",
                        "remix_artist": None,
                    },
                ],
                "from_gemini": True,
            }
        # Simulate Gemini failure falling back to heuristic (from_gemini=False)
        return {
            "performing_djs": ["Should Not Overwrite"],
            "event_name": "Should Not Overwrite",
            "tracks": [],
            "from_gemini": False,
        }

    genre_lookups: list[str] = []

    def fake_fetch_artist_tags(artist: str, **kw: Any) -> list[tuple[str, float]]:
        genre_lookups.append(artist)
        return [("Progressive House", 0.9)]

    monkeypatch.setenv("YOUTUBE_API_KEY", "fake-yt-key")
    monkeypatch.setenv("GEMINI_API_KEY", "fake-gemini-key")
    monkeypatch.setattr(pipeline_mod, "create_genai_client", lambda key: object())
    monkeypatch.setattr(pipeline_mod, "fetch_top_comments", lambda vid, key, **kw: [])
    monkeypatch.setattr(pipeline_mod, "parse_live_set", fake_parse_live_set)
    monkeypatch.setattr(pipeline_mod, "fetch_artist_tags", fake_fetch_artist_tags)

    with caplog.at_level(logging.WARNING, logger="ingest.pipeline"):
        stats = pipeline_mod.run_ingest(db_path=db, offline=False, reparse_sets=True)

    assert stats["live_sets_parsed"] == 1
    assert any("ReparseErr1" in rec.message for rec in caplog.records)

    with get_connection(db) as conn:
        # ReparseOk01 was cleanly replaced with authoritative Gemini parse
        ok_vid = conn.execute(
            "SELECT event_name, performing_djs_json, gemini_fetched FROM videos WHERE video_id = 'ReparseOk01'"
        ).fetchone()
        assert ok_vid["event_name"] == "Red Rocks 2025"
        assert json.loads(ok_vid["performing_djs_json"]) == ["Martin Garrix"]
        assert ok_vid["gemini_fetched"] == 1
        ok_tracks = [
            (r["artist"], r["title"])
            for r in conn.execute(
                "SELECT artist, title FROM tracks WHERE video_id = 'ReparseOk01' ORDER BY start_seconds"
            )
        ]
        assert ok_tracks == [("Martin Garrix", "Carry You"), ("Third Party", "Free")]

        # ReparseErr1 remained completely intact when Gemini failed
        err_vid = conn.execute(
            "SELECT event_name, performing_djs_json, gemini_fetched FROM videos WHERE video_id = 'ReparseErr1'"
        ).fetchone()
        assert err_vid["event_name"] == "Keep Me Intact"
        assert json.loads(err_vid["performing_djs_json"]) == ["John Summit"]
        assert err_vid["gemini_fetched"] == 1
        err_tracks = [
            (r["artist"], r["title"])
            for r in conn.execute(
                "SELECT artist, title FROM tracks WHERE video_id = 'ReparseErr1'"
            )
        ]
        assert err_tracks == [("John Summit", "Existing Track")]

    # Already-cached "Martin Garrix" skipped; newly discovered "Third Party" fetched
    assert "Martin Garrix" not in genre_lookups
    assert "Third Party" in genre_lookups


def test_reparse_sets_offline_preserves_existing_gemini_fetched_rows(
    tmp_path: Path,
) -> None:
    db = tmp_path / "reparse_offline.db"
    init_db(db)

    with get_connection(db) as conn:
        conn.execute(
            """
            INSERT INTO videos (
                video_id, title, description, channel_title, category_id,
                duration_seconds, classification, event_name, performing_djs_json,
                youtube_fetched, gemini_fetched
            ) VALUES (
                'OfflineSet1', 'ALESSO LIVE @ RED ROCKS 2025', '', 'Alesso', '10',
                4000, 'live_set', 'Original Event', '["Alesso"]', 1, 1
            )
            """
        )
        conn.execute(
            "INSERT INTO tracks (video_id, start_seconds, artist, title) VALUES ('OfflineSet1', 0, 'Alesso', 'Heroes')"
        )

    stats = pipeline_mod.run_ingest(db_path=db, offline=True, reparse_sets=True)
    assert stats["live_sets_parsed"] == 0

    with get_connection(db) as conn:
        row = conn.execute(
            "SELECT event_name, gemini_fetched FROM videos WHERE video_id = 'OfflineSet1'"
        ).fetchone()
        assert row["event_name"] == "Original Event"
        assert row["gemini_fetched"] == 1
        assert (
            conn.execute(
                "SELECT COUNT(*) FROM tracks WHERE video_id = 'OfflineSet1'"
            ).fetchone()[0]
            == 1
        )


def test_cli_reclassify_and_reparse_flags_work_on_existing_db(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    db = tmp_path / "cli_maint.db"
    init_db(db)
    with get_connection(db) as conn:
        conn.execute(
            """
            INSERT INTO videos (
                video_id, title, description, channel_title, category_id,
                duration_seconds, classification, youtube_fetched, gemini_fetched
            ) VALUES (
                'CliSet00001', 'The Chainsmokers - Live at Lost Lands 2026', '',
                'The Chainsmokers', '10', 3200, 'other', 1, 0
            )
            """
        )

    monkeypatch.delenv("WATCH_HISTORY_PATH", raising=False)
    runner = CliRunner()
    res = runner.invoke(
        cli_mod.main, ["--offline", "--reclassify", "--db", str(db)]
    )
    assert res.exit_code == 0, res.output
    payload = json.loads(res.output)
    assert payload["reclassified"] == 1
    assert payload["live_sets_parsed"] == 1
