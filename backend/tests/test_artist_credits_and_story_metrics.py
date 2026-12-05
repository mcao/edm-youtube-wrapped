"""Unit and API tests for collab artist splitting, umbrella genre down-weighting,
top festivals normalization, and monthly listening rhythm metrics."""

from __future__ import annotations

import json
import sqlite3
from pathlib import Path

from fastapi.testclient import TestClient
import pytest

from app.artist_credits import split_artist_credits
from app.db import connect, init_db
from app.main import app
from app.stats import UMBRELLA_GENRE_FACTOR, UMBRELLA_GENRES, build_wrapped
from app.story_metrics import build_listening_timeline, normalize_festival_name
from ingest import pipeline as pipeline_mod
from ingest.spotify_pipeline import run_spotify_ingest


def _seed_video(
    conn: sqlite3.Connection,
    *,
    video_id: str,
    title: str,
    classification: str,
    event_name: str | None = None,
    duration_seconds: int = 3600,
    channel_title: str = "Channel",
    performing_djs: list[str] | None = None,
) -> None:
    conn.execute(
        """
        INSERT INTO videos (
            video_id, title, description, channel_title, duration_seconds,
            classification, event_name, performing_djs_json
        ) VALUES (?, ?, '', ?, ?, ?, ?, ?)
        """,
        (
            video_id,
            title,
            channel_title,
            duration_seconds,
            classification,
            event_name,
            json.dumps(performing_djs or []),
        ),
    )


def _seed_listen(
    conn: sqlite3.Connection,
    *,
    video_id: str,
    listened_at: str,
    estimated_seconds: int,
    source_header: str = "YouTube",
) -> None:
    conn.execute(
        """
        INSERT INTO listens (video_id, listened_at, estimated_seconds, source_header)
        VALUES (?, ?, ?, ?)
        """,
        (video_id, listened_at, estimated_seconds, source_header),
    )


def _seed_track(
    conn: sqlite3.Connection,
    *,
    video_id: str,
    start_seconds: int,
    artist: str,
    title: str,
    remix_artist: str | None = None,
) -> None:
    conn.execute(
        """
        INSERT INTO tracks (video_id, start_seconds, artist, title, remix_artist)
        VALUES (?, ?, ?, ?, ?)
        """,
        (video_id, start_seconds, artist, title, remix_artist),
    )


def _seed_genre(
    conn: sqlite3.Connection,
    *,
    artist: str,
    tag: str,
    weight: float,
    track_title: str = "",
) -> None:
    conn.execute(
        """
        INSERT INTO genres (artist, track_title, tag, weight)
        VALUES (?, ?, ?, ?)
        """,
        (artist, track_title, tag, weight),
    )


# ---------------------------------------------------------------------------
# 1. Smart Collab Artist Splitting
# ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("raw", "expected"),
    [
        # Featured markers (bare and parenthesized/bracketed)
        ("Kygo (feat. Conrad Sewell)", ["Kygo", "Conrad Sewell"]),
        ("Martin Garrix [ft. Oaks]", ["Martin Garrix", "Oaks"]),
        ("John Summit ft. HAYLA", ["John Summit", "HAYLA"]),
        ("John Summit ft HAYLA", ["John Summit", "HAYLA"]),
        ("Swedish House Mafia featuring John Martin", ["Swedish House Mafia", "John Martin"]),
        ("Skrillex with Nai Barghouti", ["Skrillex", "Nai Barghouti"]),
        ("Calvin Harris (with Dua Lipa & Young Thug)", ["Calvin Harris", "Dua Lipa", "Young Thug"]),
        # Collab delimiters (&, x, ×, vs., vs, ,, +, and)
        ("Martin Garrix & Lauv", ["Martin Garrix", "Lauv"]),
        ("John Summit x Sub Focus", ["John Summit", "Sub Focus"]),
        ("Fred again.. × Skrillex × Four Tet", ["Fred again..", "Skrillex", "Four Tet"]),
        ("Alesso vs. OneRepublic", ["Alesso", "OneRepublic"]),
        ("Martin Garrix vs NOME", ["Martin Garrix", "NOME"]),
        ("GRYFFIN, ILLENIUM, DAYA", ["GRYFFIN", "ILLENIUM", "DAYA"]),
        ("Zedd + Alessia Cara", ["Zedd", "Alessia Cara"]),
        ("Skrillex and Diplo", ["Skrillex", "Diplo"]),
        # Protected duos and stylized artist names (must NOT be split)
        ("Chase & Status", ["Chase & Status"]),
        ("Above & Beyond", ["Above & Beyond"]),
        ("Matisse & Sadko", ["Matisse & Sadko"]),
        ("Axwell Λ Ingrosso", ["Axwell Λ Ingrosso"]),
        ("Third ≡ Party", ["Third ≡ Party"]),
        ("Third ☰ Party", ["Third ☰ Party"]),
        ("Sultan + Shepard", ["Sultan + Shepard"]),
        ("Eli & Fur", ["Eli & Fur"]),
        ("W&W", ["W&W"]),
        ("Dimitri Vegas & Like Mike", ["Dimitri Vegas & Like Mike"]),
        ("Florence + The Machine", ["Florence + The Machine"]),
        ("Earth, Wind & Fire", ["Earth, Wind & Fire"]),
        ("Of Monsters and Men", ["Of Monsters and Men"]),
        ("Fred again..", ["Fred again.."]),
        ("BUNT.", ["BUNT."]),
        ("RÜFÜS DU SOL", ["RÜFÜS DU SOL"]),
        # Compound credits containing protected duos + other artists
        (
            "Martin Garrix & Matisse & Sadko ft. John Martin",
            ["Martin Garrix", "Matisse & Sadko", "John Martin"],
        ),
        (
            "Martin Garrix & Third ≡ Party ft. Oaks & Declan J Donovan",
            ["Martin Garrix", "Third ≡ Party", "Oaks", "Declan J Donovan"],
        ),
        (
            "| Sentinel & Alesso vs Martin Garrix & Jay Hardway vs Third ☰ Party & Max Elligot",
            ["Sentinel", "Alesso", "Martin Garrix", "Jay Hardway", "Third ☰ Party", "Max Elligot"],
        ),
        (
            "| Dimitri Vegas & Like Mike & Martin Garrix vs Afrojack & R3HAB",
            ["Dimitri Vegas & Like Mike", "Martin Garrix", "Afrojack", "R3HAB"],
        ),
        (
            "| Tiësto x Lucas & Steve",
            ["Tiësto", "Lucas & Steve"],
        ),
        (
            "| Faithless vs. Florence + The Machine vs. Matisse & Sadko",
            ["Faithless", "Florence + The Machine", "Matisse & Sadko"],
        ),
        # Names containing x / vs / and internally must NEVER be split
        ("ISOxo", ["ISOxo"]),
        ("Kx5", ["Kx5"]),
        ("Alesso", ["Alesso"]),
        ("Skrillex", ["Skrillex"]),
        ("Slander", ["Slander"]),
        ("Maddix", ["Maddix"]),
        ("OLLY ALEXANDER x ISOXO", ["OLLY ALEXANDER", "ISOXO"]),
        # Noise stripping & case-insensitive deduplication
        ("Martin Garrix - Topic", ["Martin Garrix"]),
        ("| Martin Garrix & martin garrix ft. Lauv", ["Martin Garrix", "Lauv"]),
        ("- Martin Garrix & Matisse & Sadko", ["Martin Garrix", "Matisse & Sadko"]),
        ("", []),
        (None, []),
    ],
)
def test_split_artist_credits(raw: str | None, expected: list[str]) -> None:
    assert split_artist_credits(raw) == expected


