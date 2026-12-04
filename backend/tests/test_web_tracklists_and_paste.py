"""Tests for comment depth, Gemini Google Search grounded tracklists, and paste-tracklist API."""

from __future__ import annotations

import json
import logging
from pathlib import Path
from types import SimpleNamespace
from typing import Any

from click.testing import CliRunner
from fastapi.testclient import TestClient
import httpx
import pytest

from app.db import get_connection, init_db
from app.main import app
from ingest import __main__ as cli_mod
from ingest import gemini as gemini_mod
from ingest import pipeline as pipeline_mod
from ingest.gemini import (
    WEB_TRACKLIST_SYSTEM_INSTRUCTION,
    _heuristic_parse,
    fetch_grounded_tracklist,
)
from ingest.youtube import fetch_top_comments


# ---------------------------------------------------------------------------
# 1. YouTube comment depth default (max_results=100)
# ---------------------------------------------------------------------------


def test_fetch_top_comments_defaults_to_100_results() -> None:
    seen_params: list[dict[str, str]] = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen_params.append(dict(request.url.params))
        return httpx.Response(
            200,
            json={
                "items": [
                    {
                        "snippet": {
                            "topLevelComment": {
                                "snippet": {"textDisplay": "00:00 Fred again.. - Delilah"}
                            }
                        }
                    }
                ]
            },
            request=request,
        )

    with httpx.Client(transport=httpx.MockTransport(handler)) as client:
        comments = fetch_top_comments("Vid100", "yt-secret", client=client)

    assert len(seen_params) == 1
    assert seen_params[0]["maxResults"] == "100"
    assert comments == ["00:00 Fred again.. - Delilah"]


# ---------------------------------------------------------------------------
# 2. _heuristic_parse bulleted / numbered / non-timestamped tracklists
# ---------------------------------------------------------------------------


def test_heuristic_parse_handles_bulleted_and_numbered_timestamped_lines() -> None:
    parsed = _heuristic_parse(
        title="John Summit @ Ultra Miami 2026",
        description="",
        timestamp_text=(
            "* 01:13 John Summit - Where You Are (GRiZ Remix)\n"
            "- 05:45 Dom Dolla - Rhyme Dust\n"
            "1. 10:20 Fred again.. - Delilah (Pull Me Out Of This)\n"
            "2) [15:00] - Anyma — Consciousness\n"
        ),
    )

    assert parsed["performing_djs"] == ["John Summit"]
    assert parsed["event_name"] == "Ultra Miami 2026"
    assert parsed["tracks"] == [
        {
            "start_seconds": 73,
            "artist": "John Summit",
            "title": "Where You Are",
            "remix_artist": "GRiZ",
        },
        {
            "start_seconds": 345,
            "artist": "Dom Dolla",
            "title": "Rhyme Dust",
            "remix_artist": None,
        },
        {
            "start_seconds": 620,
            "artist": "Fred again..",
            "title": "Delilah (Pull Me Out Of This)",
            "remix_artist": None,
        },
        {
            "start_seconds": 900,
            "artist": "Anyma",
            "title": "Consciousness",
            "remix_artist": None,
        },
    ]


def test_heuristic_parse_handles_numbered_non_timestamped_pasted_lines() -> None:
    parsed = _heuristic_parse(
        title="Martin Garrix Live at Tomorrowland 2026",
        description="",
        timestamp_text=(
            "Tracklist:\n"
            "1. Martin Garrix & Third Party - Carry You\n"
            "2. DubVision - Turn It Around (VIP Remix)\n"
            "3. Alesso - Heroes\n"
            "Source - https://1001tracklists.com/example\n"
        ),
    )

    assert parsed["performing_djs"] == ["Martin Garrix"]
    assert parsed["tracks"] == [
        {
            "start_seconds": 0,
            "artist": "Martin Garrix & Third Party",
            "title": "Carry You",
            "remix_artist": None,
        },
        {
            "start_seconds": 0,
            "artist": "DubVision",
            "title": "Turn It Around",
            "remix_artist": "VIP",
        },
        {
            "start_seconds": 0,
            "artist": "Alesso",
            "title": "Heroes",
            "remix_artist": None,
        },
    ]


