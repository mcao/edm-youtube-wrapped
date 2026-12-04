"""YouTube Data API v3 helpers + offline fixture enrichment."""

from __future__ import annotations

import re
from typing import Any

import httpx

ISO_DURATION_RE = re.compile(
    r"P(?:(?P<days>\d+)D)?(?:T(?:(?P<hours>\d+)H)?(?:(?P<minutes>\d+)M)?(?:(?P<seconds>\d+)S)?)?"
)


def parse_iso_duration(value: str | None) -> int | None:
    if not value:
        return None
    match = ISO_DURATION_RE.fullmatch(value)
    if not match or not any(match.groupdict().values()):
        return None
    if "T" in value and not any(
        match.group(part) for part in ("hours", "minutes", "seconds")
    ):
        return None
    days = int(match.group("days") or 0)
    hours = int(match.group("hours") or 0)
    minutes = int(match.group("minutes") or 0)
    seconds = int(match.group("seconds") or 0)
    return days * 86400 + hours * 3600 + minutes * 60 + seconds


def _extract_youtube_error_reasons(resp: httpx.Response) -> set[str]:
    """Return YouTube Data API v3 error.errors[*].reason values if present."""
    try:
        payload = resp.json()
    except Exception:
        return set()
    if not isinstance(payload, dict):
        return set()
    err = payload.get("error")
    if not isinstance(err, dict):
        return set()
    errors = err.get("errors")
    if not isinstance(errors, list):
        return set()
    return {
        str(item.get("reason"))
        for item in errors
        if isinstance(item, dict) and item.get("reason")
    }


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
    headers = {"X-Goog-Api-Key": api_key}
    try:
        for i in range(0, len(video_ids), 50):
            batch = video_ids[i : i + 50]
            resp = http.get(
                "https://www.googleapis.com/youtube/v3/videos",
                params={
                    "part": "snippet,contentDetails",
                    "id": ",".join(batch),
                },
                headers=headers,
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
    max_results: int = 100,
    client: httpx.Client | None = None,
) -> list[str]:
    owns = client is None
    http = client or httpx.Client(timeout=30.0)
    headers = {"X-Goog-Api-Key": api_key}
    try:
        resp = http.get(
            "https://www.googleapis.com/youtube/v3/commentThreads",
            params={
                "part": "snippet",
                "videoId": video_id,
                "order": "relevance",
                "maxResults": max_results,
                "textFormat": "plainText",
            },
            headers=headers,
        )
        if resp.status_code == 403:
            reasons = _extract_youtube_error_reasons(resp)
            if "commentsDisabled" in reasons:
                return []
            resp.raise_for_status()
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

MIN_TRACKLIST_TIMESTAMPS = 3


def _timestamp_stats(text: str) -> tuple[int, int]:
    """Return (timestamp_count, max_timestamp_seconds) for matching timestamp lines."""
    matches = list(TIMESTAMP_LINE_RE.finditer(text or ""))
    if not matches:
        return 0, -1
    maxima = 0
    for m in matches:
        h = int(m.group("h"))
        mi = int(m.group("m"))
        s = int(m.group("s") or 0)
        # Ambiguous mm:ss vs hh:mm — treat 2-part as mm:ss if no seconds group
        if m.group("s") is None:
            total = h * 60 + mi
        else:
            total = h * 3600 + mi * 60 + s
        maxima = max(maxima, total)
    return len(matches), maxima


def pick_timestamp_source(description: str, comments: list[str]) -> str:
    """Pick the richest timestamp source (description or comment) with >= 3 timestamps."""
    desc = description or ""
    desc_count, _ = _timestamp_stats(desc)

    best_comment = ""
    best_comment_count = 0
    best_comment_max = -1
    for comment in comments:
        count, maxima = _timestamp_stats(comment)
        if count < MIN_TRACKLIST_TIMESTAMPS:
            continue
        if (count, maxima) > (best_comment_count, best_comment_max):
            best_comment_count = count
            best_comment_max = maxima
            best_comment = comment

    desc_valid = desc_count >= MIN_TRACKLIST_TIMESTAMPS
    comment_valid = best_comment_count >= MIN_TRACKLIST_TIMESTAMPS

    if desc_valid and comment_valid:
        if best_comment_count > desc_count:
            return best_comment
        return desc
    if desc_valid:
        return desc
    if comment_valid:
        return best_comment
    return ""
