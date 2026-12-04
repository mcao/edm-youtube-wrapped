"""Comprehensive tests for EDM-safe track matching, mode=all, multi-year filtering, and import API."""

from __future__ import annotations

import io
import json
import stat
import zipfile
from pathlib import Path

import pytest
from click.testing import CliRunner
from fastapi.testclient import TestClient

from app import main as main_mod
from app.db import available_modes, available_years, get_connection, init_db
from app.main import app
from app.stats import build_wrapped
from ingest.__main__ import main as cli_main
from ingest.match_tracks import (
    AUTO_LINK_THRESHOLD,
    PROVISIONAL_THRESHOLD,
    REMIX_MISMATCH_CAP,
    list_provisional_matches,
    match_youtube_spotify_tracks,
    normalize_track_identity,
    score_track_pair,
    set_match_review,
)


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------


def _make_zip_bytes(entries: dict[str, bytes | str]) -> bytes:
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", compression=zipfile.ZIP_DEFLATED) as zf:
        for name, content in entries.items():
            data = content.encode("utf-8") if isinstance(content, str) else content
            zf.writestr(name, data)
    return buf.getvalue()


def _make_symlink_zip_bytes(link_name: str, target: str) -> bytes:
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as zf:
        info = zipfile.ZipInfo(link_name)
        info.create_system = 3  # Unix
        info.external_attr = (stat.S_IFLNK | 0o777) << 16
        zf.writestr(info, target)
    return buf.getvalue()