def test_stats_collab_splitting_preserves_song_display_and_genre_fallback(
    tmp_path: Path,
) -> None:
    db = init_db(tmp_path / "collab_stats.db")
    conn = connect(db)
    try:
        _seed_video(
            conn,
            video_id="SetCollab01",
            title="Martin Garrix @ Ultra Miami 2026",
            classification="live_set",
            event_name="ULTRA MIAMI 2026",
            duration_seconds=1200,
            performing_djs=["Martin Garrix"],
        )
        # Track 1: compound collab with protected duo
        _seed_track(
            conn,
            video_id="SetCollab01",
            start_seconds=0,
            artist="Martin Garrix & Matisse & Sadko ft. John Martin",
            title="Won't Let You Go",
        )
        # Track 2: collab whose genres are ONLY stored under the unsplit collab string
        _seed_track(
            conn,
            video_id="SetCollab01",
            start_seconds=600,
            artist="Zedd & Knock2",
            title="No Regrets",
        )
        _seed_listen(
            conn,
            video_id="SetCollab01",
            listened_at="2026-07-10T22:00:00+00:00",
            estimated_seconds=1200,
        )

        # Genres for Track 1 stored on split artists
        _seed_genre(conn, artist="Martin Garrix", tag="Progressive House", weight=1.0)
        _seed_genre(conn, artist="Matisse & Sadko", tag="Progressive House", weight=1.0)
        # Genres for Track 2 stored ONLY on full unsplit string (fallback coverage!)
        _seed_genre(conn, artist="Zedd & Knock2", tag="Bass House", weight=1.0)
        conn.commit()

        wrapped = build_wrapped(conn, "live_sets")

        # Default (include_featured=False): counts primary artists only (excludes ft. John Martin)
        artist_map = {a.name: a for a in wrapped.top_artists}
        assert set(artist_map.keys()) == {
            "Martin Garrix",
            "Matisse & Sadko",
            "Zedd",
            "Knock2",
        }
        assert artist_map["Martin Garrix"].play_count == 1
        assert artist_map["Matisse & Sadko"].play_count == 1
        assert wrapped.summary.unique_artists == 4

        # Opt-in (include_featured=True): includes featured vocalist John Martin
        wrapped_with_featured = build_wrapped(conn, "live_sets", include_featured=True)
        assert {a.name for a in wrapped_with_featured.top_artists} == {
            "Martin Garrix",
            "Matisse & Sadko",
            "John Martin",
            "Zedd",
            "Knock2",
        }
        assert wrapped_with_featured.summary.unique_artists == 5

        # TopSong keeps original clean collab display string!
        song_map = {s.title: s for s in wrapped.top_songs}
        assert song_map["Won't Let You Go"].artist == "Martin Garrix & Matisse & Sadko ft. John Martin"
        assert song_map["No Regrets"].artist == "Zedd & Knock2"

        # Genres credit BOTH split artists (Progressive House: 1+1=2.0) AND fallback (Bass House: 1.0)
        genre_map = {g.genre: g for g in wrapped.top_genres}
        assert genre_map["Progressive House"].weight == pytest.approx(2.0)
        assert genre_map["Bass House"].weight == pytest.approx(1.0)
    finally:
        conn.close()


def test_spotify_mode_splits_collab_artists_and_preserves_song_artist(
    tmp_path: Path,
) -> None:
    db = init_db(tmp_path / "spotify_collab.db")
    conn = connect(db)
    try:
        conn.execute(
            """
            INSERT INTO spotify_tracks (spotify_track_id, track_name, artist_name)
            VALUES ('sp1', 'In The Name Of Love', 'Martin Garrix & Bebe Rexha'),
                   ('sp2', 'Backbone', 'Chase & Status & Stormzy')
            """
        )
        conn.execute(
            """
            INSERT INTO spotify_listens (spotify_track_id, listened_at, duration_seconds, ms_played)
            VALUES ('sp1', '2026-06-05T19:00:00Z', 195, 195000),
                   ('sp2', '2026-06-06T20:00:00Z', 180, 180000)
            """
        )
        conn.commit()

        wrapped = build_wrapped(conn, "spotify")
        artist_names = {a.name for a in wrapped.top_artists}
        assert artist_names == {"Martin Garrix", "Bebe Rexha", "Chase & Status", "Stormzy"}
        song_artists = {s.title: s.artist for s in wrapped.top_songs}
        assert song_artists["In The Name Of Love"] == "Martin Garrix & Bebe Rexha"
        assert song_artists["Backbone"] == "Chase & Status & Stormzy"
    finally:
        conn.close()


# ---------------------------------------------------------------------------
# 2. Umbrella Genre Down-Weighting
# ---------------------------------------------------------------------------


