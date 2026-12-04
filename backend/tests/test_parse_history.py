"""Unit tests for watch-history duration delta estimation (offline, no network)."""

from __future__ import annotations

import json
from datetime import datetime, timezone
from pathlib import Path

import pytest

from ingest.parse_history import (
    DEFAULT_SESSION_END_SECONDS,
    MIN_LISTEN_SECONDS,
    SESSION_GAP_SECONDS,
    HistoryEntry,
    extract_video_id,
    load_watch_history,
    resolve_listen_seconds,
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
    assert (
        extract_video_id("https://www.youtube.com/watch?v=abcdefghijk&list=PL123&t=42s")
        == "abcdefghijk"
    )
    assert extract_video_id("https://youtu.be/abcdefghijk") == "abcdefghijk"
    assert extract_video_id("https://youtu.be/abcdefghijk?si=token") == "abcdefghijk"
    assert (
        extract_video_id("https://music.youtube.com/watch?v=abcdefghijk")
        == "abcdefghijk"
    )
    assert (
        extract_video_id("https://m.youtube.com/watch?v=abcdefghijk")
        == "abcdefghijk"
    )
    assert (
        extract_video_id("https://www.youtube.com/shorts/abcdefghijk")
        == "abcdefghijk"
    )
    assert (
        extract_video_id("https://www.youtube.com/live/abcdefghijk?feature=share")
        == "abcdefghijk"
    )
    # Non-YouTube, spoofed hosts, and malformed IDs rejected
    assert extract_video_id("https://example.com/watch?v=abcdefghijk") is None
    assert extract_video_id("https://notyoutube.com/watch?v=abcdefghijk") is None
    assert extract_video_id("https://youtube.com.evil.com/watch?v=abcdefghijk") is None
    assert extract_video_id("https://www.youtube.com/watch?v=short") is None
    assert extract_video_id("") is None


def test_min_listen_seconds_exact_boundary(tmp_path: Path):
    path = _write_history(
        tmp_path,
        [
            {
                "header": "YouTube",
                "title": "Watched 44s Dropped",
                "titleUrl": "https://www.youtube.com/watch?v=drop44sec01",
                "time": "2026-02-01T10:00:00.000Z",
            },
            {
                "header": "YouTube",
                "title": "Watched 45s Kept",
                "titleUrl": "https://www.youtube.com/watch?v=keep45sec02",
                "time": "2026-02-01T10:00:44.000Z",  # +44s < 45 -> first dropped
            },
            {
                "header": "YouTube",
                "title": "Watched Anchor",
                "titleUrl": "https://www.youtube.com/watch?v=anchor00003",
                "time": "2026-02-01T10:01:29.000Z",  # +45s == MIN_LISTEN_SECONDS -> second kept
            },
        ],
    )

    entries = load_watch_history(path, year=2026)
    assert [e.video_id for e in entries] == ["keep45sec02", "anchor00003"]
    assert entries[0].estimated_seconds == 45
    assert entries[1].estimated_seconds == DEFAULT_SESSION_END_SECONDS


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


def test_is_session_end_flags_final_and_post_gap_entries(tmp_path: Path):
    path = _write_history(
        tmp_path,
        [
            {
                "header": "YouTube",
                "title": "Watched Set 1",
                "titleUrl": "https://www.youtube.com/watch?v=aaaaaaaaaaa",
                "time": "2026-06-01T18:00:00.000Z",
            },
            {
                "header": "YouTube",
                "title": "Watched Set 2 (overnight gap after)",
                "titleUrl": "https://www.youtube.com/watch?v=bbbbbbbbbbb",
                "time": "2026-06-01T18:30:00.000Z",  # +30m from Set 1
            },
            {
                "header": "YouTube",
                "title": "Watched Set 3 (exact 6h gap after)",
                "titleUrl": "https://www.youtube.com/watch?v=ccccccccccc",
                "time": "2026-06-02T10:00:00.000Z",  # +15.5h > 6h gap
            },
            {
                "header": "YouTube",
                "title": "Watched Set 4 (final)",
                "titleUrl": "https://www.youtube.com/watch?v=ddddddddddd",
                "time": "2026-06-02T16:00:00.000Z",  # +6h == SESSION_GAP_SECONDS
            },
        ],
    )

    entries = load_watch_history(path, year=2026)
    by_id = {e.video_id: e for e in entries}

    assert by_id["aaaaaaaaaaa"].estimated_seconds == 1800
    assert by_id["aaaaaaaaaaa"].is_session_end is False

    assert by_id["bbbbbbbbbbb"].estimated_seconds == DEFAULT_SESSION_END_SECONDS
    assert by_id["bbbbbbbbbbb"].is_session_end is True

    # Exact 6h boundary is not strictly > SESSION_GAP_SECONDS
    assert by_id["ccccccccccc"].estimated_seconds == SESSION_GAP_SECONDS
    assert by_id["ccccccccccc"].is_session_end is False

    assert by_id["ddddddddddd"].estimated_seconds == DEFAULT_SESSION_END_SECONDS
    assert by_id["ddddddddddd"].is_session_end is True


def test_resolve_listen_seconds_handles_session_end_and_known_durations():
    ts = datetime(2026, 6, 1, 18, 0, tzinfo=timezone.utc)
    session_end_entry = HistoryEntry(
        video_id="aaaaaaaaaaa",
        title="90-min Live Set",
        title_url="https://www.youtube.com/watch?v=aaaaaaaaaaa",
        listened_at=ts,
        header="YouTube",
        estimated_seconds=DEFAULT_SESSION_END_SECONDS,
        is_session_end=True,
    )
    mid_session_entry = HistoryEntry(
        video_id="bbbbbbbbbbb",
        title="Mid-session listen",
        title_url="https://www.youtube.com/watch?v=bbbbbbbbbbb",
        listened_at=ts,
        header="YouTube",
        estimated_seconds=900,
        is_session_end=False,
    )

    # Session-end uses full known duration (90-min live set -> 5400s, not 180s)
    assert resolve_listen_seconds(session_end_entry, 5400) == 5400
    # Session-end caps absurdly long videos (e.g. 10h stream) at SESSION_GAP_SECONDS
    assert resolve_listen_seconds(session_end_entry, 36000) == SESSION_GAP_SECONDS
    # Session-end falls back to 180s when duration is unknown or non-positive
    assert resolve_listen_seconds(session_end_entry, None) == DEFAULT_SESSION_END_SECONDS
    assert resolve_listen_seconds(session_end_entry, 0) == DEFAULT_SESSION_END_SECONDS

    # Non-session-end keeps inter-watch delta when shorter than video duration
    assert resolve_listen_seconds(mid_session_entry, 5400) == 900
    # Non-session-end still caps by video duration when song is shorter than delta
    assert resolve_listen_seconds(mid_session_entry, 215) == 215
    # Non-session-end keeps delta when duration is unknown
    assert resolve_listen_seconds(mid_session_entry, None) == 900
