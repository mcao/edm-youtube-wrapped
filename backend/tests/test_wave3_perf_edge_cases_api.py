"""Targeted tests for Wave 3 backend improvements (M1–M4, M6, L2–L5)."""

from __future__ import annotations

import json
import logging
import sqlite3
import sys
import types as pytypes
from pathlib import Path
from typing import Any

import httpx
import pytest
from fastapi.testclient import TestClient

from app.db import connect, get_connection, init_db
from app.main import app
from app.stats import build_wrapped
from ingest import gemini as gemini_mod
from ingest import genres as genres_mod
from ingest import pipeline as pipeline_mod
from ingest.parse_history import extract_video_id, load_watch_history
from ingest.youtube import parse_iso_duration


def _write_json(path: Path, data: Any) -> Path:
    path.write_text(json.dumps(data), encoding="utf-8")
    return path


def _install_fake_genai_tracker(
    monkeypatch: pytest.MonkeyPatch,
    response_factory: Any,
) -> dict[str, Any]:
    state: dict[str, Any] = {
        "client_inits": 0,
        "models_called": [],
        "client_instances": [],
    }

    class FakeModels:
        def __init__(self, owner: Any) -> None:
            self._owner = owner

        def generate_content(self, *, model: str, contents: Any, config: Any) -> Any:
            state["models_called"].append(model)
            state["client_instances"].append(self._owner)
            res = response_factory(model=model, contents=contents, config=config)
            if isinstance(res, Exception):
                raise res
            return pytypes.SimpleNamespace(text=res)

    class FakeClient:
        def __init__(self, *, api_key: str) -> None:
            state["client_inits"] += 1
            self.api_key = api_key
            self.models = FakeModels(self)

    class FakeGenerateContentConfig:
        def __init__(self, **kwargs: Any) -> None:
            for k, v in kwargs.items():
                setattr(self, k, v)

    fake_types = pytypes.SimpleNamespace(GenerateContentConfig=FakeGenerateContentConfig)
    fake_genai = pytypes.SimpleNamespace(Client=FakeClient, types=fake_types)

    import google

    monkeypatch.setattr(google, "genai", fake_genai, raising=False)
    monkeypatch.setitem(sys.modules, "google.genai", fake_genai)
    monkeypatch.setitem(sys.modules, "google.genai.types", fake_types)
    return state


# ---------------------------------------------------------------------------
# M1: Configurable models, logging without secret leaks, WATCH_HISTORY_PATH
# ---------------------------------------------------------------------------