def test_umbrella_genre_downweighting_preserves_h2_normalization(tmp_path: Path) -> None:
    assert {"Electronic", "Dance", "EDM", "Club", "House", "Pop"}.issubset(UMBRELLA_GENRES)
    assert UMBRELLA_GENRE_FACTOR == pytest.approx(0.0)

    db = init_db(tmp_path / "umbrella.db")
    conn = connect(db)
    try:
        _seed_video(
            conn,
            video_id="SetUmb00001",
            title="Umbrella Balance Set",
            classification="live_set",
            event_name="Red Rocks 2026",
            duration_seconds=1800,
            performing_djs=["SpecificArtist"],
        )
        # Artist 1: specific EDM + broad umbrella + meta-tag + crossover (10 plays)
        _seed_track(conn, video_id="SetUmb00001", start_seconds=0, artist="SpecificArtist", title="Song A")
        # Artist 2: umbrella-only tags (10 plays)
        _seed_track(conn, video_id="SetUmb00001", start_seconds=600, artist="UmbrellaOnlyArtist", title="Song B")

        for day in range(1, 11):
            _seed_listen(
                conn,
                video_id="SetUmb00001",
                listened_at=f"2026-07-{day:02d}T21:00:00+00:00",
                estimated_seconds=1800,
            )

        # SpecificArtist: Electronic/EDM/House/Pop dropped (0x), Special Purpose Artist excluded,
        # Progressive House (1.0) + Electro House (1.0) split 10 plays evenly (5.0 each).
        _seed_genre(conn, artist="SpecificArtist", tag="Electronic", weight=1.0)
        _seed_genre(conn, artist="SpecificArtist", tag="EDM", weight=1.0)
        _seed_genre(conn, artist="SpecificArtist", tag="House", weight=1.0)
        _seed_genre(conn, artist="SpecificArtist", tag="Pop", weight=1.0)
        _seed_genre(conn, artist="SpecificArtist", tag="Special Purpose Artist", weight=1.0)
        _seed_genre(conn, artist="SpecificArtist", tag="Progressive House", weight=1.0)
        _seed_genre(conn, artist="SpecificArtist", tag="Electro House", weight=1.0)

        # UmbrellaOnlyArtist: Dance (1.0), Club (1.0) -> NO specific tags, so weights stay at 1.0x!
        # Normalized: Dance = 0.5 * 10 = 5.0, Club = 0.5 * 10 = 5.0 (sum = 10.0!)
        _seed_genre(conn, artist="UmbrellaOnlyArtist", tag="Dance", weight=1.0)
        _seed_genre(conn, artist="UmbrellaOnlyArtist", tag="Club", weight=1.0)
        conn.commit()

        wrapped = build_wrapped(conn, "live_sets")
        by_genre = {g.genre: g for g in wrapped.top_genres}

        # Total mass across both artists = 10.0 + 10.0 = 20.0 (H2 invariant preserved!)
        assert sum(g.weight for g in wrapped.top_genres) == pytest.approx(20.0, abs=0.02)
        assert sum(g.share for g in wrapped.top_genres) == pytest.approx(1.0, abs=0.002)

        # Meta-tag and broad umbrellas dropped for SpecificArtist; specific subgenres get full mass
        assert "Special Purpose Artist" not in by_genre
        assert "Electronic" not in by_genre
        assert "EDM" not in by_genre
        assert "House" not in by_genre
        assert "Pop" not in by_genre
        assert by_genre["Progressive House"].weight == pytest.approx(5.0)
        assert by_genre["Electro House"].weight == pytest.approx(5.0)
        assert by_genre["Progressive House"].top_artists == ["SpecificArtist"]
        assert by_genre["Electro House"].top_artists == ["SpecificArtist"]

        # UmbrellaOnlyArtist's tags remain full strength (5.0 each, summing to 10.0)
        assert by_genre["Dance"].weight == pytest.approx(5.0)
        assert by_genre["Club"].weight == pytest.approx(5.0)
        assert by_genre["Dance"].top_artists == ["UmbrellaOnlyArtist"]

        # TopArtist carries top_songs and top_sets highlights
        by_artist = {a.name: a for a in wrapped.top_artists}
        assert [s.title for s in by_artist["SpecificArtist"].top_songs] == ["Song A"]
        assert [s.title for s in by_artist["SpecificArtist"].top_sets] == ["Umbrella Balance Set"]
    finally:
        conn.close()


# ---------------------------------------------------------------------------
# 3. Top Festivals & Venues Normalization + Aggregation
# ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("raw_event", "video_title", "expected"),
    [
        ("ULTRA MUSIC FESTIVAL MIAMI 2026", None, "Ultra Miami"),
        ("ULTRA MIAMI MAIN STAGE 2026", None, "Ultra Miami"),
        ("Ultra Music Festival (Miami 2026)", None, "Ultra Miami"),
        ("SWEDISH HOUSE MAFIA LIVE (", "UMF 2018 - SWEDISH HOUSE MAFIA LIVE (FULL SET)", "Ultra Miami"),
        ("ULTRA MUSIC FESTIVAL JAPAN 2025", None, "Ultra Japan"),
        ("ULTRA JAPAN 2026 [Livestream]", None, "Ultra Japan"),
        ("ULTRA EUROPE 2025 (FULL DJ SET)", None, "Ultra Europe"),
        ("TOMORROWLAND 2025 (W2)", None, "Tomorrowland"),
        ("Tomorrowland Belgium 2017 | Axwell Λ Ingrosso W2", None, "Tomorrowland"),
        ("Swedish House Mafia WE2 | Tomorrowland 2024", None, "Tomorrowland"),
        ("EDC LAS VEGAS 2025 (", "ILLENIUM B2B SLANDER - EDC LAS VEGAS 2025 (Full Set)", "EDC Las Vegas"),
        ("EDC Vegas 2024 (circuitGROUNDS) | Full Set", None, "EDC Las Vegas"),
        ("EDC Orlando 2026 - 4K@60fps", None, "EDC Orlando"),
        ("Zedd Live at EDC México 2026 (Full set 4k)", None, "EDC Mexico"),
        ("RED ROCKS 2025", None, "Red Rocks"),
        ("Red Rocks Amphitheatre | Full DJ Set", None, "Red Rocks"),
        ("Lost Lands 2025 - Full Set", None, "Lost Lands"),
        ("LOST LANDS MUSIC FESTIVAL 2026", None, "Lost Lands"),
        ("LOLLAPALOOZA CHICAGO 2026", None, "Lollapalooza Chicago"),
        ("COACHELLA 2026 Weekend 2", None, "Coachella"),
        ("Armin van Buuren live at A State of Trance 2025 (Friday | Area 1)", None, "A State of Trance"),
        ("Chase & Status | Boiler Room: London", None, "Boiler Room"),
        ("AMF 2024", None, "AMF"),
        ("The Gorge 2026 [4K]", None, "The Gorge"),
        ("COW PALACE", None, "Cow Palace"),
        ("Storm Electronic Music Festival Guangzhou, China 2025-01-01 Full-set", None, "Storm Festival"),
        ("Storm Festival 2025 Nanjing Full Set", None, "Storm Festival"),
        ("Siam Songkran Music Festival, Bangkok, Thailand 2026", None, "Siam Songkran"),
        # Clean generic non-aliased venues
        ("SUPERSONIC BALLROOM [", "ALLEYCVT - SUPERSONIC BALLROOM [FULL SET]", "Supersonic Ballroom"),
        ("Live from Atomium Brussels", "Tiësto - Live from Atomium Brussels", "Atomium Brussels"),
        ("LIVE AT ACADEMY LA (2026)", "TELYKAST - LIVE AT ACADEMY LA (2026)", "Academy LA"),
        # Empty / junk / vlog titles must return None
        (None, None, None),
        ("", "", None),
        (
            "Sharp Focus for ADHD Brains | Organic House | ADHD High Focus Support",
            "Sharp Focus for ADHD Brains | Organic House | ADHD High Focus Support",
            None,
        ),
        (
            "I Flew 15,000km To Find Out If Tomorrowland 2026 Is Worth The Hype",
            "I Flew 15,000km To Find Out If Tomorrowland 2026 Is Worth The Hype",
            None,
        ),
        (
            "End of the Year",
            "Proximity - End of the Year Mix (Best Songs of 2025)",
            None,
        ),
        (
            "Random Unparsed Video Title Without Any Venue",
            "Random Unparsed Video Title Without Any Venue",
            None,
        ),
    ],
)
def test_normalize_festival_name(
    raw_event: str | None, video_title: str | None, expected: str | None
) -> None:
    assert normalize_festival_name(raw_event, video_title) == expected