# ---------------------------------------------------------------------------
# 3. Gemini Google Search grounding fallback (fetch_grounded_tracklist)
# ---------------------------------------------------------------------------


class _FakeModels:
    def __init__(self, handler: Any) -> None:
        self._handler = handler
        self.calls: list[dict[str, Any]] = []

    def generate_content(self, **kwargs: Any) -> Any:
        self.calls.append(kwargs)
        return self._handler(**kwargs)


def _make_fake_client(handler: Any) -> SimpleNamespace:
    return SimpleNamespace(models=_FakeModels(handler))


def test_fetch_grounded_tracklist_success_with_grounding_chunks() -> None:
    sample_tracklist = (
        "00:00 Fred again.. - Delilah\n"
        "04:30 John Summit - Where You Are\n"
        "09:15 Dom Dolla - Rhyme Dust"
    )
    fake_client = _make_fake_client(
        lambda **kw: SimpleNamespace(
            text=sample_tracklist,
            candidates=[
                SimpleNamespace(
                    grounding_metadata=SimpleNamespace(
                        grounding_chunks=[SimpleNamespace(web=SimpleNamespace(uri="https://1001tracklists.com/set"))],
                        web_search_queries=["Fred again Boiler Room tracklist"],
                    )
                )
            ],
        )
    )

    result = fetch_grounded_tracklist(
        "Fred again.. | Boiler Room: London",
        "c0-hvjV2A5Y",
        channel_title="Boiler Room",
        client=fake_client,
    )

    assert result == sample_tracklist
    assert len(fake_client.models.calls) == 1
    cfg = fake_client.models.calls[0]["config"]
    assert cfg.system_instruction == WEB_TRACKLIST_SYSTEM_INSTRUCTION
    assert cfg.tools and cfg.tools[0].google_search is not None


def test_fetch_grounded_tracklist_accepts_non_timestamped_artist_title_lines() -> None:
    sample = (
        "1. Martin Garrix - Carry You\n"
        "2. Third Party - Free\n"
        "3. Alesso - Calling"
    )
    fake_client = _make_fake_client(
        lambda **kw: SimpleNamespace(
            text=sample,
            candidates=[
                SimpleNamespace(
                    grounding_metadata=SimpleNamespace(
                        grounding_chunks=[],
                        web_search_queries=["Martin Garrix Tomorrowland tracklist"],
                    )
                )
            ],
        )
    )

    result = fetch_grounded_tracklist("Martin Garrix @ Tomorrowland", "VidMG1", client=fake_client)
    assert result == sample


def test_fetch_grounded_tracklist_rejects_no_tracklist_found() -> None:
    fake_client = _make_fake_client(
        lambda **kw: SimpleNamespace(
            text="NO_TRACKLIST_FOUND",
            candidates=[
                SimpleNamespace(
                    grounding_metadata=SimpleNamespace(
                        grounding_chunks=[SimpleNamespace(web=SimpleNamespace(uri="https://example.com"))],
                        web_search_queries=["obscure dj set"],
                    )
                )
            ],
        )
    )

    assert fetch_grounded_tracklist("Obscure Set", "VidNone", client=fake_client) == ""


def test_fetch_grounded_tracklist_rejects_ungrounded_hallucinations(
    caplog: pytest.LogCaptureFixture,
) -> None:
    hallucinated = (
        "00:00 Fake Artist - Track 1\n"
        "04:00 Fake Artist - Track 2\n"
        "08:00 Fake Artist - Track 3"
    )
    empty_gm_client = _make_fake_client(
        lambda **kw: SimpleNamespace(
            text=hallucinated,
            candidates=[
                SimpleNamespace(
                    grounding_metadata=SimpleNamespace(
                        grounding_chunks=[],
                        web_search_queries=[],
                    )
                )
            ],
        )
    )
    none_gm_client = _make_fake_client(
        lambda **kw: SimpleNamespace(
            text=hallucinated,
            candidates=[SimpleNamespace(grounding_metadata=None)],
        )
    )

    with caplog.at_level(logging.WARNING, logger="ingest.gemini"):
        assert fetch_grounded_tracklist("Set A", "VidUng1", client=empty_gm_client) == ""
        assert fetch_grounded_tracklist("Set B", "VidUng2", client=none_gm_client) == ""

    assert any("VidUng1" in rec.message for rec in caplog.records)
    assert any("VidUng2" in rec.message for rec in caplog.records)


