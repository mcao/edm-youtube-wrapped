"""End-to-end offline tests for pipeline idempotency, stats modes, and FastAPI routes."""

from __future__ import annotations

import json
import sqlite3
from pathlib import Path
from typing import Any

import pytest
from fastapi.testclient import TestClient

from app.db import connect, get_connection, init_db
from app.main import app
from app.stats import build_wrapped
from ingest import pipeline as pipeline_mod
from ingest.spotify_pipeline import run_spotify_ingest


def _table_counts(conn: sqlite3.Connection, tables: tuple[str, ...]) -> dict[str, int]:
    return {
        table: conn.execute(f"SELECT COUNT(*) FROM {table}").fetchone()[0]
        for table in tables
    }


def test_fixture_ingest_is_idempotent(tmp_path: Path) -> None:
    db = tmp_path / "idempotent.db"

    stats1 = pipeline_mod.run_ingest(db_path=db, year=2026, use_fixture=True)
    with get_connection(db) as conn:
        counts_after_first = _table_counts(
            conn, ("videos", "listens", "tracks", "genres", "comments_cache")
        )
        live_first = build_wrapped(conn, "live_sets").model_dump()
        combined_first = build_wrapped(conn, "combined").model_dump()

    assert counts_after_first["videos"] > 0
    assert counts_after_first["listens"] > 0
    assert counts_after_first["tracks"] > 0
    assert counts_after_first["genres"] > 0

    # Running ingest a second time against the same DB must not duplicate any rows
    stats2 = pipeline_mod.run_ingest(db_path=db, year=2026, use_fixture=True)
    with get_connection(db) as conn:
        counts_after_second = _table_counts(
            conn, ("videos", "listens", "tracks", "genres", "comments_cache")
        )
        live_second = build_wrapped(conn, "live_sets").model_dump()
        combined_second = build_wrapped(conn, "combined").model_dump()

    assert counts_after_second == counts_after_first
    assert stats1["unique_videos"] == stats2["unique_videos"]
    assert stats1["history_entries"] == stats2["history_entries"]
    assert live_second == live_first
    assert combined_second == combined_first


def test_spotify_fixture_ingest_is_idempotent(tmp_path: Path) -> None:
    db = tmp_path / "spotify_idempotent.db"

    run_spotify_ingest(use_fixture=True, db_path=db, year=2026, offline=True)
    with get_connection(db) as conn:
        counts_first = _table_counts(
            conn, ("spotify_tracks", "spotify_listens", "genres")
        )
        wrapped_first = build_wrapped(conn, "spotify").model_dump()

    run_spotify_ingest(use_fixture=True, db_path=db, year=2026, offline=True)
    with get_connection(db) as conn:
        counts_second = _table_counts(
            conn, ("spotify_tracks", "spotify_listens", "genres")
        )
        wrapped_second = build_wrapped(conn, "spotify").model_dump()

    assert counts_second == counts_first
    assert wrapped_second == wrapped_first


def test_fixture_build_wrapped_live_sets_vs_combined_modes(tmp_path: Path) -> None:
    db = tmp_path / "modes.db"
    pipeline_mod.run_ingest(db_path=db, year=2026, use_fixture=True)

    conn = connect(db)
    try:
        live = build_wrapped(conn, "live_sets")
        combined = build_wrapped(conn, "combined")
    finally:
        conn.close()

    assert live.summary.mode == "live_sets"
    assert combined.summary.mode == "combined"
    assert live.summary.year == 2026
    assert combined.summary.year == 2026

    # Combined mode adds yt_music listens/songs on top of live sets
    assert live.summary.sets_played > 0
    assert combined.summary.sets_played == live.summary.sets_played
    assert combined.summary.total_listens > live.summary.total_listens
    assert combined.summary.tracks_played >= live.summary.tracks_played
    assert live.summary.tracks_played >= live.summary.unique_songs
    assert combined.summary.tracks_played >= combined.summary.unique_songs

    # live_sets mode only contains live_sets badges and live_set sources
    assert len(live.top_sets) > 0
    assert len(live.top_djs) > 0
    assert all(s.badge == "live_sets" for s in live.top_songs)
    assert all("yt_music" not in a.sources for a in live.top_artists)

    # combined mode includes yt_music / both songs
    assert any(s.badge in {"yt_music", "both"} for s in combined.top_songs)

    # Genre shares are normalized to (0, 1] and sum to <= 1.0 (top 8 slices)
    for wrapped in (live, combined):
        assert len(wrapped.top_genres) > 0
        total_share = sum(g.share for g in wrapped.top_genres)
        assert 0.0 < total_share <= 1.001
        assert all(0.0 < g.share <= 1.0 for g in wrapped.top_genres)