def test_m1_gemini_model_env_overrides_read_at_call_time(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.delenv("GEMINI_MODEL", raising=False)
    monkeypatch.delenv("GEMINI_GENRE_MODEL", raising=False)

    assert gemini_mod.resolve_gemini_model() == gemini_mod.DEFAULT_GEMINI_MODEL
    assert gemini_mod.resolve_gemini_genre_model() == gemini_mod.DEFAULT_GEMINI_LITE_MODEL

    monkeypatch.setenv("GEMINI_MODEL", "gemini-custom-flash")
    monkeypatch.setenv("GEMINI_GENRE_MODEL", "gemini-custom-lite")

    def factory(*, model: str, contents: Any, config: Any) -> str:
        if "untrusted_video_metadata" in contents:
            return json.dumps(
                {"performing_djs": ["DJ X"], "event_name": "Fest", "tracks": []}
            )
        return json.dumps({"tags": [{"tag": "Techno", "weight": 0.9}]})

    tracker = _install_fake_genai_tracker(monkeypatch, factory)

    res = gemini_mod.parse_live_set(
        title="DJ X @ Fest",
        description="",
        timestamp_text="",
        api_key="super-secret-gemini-key",
    )
    assert res["from_gemini"] is True

    tags = genres_mod.fetch_gemini_artist_tags(
        "DJ X", api_key="super-secret-gemini-key"
    )
    assert tags == [("Techno", 0.9)]
    assert tracker["models_called"] == ["gemini-custom-flash", "gemini-custom-lite"]


def test_m1_error_logging_includes_safe_context_and_no_secrets(
    monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    secret = "AIzaSySUPERSECRETKEY12345"
    _install_fake_genai_tracker(
        monkeypatch, lambda **kw: RuntimeError("upstream 503 unavailable")
    )

    with caplog.at_level(logging.WARNING):
        gemini_mod.parse_live_set(
            title="Charlotte @ Awakenings",
            description="",
            timestamp_text="",
            api_key=secret,
            video_id="VidLogTest1",
        )
        genres_mod.fetch_gemini_artist_tags("Charlotte de Witte", api_key=secret)

        # Trigger unexpected error in MusicBrainz lookup
        def boom_handler(request: httpx.Request) -> httpx.Response:
            raise ValueError("unexpected decode error")

        monkeypatch.setattr(genres_mod, "_mb_throttle", lambda: None)
        with httpx.Client(transport=httpx.MockTransport(boom_handler)) as client:
            assert genres_mod.fetch_musicbrainz_artist_tags("MB Error Artist", client=client) == []

    log_text = caplog.text
    assert "VidLogTest1" in log_text
    assert "Charlotte de Witte" in log_text
    assert "MB Error Artist" in log_text
    assert "RuntimeError" in log_text
    assert "ValueError" in log_text
    assert secret not in log_text


def test_m1_watch_history_path_env_and_forced_offline_warning(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    custom_history = _write_json(
        tmp_path / "custom-history.json",
        [
            {
                "header": "YouTube Music",
                "title": "Watched Custom Track",
                "titleUrl": "https://music.youtube.com/watch?v=CustomVid01",
                "time": "2026-03-01T12:00:00Z",
            }
        ],
    )
    db_file = tmp_path / "env_path.db"
    monkeypatch.setenv("WATCH_HISTORY_PATH", str(custom_history))
    monkeypatch.delenv("YOUTUBE_API_KEY", raising=False)
    monkeypatch.delenv("GEMINI_API_KEY", raising=False)

    with caplog.at_level(logging.WARNING):
        stats = pipeline_mod.run_ingest(input_path=None, db_path=db_file, year=2026)

    assert stats["input"] == str(custom_history)
    assert stats["offline"] is True
    assert stats["unique_videos"] == 1
    assert "YOUTUBE_API_KEY" in caplog.text

    # --fixture must still use FIXTURE_HISTORY even when WATCH_HISTORY_PATH is set
    fixture_db = tmp_path / "fixture.db"
    fixture_stats = pipeline_mod.run_ingest(
        input_path=None, db_path=fixture_db, year=2026, use_fixture=True
    )
    assert fixture_stats["input"] == str(pipeline_mod.FIXTURE_HISTORY)


# ---------------------------------------------------------------------------
# M2: Client reuse, negative caching, index, and case-insensitive genres
# ---------------------------------------------------------------------------


def test_m2_reuses_single_http_and_genai_clients_and_negative_caches_safely(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    history = _write_json(
        tmp_path / "watch-history.json",
        [
            {
                "header": "YouTube",
                "title": "Watched Set 1",
                "titleUrl": "https://www.youtube.com/watch?v=LiveReuse01",
                "time": "2026-04-01T10:00:00Z",
            },
            {
                "header": "YouTube",
                "title": "Watched Set 2",
                "titleUrl": "https://www.youtube.com/watch?v=LiveReuse02",
                "time": "2026-04-01T12:00:00Z",
            },
        ],
    )
    db_file = tmp_path / "reuse.db"
    monkeypatch.setenv("YOUTUBE_API_KEY", "yt-key")
    monkeypatch.setenv("GEMINI_API_KEY", "gem-key")

    seen_http_clients: list[int] = []

    def fake_fetch_videos(ids: list[str], key: str, *, client: httpx.Client | None = None) -> dict[str, Any]:
        assert client is not None
        seen_http_clients.append(id(client))
        return {
            vid: {
                "title": f"DJ @ Fest {vid} Live Set",
                "description": "",
                "channel_title": "Festival",
                "category_id": "10",
                "duration_seconds": 3600,
                "thumbnail_url": None,
            }
            for vid in ids
        }

    def fake_fetch_comments(vid: str, key: str, *, client: httpx.Client | None = None) -> list[str]:
        assert client is not None
        seen_http_clients.append(id(client))
        return []

    artist_calls: list[str] = []

    def fake_fetch_artist_tags(
        artist: str,
        *,
        client: httpx.Client | None = None,
        gemini_client: Any = None,
        status: dict[str, bool] | None = None,
        **kwargs: Any,
    ) -> list[tuple[str, float]]:
        assert client is not None
        assert gemini_client is not None
        seen_http_clients.append(id(client))
        artist_calls.append(artist)
        if artist == "Unresolvable Artist":
            if status is not None:
                status["ok"] = True
            return []
        if artist == "Transient Error Artist":
            if status is not None:
                status["ok"] = False
            return []
        return [("Techno", 0.9)]

    def genai_factory(*, model: str, contents: Any, config: Any) -> str:
        if "LiveReuse01" in contents:
            return json.dumps(
                {
                    "performing_djs": ["DJ A"],
                    "event_name": "Fest 1",
                    "tracks": [
                        {"start_seconds": 0, "artist": "Known Artist", "title": "T1", "remix_artist": None},
                        {"start_seconds": 300, "artist": "Unresolvable Artist", "title": "T2", "remix_artist": None},
                    ],
                }
            )
        return json.dumps(
            {
                "performing_djs": ["DJ B"],
                "event_name": "Fest 2",
                "tracks": [
                    {"start_seconds": 0, "artist": "Transient Error Artist", "title": "T3", "remix_artist": None},
                ],
            }
        )

    tracker = _install_fake_genai_tracker(monkeypatch, genai_factory)
    monkeypatch.setattr(pipeline_mod, "fetch_videos", fake_fetch_videos)
    monkeypatch.setattr(pipeline_mod, "fetch_top_comments", fake_fetch_comments)
    monkeypatch.setattr(pipeline_mod, "fetch_artist_tags", fake_fetch_artist_tags)

    # Run 1
    pipeline_mod.run_ingest(input_path=history, db_path=db_file, year=2026)

    # All HTTP calls in run 1 reused a single httpx.Client; Gemini reused a single genai.Client
    assert len(set(seen_http_clients)) == 1
    assert tracker["client_inits"] == 1
    assert len({id(c) for c in tracker["client_instances"]}) == 1
    assert sorted(artist_calls) == ["Known Artist", "Transient Error Artist", "Unresolvable Artist"]

    with get_connection(db_file) as conn:
        neg_keys = {
            r["artist_key"]
            for r in conn.execute("SELECT artist_key FROM artist_genre_lookups")
        }
        # Only the genuinely empty online lookup is negative-cached, NOT the transient failure!
        assert neg_keys == {"unresolvable artist"}

    # Run 2: Unresolvable Artist is skipped; Transient Error Artist IS retried!
    artist_calls.clear()
    pipeline_mod.run_ingest(input_path=history, db_path=db_file, year=2026)
    assert artist_calls == ["Transient Error Artist"]


def test_m2_offline_run_does_not_negative_cache_artists(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    history = _write_json(
        tmp_path / "watch-history.json",
        [
            {
                "header": "YouTube Music",
                "title": "Watched Mystery Artist - Mystery Song",
                "titleUrl": "https://music.youtube.com/watch?v=OffNegVid01",
                "time": "2026-04-01T10:00:00Z",
            }
        ],
    )
    db_file = tmp_path / "offline_no_neg.db"
    monkeypatch.delenv("YOUTUBE_API_KEY", raising=False)
    monkeypatch.delenv("GEMINI_API_KEY", raising=False)

    pipeline_mod.run_ingest(input_path=history, db_path=db_file, year=2026, offline=True)
    with get_connection(db_file) as conn:
        count = conn.execute("SELECT COUNT(*) FROM artist_genre_lookups").fetchone()[0]
        assert count == 0


def test_m2_index_cascade_and_case_insensitive_genre_dedup(tmp_path: Path) -> None:
    db_file = init_db(tmp_path / "schema_check.db")
    conn = connect(db_file)
    try:
        indexes = {
            row["name"]
            for row in conn.execute("PRAGMA index_list(videos)")
        }
        assert "idx_videos_classification" in indexes

        # Case-insensitive conflict on genres table (COLLATE NOCASE)
        conn.execute(
            "INSERT INTO genres (artist, track_title, tag, weight) VALUES ('Fred Again..', '', 'House', 1.0)"
        )
        conn.execute(
            """
            INSERT INTO genres (artist, track_title, tag, weight) VALUES ('Fred again..', '', 'house', 0.8)
            ON CONFLICT(artist, track_title, tag) DO UPDATE SET weight=excluded.weight
            """
        )
        rows = conn.execute("SELECT artist, tag, weight FROM genres").fetchall()
        assert len(rows) == 1
        assert rows[0]["weight"] == pytest.approx(0.8)

        # L5: ON DELETE CASCADE removes listens and tracks when video is deleted
        conn.execute(
            """
            INSERT INTO videos (video_id, title, classification, duration_seconds)
            VALUES ('CascadeVid1', 'Test Set', 'live_set', 3600)
            """
        )
        conn.execute(
            "INSERT INTO listens (video_id, listened_at, estimated_seconds) VALUES ('CascadeVid1', '2026-01-01T00:00:00+00:00', 3600)"
        )
        conn.execute(
            "INSERT INTO tracks (video_id, start_seconds, artist, title) VALUES ('CascadeVid1', 0, 'Artist', 'Title')"
        )
        conn.execute("DELETE FROM videos WHERE video_id = 'CascadeVid1'")
        assert conn.execute("SELECT COUNT(*) FROM listens").fetchone()[0] == 0
        assert conn.execute("SELECT COUNT(*) FROM tracks").fetchone()[0] == 0
    finally:
        conn.close()

    # Defensive dedup in stats.py on an older DB without COLLATE NOCASE
    legacy_db = tmp_path / "legacy_genres.db"
    lconn = sqlite3.connect(str(legacy_db))
    lconn.row_factory = sqlite3.Row
    try:
        lconn.executescript(
            """
            CREATE TABLE videos (
                video_id TEXT PRIMARY KEY,
                title TEXT NOT NULL,
                description TEXT,
                channel_title TEXT,
                category_id TEXT,
                duration_seconds INTEGER,
                thumbnail_url TEXT,
                classification TEXT NOT NULL,
                event_name TEXT,
                performing_djs_json TEXT,
                enriched_at TEXT,
                youtube_fetched INTEGER NOT NULL DEFAULT 0,
                gemini_fetched INTEGER NOT NULL DEFAULT 0
            );
            CREATE TABLE listens (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                video_id TEXT NOT NULL,
                listened_at TEXT NOT NULL,
                estimated_seconds INTEGER NOT NULL,
                source_header TEXT
            );
            CREATE TABLE tracks (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                video_id TEXT NOT NULL,
                start_seconds INTEGER NOT NULL DEFAULT 0,
                artist TEXT NOT NULL,
                title TEXT NOT NULL,
                remix_artist TEXT
            );
            CREATE TABLE genres (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                artist TEXT NOT NULL,
                track_title TEXT,
                tag TEXT NOT NULL,
                weight REAL NOT NULL DEFAULT 1.0
            );
            CREATE TABLE meta (key TEXT PRIMARY KEY, value TEXT NOT NULL);
            """
        )
        lconn.execute(
            "INSERT INTO videos (video_id, title, classification, duration_seconds, performing_djs_json) VALUES ('V1', 'Set', 'live_set', 3600, '[]')"
        )
        lconn.execute(
            "INSERT INTO listens (video_id, listened_at, estimated_seconds) VALUES ('V1', '2026-01-01T10:00:00+00:00', 3600)"
        )
        lconn.execute(
            "INSERT INTO tracks (video_id, start_seconds, artist, title) VALUES ('V1', 0, 'Fred again..', 'Delilah')"
        )
        # Duplicate mixed-case rows for Deep House should NOT turn Deep House into 2.0 vs UK Garage 1.0
        lconn.execute("INSERT INTO genres (artist, track_title, tag, weight) VALUES ('Fred Again..', '', 'Deep House', 1.0)")
        lconn.execute("INSERT INTO genres (artist, track_title, tag, weight) VALUES ('Fred again..', '', 'Deep House', 1.0)")
        lconn.execute("INSERT INTO genres (artist, track_title, tag, weight) VALUES ('Fred Again..', '', 'UK Garage', 1.0)")
        lconn.commit()

        wrapped = build_wrapped(lconn, "live_sets")
        by_genre = {g.genre: g for g in wrapped.top_genres}
        assert by_genre["Deep House"].share == pytest.approx(0.5)
        assert by_genre["UK Garage"].share == pytest.approx(0.5)
        # Default year fallback when meta has no wrapped_year
        assert wrapped.summary.year == 2026
    finally:
        lconn.close()


# ---------------------------------------------------------------------------
# M3 & L3: Parsing edge cases, YT Music priority, Topic stripping, DJ dedup
# ---------------------------------------------------------------------------


def test_m3_extract_video_id_host_security_and_shorts_live() -> None:
    # Supported URL forms
    assert extract_video_id("https://www.youtube.com/shorts/abcdefghijk") == "abcdefghijk"
    assert extract_video_id("https://youtube.com/shorts/abcdefghijk?feature=share") == "abcdefghijk"
    assert extract_video_id("https://www.youtube.com/live/abcdefghijk") == "abcdefghijk"
    assert extract_video_id("https://m.youtube.com/watch?v=abcdefghijk") == "abcdefghijk"
    assert extract_video_id("https://music.youtube.com/watch?v=abcdefghijk") == "abcdefghijk"
    assert extract_video_id("https://youtu.be/abcdefghijk?t=42") == "abcdefghijk"

    # Spoofed / non-YouTube hosts MUST be rejected
    assert extract_video_id("https://notyoutube.com/watch?v=abcdefghijk") is None
    assert extract_video_id("https://youtube.com.evil.com/watch?v=abcdefghijk") is None
    assert extract_video_id("https://evil.com/youtube.com/watch?v=abcdefghijk") is None
    assert extract_video_id("https://notyoutu.be/abcdefghijk") is None
    assert extract_video_id("javascript://youtube.com/watch?v=abcdefghijk") is None


def test_m3_mixed_naive_and_aware_timestamps_sort_cleanly(tmp_path: Path) -> None:
    history = _write_json(
        tmp_path / "mixed_tz.json",
        [
            {
                "header": "YouTube",
                "title": "Watched Aware Plus2",
                "titleUrl": "https://www.youtube.com/watch?v=TzAware0001",
                "time": "2026-05-01T14:05:00+02:00",  # 12:05 UTC
            },
            {
                "header": "YouTube",
                "title": "Watched Naive UTC",
                "titleUrl": "https://www.youtube.com/watch?v=TzNaive0002",
                "time": "2026-05-01T12:00:00",  # 12:00 UTC
            },
            {
                "header": "YouTube",
                "title": "Watched Zulu",
                "titleUrl": "https://www.youtube.com/watch?v=TzZulu00003",
                "time": "2026-05-01T12:10:00Z",  # 12:10 UTC
            },
        ],
    )
    entries = load_watch_history(history, year=2026)
    assert [e.video_id for e in entries] == ["TzNaive0002", "TzAware0001", "TzZulu00003"]
    assert all(e.listened_at.tzinfo is not None for e in entries)
    assert entries[0].estimated_seconds == 300
    assert entries[1].estimated_seconds == 300


def test_m3_iso_duration_supports_days() -> None:
    assert parse_iso_duration("P1DT2H3M4S") == 86400 + 7384
    assert parse_iso_duration("P2D") == 2 * 86400
    assert parse_iso_duration("PT0S") == 0
    assert parse_iso_duration("P") is None
    assert parse_iso_duration("PT") is None
    assert parse_iso_duration("P1DT") is None


def test_m3_yt_music_priority_and_topic_suffix_stripping_and_dj_dedup(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    history = _write_json(
        tmp_path / "watch-history.json",
        [
            # First watched on regular YouTube, THEN watched on YouTube Music
            {
                "header": "YouTube",
                "title": "Watched Delilah",
                "titleUrl": "https://www.youtube.com/watch?v=TopicSong01",
                "time": "2025-05-01T10:00:00Z",
            },
            {
                "header": "YouTube Music",
                "title": "Watched Delilah",
                "titleUrl": "https://music.youtube.com/watch?v=TopicSong01",
                "time": "2025-05-01T10:10:00Z",
            },
            {
                "header": "YouTube",
                "title": "Watched Set One",
                "titleUrl": "https://www.youtube.com/watch?v=LiveDjCas01",
                "time": "2025-05-02T10:00:00Z",
            },
            {
                "header": "YouTube",
                "title": "Watched Set Two",
                "titleUrl": "https://www.youtube.com/watch?v=LiveDjCas02",
                "time": "2025-05-03T10:00:00Z",
            },
        ],
    )
    db_file = tmp_path / "m3.db"
    monkeypatch.setenv("YOUTUBE_API_KEY", "yt-key")
    monkeypatch.setenv("GEMINI_API_KEY", "gem-key")

    monkeypatch.setattr(
        pipeline_mod,
        "fetch_videos",
        lambda ids, key, **kw: {
            "TopicSong01": {
                "title": "Delilah",
                "description": "",
                "channel_title": "Fred again.. - Topic",
                "category_id": None,  # Forces classification to rely on YT Music history_meta!
                "duration_seconds": 240,
                "thumbnail_url": None,
            },
            "LiveDjCas01": {
                "title": "Fred Again.. @ Boiler Room Live Set",
                "description": "",
                "channel_title": "Boiler Room",
                "category_id": "10",
                "duration_seconds": 3600,
                "thumbnail_url": None,
            },
            "LiveDjCas02": {
                "title": "Fred again.. @ Glastonbury Live Set",
                "description": "",
                "channel_title": "BBC",
                "category_id": "10",
                "duration_seconds": 3600,
                "thumbnail_url": None,
            },
        },
    )
    monkeypatch.setattr(pipeline_mod, "fetch_top_comments", lambda vid, key, **kw: [])
    monkeypatch.setattr(pipeline_mod, "fetch_artist_tags", lambda artist, **kw: [])

    def fake_parse(**kw: Any) -> dict[str, Any]:
        if kw.get("video_id") == "LiveDjCas01":
            return {
                "performing_djs": ["Fred Again.."],
                "event_name": "Boiler Room",
                "tracks": [{"start_seconds": 0, "artist": "Fred again..", "title": "Delilah", "remix_artist": None}],
                "from_gemini": True,
            }
        return {
            "performing_djs": ["Fred again.."],
            "event_name": "Glastonbury",
            "tracks": [],
            "from_gemini": True,
        }

    monkeypatch.setattr(pipeline_mod, "parse_live_set", fake_parse)

    pipeline_mod.run_ingest(input_path=history, db_path=db_file, year=2025)

    with get_connection(db_file) as conn:
        # TopicSong01 was classified as yt_music despite first watch being regular YouTube
        cls = conn.execute(
            "SELECT classification FROM videos WHERE video_id = 'TopicSong01'"
        ).fetchone()["classification"]
        assert cls == "yt_music"

        # " - Topic" was stripped so artist matches live set track
        yt_track_artist = conn.execute(
            "SELECT artist FROM tracks WHERE video_id = 'TopicSong01'"
        ).fetchone()["artist"]
        assert yt_track_artist == "Fred again.."

        wrapped = build_wrapped(conn, "combined")
        # Summary exposes persisted year (2025)
        assert wrapped.summary.year == 2025
        # Song merges across live_set and yt_music -> "both" badge
        delilah = next(s for s in wrapped.top_songs if s.title == "Delilah")
        assert delilah.badge == "both"
        assert delilah.play_count == 3  # 2 yt_music + 1 live_set
        # top_djs merges "Fred Again.." and "Fred again.." into one entry
        assert len(wrapped.top_djs) == 1
        assert wrapped.top_djs[0].set_count == 2
        assert wrapped.top_djs[0].listen_count == 2


def test_l3_heuristic_parse_strips_remix_case_insensitively() -> None:
    parsed = gemini_mod._heuristic_parse(
        title="DJ Test @ Club",
        description="",
        timestamp_text=(
            "00:00 Artist A - Track One (UPPER REMIX)\n"
            "04:00 Artist B - Track Two (MiXeD ReMiX)\n"
        ),
    )
    assert parsed["tracks"][0]["remix_artist"] == "UPPER"
    assert parsed["tracks"][1]["remix_artist"] == "MiXeD"


# ---------------------------------------------------------------------------
# M4: FastAPI health, CORS, lifespan, and SQLite error handling
# ---------------------------------------------------------------------------


def test_m4_api_health_no_db_path_and_cors_and_sqlite_error_handling(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    # 1) Missing DB: /api/health returns db_exists=False WITHOUT creating file or leaking db_path
    missing_db = tmp_path / "does_not_exist.db"
    monkeypatch.setenv("WRAPPED_DB_PATH", str(missing_db))

    with TestClient(app) as client:
        resp = client.get("/api/health")
        assert resp.status_code == 200
        body = resp.json()
        assert "db_path" not in body
        assert body["status"] == "ok"
        assert body["db_exists"] is False
        assert body["listen_count"] == 0
        assert not missing_db.exists()

        # CORS preflight: allow_credentials=False, allow_methods=["GET", "POST"]
        preflight = client.options(
            "/api/health",
            headers={
                "Origin": "http://localhost:5173",
                "Access-Control-Request-Method": "GET",
            },
        )
        assert preflight.headers.get("access-control-allow-credentials") is None
        assert preflight.headers.get("access-control-allow-methods") == "GET, POST"

    # 2) Corrupt DB: /api/health and /api/wrapped catch sqlite3.Error -> clean 503 JSON
    corrupt_db = tmp_path / "corrupt.db"
    corrupt_db.write_bytes(b"not a valid sqlite database file at all!")
    monkeypatch.setenv("WRAPPED_DB_PATH", str(corrupt_db))

    with TestClient(app, raise_server_exceptions=False) as client:
        h_resp = client.get("/api/health")
        assert h_resp.status_code == 503
        assert "detail" in h_resp.json()
        assert str(corrupt_db) not in h_resp.text

        w_resp = client.get("/api/wrapped?mode=live_sets")
        assert w_resp.status_code == 503
        assert "detail" in w_resp.json()
        assert str(corrupt_db) not in w_resp.text

    # 3) Valid DB: /api/health and /api/wrapped succeed with summary.year
    valid_db = tmp_path / "valid.db"
    pipeline_mod.run_ingest(db_path=valid_db, year=2026, use_fixture=True)
    monkeypatch.setenv("WRAPPED_DB_PATH", str(valid_db))

    with TestClient(app) as client:
        h_resp = client.get("/api/health")
        assert h_resp.status_code == 200
        h_body = h_resp.json()
        assert "db_path" not in h_body
        assert h_body["status"] == "ok"
        assert h_body["db_exists"] is True
        assert h_body["listen_count"] > 0

        w_resp = client.get("/api/wrapped?mode=combined")
        assert w_resp.status_code == 200
        w_body = w_resp.json()
        assert w_body["summary"]["year"] == 2026
