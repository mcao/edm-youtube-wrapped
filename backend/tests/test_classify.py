"""Unit tests for classify_video rule priority (offline, no network)."""

from __future__ import annotations

import pytest

from ingest.classify import classify_video, is_live_set, is_yt_music


@pytest.mark.parametrize(
    "title,description,duration,expected",
    [
        ("Charlotte de Witte Live Set", "", 26 * 60, True),
        ("Ultra Music Festival Mainstage", "", 90 * 60, True),
        ("Essential Mix", "BBC Radio 1", 120 * 60, True),
        ("Boiler Room Berlin", "", 60 * 60, True),
        ("Back to Back set", "", 40 * 60, True),
        ("B2B closing set", "", 45 * 60, True),
        ("Recorded live from EDC", "", 80 * 60, True),
        ("DJ set at Tomorrowland", "", 70 * 60, True),
        # Duration must be > 25 minutes
        ("Live Set Festival Mix", "", 25 * 60, False),
        ("Live Set Festival Mix", "", None, False),
        # Keywords required even with long duration
        ("Chill piano study music 3 hours", "relaxing", 3 * 3600, False),
    ],
)
def test_is_live_set_rules(title, description, duration, expected):
    assert (
        is_live_set(
            duration_seconds=duration, title=title, description=description
        )
        is expected
    )


@pytest.mark.parametrize(
    "header,title_url,duration,expected",
    [
        ("YouTube Music", "https://www.youtube.com/watch?v=abcdefghijk", 200, True),
        (
            "YouTube",
            "https://music.youtube.com/watch?v=abcdefghijk",
            180,
            True,
        ),
        ("YouTube", "https://www.youtube.com/watch?v=abcdefghijk", 180, False),
        # Duration must be < 12 minutes
        ("YouTube Music", "https://music.youtube.com/watch?v=abcdefghijk", 12 * 60, False),
        ("YouTube Music", "https://music.youtube.com/watch?v=abcdefghijk", None, False),
    ],
)
def test_is_yt_music_rules(header, title_url, duration, expected):
    assert (
        is_yt_music(header=header, title_url=title_url, duration_seconds=duration)
        is expected
    )


def test_classify_live_set_beats_yt_music_signals():
    # Long live set that also came from Music header/URL still classifies as live_set
    assert (
        classify_video(
            duration_seconds=50 * 60,
            title="Festival Live Set Mainstage",
            description="",
            header="YouTube Music",
            title_url="https://music.youtube.com/watch?v=abcdefghijk",
        )
        == "live_set"
    )


def test_classify_yt_music_when_not_live():
    assert (
        classify_video(
            duration_seconds=210,
            title="Some Track",
            description="",
            header="YouTube Music",
            title_url="https://www.youtube.com/watch?v=abcdefghijk",
        )
        == "yt_music"
    )


def test_classify_other_fallback():
    assert (
        classify_video(
            duration_seconds=600,
            title="Random vlog",
            description="day in the life",
            header="YouTube",
            title_url="https://www.youtube.com/watch?v=abcdefghijk",
        )
        == "other"
    )


def test_live_keyword_can_match_description_only():
    assert (
        classify_video(
            duration_seconds=40 * 60,
            title="Untitled upload",
            description="Full set recorded live at Awakenings",
            header="YouTube",
            title_url="https://www.youtube.com/watch?v=abcdefghijk",
        )
        == "live_set"
    )
