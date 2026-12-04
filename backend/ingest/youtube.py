"""YouTube Data API v3 helpers + offline fixture enrichment."""

from __future__ import annotations

import re
from typing import Any

import httpx

ISO_DURATION_RE = re.compile(
    r"PT(?:(?P<hours>\d+)H)?(?:(?P<minutes>\d+)M)?(?:(?P<seconds>\d+)S)?"
)


def parse_iso_duration(value: str | None) -> int | None:
    if not value:
        return None
    match = ISO_DURATION_RE.fullmatch(value)
    if not match:
        return None
    hours = int(match.group("hours") or 0)
    minutes = int(match.group("minutes") or 0)
    seconds = int(match.group("seconds") or 0)
    return hours * 3600 + minutes * 60 + seconds


def fetch_videos(
    video_ids: list[str],
    api_key: str,
    *,
    client: httpx.Client | None = None,
) -> dict[str, dict[str, Any]]:
    """Fetch snippet + contentDetails for unique video IDs (batched)."""
    results: dict[str, dict[str, Any]] = {}
    if not video_ids:
        return results

    owns = client is None
    http = client or httpx.Client(timeout=30.0)
    try:
        for i in range(0, len(video_ids), 50):
            batch = video_ids[i : i + 50]
            resp = http.get(
                "https://www.googleapis.com/youtube/v3/videos",
                params={
                    "part": "snippet,contentDetails",
                    "id": ",".join(batch),
                    "key": api_key,
                },
            )
            resp.raise_for_status()
            for item in resp.json().get("items", []):
                snippet = item.get("snippet") or {}
                content = item.get("contentDetails") or {}
                thumbs = snippet.get("thumbnails") or {}
                thumb = (
                    (thumbs.get("high") or {}).get("url")
                    or (thumbs.get("medium") or {}).get("url")
                    or (thumbs.get("default") or {}).get("url")
                )
                category_id = snippet.get("categoryId")
                results[item["id"]] = {
                    "title": snippet.get("title") or "",
                    "description": snippet.get("description") or "",
                    "channel_title": snippet.get("channelTitle") or "",
                    "category_id": str(category_id) if category_id is not None else None,
                    "duration_seconds": parse_iso_duration(content.get("duration")),
                    "thumbnail_url": thumb,
                }
    finally:
        if owns:
            http.close()
    return results


def fetch_top_comments(
    video_id: str,
    api_key: str,
    *,
    max_results: int = 20,
    client: httpx.Client | None = None,
) -> list[str]:
    owns = client is None
    http = client or httpx.Client(timeout=30.0)
    try:
        resp = http.get(
            "https://www.googleapis.com/youtube/v3/commentThreads",
            params={
                "part": "snippet",
                "videoId": video_id,
                "order": "relevance",
                "maxResults": max_results,
                "textFormat": "plainText",
                "key": api_key,
            },
        )
        if resp.status_code == 403:
            # Comments disabled
            return []
        resp.raise_for_status()
        comments: list[str] = []
        for item in resp.json().get("items", []):
            top = (
                ((item.get("snippet") or {}).get("topLevelComment") or {}).get(
                    "snippet"
                )
                or {}
            )
            text = top.get("textDisplay") or top.get("textOriginal") or ""
            if text:
                comments.append(text)
        return comments
    finally:
        if owns:
            http.close()


TIMESTAMP_LINE_RE = re.compile(
    r"(?P<h>\d{1,2}):(?P<m>\d{2})(?::(?P<s>\d{2}))?\s+.+",
    re.MULTILINE,
)


def pick_timestamp_source(description: str, comments: list[str]) -> str:
    """Prefer description if it has timestamps; else highest-timestamp comment."""
    if TIMESTAMP_LINE_RE.search(description or ""):
        return description

    best = ""
    best_max = -1
    for comment in comments:
        matches = list(TIMESTAMP_LINE_RE.finditer(comment))
        if not matches:
            continue
        maxima = 0
        for m in matches:
            h = int(m.group("h"))
            mi = int(m.group("m"))
            s = int(m.group("s") or 0)
            # Ambiguous mm:ss vs hh:mm — treat 2-part as mm:ss if first < 60 and no seconds group
            if m.group("s") is None:
                total = h * 60 + mi
            else:
                total = h * 3600 + mi * 60 + s
            maxima = max(maxima, total)
        if maxima > best_max:
            best_max = maxima
            best = comment
    return best or description or ""