def test_top_festivals_aggregation_live_combined_and_spotify(tmp_path: Path) -> None:
    db = init_db(tmp_path / "festivals.db")
    conn = connect(db)
    try:
        # 2 Ultra Miami sets (different raw spellings) -> should collapse into 1 "Ultra Miami" entry
        _seed_video(
            conn,
            video_id="UltraSet001",
            title="MARTIN GARRIX LIVE @ ULTRA MUSIC FESTIVAL MIAMI 2026",
            classification="live_set",
            event_name="ULTRA MUSIC FESTIVAL MIAMI 2026",
            performing_djs=["MARTIN GARRIX", "UMF 2026"],
        )
        _seed_video(
            conn,
            video_id="UltraSet002",
            title="JOHN SUMMIT LIVE @ ULTRA MIAMI MAIN STAGE 2026",
            classification="live_set",
            event_name="ULTRA MIAMI MAIN STAGE 2026",
            performing_djs=["John Summit", "Martin Garrix"],
        )
        # 1 Tomorrowland set
        _seed_video(
            conn,
            video_id="TmlSet00001",
            title="Swedish House Mafia WE2 | Tomorrowland 2025",
            classification="live_set",
            event_name="TOMORROWLAND 2025 (W2)",
            performing_djs=["Swedish House Mafia", "Tomorrowland Belgium 2025"],
        )
        # 1 junk non-festival video (must be ignored in top_festivals)
        _seed_video(
            conn,
            video_id="JunkSet0001",
            title="Sharp Focus for ADHD Brains | Organic House",
            classification="live_set",
            event_name="Sharp Focus for ADHD Brains | Organic House",
            performing_djs=[],
        )

        # UltraSet001: 3 listens (3000s), UltraSet002: 2 listens (2000s) -> Ultra Miami: 2 sets, 5 listens, 5000s
        for idx in range(3):
            _seed_listen(
                conn,
                video_id="UltraSet001",
                listened_at=f"2026-04-0{idx + 1}T20:00:00Z",
                estimated_seconds=1000,
            )
        for idx in range(2):
            _seed_listen(
                conn,
                video_id="UltraSet002",
                listened_at=f"2026-04-1{idx + 1}T20:00:00Z",
                estimated_seconds=1000,
            )
        # Tomorrowland: 1 set, 2 listens, 4000s
        for idx in range(2):
            _seed_listen(
                conn,
                video_id="TmlSet00001",
                listened_at=f"2026-07-0{idx + 1}T18:00:00Z",
                estimated_seconds=2000,
            )
        # Junk: 5 listens (must NOT show up in top_festivals)
        for idx in range(5):
            _seed_listen(
                conn,
                video_id="JunkSet0001",
                listened_at=f"2026-08-0{idx + 1}T12:00:00Z",
                estimated_seconds=1800,
            )

        # Also seed a Spotify listen to test spotify mode returns top_festivals=[]
        conn.execute(
            "INSERT INTO spotify_tracks (spotify_track_id, track_name, artist_name) VALUES ('sp1', 'Shiver', 'John Summit')"
        )
        conn.execute(
            "INSERT INTO spotify_listens (spotify_track_id, listened_at, duration_seconds, ms_played) VALUES ('sp1', '2026-05-01T15:00:00Z', 210, 210000)"
        )
        conn.commit()

        for mode in ("live_sets", "combined"):
            wrapped = build_wrapped(conn, mode)
            assert [f.name for f in wrapped.top_festivals] == ["Ultra Miami", "Tomorrowland"]
            ultra = wrapped.top_festivals[0]
            assert ultra.set_count == 2
            assert ultra.listen_count == 5
            assert ultra.total_seconds == 5000
            # Mixed-case DJ spelling chosen and festival-name DJ ("UMF 2026") excluded
            assert ultra.djs == ["Martin Garrix", "John Summit"]

            tml = wrapped.top_festivals[1]
            assert tml.set_count == 1
            assert tml.listen_count == 2
            assert tml.total_seconds == 4000
            assert tml.djs == ["Swedish House Mafia"]

        sp = build_wrapped(conn, "spotify")
        assert sp.top_festivals == []
    finally:
        conn.close()


# ---------------------------------------------------------------------------
# 4. Monthly Listening & Listening Rhythm
# ---------------------------------------------------------------------------


def test_build_listening_timeline_empty_returns_empty_and_none() -> None:
    monthly, rhythm = build_listening_timeline([], 2026)
    assert monthly == []
    assert rhythm is None


@pytest.mark.parametrize(
    ("hour", "expected_period"),
    [
        (0, "Late Night"),
        (4, "Late Night"),
        (5, "Morning"),
        (11, "Morning"),
        (12, "Afternoon"),
        (16, "Afternoon"),
        (17, "Evening"),
        (20, "Evening"),
        (21, "Night Owl"),
        (23, "Night Owl"),
    ],
)
def test_build_listening_timeline_period_boundaries(
    hour: int, expected_period: str
) -> None:
    rows = [{"listened_at": f"2026-07-04T{hour:02d}:30:00Z", "estimated_seconds": 3600}]
    monthly, rhythm = build_listening_timeline(rows, 2026)
    assert len(monthly) == 12
    assert rhythm is not None
    assert rhythm.peak_hour == hour
    assert rhythm.peak_period == expected_period
    assert rhythm.peak_month == "July"
    assert rhythm.peak_month_hours == 1.0
    assert rhythm.peak_weekday == "Saturday"  # 2026-07-04 is Saturday
    assert rhythm.active_days == 1