def _seed_matching_and_multiyear_db(db_path: Path) -> dict[str, int]:
    """Seed a clean DB with YouTube + Spotify tracks across 2025 & 2026 for matching & mode=all tests."""
    init_db(db_path)
    with get_connection(db_path) as conn:
        # Videos: one live_set + one yt_music
        conn.execute(
            """
            INSERT INTO videos (
                video_id, title, channel_title, category_id, duration_seconds,
                classification, event_name, performing_djs_json,
                youtube_fetched, gemini_fetched
            ) VALUES
                ('set_2026_01', 'Dom Dolla Live @ Ultra Miami 2026 (Full Set)',
                 'Ultra Music Festival', '10', 3600, 'live_set', 'Ultra Miami 2026',
                 '["Dom Dolla", "Chris Lake"]', 1, 1),
                ('ytm_2026_01', 'Dom Dolla - Rhyme Dust (Official Video)',
                 'Dom Dolla - Topic', '10', 210, 'yt_music', NULL, '[]', 1, 0),
                ('set_2025_01', 'Fred again.. Live @ Tomorrowland 2025',
                 'Tomorrowland', '10', 3600, 'live_set', 'Tomorrowland 2025',
                 '["Fred again.."]', 1, 1)
            """
        )

        # Listens across 2026 and 2025
        conn.execute(
            """
            INSERT INTO listens (video_id, listened_at, estimated_seconds, source_header)
            VALUES
                ('set_2026_01', '2026-03-15T22:00:00+00:00', 3600, 'YouTube'),
                ('set_2026_01', '2026-03-20T22:30:00+00:00', 3600, 'YouTube'),
                ('ytm_2026_01', '2026-04-10T18:00:00+00:00', 210, 'YouTube Music'),
                ('set_2025_01', '2025-07-20T21:00:00+00:00', 3600, 'YouTube')
            """
        )

        # Tracks:
        # 1) Exact auto-match candidate in live_set: Dom Dolla - Rhyme Dust (2 plays in 2026)
        # 2) Exact auto-match candidate in yt_music: Dom Dolla - Rhyme Dust (Official Video) (1 play in 2026)
        # 3) Provisional match candidate: Fred again.. & Baby Keem - leavemealone (2 plays in 2026)
        #    vs Spotify Baby Keem - leavemealone -> score ~0.88 (provisional!)
        # 4) Remix mismatch (must NEVER link): Dom Dolla - Feel It (Chris Lake Remix) (2 plays in 2026)
        #    vs Spotify Dom Dolla - Feel It (original)
        # 5) 2025 track in set_2025_01: Fred again.. - Delilah (pull me out of this)
        # 6) Placeholder track (must be ignored): ID - ID
        tracks_data = [
            ("set_2026_01", 0, "Dom Dolla", "Rhyme Dust", None),
            ("ytm_2026_01", 0, "Dom Dolla - Topic", "Rhyme Dust (Official Video)", None),
            ("set_2026_01", 300, "Fred again.. & Baby Keem", "leavemealone", None),
            ("set_2026_01", 600, "Dom Dolla", "Feel It", "Chris Lake"),
            ("set_2025_01", 0, "Fred again..", "Delilah (pull me out of this)", None),
            ("set_2026_01", 900, "ID", "ID", None),
        ]
        track_ids: dict[str, int] = {}
        labels = [
            "rhyme_dust_live",
            "rhyme_dust_ytm",
            "leavemealone_prov",
            "feel_it_remix",
            "delilah_2025",
            "placeholder_id",
        ]
        for label, row in zip(labels, tracks_data, strict=True):
            cur = conn.execute(
                """
                INSERT INTO tracks (video_id, start_seconds, artist, title, remix_artist)
                VALUES (?, ?, ?, ?, ?)
                """,
                row,
            )
            track_ids[label] = int(cur.lastrowid)

        # Spotify tracks
        conn.execute(
            """
            INSERT INTO spotify_tracks (
                spotify_track_id, track_uri, track_name, artist_name, album_name, remix_artist
            ) VALUES
                ('sp_rhyme_dust', 'spotify:track:sp_rhyme_dust', 'Rhyme Dust', 'Dom Dolla', 'Rhyme Dust', NULL),
                ('sp_leavemealone', 'spotify:track:sp_leavemealone', 'leavemealone', 'Baby Keem', 'Single', NULL),
                ('sp_feel_it_orig', 'spotify:track:sp_feel_it_orig', 'Feel It', 'Dom Dolla', 'Feel It', NULL),
                ('sp_delilah', 'spotify:track:sp_delilah', 'Delilah (pull me out of this)', 'Fred again..', 'Actual Life 3', NULL),
                ('sp_only_2026', 'spotify:track:sp_only_2026', 'Miracle Maker', 'Dom Dolla', 'Single', NULL)
            """
        )

        # Spotify listens across 2026 and 2025
        conn.execute(
            """
            INSERT INTO spotify_listens (
                spotify_track_id, listened_at, duration_seconds, ms_played, skipped, platform, source_file
            ) VALUES
                ('sp_rhyme_dust', '2026-03-16T10:00:00+00:00', 200, 200000, 0, 'ios', 'test.json'),
                ('sp_rhyme_dust', '2026-03-17T10:00:00+00:00', 200, 200000, 0, 'ios', 'test.json'),
                ('sp_rhyme_dust', '2026-03-18T10:00:00+00:00', 200, 200000, 0, 'ios', 'test.json'),
                ('sp_leavemealone', '2026-05-01T14:00:00+00:00', 220, 220000, 0, 'ios', 'test.json'),
                ('sp_leavemealone', '2026-05-02T14:00:00+00:00', 220, 220000, 0, 'ios', 'test.json'),
                ('sp_feel_it_orig', '2026-06-01T15:00:00+00:00', 190, 190000, 0, 'ios', 'test.json'),
                ('sp_only_2026', '2026-06-05T15:00:00+00:00', 240, 240000, 0, 'ios', 'test.json'),
                ('sp_delilah', '2025-07-21T20:00:00+00:00', 250, 250000, 0, 'ios', 'test.json')
            """
        )

        # Genres
        conn.execute(
            """
            INSERT INTO genres (artist, track_title, tag, weight) VALUES
                ('Dom Dolla', '', 'Tech House', 2.0),
                ('Fred again..', '', 'UK Garage', 2.0),
                ('Baby Keem', '', 'Electronic', 1.0)
            """
        )

        conn.execute(
            """
            INSERT INTO meta (key, value) VALUES
                ('wrapped_year', '2026'),
                ('spotify_year', '2026'),
                ('last_ingest_at', '2026-06-10T12:00:00+00:00'),
                ('last_spotify_ingest_at', '2026-06-11T12:00:00+00:00')
            """
        )

    return track_ids


# ---------------------------------------------------------------------------
# 1) normalize_track_identity & score_track_pair unit tests
# ---------------------------------------------------------------------------


def test_normalize_and_score_exact_match_and_video_suffix_stripping() -> None:
    yt = normalize_track_identity(
        "Martin Garrix - Topic",
        "Scared to Be Lonely (feat. Dua Lipa) (Official Music Video) [4K]",
    )
    sp = normalize_track_identity("Martin Garrix", "Scared to Be Lonely (Original Mix)")

    assert yt.display_artist == "Martin Garrix"
    assert yt.core_title == "scared to be lonely"
    assert "dua lipa" in yt.artists
    assert yt.remix_key is None
    assert sp.core_title == "scared to be lonely"
    assert sp.remix_key is None

    score, method = score_track_pair(yt, sp)
    assert score >= AUTO_LINK_THRESHOLD
    assert method == "normalized"


