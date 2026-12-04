"""Classify enriched videos as live_set, yt_music, or other."""

from __future__ import annotations

import re

LIVE_KEYWORDS = re.compile(
    r"("
    r"live\s*set|dj\s*set|festival|ultra|edc|tomorrowland|"
    r"boilers?\s*room|mix\b|back[\s-]?to[\s-]?back|b2b|"
    r"mainstage|closing\s*set|opening\s*set|radio\s*show|"
    r"essential\s*mix|recorded\s*live|full\s*set|live\s*from"
    r")",
    re.IGNORECASE,
)

YT_MUSIC_HEADER = "YouTube Music"


def is_live_set(
    *,
    duration_seconds: int | None,
    title: str,
    description: str,
) -> bool:
    if duration_seconds is None or duration_seconds <= 25 * 60:
        return False
    blob = f"{title}\n{description or ''}"
    return bool(LIVE_KEYWORDS.search(blob))


def is_yt_music(
    *,
    header: str | None,
    title_url: str | None,
    duration_seconds: int | None,
) -> bool:
    if duration_seconds is None or duration_seconds >= 12 * 60:
        return False
    if (header or "") == YT_MUSIC_HEADER:
        return True
    url = (title_url or "").lower()
    return "music.youtube.com" in url


def classify_video(
    *,
    duration_seconds: int | None,
    title: str,
    description: str,
    header: str | None,
    title_url: str | None,
) -> str:
    if is_live_set(
        duration_seconds=duration_seconds, title=title, description=description
    ):
        return "live_set"
    if is_yt_music(
        header=header, title_url=title_url, duration_seconds=duration_seconds
    ):
        return "yt_music"
    return "other"