def test_build_listening_timeline_zero_fills_12_months_and_handles_formats() -> None:
    rows = [
        # July: 2 listens on same day (2026-07-01, Wednesday), Z + offset, 5400s + 1800s = 2.0h
        {"listened_at": "2026-07-01T22:00:00Z", "estimated_seconds": 5400},
        {"listened_at": "2026-07-01T22:45:00+00:00", "estimated_seconds": 1800},
        # March: naive timestamp, 1800s = 0.5h (2026-03-02, Monday)
        {"listened_at": "2026-03-02T09:15:00", "duration_seconds": 1800},
        # Invalid timestamp should be skipped gracefully
        {"listened_at": "not-a-timestamp", "estimated_seconds": 9999},
    ]
    monthly, rhythm = build_listening_timeline(rows, 2026)

    assert len(monthly) == 12
    assert [m.month for m in monthly] == [f"2026-{i:02d}" for i in range(1, 13)]
    assert [m.label for m in monthly] == [
        "Jan", "Feb", "Mar", "Apr", "May", "Jun",
        "Jul", "Aug", "Sep", "Oct", "Nov", "Dec",
    ]
    assert monthly[2].hours == 0.5
    assert monthly[2].listen_count == 1
    assert monthly[6].hours == 2.0
    assert monthly[6].listen_count == 2
    assert monthly[0].hours == 0.0
    assert monthly[0].listen_count == 0

    assert rhythm is not None
    assert rhythm.peak_month == "July"
    assert rhythm.peak_month_hours == 2.0
    assert rhythm.peak_hour == 22
    assert rhythm.peak_period == "Night Owl"
    assert rhythm.peak_weekday == "Wednesday"
    assert rhythm.active_days == 2


def test_listening_timeline_across_all_modes_in_build_wrapped(tmp_path: Path) -> None:
    db = init_db(tmp_path / "timeline_modes.db")
    conn = connect(db)
    try:
        _seed_video(
            conn,
            video_id="LiveVid0001",
            title="Set @ Red Rocks 2026",
            classification="live_set",
            event_name="Red Rocks 2026",
            performing_djs=["Martin Garrix"],
        )
        _seed_video(
            conn,
            video_id="YtVid000001",
            title="High On Life",
            classification="yt_music",
            channel_title="Martin Garrix",
        )
        # Live set in July at 23:00 (2h)
        _seed_listen(
            conn,
            video_id="LiveVid0001",
            listened_at="2026-07-05T23:00:00+00:00",
            estimated_seconds=7200,
        )
        # YT Music in August at 08:00 (3h across 3 listens on 2 days) -> shifts peak in combined mode!
        _seed_listen(
            conn,
            video_id="YtVid000001",
            listened_at="2026-08-03T08:00:00+00:00",
            estimated_seconds=5400,
            source_header="YouTube Music",
        )
        _seed_listen(
            conn,
            video_id="YtVid000001",
            listened_at="2026-08-10T08:30:00+00:00",
            estimated_seconds=5400,
            source_header="YouTube Music",
        )
        # Spotify in November at 14:00 (1h)
        conn.execute(
            "INSERT INTO spotify_tracks (spotify_track_id, track_name, artist_name) VALUES ('sp1', 'Shiver', 'John Summit')"
        )
        conn.execute(
            "INSERT INTO spotify_listens (spotify_track_id, listened_at, duration_seconds, ms_played) VALUES ('sp1', '2026-11-12T14:00:00Z', 3600, 3600000)"
        )
        conn.commit()

        live = build_wrapped(conn, "live_sets")
        assert len(live.monthly_listening) == 12
        assert live.listening_rhythm is not None
        assert live.listening_rhythm.peak_month == "July"
        assert live.listening_rhythm.peak_hour == 23
        assert live.listening_rhythm.peak_period == "Night Owl"
        assert live.listening_rhythm.active_days == 1

        combined = build_wrapped(conn, "combined")
        assert len(combined.monthly_listening) == 12
        assert combined.listening_rhythm is not None
        assert combined.listening_rhythm.peak_month == "August"
        assert combined.listening_rhythm.peak_month_hours == 3.0
        assert combined.listening_rhythm.peak_hour == 8
        assert combined.listening_rhythm.peak_period == "Morning"
        assert combined.listening_rhythm.peak_weekday == "Monday"
        assert combined.listening_rhythm.active_days == 3

        sp = build_wrapped(conn, "spotify")
        assert len(sp.monthly_listening) == 12
        assert sp.listening_rhythm is not None
        assert sp.listening_rhythm.peak_month == "November"
        assert sp.listening_rhythm.peak_month_hours == 1.0
        assert sp.listening_rhythm.peak_hour == 14
        assert sp.listening_rhythm.peak_period == "Afternoon"
        assert sp.listening_rhythm.active_days == 1
    finally:
        conn.close()


# ---------------------------------------------------------------------------
# 5. FastAPI /api/wrapped Contract Verification
# ---------------------------------------------------------------------------


