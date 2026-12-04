"""Offline tests for Spotify ingest → stats mode."""

from __future__ import annotations

from pathlib import Path

from app.db import available_modes, connect, init_db
from app.stats import build_wrapped
from ingest.spotify_pipeline import run_spotify_ingest

REPO_ROOT = Path(__file__).resolve().parents[2]
FIXTURE_DIR = REPO_ROOT / "data" / "fixtures" / "spotify"


def test_spotify_fixture_ingest_and_wrapped(tmp_path: Path):
    db = tmp_path / "wrapped.db"
    stats = run_spotify_ingest(use_fixture=True, db_path=db, year=2026, offline=True)

    assert stats["spotify_listens_upserted"] >= 10
    assert stats["spotify_tracks_upserted"] >= 5
    assert stats["source"] == "spotify"

    init_db(db)
    conn = connect(db)
    try:
        assert "spotify" in available_modes(conn)
        wrapped = build_wrapped(conn, "spotify")
    finally:
        conn.close()

    assert wrapped.summary.mode == "spotify"
    assert wrapped.summary.total_listens >= 10
    assert wrapped.summary.total_hours > 0
    assert wrapped.summary.sets_played == 0
    assert wrapped.top_sets == []
    assert wrapped.top_djs == []
    assert len(wrapped.top_artists) >= 1
    assert wrapped.top_artists[0].sources == ["spotify"]
    assert len(wrapped.top_songs) >= 1
    assert wrapped.top_songs[0].badge == "spotify"
    # Fixture artists overlap enrichment genres → genre chart should populate
    assert len(wrapped.top_genres) >= 1


def test_spotify_dir_ingest_matches_fixture_path(tmp_path: Path):
    db = tmp_path / "wrapped.db"
    stats = run_spotify_ingest(
        input_path=FIXTURE_DIR,
        db_path=db,
        year=2026,
        offline=True,
        use_fixture=False,
    )
    assert stats["spotify_listens_kept"] == stats["spotify_listens_upserted"]
