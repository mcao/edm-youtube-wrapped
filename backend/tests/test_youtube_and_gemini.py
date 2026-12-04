"""Focused offline unit tests for ingest.youtube and ingest.gemini helpers."""

from __future__ import annotations

import httpx
import pytest

from ingest.gemini import _heuristic_parse
from ingest.youtube import (
    fetch_top_comments,
    fetch_videos,
    parse_iso_duration,
    pick_timestamp_source,
)


@pytest.mark.parametrize(
    "raw,expected",
    [
        ("PT30S", 30),
        ("PT45M", 45 * 60),
        ("PT1H2M3S", 3600 + 120 + 3),
        ("PT0S", 0),
        ("P1DT2H3M4S", 86400 + 2 * 3600 + 3 * 60 + 4),
        ("P1DT12H", 86400 + 12 * 3600),
        ("P2D", 2 * 86400),
        (None, None),
        ("", None),
        ("P", None),
        ("PT", None),
        ("P1DT", None),
        ("1H30M", None),
        ("invalid", None),
    ],
)
def test_parse_iso_duration_cases(raw: str | None, expected: int | None) -> None:
    assert parse_iso_duration(raw) == expected


def test_pick_timestamp_source_threshold_and_tiebreakers() -> None:
    desc_two = "00:00 Intro\n04:00 Drop"
    comment_three_short = "00:00 A - One\n03:00 B - Two\n06:00 C - Three"
    comment_three_long = "00:00 A - One\n25:00 B - Two\n1:10:00 C - Three"
    comment_four = (
        "00:00 A - One\n04:00 B - Two\n08:00 C - Three\n12:00 D - Four"
    )

    # Fewer than 3 timestamps in all sources returns empty string
    assert pick_timestamp_source(desc_two, ["01:00 only one", "01:00 a\n02:00 b"]) == ""

    # Among comments tied at 3 timestamps, the one spanning further into the set wins
    assert (
        pick_timestamp_source(desc_two, [comment_three_short, comment_three_long])
        == comment_three_long
    )

    # Comment with strictly more timestamps beats description
    assert pick_timestamp_source(comment_three_long, [comment_four]) == comment_four

    # Tie between valid description and valid comment favors description
    assert (
        pick_timestamp_source(comment_three_short, [comment_three_long])
        == comment_three_short
    )


def test_heuristic_parse_remixes_djs_and_timestamp_formats() -> None:
    parsed = _heuristic_parse(
        title="Charlotte de Witte b2b Amelie Lens & Sara Landry @ Awakenings 2026",
        description="",
        timestamp_text=(
            "[00:00] Fred again.. - Delilah (Pull Me Out Of This) (John Summit Remix)\n"
            "05:30 Anyma – Consciousness (ERIC PRYDZ REMIX)\n"
            "1:02:15 Dom Dolla - Rhyme Dust (MiXeD rEmIx)\n"
            "1:10:00 Solo Unseparated Track (Remix)\n"
        ),
    )

    assert parsed["from_gemini"] is False
    assert parsed["performing_djs"] == [
        "Charlotte de Witte",
        "Amelie Lens",
        "Sara Landry",
    ]
    assert parsed["event_name"] == "Awakenings 2026"

    tracks = parsed["tracks"]
    assert len(tracks) == 4

    assert tracks[0] == {
        "start_seconds": 0,
        "artist": "Fred again..",
        "title": "Delilah (Pull Me Out Of This)",
        "remix_artist": "John Summit",
    }
    assert tracks[1] == {
        "start_seconds": 330,
        "artist": "Anyma",
        "title": "Consciousness",
        "remix_artist": "ERIC PRYDZ",
    }
    assert tracks[2] == {
        "start_seconds": 3735,
        "artist": "Dom Dolla",
        "title": "Rhyme Dust",
        "remix_artist": "MiXeD",
    }
    # Bare "(Remix)" yields remix_artist=None and falls back to first performing DJ
    assert tracks[3] == {
        "start_seconds": 4200,
        "artist": "Charlotte de Witte",
        "title": "Solo Unseparated Track",
        "remix_artist": None,
    }


