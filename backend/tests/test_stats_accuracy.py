"""Unit and integration tests for H1 (duration & track stats accuracy) and H2 (genre normalization)."""

from __future__ import annotations

import json
import sqlite3
from pathlib import Path

import pytest

from app.db import connect, init_db
from app.stats import _estimate_listen_track_durations, build_wrapped
from ingest.pipeline import run_ingest


def _seed_video(
    conn: sqlite3.Connection,
    *,
    video_id: str,
    title: str,
    classification: str,
    duration_seconds: int | None = 3600,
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
            title,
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
# H1: Pipeline integration — session-ending listens use duration_seconds
# ---------------------------------------------------------------------------


def test_h1_pipeline_uses_video_duration_for_session_end_listens(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
):
    history_path = tmp_path / "watch-history.json"
    history_path.write_text(
        json.dumps(
            [
                # 1) Non-session-end partial listen of a 90-min set (+15m -> 900s)
                {
                    "header": "YouTube",
                    "title": "Watched 90m Set Partial",
                    "titleUrl": "https://www.youtube.com/watch?v=LiveSet90aa",
                    "time": "2026-06-01T18:00:00.000Z",
                },
                # 2) Non-session-end song listen (+10m gap, but song is 215s -> capped at 215s)
                {
                    "header": "YouTube Music",
                    "title": "Watched Short Song",
                    "titleUrl": "https://music.youtube.com/watch?v=Song215sbbb",
                    "time": "2026-06-01T18:15:00.000Z",
                },
                # 3) Session-end (overnight gap > 6h) 90-min live set -> full 5400s!
                {
                    "header": "YouTube",
                    "title": "Watched 90m Set Full",
                    "titleUrl": "https://www.youtube.com/watch?v=LiveSet90aa",
                    "time": "2026-06-01T18:25:00.000Z",
                },
                # 4) Final entry with unknown duration (duration_seconds=None) -> falls back to 180s
                {
                    "header": "YouTube",
                    "title": "Watched Unknown Duration Final",
                    "titleUrl": "https://www.youtube.com/watch?v=NoDurFinccc",
                    "time": "2026-06-02T12:00:00.000Z",
                },
            ]
        ),
        encoding="utf-8",
    )

    monkeypatch.setenv("YOUTUBE_API_KEY", "test-yt-key")
    monkeypatch.delenv("GEMINI_API_KEY", raising=False)
    monkeypatch.setattr(
        "ingest.pipeline.fetch_videos",
        lambda ids, key, **kw: {
            "LiveSet90aa": {
                "title": "Charlotte de Witte @ Awakenings 2026 Live Set",
                "description": "",
                "channel_title": "Awakenings",
                "category_id": "10",
                "duration_seconds": 5400,
                "thumbnail_url": None,
            },
            "Song215sbbb": {
                "title": "John Summit - Air Up There",
                "description": "",
                "channel_title": "John Summit",
                "category_id": "10",
                "duration_seconds": 215,
                "thumbnail_url": None,
            },
            "NoDurFinccc": {
                "title": "Mystery Stream",
                "description": "",
                "channel_title": "Mystery",
                "category_id": "10",
                "duration_seconds": None,
                "thumbnail_url": None,
            },
        },
    )
    monkeypatch.setattr("ingest.pipeline.fetch_top_comments", lambda vid, key, **kw: [])
    monkeypatch.setattr(
        "ingest.pipeline.fetch_artist_tags", lambda artist, **kwargs: []
    )

    db = tmp_path / "wrapped.db"
    run_ingest(input_path=history_path, db_path=db, year=2026, offline=False)

    conn = connect(db)
    try:
        rows = conn.execute(
            "SELECT video_id, listened_at, estimated_seconds FROM listens ORDER BY listened_at"
        ).fetchall()
    finally:
        conn.close()

    assert [(r["video_id"], r["estimated_seconds"]) for r in rows] == [
        ("LiveSet90aa", 900),
        ("Song215sbbb", 215),
        ("LiveSet90aa", 5400),
        ("NoDurFinccc", 180),
    ]


# ---------------------------------------------------------------------------
# H1: Track filtering, per-track duration deltas, and summary.tracks_played
# ---------------------------------------------------------------------------


def test_h1_set_tracks_filtered_by_estimated_seconds_and_use_delta_durations(
    tmp_path: Path,
):
    db = init_db(tmp_path / "wrapped.db")
    conn = connect(db)
    try:
        _seed_video(
            conn,
            video_id="SetAlpha001",
            title="Test Live Set",
            classification="live_set",
            duration_seconds=3600,
            performing_djs=["DJ One"],
        )
        # 4 tracks at 0, 600, 1200, 2400
        _seed_track(conn, video_id="SetAlpha001", start_seconds=0, artist="Artist A", title="Track 1")
        _seed_track(conn, video_id="SetAlpha001", start_seconds=600, artist="Artist B", title="Track 2")
        _seed_track(conn, video_id="SetAlpha001", start_seconds=1200, artist="Artist C", title="Track 3")
        _seed_track(conn, video_id="SetAlpha001", start_seconds=2400, artist="Artist D", title="Track 4")

        # Partial listen of 1200s:
        #   Track 1 (0 -> 600): 600s
        #   Track 2 (600 -> 1200): 600s
        #   Track 3 (start == 1200): EXCLUDED (start_seconds >= estimated_seconds)
        #   Track 4 (start == 2400): EXCLUDED
        _seed_listen(
            conn,
            video_id="SetAlpha001",
            listened_at="2026-05-01T20:00:00+00:00",
            estimated_seconds=1200,
        )
        # Second partial listen of 1500s:
        #   Track 1 (0 -> 600): 600s
        #   Track 2 (600 -> 1200): 600s
        #   Track 3 (1200 -> 1500): 300s
        #   Track 4 (start == 2400): EXCLUDED
        _seed_listen(
            conn,
            video_id="SetAlpha001",
            listened_at="2026-05-02T20:00:00+00:00",
            estimated_seconds=1500,
        )

        # Also add a yt_music track (played 3 times) and a fallback yt_music video (played 2 times)
        _seed_video(
            conn,
            video_id="YtSong00001",
            title="Track 1",
            classification="yt_music",
            duration_seconds=200,
            channel_title="Artist A",
        )
        _seed_track(conn, video_id="YtSong00001", start_seconds=0, artist="Artist A", title="Track 1")
        for day in ("03", "04", "05"):
            _seed_listen(
                conn,
                video_id="YtSong00001",
                listened_at=f"2026-05-{day}T10:00:00+00:00",
                estimated_seconds=200,
                source_header="YouTube Music",
            )

        _seed_video(
            conn,
            video_id="YtFallback1",
            title="Fallback Tune",
            classification="yt_music",
            duration_seconds=180,
            channel_title="Artist E",
        )
        for day in ("06", "07"):
            _seed_listen(
                conn,
                video_id="YtFallback1",
                listened_at=f"2026-05-{day}T10:00:00+00:00",
                estimated_seconds=180,
                source_header="YouTube Music",
            )
        conn.commit()

        # Verify live_sets mode
        live = build_wrapped(conn, "live_sets")
        live_songs = {s.title: s for s in live.top_songs}
        assert set(live_songs.keys()) == {"Track 1", "Track 2", "Track 3"}
        assert "Track 4" not in live_songs

        assert live_songs["Track 1"].play_count == 2
        assert live_songs["Track 1"].total_seconds == 1200  # 600 + 600 (NOT 2700!)
        assert live_songs["Track 2"].play_count == 2
        assert live_songs["Track 2"].total_seconds == 1200  # 600 + 600
        assert live_songs["Track 3"].play_count == 1
        assert live_songs["Track 3"].total_seconds == 300  # 1500 - 1200

        # Total track duration across all heard tracks equals total set listen time (1200 + 1500)
        assert sum(s.total_seconds for s in live.top_songs) == 2700
        # summary.tracks_played sums total plays (2 + 2 + 1 = 5), distinct from unique_songs (3)
        assert live.summary.tracks_played == 5
        assert live.summary.unique_songs == 3
        assert live.summary.total_listens == 2
        assert live.summary.sets_played == 1

        # Verify combined mode
        combined = build_wrapped(conn, "combined")
        combined_songs = {s.title: s for s in combined.top_songs}
        assert set(combined_songs.keys()) == {
            "Track 1",
            "Track 2",
            "Track 3",
            "Fallback Tune",
        }
        assert "Track 4" not in combined_songs

        assert combined_songs["Track 1"].play_count == 5  # 2 from set + 3 from yt_music
        assert combined_songs["Track 1"].total_seconds == 1800  # 1200 + 600
        assert combined_songs["Track 1"].badge == "both"
        assert combined_songs["Fallback Tune"].play_count == 2
        assert combined_songs["Fallback Tune"].total_seconds == 360

        # summary.tracks_played sums ALL track plays (5 + 2 + 1 + 2 = 10) vs unique_songs (4)
        assert combined.summary.tracks_played == 10
        assert combined.summary.unique_songs == 4
    finally:
        conn.close()


def test_h1_track_duration_edge_cases_unsorted_duplicate_null_and_zero():
    # Unsorted + duplicate timestamps (mashup at 300s)
    tracks = [
        {"start_seconds": 600, "title": "Late"},
        {"start_seconds": 300, "title": "Mashup A"},
        {"start_seconds": 0, "title": "Opener"},
        {"start_seconds": 300, "title": "Mashup B"},
        {"start_seconds": 1000, "title": "Unreached"},
    ]
    res = _estimate_listen_track_durations(tracks, 800)  # type: ignore[arg-type]
    by_title = {t["title"]: secs for t, secs in res}
    assert by_title == {
        "Opener": 300,
        "Mashup A": 150,  # (600 - 300) // 2
        "Mashup B": 150,
        "Late": 200,  # 800 - 600
    }
    assert all(secs >= 0 for secs in by_title.values())

    # Pure untimestamped tracks (start_seconds is None) split listen duration evenly
    null_only = [
        {"start_seconds": None, "title": "U1"},
        {"start_seconds": None, "title": "U2"},
    ]
    res_null = _estimate_listen_track_durations(null_only, 600)  # type: ignore[arg-type]
    assert [(t["title"], secs) for t, secs in res_null] == [("U1", 300), ("U2", 300)]

    # Mixed timestamped + untimestamped: untimestamped kept with 0s (no double-counting)
    mixed = [
        {"start_seconds": 0, "title": "T1"},
        {"start_seconds": None, "title": "U1"},
    ]
    res_mixed = _estimate_listen_track_durations(mixed, 500)  # type: ignore[arg-type]
    assert {t["title"]: secs for t, secs in res_mixed} == {"T1": 500, "U1": 0}

    # Zero / negative listen duration yields no played tracks
    assert _estimate_listen_track_durations(tracks, 0) == []  # type: ignore[arg-type]
    assert _estimate_listen_track_durations(tracks, -10) == []  # type: ignore[arg-type]

    # Negative start_seconds clamped safely to 0
    neg = [{"start_seconds": -30, "title": "Neg"}, {"start_seconds": 200, "title": "T2"}]
    res_neg = _estimate_listen_track_durations(neg, 500)  # type: ignore[arg-type]
    assert {t["title"]: secs for t, secs in res_neg} == {"Neg": 200, "T2": 300}


def test_h1_spotify_summary_tracks_played_sums_total_plays(tmp_path: Path):
    db = init_db(tmp_path / "wrapped.db")
    conn = connect(db)
    try:
        conn.execute(
            """
            INSERT INTO spotify_tracks (spotify_track_id, track_name, artist_name)
            VALUES ('sp1', 'Rave The Planet', 'Charlotte de Witte'),
                   ('sp2', 'Saving Up', 'Dom Dolla')
            """
        )
        for idx in range(4):
            conn.execute(
                """
                INSERT INTO spotify_listens (spotify_track_id, listened_at, duration_seconds, ms_played)
                VALUES ('sp1', ?, 200, 200000)
                """,
                (f"2026-04-0{idx + 1}T10:00:00+00:00",),
            )
        for idx in range(2):
            conn.execute(
                """
                INSERT INTO spotify_listens (spotify_track_id, listened_at, duration_seconds, ms_played)
                VALUES ('sp2', ?, 180, 180000)
                """,
                (f"2026-04-1{idx + 1}T10:00:00+00:00",),
            )
        conn.commit()

        wrapped = build_wrapped(conn, "spotify")
        assert wrapped.summary.total_listens == 6
        assert wrapped.summary.tracks_played == 6
        assert wrapped.summary.unique_songs == 2
        assert wrapped.summary.unique_artists == 2
    finally:
        conn.close()


# ---------------------------------------------------------------------------
# H2: Per-artist genre weight normalization across all modes
# ---------------------------------------------------------------------------


def test_h2_genre_weights_normalized_per_artist_live_sets_and_combined(tmp_path: Path):
    db = init_db(tmp_path / "wrapped.db")
    conn = connect(db)
    try:
        # One live set containing 1 track by ManyTagArtist and 1 track by SingleTagArtist
        _seed_video(
            conn,
            video_id="SetGenre001",
            title="Genre Balance Set",
            classification="live_set",
            duration_seconds=1200,
            performing_djs=["DJ Balance"],
        )
        _seed_track(conn, video_id="SetGenre001", start_seconds=0, artist="ManyTagArtist", title="Song M")
        _seed_track(conn, video_id="SetGenre001", start_seconds=600, artist="SingleTagArtist", title="Song S")

        # 10 full listens -> each artist has play_count == 10 in live_sets mode
        for idx in range(10):
            _seed_listen(
                conn,
                video_id="SetGenre001",
                listened_at=f"2026-07-{idx + 1:02d}T20:00:00+00:00",
                estimated_seconds=1200,
            )

        # ManyTagArtist has 5 tags at weight 1.0 -> normalized 0.2 each (total 1.0)
        for tag in ("Tag1", "Tag2", "Tag3", "Tag4", "Tag5"):
            _seed_genre(conn, artist="ManyTagArtist", tag=tag, weight=1.0)
        # SingleTagArtist has 1 tag at weight 1.0 -> normalized 1.0 (total 1.0)
        _seed_genre(conn, artist="SingleTagArtist", tag="Techno", weight=1.0)

        # Zero/negative weights on another artist should never crash or skew totals
        _seed_genre(conn, artist="SingleTagArtist", tag="ZeroTag", weight=0.0)
        _seed_genre(conn, artist="SingleTagArtist", tag="NegTag", weight=-5.0)

        # Add a yt_music artist with unequal relative weights (1.0 vs 0.5 -> 2/3 vs 1/3)
        _seed_video(
            conn,
            video_id="YtWeighted1",
            title="Weighted Song",
            classification="yt_music",
            duration_seconds=200,
            channel_title="WeightedArtist",
        )
        _seed_track(conn, video_id="YtWeighted1", start_seconds=0, artist="WeightedArtist", title="Weighted Song")
        for idx in range(10):
            _seed_listen(
                conn,
                video_id="YtWeighted1",
                listened_at=f"2026-08-{idx + 1:02d}T12:00:00+00:00",
                estimated_seconds=200,
                source_header="YouTube Music",
            )
        _seed_genre(conn, artist="WeightedArtist", tag="Tech House", weight=1.0)
        _seed_genre(conn, artist="WeightedArtist", tag="Garage", weight=0.5)
        conn.commit()

        # live_sets mode: SingleTagArtist (10 plays) and ManyTagArtist (10 plays) each contribute 10.0 total weight
        live = build_wrapped(conn, "live_sets")
        live_genres = {g.genre: g for g in live.top_genres}
        assert "ZeroTag" not in live_genres
        assert "NegTag" not in live_genres
        assert live_genres["Techno"].weight == pytest.approx(10.0)
        assert live_genres["Techno"].share == pytest.approx(0.5)
        for tag in ("Tag1", "Tag2", "Tag3", "Tag4", "Tag5"):
            assert live_genres[tag].weight == pytest.approx(2.0)
            assert live_genres[tag].share == pytest.approx(0.1)

        # combined mode: all 3 artists have 10 plays -> total weight = 30.0
        # WeightedArtist's relative weights (1.0 vs 0.5) become 2/3 * 10 = 6.67 and 1/3 * 10 = 3.33
        combined = build_wrapped(conn, "combined")
        comb_genres = {g.genre: g for g in combined.top_genres}
        assert comb_genres["Techno"].weight == pytest.approx(10.0)
        assert comb_genres["Techno"].share == pytest.approx(1 / 3, abs=1e-4)
        assert comb_genres["Tech House"].weight == pytest.approx(6.67, abs=0.01)
        assert comb_genres["Tech House"].share == pytest.approx((2 / 3) / 3, abs=1e-4)
        assert comb_genres["Garage"].weight == pytest.approx(3.33, abs=0.01)
        assert comb_genres["Garage"].share == pytest.approx((1 / 3) / 3, abs=1e-4)
        for tag in ("Tag1", "Tag2", "Tag3", "Tag4", "Tag5"):
            assert comb_genres[tag].weight == pytest.approx(2.0)
            assert comb_genres[tag].share == pytest.approx(2 / 30, abs=1e-4)
    finally:
        conn.close()


def test_h2_genre_weights_normalized_in_spotify_mode(tmp_path: Path):
    db = init_db(tmp_path / "wrapped.db")
    conn = connect(db)
    try:
        conn.execute(
            """
            INSERT INTO spotify_tracks (spotify_track_id, track_name, artist_name)
            VALUES ('spA', 'Track A', 'Artist FiveTags'),
                   ('spB', 'Track B', 'Artist Relative')
            """
        )
        for idx in range(6):
            conn.execute(
                """
                INSERT INTO spotify_listens (spotify_track_id, listened_at, duration_seconds, ms_played)
                VALUES ('spA', ?, 200, 200000),
                       ('spB', ?, 200, 200000)
                """,
                (
                    f"2026-09-0{idx + 1}T10:00:00+00:00",
                    f"2026-09-0{idx + 1}T11:00:00+00:00",
                ),
            )
        for tag in ("G1", "G2", "G3", "G4", "G5"):
            _seed_genre(conn, artist="Artist FiveTags", tag=tag, weight=1.0)
        _seed_genre(conn, artist="Artist Relative", tag="Techno", weight=1.0)
        _seed_genre(conn, artist="Artist Relative", tag="Trance", weight=0.5)
        conn.commit()

        wrapped = build_wrapped(conn, "spotify")
        by_genre = {g.genre: g for g in wrapped.top_genres}
        # Both artists have 6 plays -> total weight = 12.0
        # Artist Relative: Techno = 4.0 (share 1/3), Trance = 2.0 (share 1/6)
        # Artist FiveTags: each of 5 tags = 1.2 (share 0.1), summing to 6.0 (share 0.5)
        assert by_genre["Techno"].weight == pytest.approx(4.0)
        assert by_genre["Techno"].share == pytest.approx(4 / 12, abs=1e-4)
        assert by_genre["Trance"].weight == pytest.approx(2.0)
        assert by_genre["Trance"].share == pytest.approx(2 / 12, abs=1e-4)
        for tag in ("G1", "G2", "G3", "G4", "G5"):
            assert by_genre[tag].weight == pytest.approx(1.2)
            assert by_genre[tag].share == pytest.approx(0.1, abs=1e-4)
    finally:
        conn.close()