def test_normalize_strips_vevo_and_radio_edit_and_matches_explicit_remix() -> None:
    yt = normalize_track_identity("DomDollaVEVO", "Feel It", remix_artist="Chris Lake")
    sp = normalize_track_identity("Dom Dolla", "Feel It - Chris Lake Remix (Radio Edit)")

    assert yt.remix_key == "chris lake|remix"
    assert sp.remix_key == "chris lake|remix"
    assert yt.core_title == "feel it"
    assert sp.core_title == "feel it"

    score, method = score_track_pair(yt, sp)
    assert score >= AUTO_LINK_THRESHOLD
    assert method == "normalized"


@pytest.mark.parametrize(
    ("yt_args", "sp_args"),
    [
        # Original vs Remix
        (("Dom Dolla", "Feel It", None), ("Dom Dolla", "Feel It (Chris Lake Remix)", None)),
        # Original vs VIP
        (("Dom Dolla", "Feel It", None), ("Dom Dolla", "Feel It (VIP)", None)),
        # Remix vs VIP
        (
            ("Dom Dolla", "Feel It (Chris Lake Remix)", None),
            ("Dom Dolla", "Feel It (VIP)", None),
        ),
        # Different remixers
        (
            ("Dom Dolla", "Feel It (Chris Lake Remix)", None),
            ("Dom Dolla", "Feel It (Dom Dolla Remix)", None),
        ),
        # Explicit remix_artist column vs original
        (("Dom Dolla", "Feel It", "Chris Lake"), ("Dom Dolla", "Feel It", None)),
        # Remix vs Edit
        (
            ("Dom Dolla", "Feel It (Chris Lake Remix)", None),
            ("Dom Dolla", "Feel It (Chris Lake Edit)", None),
        ),
    ],
)
def test_score_track_pair_hard_rejects_remix_and_vip_mismatches(
    yt_args: tuple[str, str, str | None],
    sp_args: tuple[str, str, str | None],
) -> None:
    yt = normalize_track_identity(*yt_args)
    sp = normalize_track_identity(*sp_args)

    score, _method = score_track_pair(yt, sp)
    assert score <= REMIX_MISMATCH_CAP
    assert score < PROVISIONAL_THRESHOLD

    # Hard invariant holds even with matching ISRC/MBID and identical duration
    score_with_ids, _ = score_track_pair(
        yt,
        sp,
        yt_duration_ms=210_000,
        sp_duration_ms=210_000,
        isrc_match=True,
        mbid_match=True,
    )
    assert score_with_ids <= REMIX_MISMATCH_CAP
    assert score_with_ids < PROVISIONAL_THRESHOLD


def test_score_track_pair_duration_boost_penalty_and_provisional_band() -> None:
    # Secondary artist overlap produces provisional confidence (0.70 <= score < 0.90)
    yt = normalize_track_identity("Fred again.. & Baby Keem", "leavemealone")
    sp = normalize_track_identity("Baby Keem", "leavemealone")

    base_score, base_method = score_track_pair(yt, sp)
    assert PROVISIONAL_THRESHOLD <= base_score < AUTO_LINK_THRESHOLD
    assert base_method == "fuzzy"

    # Close duration (<= 8% diff) gives +0.05 boost (pushes 0.88 -> 0.93)
    boosted_score, _ = score_track_pair(
        yt, sp, yt_duration_ms=210_000, sp_duration_ms=215_000
    )
    assert boosted_score == pytest.approx(base_score + 0.05, abs=1e-4)

    # Very different duration (> 20% diff) applies -0.15 penalty (0.88 -> 0.73)
    penalized_score, _ = score_track_pair(
        yt, sp, yt_duration_ms=210_000, sp_duration_ms=360_000
    )
    assert penalized_score == pytest.approx(base_score - 0.15, abs=1e-4)

    # ISRC match overrides method and boosts strong matches
    exact_yt = normalize_track_identity("Dom Dolla", "Rhyme Dust")
    exact_sp = normalize_track_identity("Dom Dolla", "Rhyme Dust")
    isrc_score, isrc_method = score_track_pair(exact_yt, exact_sp, isrc_match=True)
    assert isrc_score == 1.0
    assert isrc_method == "isrc"


# ---------------------------------------------------------------------------
# 2) DB matching, provisional review, persistence across re-runs & CLI
# ---------------------------------------------------------------------------