def test_fetch_grounded_tracklist_rejects_fewer_than_3_track_lines() -> None:
    too_short = "00:00 Artist A - Song 1\n04:00 Artist B - Song 2"
    fake_client = _make_fake_client(
        lambda **kw: SimpleNamespace(
            text=too_short,
            candidates=[
                SimpleNamespace(
                    grounding_metadata=SimpleNamespace(
                        grounding_chunks=[SimpleNamespace(web=SimpleNamespace(uri="https://example.com"))],
                        web_search_queries=["set tracklist"],
                    )
                )
            ],
        )
    )

    assert fetch_grounded_tracklist("Short Set", "VidShort", client=fake_client) == ""


def test_fetch_grounded_tracklist_handles_api_error_safely(
    caplog: pytest.LogCaptureFixture,
) -> None:
    def boom(**kw: Any) -> Any:
        raise RuntimeError("transient network failure")

    fake_client = _make_fake_client(boom)
    with caplog.at_level(logging.WARNING, logger="ingest.gemini"):
        out = fetch_grounded_tracklist(
            "Broken Set",
            "VidErr01",
            api_key="super-secret-gemini-key",
            client=fake_client,
        )

    assert out == ""
    assert any("VidErr01" in rec.message for rec in caplog.records)
    assert all("super-secret-gemini-key" not in rec.message for rec in caplog.records)


# ---------------------------------------------------------------------------
# 4. Pipeline integration: run_ingest(..., web_tracklists=True) & CLI flag
# ---------------------------------------------------------------------------


