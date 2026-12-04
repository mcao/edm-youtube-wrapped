"""Unit tests for classify_video rule priority (offline, no network)."""

from __future__ import annotations

import pytest

from ingest.classify import classify_video, is_live_set, is_song_like, is_yt_music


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
        # H5: Word-boundary false-positive regressions (all > 25m)
        ("Daft Punk - One More Time (Extended Remix) 1 Hour Loop", "", 60 * 60, False),
        ("Top 100 Remixes Compilation", "Best remixed tracks", 60 * 60, False),
        ("Audio Mixer Tutorial for Beginners", "premix setup", 45 * 60, False),
        ("4K Ultra HD Nature Documentary", "Ultra HD 60fps", 50 * 60, False),
        ("Ultra Wide Monitor Deep Dive Review", "Ultra-HD display", 40 * 60, False),
        ("Ultra Relaxing Rain Sounds 3 Hours", "", 3 * 3600, False),
        ("MedCare Healthcare Podcast Episode 12", "", 55 * 60, False),
        ("B2B2C SaaS Growth Strategy Webinar", "", 60 * 60, False),
        # Valid Ultra festival contexts still match
        ("Carl Cox @ Ultra", "", 60 * 60, True),
        ("Hardwell - Ultra Miami 2026", "", 60 * 60, True),
        ("Sara Landry", "Hard techno takeover at Ultra.", 60 * 60, True),
        ("Armin van Buuren - Ultra Europe 2026", "", 60 * 60, True),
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