def test_match_review_and_preserve_manual_decisions_across_reruns(tmp_path: Path) -> None:
    db = tmp_path / "match.db"
    _seed_matching_and_multiyear_db(db)

    summary = match_youtube_spotify_tracks(db_path=db)
    # Auto-linked: rhyme_dust_live, rhyme_dust_ytm, delilah_2025 -> 3
    # Provisional: leavemealone_prov -> 1
    # Unmatched: feel_it_remix (remix mismatch!), placeholder_id -> 2
    assert summary["auto_linked"] == 3
    assert summary["provisional"] == 1
    assert summary["unmatched"] == 2
    assert summary["recordings"] >= 3

    pending = list_provisional_matches(db_path=db)
    assert len(pending) == 1
    prov = pending[0]
    assert PROVISIONAL_THRESHOLD <= prov["confidence"] < AUTO_LINK_THRESHOLD
    assert prov["youtube"]["title"] == "leavemealone"
    assert prov["spotify"]["spotify_track_id"] == "sp_leavemealone"

    # Approve the provisional match
    approved = set_match_review(db, prov["link_id"], approve=True)
    assert approved["reviewed"] == 1
    assert approved["rejected"] == 0
    assert approved["approved"] is True
    assert list_provisional_matches(db_path=db) == []

    # Re-running matcher preserves approved decision (reviewed=1, rejected=0)
    summary_after_approve = match_youtube_spotify_tracks(db_path=db)
    assert summary_after_approve["auto_linked"] == 4
    assert summary_after_approve["provisional"] == 0
    assert list_provisional_matches(db_path=db) == []

    # Rejecting that same link is also preserved across re-runs
    rejected = set_match_review(db, prov["link_id"], approve=False)
    assert rejected["reviewed"] == 1
    assert rejected["rejected"] == 1
    assert rejected["approved"] is False

    summary_after_reject = match_youtube_spotify_tracks(db_path=db)
    assert summary_after_reject["auto_linked"] == 3
    assert summary_after_reject["provisional"] == 0
    assert summary_after_reject["unmatched"] == 3

    with get_connection(db) as conn:
        row = conn.execute(
            "SELECT reviewed, rejected FROM recording_links WHERE id = ?",
            (prov["link_id"],),
        ).fetchone()
        assert row["reviewed"] == 1
        assert row["rejected"] == 1

    # Missing link_id raises LookupError
    with pytest.raises(LookupError):
        set_match_review(db, 999_999, approve=True)


def test_cli_match_review_approve_and_reject_commands(tmp_path: Path) -> None:
    db = tmp_path / "cli_match.db"
    _seed_matching_and_multiyear_db(db)
    runner = CliRunner()

    res_match = runner.invoke(cli_main, ["--match-tracks", "--db", str(db)])
    assert res_match.exit_code == 0, res_match.output
    match_data = json.loads(res_match.output)
    assert match_data["auto_linked"] == 3
    assert match_data["provisional"] == 1

    res_review = runner.invoke(cli_main, ["--review-matches", "--db", str(db)])
    assert res_review.exit_code == 0, res_review.output
    pending = json.loads(res_review.output)
    assert len(pending) == 1
    link_id = pending[0]["link_id"]

    res_approve = runner.invoke(
        cli_main, ["--approve-match", str(link_id), "--db", str(db)]
    )
    assert res_approve.exit_code == 0, res_approve.output
    assert json.loads(res_approve.output)["approved"] is True

    res_reject = runner.invoke(
        cli_main, ["--reject-match", str(link_id), "--db", str(db)]
    )
    assert res_reject.exit_code == 0, res_reject.output
    assert json.loads(res_reject.output)["rejected"] == 1

    # Passing both flags fails cleanly
    res_both = runner.invoke(
        cli_main,
        ["--approve-match", str(link_id), "--reject-match", str(link_id), "--db", str(db)],
    )
    assert res_both.exit_code == 2


# ---------------------------------------------------------------------------
# 3) build_wrapped(..., mode="all") & multi-year filtering
# ---------------------------------------------------------------------------


