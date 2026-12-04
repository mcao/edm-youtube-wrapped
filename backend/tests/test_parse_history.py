"""Unit tests for watch-history duration delta estimation (offline, no network)."""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from ingest.parse_history import (
    MIN_LISTEN_SECONDS,
    extract_video_id,
    load_watch_history,
)


def _write_history(tmp_path: Path, entries: list[dict]) -> Path:
    path = tmp_path / "watch-history.json"
    path.write_text(json.dumps(entries), encoding="utf-8")
    return path


def test_extract_video_id_watch_and_short_urls():
    assert (
        extract_video_id("https://www.youtube.com/watch?v=abcdefghijk")
        == "abcdefghijk"
    )
    assert extract_video_id("https://youtu.be/abcdefghijk") == "abcdefghijk"
    assert (
        extract_video_id("https://music.youtube.com/watch?v=abcdefghijk")
        == "abcdefghijk"
    )
    assert extract_video_id("https://example.com/watch?v=abcdefghijk") is None
    assert extract_video_id("https://www.youtube.com/watch?v=short") is None


def test_duration_delta_is_seconds_until_next_watch(tmp_path: Path):
    path = _write_history(
        tmp_path,
        [
            {
                "header": "YouTube",
                "title": "Watched Track A",
                "titleUrl": "https://www.youtube.com/watch?v=aaaaaaaaaaa",
                "time": "2026-01-01T12:00:00.000Z",
            },
            {
                "header": "YouTube",
                "title": "Watched Track B",
                "titleUrl": "https://www.youtube.com/watch?v=bbbbbbbbbbb",
                "time": "2026-01-01T12:03:20.000Z",  # +200s
            },
            {
                "header": "YouTube",
                "title": "Watched Track C",
                "titleUrl": "https://www.youtube.com/watch?v=ccccccccccc",
                "time": "2026-01-01T12:10:00.000Z",  # +400s from B
            },
        ],
    )

    entries = load_watch_history(path, year=2026)
    by_id = {e.video_id: e.estimated_seconds for e in entries}

    assert by_id["aaaaaaaaaaa"] == 200
    assert by_id["bbbbbbbbbbb"] == 400
    # Last item has no successor → default 180s
    assert by_id["ccccccccccc"] == 180


def test_duration_delta_drops_listens_under_min_seconds(tmp_path: Path):
    path = _write_history(
        tmp_path,
        [
            {
                "header": "YouTube",
                "title": "Watched Skipped Fast",
                "titleUrl": "https://www.youtube.com/watch?v=ddddddddddd",
                "time": "2026-02-01T10:00:00.000Z",
            },
            {
                "header": "YouTube",
                "title": "Watched Kept",
                "titleUrl": "https://www.youtube.com/watch?v=eeeeeeeeeee",
                "time": "2026-02-01T10:00:30.000Z",  # +30s < 45 → first dropped
            },
            {
                "header": "YouTube",
                "title": "Watched Anchor",
                "titleUrl": "https://www.youtube.com/watch?v=fffffffffff",
                "time": "2026-02-01T10:05:00.000Z",  # +270s from second
            },
        ],
    )

    entries = load_watch_history(path, year=2026)
    ids = [e.video_id for e in entries]

    assert "ddddddddddd" not in ids
    assert MIN_LISTEN_SECONDS == 45
    assert ids == ["eeeeeeeeeee", "fffffffffff"]
    assert entries[0].estimated_seconds == 270
    assert entries[1].estimated_seconds == 180


def test_duration_delta_caps_absurd_overnight_gaps(tmp_path: Path):
    path = _write_history(
        tmp_path,
        [
            {
                "header": "YouTube",
                "title": "Watched Evening",
                "titleUrl": "https://www.youtube.com/watch?v=ggggggggggg",
                "time": "2026-03-01T22:00:00.000Z",
            },
            {
                "header": "YouTube",
                "title": "Watched Next Morning",
                "titleUrl": "https://www.youtube.com/watch?v=hhhhhhhhhhh",
                "time": "2026-03-02T10:00:00.000Z",  # +12h > 6h cap
            },
        ],
    )

    entries = load_watch_history(path, year=2026)
    assert len(entries) == 2
    assert entries[0].estimated_seconds == 180
    assert entries[1].estimated_seconds == 180


def test_entries_sorted_before_deltas_regardless_of_file_order(tmp_path: Path):
    path = _write_history(
        tmp_path,
        [
            {
                "header": "YouTube",
                "title": "Watched Later",
                "titleUrl": "https://www.youtube.com/watch?v=iiiiiiiiiii",
                "time": "2026-04-01T12:05:00.000Z",
            },
            {
                "header": "YouTube",
                "title": "Watched Earlier",
                "titleUrl": "https://www.youtube.com/watch?v=jjjjjjjjjjj",
                "time": "2026-04-01T12:00:00.000Z",
            },
        ],
    )

    entries = load_watch_history(path, year=2026)
    assert [e.video_id for e in entries] == ["jjjjjjjjjjj", "iiiiiiiiiii"]
    assert entries[0].estimated_seconds == 300
    assert entries[1].estimated_seconds == 180


def test_wrong_year_and_non_array_rejected(tmp_path: Path):
    path = _write_history(
        tmp_path,
        [
            {
                "header": "YouTube",
                "title": "Watched Old",
                "titleUrl": "https://www.youtube.com/watch?v=kkkkkkkkkkk",
                "time": "2025-12-31T23:59:00.000Z",
            },
        ],
    )
    assert load_watch_history(path, year=2026) == []

    bad = tmp_path / "bad.json"
    bad.write_text("{}", encoding="utf-8")
    with pytest.raises(ValueError, match="JSON array"):
        load_watch_history(bad, year=2026)