def test_topic_stripping_and_negative_genre_cache_integration(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    history = tmp_path / "watch-history.json"
    history.write_text(
        json.dumps(
            [
                {
                    "header": "YouTube Music",
                    "title": "Watched Night Drive",
                    "titleUrl": "https://music.youtube.com/watch?v=TopicNeg001",
                    "time": "2026-07-01T10:00:00Z",
                }
            ]
        ),
        encoding="utf-8",
    )
    db = tmp_path / "topic_neg.db"
    monkeypatch.setenv("YOUTUBE_API_KEY", "yt-key")
    monkeypatch.delenv("GEMINI_API_KEY", raising=False)

    monkeypatch.setattr(
        pipeline_mod,
        "fetch_videos",
        lambda ids, key, **kw: {
            "TopicNeg001": {
                "title": "Night Drive",
                "description": "",
                "channel_title": "Mystery DJ - topic",
                "category_id": "10",
                "duration_seconds": 210,
                "thumbnail_url": None,
            }
        },
    )

    genre_lookups: list[str] = []

    def fake_fetch_artist_tags(
        artist: str,
        *,
        status: dict[str, bool] | None = None,
        **kwargs: Any,
    ) -> list[tuple[str, float]]:
        genre_lookups.append(artist)
        if status is not None:
            status["ok"] = True
        return []

    monkeypatch.setattr(pipeline_mod, "fetch_artist_tags", fake_fetch_artist_tags)

    pipeline_mod.run_ingest(input_path=history, db_path=db, year=2026, offline=False)
    with get_connection(db) as conn:
        track = conn.execute(
            "SELECT artist, title FROM tracks WHERE video_id = 'TopicNeg001'"
        ).fetchone()
        assert track["artist"] == "Mystery DJ"
        assert track["title"] == "Night Drive"
        cached = [
            r["artist_key"]
            for r in conn.execute("SELECT artist_key FROM artist_genre_lookups")
        ]
        assert cached == ["mystery dj"]

    assert genre_lookups == ["Mystery DJ"]

    # Second run skips negative-cached artist
    pipeline_mod.run_ingest(input_path=history, db_path=db, year=2026, offline=False)
    assert genre_lookups == ["Mystery DJ"]


def test_api_health_and_wrapped_missing_and_empty_db(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    # 1) Missing DB file
    missing_db = tmp_path / "missing.db"
    monkeypatch.setenv("WRAPPED_DB_PATH", str(missing_db))

    with TestClient(app) as client:
        h_resp = client.get("/api/health")
        assert h_resp.status_code == 200
        h_body = h_resp.json()
        assert "db_path" not in h_body
        assert h_body["ok"] is True
        assert h_body["db_exists"] is False
        assert h_body["listen_count"] == 0
        assert h_body["available_modes"] == []
        assert not missing_db.exists()

        for mode in ("live_sets", "combined", "spotify"):
            w_resp = client.get(f"/api/wrapped?mode={mode}")
            assert w_resp.status_code == 404
            assert "detail" in w_resp.json()

    # 2) Initialized but empty DB (0 listens)
    empty_db = init_db(tmp_path / "empty.db")
    monkeypatch.setenv("WRAPPED_DB_PATH", str(empty_db))

    with TestClient(app) as client:
        h_resp = client.get("/api/health")
        assert h_resp.status_code == 200
        h_body = h_resp.json()
        assert "db_path" not in h_body
        assert h_body["db_exists"] is True
        assert h_body["listen_count"] == 0
        assert h_body["spotify_listen_count"] == 0
        assert h_body["available_modes"] == []

        for mode in ("live_sets", "combined", "spotify"):
            w_resp = client.get(f"/api/wrapped?mode={mode}")
            assert w_resp.status_code == 404
            assert "detail" in w_resp.json()


def test_api_wrapped_live_sets_combined_spotify_and_invalid_mode(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    db = tmp_path / "api_fixture.db"
    pipeline_mod.run_ingest(db_path=db, year=2026, use_fixture=True)
    monkeypatch.setenv("WRAPPED_DB_PATH", str(db))

    with TestClient(app) as client:
        h_resp = client.get("/api/health")
        assert h_resp.status_code == 200
        h_body = h_resp.json()
        assert "db_path" not in h_body
        assert h_body["db_exists"] is True
        assert h_body["listen_count"] > 0
        assert h_body["spotify_listen_count"] == 0
        assert h_body["available_modes"] == ["live_sets", "combined"]

        # 200 for live_sets
        live_resp = client.get("/api/wrapped?mode=live_sets")
        assert live_resp.status_code == 200
        live_body = live_resp.json()
        assert live_body["summary"]["mode"] == "live_sets"
        assert live_body["summary"]["year"] == 2026
        assert live_body["summary"]["tracks_played"] >= live_body["summary"]["unique_songs"]
        assert len(live_body["top_sets"]) > 0
        assert len(live_body["top_djs"]) > 0
        assert len(live_body["top_artists"]) > 0
        assert len(live_body["top_songs"]) > 0
        assert len(live_body["top_genres"]) > 0

        # 200 for combined
        comb_resp = client.get("/api/wrapped?mode=combined")
        assert comb_resp.status_code == 200
        comb_body = comb_resp.json()
        assert comb_body["summary"]["mode"] == "combined"
        assert comb_body["summary"]["year"] == 2026
        assert comb_body["summary"]["total_listens"] > live_body["summary"]["total_listens"]

        # 404 for spotify when no Spotify listens exist
        sp_404 = client.get("/api/wrapped?mode=spotify")
        assert sp_404.status_code == 404

        # 422 for invalid mode query value
        bad_mode = client.get("/api/wrapped?mode=invalid_mode")
        assert bad_mode.status_code == 422

    # Add Spotify fixture data into the same DB and verify spotify mode returns 200
    run_spotify_ingest(use_fixture=True, db_path=db, year=2026, offline=True)
    with TestClient(app) as client:
        h_resp = client.get("/api/health")
        assert h_resp.status_code == 200
        assert "spotify" in h_resp.json()["available_modes"]

        sp_resp = client.get("/api/wrapped?mode=spotify")
        assert sp_resp.status_code == 200
        sp_body = sp_resp.json()
        assert sp_body["summary"]["mode"] == "spotify"
        assert sp_body["summary"]["total_listens"] > 0
        assert sp_body["top_sets"] == []
        assert len(sp_body["top_songs"]) > 0


def test_cli_progress_logs_to_stderr_and_stdout_is_pure_json(tmp_path: Path) -> None:
    import subprocess
    import sys

    db = tmp_path / "progress.db"
    backend_dir = Path(__file__).resolve().parents[1]
    proc = subprocess.run(
        [sys.executable, "-m", "ingest", "--fixture", "--db", str(db)],
        cwd=str(backend_dir),
        capture_output=True,
        text=True,
        check=True,
    )
    payload = json.loads(proc.stdout)
    assert payload["youtube"]["live_sets_parsed"] > 0
    assert "INFO: Phase 1 committed:" in proc.stderr
    assert "INFO: [1/" in proc.stderr
    assert "INFO: Spotify Phase 1 committed:" in proc.stderr

    db_quiet = tmp_path / "quiet.db"
    proc_quiet = subprocess.run(
        [sys.executable, "-m", "ingest", "--fixture", "--quiet", "--db", str(db_quiet)],
        cwd=str(backend_dir),
        capture_output=True,
        text=True,
        check=True,
    )
    quiet_payload = json.loads(proc_quiet.stdout)
    assert quiet_payload["youtube"]["live_sets_parsed"] > 0
    assert "INFO:" not in proc_quiet.stderr


def test_create_genai_client_sets_bounded_http_timeout(monkeypatch: pytest.MonkeyPatch) -> None:
    from google import genai
    from google.genai import types

    from ingest.gemini import DEFAULT_GEMINI_TIMEOUT_MS, create_genai_client

    captured: dict[str, object] = {}

    class FakeClient:
        def __init__(self, *, api_key: str, http_options: types.HttpOptions | None = None) -> None:
            captured["api_key"] = api_key
            captured["http_options"] = http_options

    monkeypatch.setattr(genai, "Client", FakeClient)
    create_genai_client("test-key")
    assert captured["api_key"] == "test-key"
    opts = captured["http_options"]
    assert isinstance(opts, types.HttpOptions)
    assert opts.timeout == DEFAULT_GEMINI_TIMEOUT_MS