def test_build_wrapped_mode_all_merges_only_active_links_and_combines_metrics(
    tmp_path: Path,
) -> None:
    db = tmp_path / "all_mode.db"
    _seed_matching_and_multiyear_db(db)
    match_youtube_spotify_tracks(db_path=db)

    with get_connection(db) as conn:
        assert available_modes(conn) == ["live_sets", "combined", "spotify", "all"]
        assert available_years(conn) == [2026, 2025]

        wrapped_2026 = build_wrapped(conn, "all", year=2026)

    assert wrapped_2026.summary.mode == "all"
    assert wrapped_2026.summary.year == 2026
    # 2026 listens: 3 YouTube (3600 + 3600 + 210 = 7410s) + 7 Spotify (200*3 + 220*2 + 190 + 240 = 1470s) = 8880s
    assert wrapped_2026.summary.total_listens == 10
    assert wrapped_2026.summary.total_hours == round(8880 / 3600, 1)
    assert wrapped_2026.summary.sets_played == 1

    # Rhyme Dust auto-linked across live_set (2 plays) + yt_music (1 play) + spotify (3 plays) = 6 plays!
    rhyme_songs = [s for s in wrapped_2026.top_songs if s.title == "Rhyme Dust"]
    assert len(rhyme_songs) == 1
    assert rhyme_songs[0].play_count == 6
    assert rhyme_songs[0].badge == "both"
    assert rhyme_songs[0].sources == ["live_set", "yt_music", "spotify"]

    # Provisional-unreviewed leavemealone MUST stay separate (2 YT live_set plays vs 2 Spotify plays)
    leave_songs = [s for s in wrapped_2026.top_songs if s.title == "leavemealone"]
    assert len(leave_songs) == 2
    assert sorted(s.sources for s in leave_songs) == [["live_set"], ["spotify"]]
    assert all(s.play_count == 2 for s in leave_songs)

    # Remix mismatch Feel It (Chris Lake Remix) vs Feel It (Spotify) MUST stay separate
    feel_songs = [s for s in wrapped_2026.top_songs if s.title == "Feel It"]
    assert len(feel_songs) == 2
    assert {tuple(s.sources) for s in feel_songs} == {("live_set",), ("spotify",)}

    # Festivals, sets, DJs, artists, genres, and timeline/rhythm are all populated
    assert len(wrapped_2026.top_sets) == 1
    assert wrapped_2026.top_sets[0].video_id == "set_2026_01"
    assert len(wrapped_2026.top_djs) == 2
    assert [f.name for f in wrapped_2026.top_festivals] == ["Ultra Miami"]
    dom_artist = next(a for a in wrapped_2026.top_artists if a.name == "Dom Dolla")
    assert dom_artist.sources == ["live_set", "yt_music", "spotify"]
    assert len(wrapped_2026.top_genres) >= 2
    assert len(wrapped_2026.monthly_listening) == 12
    assert wrapped_2026.monthly_listening[0].month == "2026-01"
    assert wrapped_2026.listening_rhythm is not None
    assert wrapped_2026.listening_rhythm.peak_month == "March"
    assert wrapped_2026.listening_rhythm.active_days >= 6

    # Now approve the provisional leavemealone match -> it MUST merge in mode="all"
    prov_id = list_provisional_matches(db_path=db)[0]["link_id"]
    set_match_review(db, prov_id, approve=True)

    with get_connection(db) as conn:
        wrapped_after_approve = build_wrapped(conn, "all", year=2026)

    leave_merged = [s for s in wrapped_after_approve.top_songs if s.title == "leavemealone"]
    assert len(leave_merged) == 1
    assert leave_merged[0].play_count == 4
    assert leave_merged[0].badge == "both"
    assert leave_merged[0].sources == ["live_set", "spotify"]

    # Rejecting it separates it again
    set_match_review(db, prov_id, approve=False)
    with get_connection(db) as conn:
        wrapped_after_reject = build_wrapped(conn, "all", year=2026)

    leave_rejected = [s for s in wrapped_after_reject.top_songs if s.title == "leavemealone"]
    assert len(leave_rejected) == 2


