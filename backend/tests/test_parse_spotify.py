"""Unit tests for Spotify privacy export parsing (offline, no network)."""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from ingest.parse_spotify import (
    MIN_LISTEN_MS,
    discover_spotify_files,
    is_spotify_history_filename,
    load_spotify_export,
    load_spotify_file,
    synthetic_track_id,
    track_id_from_uri,
)

REPO_ROOT = Path(__file__).resolve().parents[2]
FIXTURE_DIR = REPO_ROOT / "data" / "fixtures" / "spotify"


def _write(tmp_path: Path, name: str, rows: list[dict]) -> Path:
    path = tmp_path / name
    path.write_text(json.dumps(rows), encoding="utf-8")
    return path


def test_filename_detection():
    assert is_spotify_history_filename("Streaming_History_Audio_2024-2026_0.json")
    assert is_spotify_history_filename("endsong_0.json")
    assert is_spotify_history_filename("StreamingHistory_music_0.json")
    assert is_spotify_history_filename("StreamingHistory0.json")
    assert not is_spotify_history_filename("Streaming_History_Video_2024-2026_0.json")
    assert not is_spotify_history_filename("Streaming_History_Episode_0.json")
    assert not is_spotify_history_filename("Identity.json")


def test_track_id_helpers():
    assert track_id_from_uri("spotify:track:abc123") == "abc123"
    assert track_id_from_uri(None) is None
    assert synthetic_track_id("A", "T", "Al") == "name:a|t|al"


def test_extended_keeps_year_and_min_ms(tmp_path: Path):
    path = _write(
        tmp_path,
        "Streaming_History_Audio_2025-2026_0.json",
        [
            {
                "ts": "2026-01-01T12:00:00.000Z",
                "ms_played": 120000,
                "master_metadata_track_name": "Kept",
                "master_metadata_album_artist_name": "Artist",
                "master_metadata_album_album_name": "Album",
                "spotify_track_uri": "spotify:track:kept0000001",
                "skipped": False,
            },
            {
                "ts": "2026-01-01T12:01:00.000Z",
                "ms_played": 10_000,
                "master_metadata_track_name": "Too Short",
                "master_metadata_album_artist_name": "Artist",
                "spotify_track_uri": "spotify:track:short000001",
            },
            {
                "ts": "2025-01-01T12:00:00.000Z",
                "ms_played": 120000,
                "master_metadata_track_name": "Wrong Year",
                "master_metadata_album_artist_name": "Artist",
                "spotify_track_uri": "spotify:track:old00000001",
            },
            {
                "ts": "2026-01-01T13:00:00.000Z",
                "ms_played": 300000,
                "episode_name": "A Show",
                "episode_show_name": "Podcast",
                "spotify_episode_uri": "spotify:episode:ep1",
            },
        ],
    )

    listens = load_spotify_file(path, year=2026)
    assert MIN_LISTEN_MS == 45_000
    assert len(listens) == 1
    assert listens[0].track_name == "Kept"
    assert listens[0].spotify_track_id == "kept0000001"
    assert listens[0].duration_seconds == 120


def test_account_history_end_time(tmp_path: Path):
    path = _write(
        tmp_path,
        "StreamingHistory_music_0.json",
        [
            {
                "endTime": "2026-03-01 10:00",
                "artistName": "Dom Dolla",
                "trackName": "Saving Up",
                "msPlayed": 190000,
            }
        ],
    )
    listens = load_spotify_file(path, year=2026)
    assert len(listens) == 1
    assert listens[0].artist_name == "Dom Dolla"
    assert listens[0].spotify_track_id.startswith("name:")
    assert listens[0].track_uri is None


def test_discover_and_load_fixture_dir():
    files = discover_spotify_files(FIXTURE_DIR)
    names = {f.name for f in files}
    assert "Streaming_History_Audio_2025-2026_0.json" in names
    assert "StreamingHistory_music_0.json" in names

    listens = load_spotify_export(FIXTURE_DIR, year=2026)
    assert len(listens) >= 10
    # Wrong-year + short + podcast rows dropped from fixtures
    assert all(l.listened_at.year == 2026 for l in listens)
    assert all(l.ms_played >= MIN_LISTEN_MS for l in listens)
    assert all(l.track_name for l in listens)

    # Charlotte's Rave The Planet appears multiple times in Extended fixture
    rave = [l for l in listens if l.track_name == "Rave The Planet"]
    assert len(rave) >= 3


def test_non_array_rejected(tmp_path: Path):
    bad = tmp_path / "StreamingHistory0.json"
    bad.write_text("{}", encoding="utf-8")
    with pytest.raises(ValueError, match="JSON array"):
        load_spotify_file(bad, year=2026)


def test_missing_export_raises(tmp_path: Path):
    empty = tmp_path / "empty"
    empty.mkdir()
    with pytest.raises(FileNotFoundError, match="No Spotify streaming-history"):
        load_spotify_export(empty, year=2026)