def test_api_wrapped_returns_festivals_monthly_and_rhythm_contract(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    db = tmp_path / "api_story_metrics.db"
    pipeline_mod.run_ingest(db_path=db, year=2026, use_fixture=True)
    run_spotify_ingest(use_fixture=True, db_path=db, year=2026, offline=True)
    monkeypatch.setenv("WRAPPED_DB_PATH", str(db))

    with TestClient(app) as client:
        for mode in ("live_sets", "combined", "spotify"):
            resp = client.get(f"/api/wrapped?mode={mode}")
            assert resp.status_code == 200
            body = resp.json()

            assert "top_festivals" in body
            assert "monthly_listening" in body
            assert "listening_rhythm" in body

            monthly = body["monthly_listening"]
            assert len(monthly) == 12
            assert monthly[0]["month"] == "2026-01"
            assert monthly[0]["label"] == "Jan"
            assert monthly[11]["month"] == "2026-12"
            assert monthly[11]["label"] == "Dec"
            assert all(
                isinstance(m["hours"], (int, float)) and isinstance(m["listen_count"], int)
                for m in monthly
            )

            rhythm = body["listening_rhythm"]
            assert rhythm is not None
            assert isinstance(rhythm["peak_month"], str)
            assert isinstance(rhythm["peak_month_hours"], (int, float))
            assert 0 <= rhythm["peak_hour"] <= 23
            assert rhythm["peak_period"] in {
                "Late Night",
                "Morning",
                "Afternoon",
                "Evening",
                "Night Owl",
            }
            assert rhythm["peak_weekday"] in {
                "Monday",
                "Tuesday",
                "Wednesday",
                "Thursday",
                "Friday",
                "Saturday",
                "Sunday",
            }
            assert rhythm["active_days"] >= 1
            assert rhythm["timezone"] == "UTC"

            if mode == "spotify":
                assert body["top_festivals"] == []
            else:
                assert len(body["top_festivals"]) >= 1
                fest = body["top_festivals"][0]
                assert set(fest.keys()) == {
                    "name",
                    "set_count",
                    "listen_count",
                    "total_seconds",
                    "djs",
                    "year_counts",
                }
                assert fest["set_count"] >= 1
                assert fest["listen_count"] >= 1
                assert isinstance(fest["djs"], list)
                assert isinstance(fest["year_counts"], dict)

        # Timezone query parameter shifts listening_rhythm buckets and reports timezone
        la_resp = client.get("/api/wrapped?mode=live_sets&tz=America/Los_Angeles")
        assert la_resp.status_code == 200
        la_rhythm = la_resp.json()["listening_rhythm"]
        assert la_rhythm is not None
        assert la_rhythm["timezone"] == "America/Los_Angeles"


def test_timezone_conversion_and_festival_year_counts(tmp_path: Path) -> None:
    db = init_db(tmp_path / "tz_years.db")
    conn = connect(db)
    try:
        _seed_video(
            conn,
            video_id="Ultra2025A",
            title="Martin Garrix @ Ultra Miami 2025",
            classification="live_set",
            event_name="Ultra Miami 2025",
            duration_seconds=3600,
            performing_djs=["Martin Garrix"],
        )
        _seed_video(
            conn,
            video_id="Ultra2026A",
            title="Alesso @ Ultra Miami 2026",
            classification="live_set",
            event_name="Ultra Miami 2026",
            duration_seconds=3600,
            performing_djs=["Alesso"],
        )
        _seed_video(
            conn,
            video_id="Ultra2026B",
            title="Calvin Harris @ Ultra Miami 2026",
            classification="live_set",
            event_name="Ultra Miami 2026",
            duration_seconds=3600,
            performing_djs=["Calvin Harris"],
        )
        # 2026-07-15T03:00:00Z -> 2026-07-14 20:00 (8 PM PDT, Tuesday) in America/Los_Angeles
        for vid in ("Ultra2025A", "Ultra2026A", "Ultra2026B"):
            _seed_listen(
                conn,
                video_id=vid,
                listened_at="2026-07-15T03:00:00+00:00",
                estimated_seconds=3600,
            )
        conn.commit()

        utc_wrapped = build_wrapped(conn, "live_sets")
        assert utc_wrapped.listening_rhythm is not None
        assert utc_wrapped.listening_rhythm.timezone == "UTC"
        assert utc_wrapped.listening_rhythm.peak_hour == 3
        assert utc_wrapped.listening_rhythm.peak_period == "Late Night"
        assert utc_wrapped.listening_rhythm.peak_weekday == "Wednesday"

        la_wrapped = build_wrapped(conn, "live_sets", tz_name="America/Los_Angeles")
        assert la_wrapped.listening_rhythm is not None
        assert la_wrapped.listening_rhythm.timezone == "America/Los_Angeles"
        assert la_wrapped.listening_rhythm.peak_hour == 20
        assert la_wrapped.listening_rhythm.peak_period == "Evening"
        assert la_wrapped.listening_rhythm.peak_weekday == "Tuesday"

        # Invalid timezone safely falls back to UTC
        bad_tz = build_wrapped(conn, "live_sets", tz_name="Not/A_Real_Zone")
        assert bad_tz.listening_rhythm is not None
        assert bad_tz.listening_rhythm.timezone == "UTC"
        assert bad_tz.listening_rhythm.peak_hour == 3

        # Festival year_counts counts unique sets per festival year sorted newest-first
        assert len(utc_wrapped.top_festivals) == 1
        ultra = utc_wrapped.top_festivals[0]
        assert ultra.name == "Ultra Miami"
        assert ultra.set_count == 3
        assert ultra.year_counts == {"2026": 2, "2025": 1}
    finally:
        conn.close()


def test_collect_genre_lookup_artists_splits_collabs_protects_duos_and_skips_placeholders() -> None:
    from app.artist_credits import collect_genre_lookup_artists

    raw = [
        "Martin Garrix & DubVision ft. Shaun Farrugia",
        "Martin Garrix & Matisse & Sadko",
        "Chase & Status ft. Bou",
        "ID",
        "ID-ID",
        "Unknown",
        "TBD",
        "dubvision",  # case-variant duplicate
    ]
    skip = {"martin garrix"}
    pending = collect_genre_lookup_artists(raw, skip)
    assert pending == ["DubVision", "Shaun Farrugia", "Matisse & Sadko", "Chase & Status", "Bou"]


def test_pipeline_phase3_splits_collab_artists_and_skips_placeholders(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from app.db import get_connection, init_db
    import ingest.pipeline as pipeline_mod

    db = tmp_path / "split_genres.db"
    init_db(db)
    with get_connection(db) as conn:
        conn.execute(
            """
            INSERT INTO videos (
                video_id, title, description, channel_title, category_id,
                duration_seconds, thumbnail_url, classification,
                youtube_fetched, gemini_fetched, enriched_at
            ) VALUES (
                'SetSplit01', 'Martin Garrix Live @ Red Rocks 2025', '', 'Martin Garrix', '10',
                3600, NULL, 'live_set', 1, 1, '2026-06-01T00:00:00+00:00'
            )
            """
        )
        conn.execute(
            """
            INSERT INTO tracks (video_id, start_seconds, artist, title, remix_artist)
            VALUES
                ('SetSplit01', 0, 'Martin Garrix & DubVision ft. Shaun Farrugia', 'Wherever You Are', NULL),
                ('SetSplit01', 240, 'Martin Garrix & Matisse & Sadko', 'Good Morning', NULL),
                ('SetSplit01', 480, 'ID', 'ID', NULL),
                ('SetSplit01', 600, 'Unknown', 'Intro', NULL)
            """
        )
        # Martin Garrix is already cached in genres
        conn.execute(
            "INSERT INTO genres (artist, track_title, tag, weight) VALUES ('Martin Garrix', '', 'Progressive House', 1.0)"
        )

    looked_up: list[str] = []

    def fake_fetch_artist_tags(
        artist: str,
        *,
        status: dict[str, bool] | None = None,
        **kwargs: object,
    ) -> list[tuple[str, float]]:
        looked_up.append(artist)
        if status is not None:
            status["ok"] = True
        return [("Progressive House", 0.9)]

    history = tmp_path / "watch-history.json"
    history.write_text("[]", encoding="utf-8")

    monkeypatch.setenv("YOUTUBE_API_KEY", "yt-key")
    monkeypatch.setenv("GEMINI_API_KEY", "gem-key")
    monkeypatch.setattr(pipeline_mod, "create_genai_client", lambda key: object())
    monkeypatch.setattr(pipeline_mod, "fetch_artist_tags", fake_fetch_artist_tags)

    pipeline_mod.run_ingest(
        input_path=history, db_path=db, year=2026, reclassify=False, reparse_sets=False
    )

    assert looked_up == ["DubVision", "Shaun Farrugia", "Matisse & Sadko"]


def test_split_artist_credits_handles_mashups_presents_and_parentheticals() -> None:
    assert split_artist_credits("Martin Garrix & Mesto w/ Benny Benassi pres. The Biz") == [
        "Martin Garrix",
        "Mesto",
        "Benny Benassi",
        "The Biz",
    ]
    assert split_artist_credits("Joy Orbison / 070 Shake") == ["Joy Orbison", "070 Shake"]
    # Unspaced slash artist names stay intact
    assert split_artist_credits("KI/KI & AR/CO") == ["KI/KI", "AR/CO"]
    # Leading feat./ft. markers and 2-letter country disambiguators are cleaned
    assert split_artist_credits("feat. Pedro Costa") == ["Pedro Costa"]
    assert split_artist_credits("Cherry (UA) & Iman (SE)") == ["Cherry", "Iman"]
    # Balanced non-featured parentheticals are not broken mid-paren
    assert split_artist_credits("Ian Asher & Olly Alexander (Years & Years)") == [
        "Ian Asher",
        "Olly Alexander (Years & Years)",
    ]


def test_stats_deduplicates_diacritic_and_symbol_artists_and_excludes_placeholder_songs(
    tmp_path: Path,
) -> None:
    from app.artist_credits import canonical_artist_key

    assert canonical_artist_key("Tiësto") == canonical_artist_key("Tiesto") == "tiesto"
    assert (
        canonical_artist_key("Third ≡ Party")
        == canonical_artist_key("Third ☰ Party")
        == canonical_artist_key("Third Party")
        == "third party"
    )
    assert canonical_artist_key("Fred again..") == canonical_artist_key("Fred again…") == "fred again"

    db = init_db(tmp_path / "canonical_dedupe.db")
    conn = connect(db)
    try:
        _seed_video(
            conn,
            video_id="SetCanon01",
            title="Festival Live Set 2026",
            classification="live_set",
            event_name="Ultra 2026",
            duration_seconds=1800,
            performing_djs=["Tiësto"],
        )
        _seed_track(conn, video_id="SetCanon01", start_seconds=0, artist="Tiësto", title="Adagio")
        _seed_track(conn, video_id="SetCanon01", start_seconds=300, artist="Tiesto", title="Traffic")
        _seed_track(
            conn, video_id="SetCanon01", start_seconds=600, artist="Third ≡ Party", title="Free"
        )
        _seed_track(
            conn, video_id="SetCanon01", start_seconds=900, artist="Third Party", title="Lions"
        )
        # Placeholder tracks should NOT inflate unique_songs
        _seed_track(conn, video_id="SetCanon01", start_seconds=1200, artist="Tiësto", title="ID")
        _seed_track(conn, video_id="SetCanon01", start_seconds=1500, artist="ID", title="ID")
        _seed_listen(
            conn,
            video_id="SetCanon01",
            listened_at="2026-07-01T20:00:00+00:00",
            estimated_seconds=1800,
        )
        _seed_genre(conn, artist="Tiësto", tag="Trance", weight=1.0)
        conn.commit()

        wrapped = build_wrapped(conn, "live_sets")
        # Only 2 canonical artists (Tiësto + Third Party), not 4!
        assert wrapped.summary.unique_artists == 2
        # Only 4 real unique songs (2 ID placeholders excluded), while total tracks_played stays 6
        assert wrapped.summary.unique_songs == 4
        assert wrapped.summary.tracks_played == 6

        artists_by_name = {a.name: a.play_count for a in wrapped.top_artists}
        assert artists_by_name["Tiësto"] == 3  # Adagio + Traffic + Tiësto ID
        assert sum(
            count for name, count in artists_by_name.items() if "third" in name.lower()
        ) == 2
        assert wrapped.top_genres[0].genre == "Trance"
    finally:
        conn.close()


def test_split_primary_and_featured_artists_separates_vocalists_and_mashups() -> None:
    from app.artist_credits import split_primary_and_featured_artists

    primaries, featured = split_primary_and_featured_artists(
        "Martin Garrix & Third ≡ Party ft. Oaks & Declan J Donovan"
    )
    assert primaries == ["Martin Garrix", "Third ≡ Party"]
    assert featured == ["Oaks", "Declan J Donovan"]

    # Mashups keep left-side producers as primary and move ft. vocalists + right-side acapellas to secondary
    m_primaries, m_featured = split_primary_and_featured_artists(
        "Martin Garrix & Mesto ft. WILHELM w/ Benny Benassi pres. The Biz"
    )
    assert m_primaries == ["Martin Garrix", "Mesto"]
    assert m_featured == ["WILHELM", "Benny Benassi", "The Biz"]

    # Parenthesized featured credits also go to featured
    p_primaries, p_featured = split_primary_and_featured_artists("John Summit (feat. Hayla)")
    assert p_primaries == ["John Summit"]
    assert p_featured == ["Hayla"]


def test_stats_groups_remixes_with_dominant_version_as_master_and_returns_top_20(
    tmp_path: Path,
) -> None:
    db = init_db(tmp_path / "remix_master_and_top20.db")
    conn = connect(db)
    try:
        # Create 22 live sets so we verify top_sets / top_djs / top_artists / top_songs cap at 20
        for idx in range(1, 23):
            vid = f"SetTop{idx:02d}"
            dj = f"DJ Headliner {idx:02d}"
            _seed_video(
                conn,
                video_id=vid,
                title=f"{dj} @ Festival {idx:02d} 2026",
                classification="live_set",
                event_name=f"Festival {idx:02d} 2026",
                duration_seconds=1800,
                performing_djs=[dj],
            )
            _seed_track(
                conn,
                video_id=vid,
                start_seconds=0,
                artist=f"Producer {idx:02d}",
                title=f"Anthem {idx:02d}",
            )
            _seed_listen(
                conn,
                video_id=vid,
                listened_at=f"2026-07-{min(idx, 28):02d}T{idx % 24:02d}:00:00+00:00",
                estimated_seconds=1800,
            )

        # Seed Cinema across 3 versions where Skrillex Remix (6 plays) beats Original (3 plays) & Luca Lush (3 plays)
        _seed_video(
            conn,
            video_id="SetCinema",
            title="Skrillex @ Red Rocks 2026",
            classification="live_set",
            event_name="Red Rocks 2026",
            duration_seconds=3600,
            performing_djs=["Skrillex"],
        )
        _seed_track(
            conn,
            video_id="SetCinema",
            start_seconds=0,
            artist="Benny Benassi ft. Gary Go",
            title="Cinema",
            remix_artist="Skrillex",
        )
        _seed_track(
            conn,
            video_id="SetCinema",
            start_seconds=300,
            artist="Benny Benassi ft. Gary Go",
            title="Cinema",
            remix_artist="Skrillex Remix",
        )
        _seed_track(
            conn,
            video_id="SetCinema",
            start_seconds=600,
            artist="Benny Benassi ft. Gary Go",
            title="Cinema",
            remix_artist=None,
        )
        _seed_track(
            conn,
            video_id="SetCinema",
            start_seconds=900,
            artist="Benny Benassi",
            title="Cinema (Acappella)",
            remix_artist="Luca Lush",
        )
        # 3 listens of SetCinema -> Skrillex Remix gets 6 plays (2 cues x 3), Original gets 3, Luca Lush gets 3
        for day in (1, 2, 3):
            _seed_listen(
                conn,
                video_id="SetCinema",
                listened_at=f"2026-08-0{day}T21:00:00+00:00",
                estimated_seconds=1800,
            )
        conn.commit()

        wrapped = build_wrapped(conn, "live_sets")
        assert len(wrapped.top_sets) == 20
        assert len(wrapped.top_djs) == 20
        assert len(wrapped.top_artists) == 20
        assert len(wrapped.top_songs) == 20
        assert wrapped.summary.unique_djs == 23  # 22 DJ Headliners + Skrillex

        cinema = wrapped.top_songs[0]
        assert cinema.title == "Cinema"
        # Dominant Skrillex remix is promoted to Master!
        assert cinema.remix_artist in {"Skrillex", "Skrillex Remix"}
        assert cinema.play_count == 12
        assert cinema.version_count == 3
        assert cinema.remix_count == 2
        assert cinema.versions[0].is_master is True
        assert cinema.versions[0].label == "Skrillex Remix"
        assert cinema.versions[0].play_count == 6
        assert {v.label for v in cinema.versions} == {
            "Skrillex Remix",
            "Original",
            "Luca Lush Remix",
        }
        # Gary Go (ft.) excluded by default, included with include_featured=True
        assert all(a.name != "Gary Go" for a in wrapped.top_artists)
        wrapped_feat = build_wrapped(conn, "live_sets", include_featured=True)
        assert any(a.name == "Gary Go" for a in wrapped_feat.top_artists)
    finally:
        conn.close()


def test_stats_dedupes_reversed_collabs_unknown_artists_and_embedded_vip(
    tmp_path: Path,
) -> None:
    db = init_db(tmp_path / "song_overlap_dedupe.db")
    conn = connect(db)
    try:
        _seed_video(
            conn,
            video_id="SetDedupe01",
            title="Alesso @ Ultra 2026",
            classification="live_set",
            event_name="Ultra 2026",
            duration_seconds=3600,
            performing_djs=["Alesso"],
        )
        # Reversed collab order + Unknown artist for the exact same song
        _seed_track(
            conn, video_id="SetDedupe01", start_seconds=0, artist="Alesso & Calvin Harris", title="Under Control"
        )
        _seed_track(
            conn,
            video_id="SetDedupe01",
            start_seconds=300,
            artist="Calvin Harris & Alesso ft. Hurts",
            title="Under Control (Acappella)",
        )
        _seed_track(
            conn, video_id="SetDedupe01", start_seconds=600, artist="Unknown", title="Under Control"
        )
        # Embedded (VIP) in title should group with Original under one unique song
        _seed_track(
            conn, video_id="SetDedupe01", start_seconds=900, artist="ALLEYCVT", title="In The Alley"
        )
        _seed_track(
            conn, video_id="SetDedupe01", start_seconds=1200, artist="ALLEYCVT", title="In The Alley (VIP)"
        )
        # Mashup stays counted as its own unique song, while right-side Katy Perry is excluded from primary artists
        _seed_track(
            conn,
            video_id="SetDedupe01",
            start_seconds=1500,
            artist="Alesso vs. Katy Perry",
            title="Heroes vs. Firework (Alesso Mashup)",
        )
        _seed_listen(
            conn,
            video_id="SetDedupe01",
            listened_at="2026-09-01T20:00:00+00:00",
            estimated_seconds=2400,
        )
        conn.commit()

        wrapped = build_wrapped(conn, "live_sets")
        # 3 unique songs: Under Control (merged 3 rows), In The Alley (merged 2 rows), Heroes vs. Firework (mashup kept)
        assert wrapped.summary.unique_songs == 3
        assert wrapped.summary.unique_djs == 1

        by_title = {s.title: s for s in wrapped.top_songs}
        assert by_title["Under Control"].play_count == 3
        assert by_title["In The Alley"].play_count == 2
        assert by_title["In The Alley"].version_count == 2
        assert {v.label for v in by_title["In The Alley"].versions} == {"Original", "VIP"}

        # Primary artists exclude both ft. Hurts AND mashup right-side Katy Perry
        primary_names = {a.name for a in wrapped.top_artists}
        assert primary_names == {"Alesso", "Calvin Harris", "ALLEYCVT"}

        # Including featured & mashup artists brings back Hurts and Katy Perry
        wrapped_all = build_wrapped(conn, "live_sets", include_featured=True)
        assert {"Hurts", "Katy Perry"}.issubset({a.name for a in wrapped_all.top_artists})
    finally:
        conn.close()