def test_fetch_videos_batches_50_and_uses_header_key() -> None:
    seen_requests: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen_requests.append(request)
        ids = request.url.params["id"].split(",")
        items = [
            {
                "id": vid,
                "snippet": {
                    "title": f"Title {vid}",
                    "description": "Desc",
                    "channelTitle": "Channel",
                    "categoryId": "10",
                    "thumbnails": {
                        "medium": {"url": f"https://i.ytimg.com/vi/{vid}/mqdefault.jpg"}
                    },
                },
                "contentDetails": {"duration": "P1DT1H0M0S"},
            }
            for vid in ids
        ]
        return httpx.Response(200, json={"items": items}, request=request)

    video_ids = [f"VidBatch{idx:03d}" for idx in range(55)]
    with httpx.Client(transport=httpx.MockTransport(handler)) as client:
        vids = fetch_videos(video_ids, "header-only-secret", client=client)

    assert len(seen_requests) == 2
    assert len(seen_requests[0].url.params["id"].split(",")) == 50
    assert len(seen_requests[1].url.params["id"].split(",")) == 5
    for req in seen_requests:
        assert req.headers.get("X-Goog-Api-Key") == "header-only-secret"
        assert "key" not in req.url.params
        assert "header-only-secret" not in str(req.url)

    assert len(vids) == 55
    assert vids["VidBatch000"]["duration_seconds"] == 86400 + 3600
    assert (
        vids["VidBatch000"]["thumbnail_url"]
        == "https://i.ytimg.com/vi/VidBatch000/mqdefault.jpg"
    )


def test_fetch_top_comments_header_and_403_handling() -> None:
    seen_headers: list[str | None] = []

    def make_client(status_code: int, payload: object) -> httpx.Client:
        def handler(request: httpx.Request) -> httpx.Response:
            assert "key" not in request.url.params
            seen_headers.append(request.headers.get("X-Goog-Api-Key"))
            if isinstance(payload, str):
                return httpx.Response(status_code, text=payload, request=request)
            return httpx.Response(status_code, json=payload, request=request)

        return httpx.Client(transport=httpx.MockTransport(handler))

    disabled_payload = {
        "error": {
            "code": 403,
            "errors": [{"reason": "commentsDisabled"}],
        }
    }
    with make_client(403, disabled_payload) as client:
        assert fetch_top_comments("Vid01", "yt-api-secret", client=client) == []

    quota_payload = {
        "error": {
            "code": 403,
            "errors": [{"reason": "quotaExceeded"}],
        }
    }
    with make_client(403, quota_payload) as client:
        with pytest.raises(httpx.HTTPStatusError):
            fetch_top_comments("Vid02", "yt-api-secret", client=client)

    assert seen_headers == ["yt-api-secret", "yt-api-secret"]


def test_gemini_response_schemas_valid_for_google_genai() -> None:
    """Both live-set and genre schemas must validate cleanly with real google-genai."""
    from google.genai import _transformers, types

    from ingest.gemini import LIVE_SET_SCHEMA, LIVE_SET_SYSTEM_INSTRUCTION
    from ingest.genres import GENRE_SYSTEM_INSTRUCTION, _genre_response_schema

    live_cfg = types.GenerateContentConfig(
        system_instruction=LIVE_SET_SYSTEM_INSTRUCTION,
        response_mime_type="application/json",
        response_schema=LIVE_SET_SCHEMA,
    )
    assert live_cfg.response_mime_type == "application/json"

    live_schema = _transformers.t_schema(None, LIVE_SET_SCHEMA)
    remix_schema = live_schema.properties["tracks"].items.properties["remix_artist"]
    assert remix_schema.type == types.Type.STRING
    assert remix_schema.nullable is True

    genre_schema_dict = _genre_response_schema()
    genre_cfg = types.GenerateContentConfig(
        system_instruction=GENRE_SYSTEM_INSTRUCTION,
        response_mime_type="application/json",
        response_schema=genre_schema_dict,
    )
    assert genre_cfg.response_mime_type == "application/json"
    genre_schema = _transformers.t_schema(None, genre_schema_dict)
    assert genre_schema.type == types.Type.OBJECT