def test_multiyear_filtering_in_stats_and_api_endpoints(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    db = tmp_path / "multiyear.db"
    _seed_matching_and_multiyear_db(db)
    match_youtube_spotify_tracks(db_path=db)
    monkeypatch.setenv("WRAPPED_DB_PATH", str(db))

    with TestClient(app) as client:
        # /api/health exposes available_years and available_modes (including "all")
        health = client.get("/api/health")
        assert health.status_code == 200
        h = health.json()
        assert h["available_years"] == [2026, 2025]
        assert h["available_modes"] == ["live_sets", "combined", "spotify", "all"]

        # /api/wrapped?mode=all&year=2025 returns ONLY 2025 listens (Delilah merged across YT + Spotify)
        r2025 = client.get("/api/wrapped?mode=all&year=2025")
        assert r2025.status_code == 200
        body25 = r2025.json()
        assert body25["summary"]["year"] == 2025
        assert body25["summary"]["total_listens"] == 2
        assert body25["summary"]["sets_played"] == 1
        assert [f["name"] for f in body25["top_festivals"]] == ["Tomorrowland"]
        assert body25["monthly_listening"][0]["month"] == "2025-01"
        assert len(body25["top_songs"]) == 1
        assert body25["top_songs"][0]["title"] == "Delilah (pull me out of this)"
        assert body25["top_songs"][0]["play_count"] == 2
        assert body25["top_songs"][0]["sources"] == ["live_set", "spotify"]
        assert body25["top_songs"][0]["badge"] == "both"

        # /api/wrapped?mode=spotify&year=2025 vs year=2026
        sp25 = client.get("/api/wrapped?mode=spotify&year=2025").json()
        sp26 = client.get("/api/wrapped?mode=spotify&year=2026").json()
        assert sp25["summary"]["year"] == 2025
        assert sp25["summary"]["total_listens"] == 1
        assert sp26["summary"]["year"] == 2026
        assert sp26["summary"]["total_listens"] == 7

        # /api/wrapped?mode=live_sets&year=2025 vs year=2026
        ls25 = client.get("/api/wrapped?mode=live_sets&year=2025").json()
        ls26 = client.get("/api/wrapped?mode=live_sets&year=2026").json()
        assert ls25["summary"]["total_listens"] == 1
        assert ls26["summary"]["total_listens"] == 2


# ---------------------------------------------------------------------------
# 4) GET /api/status, POST /api/import/spotify, POST /api/import/youtube
# ---------------------------------------------------------------------------


def test_api_status_missing_db_and_populated_db(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    missing = tmp_path / "missing.db"
    monkeypatch.setenv("WRAPPED_DB_PATH", str(missing))

    with TestClient(app) as client:
        resp = client.get("/api/status")
        assert resp.status_code == 200
        empty = resp.json()
        assert empty["db_exists"] is False
        assert empty["youtube_listens"] == 0
        assert empty["spotify_listens"] == 0
        assert empty["available_modes"] == []
        assert empty["available_years"] == []
        assert not missing.exists()

    populated = tmp_path / "populated.db"
    _seed_matching_and_multiyear_db(populated)
    match_youtube_spotify_tracks(db_path=populated)
    monkeypatch.setenv("WRAPPED_DB_PATH", str(populated))

    with TestClient(app) as client:
        resp = client.get("/api/status")
        assert resp.status_code == 200
        status = resp.json()
        assert status["db_exists"] is True
        assert status["youtube_listens"] == 4
        assert status["live_sets"] == 2
        assert status["yt_music_songs"] == 1
        assert status["spotify_listens"] == 8
        assert status["spotify_tracks"] == 5
        # 2 recordings have active YT+Spotify links (Rhyme Dust + Delilah); leavemealone is provisional
        assert status["matched_recordings"] == 2
        assert status["provisional_matches"] == 1
        assert status["available_modes"] == ["live_sets", "combined", "spotify", "all"]
        assert status["available_years"] == [2026, 2025]
        assert status["last_ingest_at"] == "2026-06-10T12:00:00+00:00"
        assert status["last_spotify_ingest_at"] == "2026-06-11T12:00:00+00:00"


def test_import_spotify_json_and_zip_and_security_rejections(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    db = tmp_path / "import_spotify.db"
    monkeypatch.setenv("WRAPPED_DB_PATH", str(db))
    monkeypatch.delenv("GEMINI_API_KEY", raising=False)

    sp_rows_2026 = [
        {
            "ts": "2026-04-01T12:00:00Z",
            "ms_played": 210000,
            "master_metadata_track_name": "Rhyme Dust",
            "master_metadata_album_artist_name": "Dom Dolla",
            "master_metadata_album_album_name": "Rhyme Dust",
            "spotify_track_uri": "spotify:track:sp_upload_1",
            "skipped": False,
            "platform": "ios",
        },
        {
            "ts": "2026-04-02T12:00:00Z",
            "ms_played": 185000,
            "master_metadata_track_name": "Miracle Maker",
            "master_metadata_album_artist_name": "Dom Dolla",
            "master_metadata_album_album_name": "Miracle Maker",
            "spotify_track_uri": "spotify:track:sp_upload_2",
            "skipped": False,
            "platform": "ios",
        },
    ]
    sp_rows_2025 = [
        {
            "ts": "2025-08-15T18:00:00Z",
            "ms_played": 240000,
            "master_metadata_track_name": "Delilah (pull me out of this)",
            "master_metadata_album_artist_name": "Fred again..",
            "master_metadata_album_album_name": "Actual Life 3",
            "spotify_track_uri": "spotify:track:sp_upload_2025",
            "skipped": False,
            "platform": "web",
        }
    ]

    with TestClient(app) as client:
        # 1) Direct JSON upload for 2026
        resp = client.post(
            "/api/import/spotify",
            files={
                "file": (
                    "Streaming_History_Audio_2025-2026_0.json",
                    json.dumps(sp_rows_2026).encode("utf-8"),
                    "application/json",
                )
            },
            data={"year": "2026", "offline": "true"},
        )
        assert resp.status_code == 200, resp.text
        body = resp.json()
        assert body["ok"] is True
        assert body["source"] == "spotify"
        assert body["year"] == 2026
        assert body["stats"]["spotify_listens_upserted"] == 2
        assert "db" not in body["stats"]
        assert "input" not in body["stats"]
        assert body["matches"] == {"auto_linked": 0, "provisional": 0, "unmatched": 0}

        # 2) ZIP upload for 2025 (nested directory + non-history file ignored)
        sp_zip = _make_zip_bytes(
            {
                "Spotify Extended Streaming History/ReadMeFirst.txt": "ignore me",
                "Spotify Extended Streaming History/Streaming_History_Audio_2024-2025_0.json": json.dumps(
                    sp_rows_2025
                ),
            }
        )
        resp_zip = client.post(
            "/api/import/spotify",
            files={"file": ("my_spotify_data.zip", sp_zip, "application/zip")},
            data={"year": "2025", "offline": "true"},
        )
        assert resp_zip.status_code == 200, resp_zip.text
        zbody = resp_zip.json()
        assert zbody["ok"] is True
        assert zbody["year"] == 2025
        assert zbody["stats"]["spotify_listens_upserted"] == 1

        # Both years now visible in /api/status
        status = client.get("/api/status").json()
        assert status["spotify_listens"] == 3
        assert status["available_years"] == [2026, 2025]
        assert status["available_modes"] == ["spotify"]

        # 3) Zip-slip traversal rejected (POSIX, absolute, Windows backslash, symlink)
        for bad_name in (
            "../Streaming_History_Audio_2026_0.json",
            "/etc/passwd",
            "folder\\..\\..\\evil.json",
        ):
            evil_zip = _make_zip_bytes({bad_name: "[]"})
            bad_resp = client.post(
                "/api/import/spotify",
                files={"file": ("evil.zip", evil_zip, "application/zip")},
                data={"year": "2026", "offline": "true"},
            )
            assert bad_resp.status_code == 400

        symlink_zip = _make_symlink_zip_bytes(
            "Streaming_History_Audio_2026_0.json", "/etc/passwd"
        )
        sym_resp = client.post(
            "/api/import/spotify",
            files={"file": ("symlink.zip", symlink_zip, "application/zip")},
            data={"year": "2026", "offline": "true"},
        )
        assert sym_resp.status_code == 400

        # 4) Bad file rejections: wrong extension, empty, invalid JSON, non-array JSON, empty/corrupt ZIP
        assert (
            client.post(
                "/api/import/spotify",
                files={"file": ("notes.txt", b"hello", "text/plain")},
            ).status_code
            == 400
        )
        assert (
            client.post(
                "/api/import/spotify",
                files={"file": ("empty.json", b"", "application/json")},
            ).status_code
            == 400
        )
        assert (
            client.post(
                "/api/import/spotify",
                files={"file": ("broken.json", b"{not valid json", "application/json")},
            ).status_code
            == 400
        )
        assert (
            client.post(
                "/api/import/spotify",
                files={"file": ("obj.json", b'{"not": "a list"}', "application/json")},
            ).status_code
            == 400
        )
        assert (
            client.post(
                "/api/import/spotify",
                files={"file": ("corrupt.zip", b"not a zip", "application/zip")},
            ).status_code
            == 400
        )
        no_match_zip = _make_zip_bytes({"random/notes.json": "[]"})
        assert (
            client.post(
                "/api/import/spotify",
                files={"file": ("nomatch.zip", no_match_zip, "application/zip")},
            ).status_code
            == 400
        )

        # 5) Size limit enforcement (413)
        monkeypatch.setattr(main_mod, "MAX_UPLOAD_BYTES", 64)
        big_resp = client.post(
            "/api/import/spotify",
            files={"file": ("big.json", b"[" + b" " * 100 + b"]", "application/json")},
        )
        assert big_resp.status_code == 413


def test_import_youtube_json_zip_auto_matching_and_rejections(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    db = tmp_path / "import_youtube.db"
    monkeypatch.setenv("WRAPPED_DB_PATH", str(db))
    monkeypatch.delenv("YOUTUBE_API_KEY", raising=False)
    monkeypatch.delenv("GEMINI_API_KEY", raising=False)

    # First import Spotify track matching fixture video "Rhyme Dust" or "Animals"
    sp_rows = [
        {
            "ts": "2026-03-01T12:00:00Z",
            "ms_played": 200000,
            "master_metadata_track_name": "Rhyme Dust",
            "master_metadata_album_artist_name": "Dom Dolla",
            "master_metadata_album_album_name": "Rhyme Dust",
            "spotify_track_uri": "spotify:track:sp_yt_match_1",
            "skipped": False,
            "platform": "ios",
        }
    ]
    yt_watch_history_json = [
        {
            "header": "YouTube Music",
            "title": "Watched Dom Dolla - Rhyme Dust",
            "titleUrl": "https://music.youtube.com/watch?v=rhymeDust01",
            "time": "2026-03-02T15:00:00.000Z",
        },
        {
            "header": "YouTube Music",
            "title": "Watched Dom Dolla - Rhyme Dust",
            "titleUrl": "https://music.youtube.com/watch?v=rhymeDust01",
            "time": "2026-03-02T15:04:00.000Z",
        },
    ]

    with TestClient(app) as client:
        sp_resp = client.post(
            "/api/import/spotify",
            files={
                "file": (
                    "Streaming_History_Audio_2026_0.json",
                    json.dumps(sp_rows).encode("utf-8"),
                    "application/json",
                )
            },
            data={"year": "2026", "offline": "true"},
        )
        assert sp_resp.status_code == 200

        # 1) Direct YouTube watch-history.json upload -> ingests & runs cross-platform matching
        yt_resp = client.post(
            "/api/import/youtube",
            files={
                "file": (
                    "watch-history.json",
                    json.dumps(yt_watch_history_json).encode("utf-8"),
                    "application/json",
                )
            },
            data={"year": "2026", "offline": "true"},
        )
        assert yt_resp.status_code == 200, yt_resp.text
        ybody = yt_resp.json()
        assert ybody["ok"] is True
        assert ybody["source"] == "youtube"
        assert ybody["year"] == 2026
        assert ybody["stats"]["history_entries"] == 2
        assert "db" not in ybody["stats"]
        assert "input" not in ybody["stats"]
        assert ybody["matches"]["auto_linked"] == 1
        assert ybody["matches"]["provisional"] == 0

        # 2) Takeout ZIP upload (nested Takeout path + ignores __MACOSX copy)
        yt_zip_entries = [
            {
                "header": "YouTube Music",
                "title": "Watched Fred again.. - Delilah",
                "titleUrl": "https://music.youtube.com/watch?v=delilah2025",
                "time": "2025-09-10T19:00:00.000Z",
            },
            {
                "header": "YouTube Music",
                "title": "Watched Fred again.. - Delilah",
                "titleUrl": "https://music.youtube.com/watch?v=delilah2025",
                "time": "2025-09-10T19:04:00.000Z",
            },
        ]
        takeout_zip = _make_zip_bytes(
            {
                "__MACOSX/Takeout/watch-history.json": "not json at all",
                "Takeout/YouTube and YouTube Music/history/watch-history.json": json.dumps(
                    yt_zip_entries
                ),
            }
        )
        yt_zip_resp = client.post(
            "/api/import/youtube",
            files={"file": ("takeout-2025.zip", takeout_zip, "application/zip")},
            data={"year": "2025", "offline": "true"},
        )
        assert yt_zip_resp.status_code == 200, yt_zip_resp.text
        assert yt_zip_resp.json()["stats"]["history_entries"] == 2

        status = client.get("/api/status").json()
        assert status["youtube_listens"] == 4
        assert status["spotify_listens"] == 1
        assert status["available_modes"] == ["live_sets", "combined", "spotify", "all"]
        assert status["available_years"] == [2026, 2025]

        # 3) Zip-slip and bad file rejections for YouTube import
        evil_yt_zip = _make_zip_bytes({"../watch-history.json": "[]"})
        assert (
            client.post(
                "/api/import/youtube",
                files={"file": ("evil.zip", evil_yt_zip, "application/zip")},
            ).status_code
            == 400
        )
        missing_wh_zip = _make_zip_bytes({"Takeout/other.json": "[]"})
        assert (
            client.post(
                "/api/import/youtube",
                files={"file": ("missing.zip", missing_wh_zip, "application/zip")},
            ).status_code
            == 400
        )
        assert (
            client.post(
                "/api/import/youtube",
                files={"file": ("bad.csv", b"a,b,c", "text/csv")},
            ).status_code
            == 400
        )
        assert (
            client.post(
                "/api/import/youtube",
                files={"file": ("watch-history.json", b'{"bad": 1}', "application/json")},
            ).status_code
            == 400
        )