def test_live_set_wins_over_category_and_vevo_signals() -> None:
    # Long festival upload can also look Music-category / VEVO-ish; live_set first
    assert (
        classify_video(
            duration_seconds=5400,
            title="Amelie Lens @ Tomorrowland 2026 Mainstage",
            description="Full festival live set",
            header="YouTube",
            title_url="https://www.youtube.com/watch?v=abcdefghijk",
            category_id="10",
            channel_title="TomorrowlandVEVO",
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


@pytest.mark.parametrize(
    "kwargs",
    [
        {"header": "YouTube Music", "title_url": "https://www.youtube.com/watch?v=abcdefghijk"},
        {
            "header": "YouTube",
            "title_url": "https://music.youtube.com/watch?v=abcdefghijk",
        },
        {
            "header": "YouTube",
            "title_url": "https://www.youtube.com/watch?v=abcdefghijk",
            "category_id": "10",
        },
        {
            "header": "YouTube",
            "title_url": "https://www.youtube.com/watch?v=abcdefghijk",
            "channel_title": "DomDollaVEVO",
        },
        {
            "header": "YouTube",
            "title_url": "https://www.youtube.com/watch?v=abcdefghijk",
            "channel_title": "Amelie Lens - Topic",
        },
    ],
)
def test_song_like_signals_under_12_minutes(kwargs: dict) -> None:
    assert is_song_like(duration_seconds=215, **kwargs)
    assert (
        classify_video(
            duration_seconds=215,
            title="Some Track",
            description="",
            **kwargs,
        )
        == "yt_music"
    )


def test_song_like_rejects_long_duration_even_with_music_signals() -> None:
    assert not is_song_like(
        duration_seconds=12 * 60,
        header="YouTube Music",
        title_url="https://music.youtube.com/watch?v=abcdefghijk",
        category_id="10",
        channel_title="Artist - Topic",
    )
    assert (
        classify_video(
            duration_seconds=20 * 60,
            title="Long mix without live keywords",
            description="",
            header="YouTube Music",
            title_url="https://music.youtube.com/watch?v=abcdefghijk",
            category_id="10",
            channel_title="ArtistVEVO",
        )
        == "other"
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


def test_plain_youtube_without_song_signals_is_other() -> None:
    assert (
        classify_video(
            duration_seconds=180,
            title="Random cooking vlog",
            description="Pasta night",
            header="YouTube",
            title_url="https://www.youtube.com/watch?v=OtherVid001",
            category_id="26",
            channel_title="Kitchen Channel",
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


def test_category_id_music_classifies_as_yt_music() -> None:
    assert is_song_like(
        duration_seconds=200,
        header="YouTube",
        title_url="https://www.youtube.com/watch?v=abcdefghijk",
        category_id="10",
    )
    assert (
        classify_video(
            duration_seconds=200,
            title="Track",
            description="",
            header="YouTube",
            title_url="https://www.youtube.com/watch?v=abcdefghijk",
            category_id="10",
        )
        == "yt_music"
    )


@pytest.mark.parametrize(
    "title,description",
    [
        ("The Chainsmokers - Live at Lost Lands 2026", ""),
        (
            "GRYFFIN - TEN YEARS OF MUSIC LIVE @ COW PALACE",
            "[OFFICIAL TRACKLIST]\n00:00 Intro",
        ),
        ("JOHN SUMMIT LIVE @ LOLLAPALOOZA CHICAGO 2026", ""),
        ("MARTIN GARRIX LIVE @ RED ROCKS 2025", ""),
        ("MARTIN GARRIX LIVE @ AMF 2024", ""),
        ("MARTIN GARRIX LIVE ON DUTCH WATERS 🇳🇱", ""),
        ("TELYKAST - LIVE AT ACADEMY LA (2026)", ""),
        ("Armin van Buuren F2F Maddix live at A State of Trance 2025", ""),
        ("Armin van Buuren ASOT 1200 Celebration", ""),
        ("Porter Robinson - Secret Sky Set (2020)", ""),
        ("Axwell Λ Ingrosso | Live at Heineken Music Hall (ADE) 2016", ""),
        ("BUNT. at COACHELLA 2026", ""),
        ("ALLDAT (ALLEYCVT + CRANKDAT) DEBUT @ LOST LANDS 2026", ""),
        ("Subtronics Liveset 2026", ""),
        ("Tiësto DJset Warehouse", ""),
        ("Untitled Warehouse Upload", "Full tracklist on 1001tracklists.com"),
        ("Untitled Special", "[OFFICIAL TRACKLIST] 00:00 Opener"),
    ],
)
def test_real_world_positive_live_sets(title: str, description: str) -> None:
    assert is_live_set(duration_seconds=3600, title=title, description=description) is True
    assert (
        classify_video(
            duration_seconds=3600,
            title=title,
            description=description,
            header="YouTube",
            title_url="https://www.youtube.com/watch?v=abcdefghijk",
            category_id="10",
        )
        == "live_set"
    )


@pytest.mark.parametrize(
    "title,description",
    [
        ("$250,000 Hunger Games In Real Life", "A crazy mix of challenges recorded live!"),
        (
            "Strike Force Five Is And Always Will Be: Kimmel, Fallon, Meyers, Oliver and Colbert",
            "Recorded live from New York for the comedy festival.",
        ),
        (
            "Stardew Valley OST - Complete Soundtrack",
            "00:00 Spring\n15:00 Flower Dance Festival\n30:00 Spirit's Eve Festival",
        ),
        (
            "Warning: These Travel Hacking Strategies Are Not For Everyone | Michael Cao",
            "Recorded live at Frequent Traveler University Festival.",
        ),
        (
            "Reacting to YOUR music + Mixing Contest - FINAL WEEK",
            "Submit your best mix for the weekly mixing contest!",
        ),
        (
            "ADHD Focus Music | Organic House | ADHD High Focus Support Isochronic",
            "This focus mix uses isochronic tones to help you concentrate.",
        ),
        (
            "He DECLINED an AMD $5000 Ultimate Tech Upgrade",
            "A wild mix of PC parts and cables.",
        ),
        (
            "Brilliant OLED Screen Test Demo 16K Dolby Vision HDR Video for 8K Video & 4K Video Ultra HD TVs",
            "4K Ultra HD HDR calibration demo.",
        ),
        (
            '"Our Economy Is Breaking!" Andrew Yang Reveals The Biggest Threat To Money, Wealth, & Savings',
            "Live from the studio with a mix of policy topics.",
        ),
        (
            "Ultra Masculine White Girl Playlist for Roadtrips with the Boys",
            "Ultimate roadtrip singalong mix.",
        ),
        (
            "What Happens When a Drag Queen Meets a Conservative Commentator?",
            "A mix of perspectives in an open conversation.",
        ),
        (
            "music for people who outwork everyone else",
            "Ambient work mix for late-night studying.",
        ),
        (
            "One Love Manchester (June 4th, 2017)",
            "Benefit concert mix recorded live from Manchester.",
        ),
    ],
)
def test_real_world_false_positive_live_sets_rejected(
    title: str, description: str
) -> None:
    assert (
        is_live_set(duration_seconds=3600, title=title, description=description) is False
    )
    assert (
        classify_video(
            duration_seconds=3600,
            title=title,
            description=description,
            header="YouTube",
            title_url="https://www.youtube.com/watch?v=abcdefghijk",
        )
        == "other"
    )


@pytest.mark.parametrize(
    "category_id,expected",
    [
        ("10", True),  # Music
        ("24", True),  # Entertainment
        ("22", True),  # People & Blogs
        (None, True),  # Unknown / not yet backfilled
        ("2", False),  # Autos
        ("15", False),  # Pets
        ("17", False),  # Sports
        ("19", False),  # Travel
        ("20", False),  # Gaming
        ("23", False),  # Comedy
        ("25", False),  # News
        ("26", False),  # Howto
        ("27", False),  # Education
        ("28", False),  # Science & Tech
    ],
)
def test_non_music_category_rejects_description_only_live_set(
    category_id: str | None, expected: bool
) -> None:
    assert (
        is_live_set(
            duration_seconds=4000,
            title="Weekly Tech Podcast Episode 42",
            description="We talk about Tomorrowland and EDC mainstage production.",
            category_id=category_id,
        )
        is expected
    )


def test_live_keywords_alias_still_exported() -> None:
    from ingest.classify import LIVE_DESC_KEYWORDS, LIVE_KEYWORDS, LIVE_TITLE_KEYWORDS

    assert LIVE_KEYWORDS is LIVE_TITLE_KEYWORDS
    assert LIVE_DESC_KEYWORDS.search("1001tracklists")
    assert LIVE_DESC_KEYWORDS.search("a great mix of songs") is None