def test_pipeline_web_tracklists_targets_only_zero_track_sets_and_enriches_genres(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    db = tmp_path / "web_tracklists.db"
    init_db(db)

    with get_connection(db) as conn:
        # Set 1: already has tracks -> MUST NOT be queued or reparsed
        # Set 2: gemini_fetched=1, 0 tracks -> MUST search web, parse tracks, enrich split artists
        # Set 3: gemini_fetched=1, 0 tracks -> web returns nothing -> MUST preserve existing metadata
        conn.execute(
            """
            INSERT INTO videos (
                video_id, title, description, channel_title, category_id,
                duration_seconds, classification, event_name, performing_djs_json,
                youtube_fetched, gemini_fetched
            ) VALUES
                ('HasTracks01', 'EXISTING SET @ ULTRA', '', 'Ultra', '10',
                 3600, 'live_set', 'Ultra 2026', '["Existing DJ"]', 1, 1),
                ('ZeroFound01', 'MARTIN GARRIX @ TOMORROWLAND 2026', '', 'Tomorrowland', '10',
                 3600, 'live_set', 'Tomorrowland 2026', '["Martin Garrix"]', 1, 1),
                ('ZeroMiss001', 'MYSTERY SET @ CLUB', '', 'Club Channel', '10',
                 3600, 'live_set', 'Keep This Event', '["Keep This DJ"]', 1, 1)
            """
        )
        # HasTracks01 is complete (15 tracks for a 60m set -> >= duration_min / 4)
        conn.executemany(
            "INSERT INTO tracks (video_id, start_seconds, artist, title) VALUES ('HasTracks01', ?, 'Existing DJ', ?)",
            [(i * 240, f"Track {i + 1}") for i in range(15)],
        )
        # Pre-cache genre for Martin Garrix so only newly discovered Third Party is looked up
        conn.execute(
            "INSERT INTO genres (artist, track_title, tag, weight) VALUES ('Martin Garrix', '', 'Progressive House', 1.0)"
        )

    grounded_calls: list[str] = []
    parsed_calls: list[tuple[str, str]] = []
    genre_calls: list[str] = []

    def fake_grounded(title: str, video_id: str, **kw: Any) -> str:
        grounded_calls.append(video_id)
        if video_id == "ZeroFound01":
            return (
                "00:00 Martin Garrix & Third Party - Carry You\n"
                "04:00 Third Party - Free\n"
                "08:00 Matisse & Sadko - Saga"
            )
        return ""

    def fake_parse_live_set(**kw: Any) -> dict[str, Any]:
        vid = kw["video_id"]
        parsed_calls.append((vid, kw["timestamp_text"]))
        return {
            "performing_djs": ["Martin Garrix"],
            "event_name": "Tomorrowland 2026",
            "tracks": [
                {
                    "start_seconds": 0,
                    "artist": "Martin Garrix & Third Party",
                    "title": "Carry You",
                    "remix_artist": None,
                },
                {
                    "start_seconds": 240,
                    "artist": "Third Party",
                    "title": "Free",
                    "remix_artist": None,
                },
                {
                    "start_seconds": 480,
                    "artist": "Matisse & Sadko",
                    "title": "Saga",
                    "remix_artist": None,
                },
            ],
            "from_gemini": True,
        }

    def fake_fetch_artist_tags(artist: str, **kw: Any) -> list[tuple[str, float]]:
        genre_calls.append(artist)
        return [("Progressive House", 0.95)]

    monkeypatch.setenv("YOUTUBE_API_KEY", "fake-yt")
    monkeypatch.setenv("GEMINI_API_KEY", "fake-gemini")
    monkeypatch.setattr(pipeline_mod, "create_genai_client", lambda key: object())
    monkeypatch.setattr(pipeline_mod, "fetch_top_comments", lambda vid, key, **kw: [])
    monkeypatch.setattr(pipeline_mod, "fetch_grounded_tracklist", fake_grounded)
    monkeypatch.setattr(pipeline_mod, "parse_live_set", fake_parse_live_set)
    monkeypatch.setattr(pipeline_mod, "fetch_artist_tags", fake_fetch_artist_tags)

    stats = pipeline_mod.run_ingest(db_path=db, offline=False, web_tracklists=True)

    # HasTracks01 must NOT be touched at all
    assert grounded_calls == ["ZeroFound01", "ZeroMiss001"]
    assert [vid for vid, _ in parsed_calls] == ["ZeroFound01"]
    assert "Carry You" in parsed_calls[0][1]
    assert stats["live_sets_parsed"] == 1
    assert stats["web_tracklists_found"] == 1

    with get_connection(db) as conn:
        found_tracks = [
            (r["artist"], r["title"])
            for r in conn.execute(
                "SELECT artist, title FROM tracks WHERE video_id = 'ZeroFound01' ORDER BY start_seconds"
            )
        ]
        assert found_tracks == [
            ("Martin Garrix & Third Party", "Carry You"),
            ("Third Party", "Free"),
            ("Matisse & Sadko", "Saga"),
        ]

        # ZeroMiss001 preserved existing metadata untouched
        miss_row = conn.execute(
            "SELECT event_name, performing_djs_json, gemini_fetched FROM videos WHERE video_id = 'ZeroMiss001'"
        ).fetchone()
        assert miss_row["event_name"] == "Keep This Event"
        assert json.loads(miss_row["performing_djs_json"]) == ["Keep This DJ"]
        assert miss_row["gemini_fetched"] == 1

    # Split-artist genre lookup: skipped cached Martin Garrix, looked up split Third Party + protected duo Matisse & Sadko
    assert "Martin Garrix" not in genre_calls
    assert "Third Party" in genre_calls
    assert "Matisse & Sadko" in genre_calls


def test_cli_web_tracklists_flag_works_on_existing_db_without_takeout(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    db = tmp_path / "cli_web.db"
    init_db(db)
    missing_default = tmp_path / "no-watch-history.json"
    monkeypatch.delenv("WATCH_HISTORY_PATH", raising=False)
    monkeypatch.setattr(cli_mod, "resolve_watch_history_path", lambda _p=None: missing_default)
    monkeypatch.setattr(pipeline_mod, "DEFAULT_INPUT", missing_default)

    captured: dict[str, Any] = {}

    def fake_run_ingest(**kw: Any) -> dict[str, Any]:
        captured.update(kw)
        return {"live_sets_parsed": 0, "web_tracklists_found": 0}

    monkeypatch.setattr(cli_mod, "run_ingest", fake_run_ingest)

    runner = CliRunner()
    res = runner.invoke(cli_mod.main, ["--web-tracklists", "--offline", "--db", str(db)])
    assert res.exit_code == 0, res.output
    assert captured["web_tracklists"] is True
    assert captured["db_path"] == db


# ---------------------------------------------------------------------------
# 5. API Endpoints: GET /api/sets/missing-tracklists & POST /api/sets/{id}/tracklist
# ---------------------------------------------------------------------------


def test_get_missing_tracklists_returns_empty_when_db_missing(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("WRAPPED_DB_PATH", str(tmp_path / "nonexistent.db"))
    with TestClient(app) as client:
        resp = client.get("/api/sets/missing-tracklists")
    assert resp.status_code == 200
    assert resp.json() == []


def test_get_missing_tracklists_sorting_and_filtering(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    db = tmp_path / "missing_sets.db"
    init_db(db)
    monkeypatch.setenv("WRAPPED_DB_PATH", str(db))

    with get_connection(db) as conn:
        conn.execute(
            """
            INSERT INTO videos (video_id, title, channel_title, classification, duration_seconds)
            VALUES
                ('SetDone', 'Set With Complete Tracks', 'Ch1', 'live_set', 3600),
                ('SetSparse', 'Set With Incomplete Tracks', 'Ch1b', 'live_set', 5400),
                ('SetTop', 'Most Played Set', 'Ch2', 'live_set', 3600),
                ('SetTieLong', 'Z Tie Long', 'Ch3', 'live_set', 3600),
                ('SetTieShortA', 'A Tie Short', 'Ch4', 'live_set', 3600),
                ('SetTieShortB', 'B Tie Short', 'Ch5', 'live_set', 3600),
                ('Song01', 'Single Song', 'Ch6', 'yt_music', 200),
                ('Other01', 'Vlog', 'Ch7', 'other', 600)
            """
        )
        conn.executemany(
            "INSERT INTO tracks (video_id, start_seconds, artist, title) VALUES ('SetDone', ?, 'DJ', ?)",
            [(i * 240, f"Song {i + 1}") for i in range(15)],
        )
        conn.executemany(
            "INSERT INTO tracks (video_id, start_seconds, artist, title) VALUES ('SetSparse', ?, 'DJ', ?)",
            [(i * 240, f"Partial {i + 1}") for i in range(3)],
        )
        conn.execute(
            """
            INSERT INTO listens (video_id, listened_at, estimated_seconds) VALUES
                ('SetTop', '2026-01-01T10:00:00+00:00', 1200),
                ('SetTop', '2026-01-02T10:00:00+00:00', 1800),
                ('SetSparse', '2026-01-02T14:00:00+00:00', 4000),
                ('SetTieLong', '2026-01-03T10:00:00+00:00', 3000),
                ('SetTieShortB', '2026-01-04T10:00:00+00:00', 900),
                ('SetTieShortA', '2026-01-05T10:00:00+00:00', 900)
            """
        )

    with TestClient(app) as client:
        resp = client.get("/api/sets/missing-tracklists")

    assert resp.status_code == 200
    data = resp.json()
    assert [row["video_id"] for row in data] == [
        "SetTop",
        "SetSparse",
        "SetTieLong",
        "SetTieShortA",
        "SetTieShortB",
    ]
    assert data[0] == {
        "video_id": "SetTop",
        "title": "Most Played Set",
        "channel_title": "Ch2",
        "listen_count": 2,
        "total_seconds": 3000,
        "track_count": 0,
        "expected_min_tracks": 15,
    }
    assert data[1] == {
        "video_id": "SetSparse",
        "title": "Set With Incomplete Tracks",
        "channel_title": "Ch1b",
        "listen_count": 1,
        "total_seconds": 4000,
        "track_count": 3,
        "expected_min_tracks": 22,
    }


def test_paste_tracklist_saves_tracks_validates_errors_and_matches_spotify(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    db = tmp_path / "paste.db"
    init_db(db)
    monkeypatch.setenv("WRAPPED_DB_PATH", str(db))
    monkeypatch.delenv("GEMINI_API_KEY", raising=False)

    with get_connection(db) as conn:
        conn.execute(
            """
            INSERT INTO videos (
                video_id, title, description, channel_title, classification,
                duration_seconds, event_name, performing_djs_json, gemini_fetched
            ) VALUES (
                'SetPaste01',
                'Fred again.. @ Boiler Room London 2026',
                '',
                'Boiler Room',
                'live_set',
                720,
                'Boiler Room London',
                '["Fred again.."]',
                0
            )
            """
        )
        conn.execute(
            """
            INSERT INTO spotify_tracks (spotify_track_id, track_name, artist_name)
            VALUES ('sp_delilah', 'Delilah (pull me out of this)', 'Fred again..')
            """
        )
        conn.execute(
            """
            INSERT INTO spotify_listens (
                spotify_track_id, listened_at, duration_seconds, ms_played
            ) VALUES ('sp_delilah', '2026-02-01T12:00:00+00:00', 250, 250000)
            """
        )

    with TestClient(app) as client:
        # 404 for unknown video_id
        r404 = client.post(
            "/api/sets/DoesNotExist/tracklist",
            json={"tracklist_text": "00:00 Artist - Song", "use_gemini": False},
        )
        assert r404.status_code == 404

        # 400 for blank whitespace-only text
        r_blank = client.post(
            "/api/sets/SetPaste01/tracklist",
            json={"tracklist_text": "   \n\t  ", "use_gemini": False},
        )
        assert r_blank.status_code == 400

        # 400 for unparseable text (no tracks)
        r_unparseable = client.post(
            "/api/sets/SetPaste01/tracklist",
            json={"tracklist_text": "hello world\nno tracklist lines here", "use_gemini": False},
        )
        assert r_unparseable.status_code == 400
        assert "Could not parse any tracks" in r_unparseable.json()["detail"]

        # Valid paste with bulleted timestamps (3 tracks satisfies expected_min_tracks(720) == 3)
        r_ok = client.post(
            "/api/sets/SetPaste01/tracklist",
            json={
                "tracklist_text": (
                    "* 00:00 Fred again.. - Delilah (pull me out of this)\n"
                    "* 05:15 John Summit - Where You Are (GRiZ Remix)\n"
                    "* 10:30 Dom Dolla - Rhyme Dust\n"
                ),
                "use_gemini": False,
            },
        )
        assert r_ok.status_code == 200
        body = r_ok.json()
        assert body == {
            "ok": True,
            "video_id": "SetPaste01",
            "tracks_saved": 3,
            "performing_djs": ["Fred again.."],
            "genres_written": 0,
        }

        # Set should no longer appear in missing-tracklists
        missing_after = client.get("/api/sets/missing-tracklists").json()
        assert missing_after == []

        # Subsequent unparseable paste must return 400 WITHOUT wiping existing 3 tracks
        r_bad_after = client.post(
            "/api/sets/SetPaste01/tracklist",
            json={"tracklist_text": "just random text", "use_gemini": False},
        )
        assert r_bad_after.status_code == 400

    with get_connection(db) as conn:
        tracks = conn.execute(
            "SELECT start_seconds, artist, title, remix_artist FROM tracks WHERE video_id = 'SetPaste01' ORDER BY start_seconds"
        ).fetchall()
        assert len(tracks) == 3
        assert tracks[1]["remix_artist"] == "GRiZ"

        vid = conn.execute(
            "SELECT gemini_fetched, enriched_at FROM videos WHERE video_id = 'SetPaste01'"
        ).fetchone()
        assert vid["gemini_fetched"] == 1
        assert vid["enriched_at"] is not None

        # Spotify cross-platform matching was triggered and linked Delilah
        links = conn.execute(
            "SELECT COUNT(*) FROM recording_links WHERE source = 'youtube_track'"
        ).fetchone()[0]
        assert links >= 1


def test_paste_tracklist_with_gemini_runs_split_artist_genre_enrichment(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    db = tmp_path / "paste_gemini.db"
    init_db(db)
    monkeypatch.setenv("WRAPPED_DB_PATH", str(db))
    monkeypatch.setenv("GEMINI_API_KEY", "fake-gemini-key")

    with get_connection(db) as conn:
        conn.execute(
            """
            INSERT INTO videos (
                video_id, title, description, channel_title, classification,
                duration_seconds, gemini_fetched
            ) VALUES (
                'SetGem01', 'Garrix Live Set', '', 'STMPD', 'live_set', 3600, 0
            )
            """
        )
        # Pre-cache Martin Garrix so only newly discovered Third Party is enriched
        conn.execute(
            "INSERT INTO genres (artist, track_title, tag, weight) VALUES ('Martin Garrix', '', 'Progressive House', 1.0)"
        )

    import app.main as main_mod

    looked_up_artists: list[str] = []

    def fake_parse(**kw: Any) -> dict[str, Any]:
        return {
            "performing_djs": ["Martin Garrix"],
            "event_name": "STMPD RCRDS Night",
            "tracks": [
                {
                    "start_seconds": 0,
                    "artist": "Martin Garrix & Third Party",
                    "title": "Carry You",
                    "remix_artist": None,
                },
                {
                    "start_seconds": 210,
                    "artist": "Chase & Status",
                    "title": "Baddadan",
                    "remix_artist": None,
                },
            ],
            "from_gemini": True,
        }

    def fake_tags(artist: str, **kw: Any) -> list[tuple[str, float]]:
        looked_up_artists.append(artist)
        if artist == "Chase & Status":
            return [("Drum and Bass", 1.0), ("Jungle", 0.6)]
        return [("Progressive House", 0.9)]

    monkeypatch.setattr(main_mod, "parse_live_set", fake_parse)
    monkeypatch.setattr(main_mod, "create_genai_client", lambda key: object())
    monkeypatch.setattr(main_mod, "fetch_artist_tags", fake_tags)

    with TestClient(app) as client:
        resp = client.post(
            "/api/sets/SetGem01/tracklist",
            json={
                "tracklist_text": (
                    "1. Martin Garrix & Third Party - Carry You\n"
                    "2. Chase & Status - Baddadan"
                ),
                "use_gemini": True,
            },
        )

    assert resp.status_code == 200
    body = resp.json()
    assert body == {
        "ok": True,
        "video_id": "SetGem01",
        "tracks_saved": 2,
        "performing_djs": ["Martin Garrix"],
        "genres_written": 3,
    }
    assert "Martin Garrix" not in looked_up_artists
    assert sorted(looked_up_artists) == ["Chase & Status", "Third Party"]


@pytest.mark.parametrize(
    ("duration_seconds", "expected"),
    [
        (None, 3),
        (0, 3),
        (600, 3),
        (1500, 6),
        (2700, 11),
        (3600, 15),
        (5400, 22),
    ],
)
def test_expected_min_tracks_thresholds(
    duration_seconds: int | None, expected: int
) -> None:
    from app.db import expected_min_tracks

    assert expected_min_tracks(duration_seconds) == expected


def test_pipeline_web_tracklists_upgrades_sparse_sets_without_downgrading(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    db = tmp_path / "sparse_web.db"
    init_db(db)

    with get_connection(db) as conn:
        # SparseUpgrade: 90m set (thresh 22) with only 3 tracks + partial desc -> web finds 5 -> upgrades!
        # SparseNoDowngrade: 60m set (thresh 15) with 4 tracks -> web only finds 2 -> preserves existing 4!
        conn.execute(
            """
            INSERT INTO videos (
                video_id, title, description, channel_title, category_id,
                duration_seconds, classification, event_name, performing_djs_json,
                youtube_fetched, gemini_fetched
            ) VALUES
                ('SparseUpgrade', 'Martin Garrix LIVE @ Storm Festival',
                 '00:00 A - 1\n05:00 B - 2\n10:00 C - 3', 'Martin Garrix', '10',
                 5400, 'live_set', 'Storm Festival', '["Martin Garrix"]', 1, 1),
                ('SparseNoDown', 'Axwell Ingrosso @ ADE',
                 '00:00 A - 1\n05:00 B - 2\n10:00 C - 3', 'SahanR', '10',
                 3600, 'live_set', 'ADE', '["Axwell Λ Ingrosso"]', 1, 1)
            """
        )
        conn.executemany(
            "INSERT INTO tracks (video_id, start_seconds, artist, title) VALUES ('SparseUpgrade', ?, 'Old Artist', ?)",
            [(i * 300, f"Old {i}") for i in range(3)],
        )
        conn.executemany(
            "INSERT INTO tracks (video_id, start_seconds, artist, title) VALUES ('SparseNoDown', ?, 'Keep Artist', ?)",
            [(i * 300, f"Keep {i}") for i in range(4)],
        )

    grounded_calls: list[str] = []

    def fake_grounded(title: str, video_id: str, **kw: Any) -> str:
        grounded_calls.append(video_id)
        return "00:00 A - T1\n03:00 B - T2\n06:00 C - T3"

    def fake_parse(**kw: Any) -> dict[str, Any]:
        vid = kw["video_id"]
        if vid == "SparseUpgrade":
            return {
                "performing_djs": ["Martin Garrix"],
                "event_name": "Storm Festival",
                "tracks": [
                    {"start_seconds": i * 240, "artist": "Martin Garrix", "title": f"New {i}", "remix_artist": None}
                    for i in range(5)
                ],
                "from_gemini": True,
            }
        return {
            "performing_djs": ["Axwell Λ Ingrosso"],
            "event_name": "ADE",
            "tracks": [
                {"start_seconds": i * 240, "artist": "Shrunk Artist", "title": f"Shrunk {i}", "remix_artist": None}
                for i in range(2)
            ],
            "from_gemini": True,
        }

    monkeypatch.setenv("YOUTUBE_API_KEY", "fake-yt")
    monkeypatch.setenv("GEMINI_API_KEY", "fake-gemini")
    monkeypatch.setattr(pipeline_mod, "create_genai_client", lambda key: object())
    monkeypatch.setattr(pipeline_mod, "fetch_top_comments", lambda vid, key, **kw: [])
    monkeypatch.setattr(pipeline_mod, "fetch_grounded_tracklist", fake_grounded)
    monkeypatch.setattr(pipeline_mod, "parse_live_set", fake_parse)
    monkeypatch.setattr(pipeline_mod, "fetch_artist_tags", lambda artist, **kw: [("House", 1.0)])

    stats = pipeline_mod.run_ingest(db_path=db, offline=False, web_tracklists=True)

    assert sorted(grounded_calls) == ["SparseNoDown", "SparseUpgrade"]
    assert stats["live_sets_parsed"] == 1
    assert stats["web_tracklists_found"] == 1

    with get_connection(db) as conn:
        up_tracks = conn.execute(
            "SELECT artist, title FROM tracks WHERE video_id = 'SparseUpgrade' ORDER BY start_seconds"
        ).fetchall()
        assert len(up_tracks) == 5
        assert up_tracks[0]["title"] == "New 0"

        keep_tracks = conn.execute(
            "SELECT artist, title FROM tracks WHERE video_id = 'SparseNoDown' ORDER BY start_seconds"
        ).fetchall()
        assert len(keep_tracks) == 4
        assert keep_tracks[0]["title"] == "Keep 0"

