"""Classify enriched videos as live_set, yt_music (song-like), or other."""

from __future__ import annotations

import re

LIVE_KEYWORDS = re.compile(
    r"(?:"
    r"\b(?:live\s*set|dj\s*set|festivals?|edc|tomorrowland|"
    r"boilers?\s*room|mix|back[\s-]?to[\s-]?back|b2b|"
    r"mainstage|closing\s*set|opening\s*set|radio\s*show|"
    r"essential\s*mix|recorded\s*live|full\s*set|live\s*from)\b"
    r"|\bultra\s+(?:music(?:\s+festival)?|miami|europe|japan|korea|australia|"
    r"worldwide|mainstage|resistance|live|20\d{2})\b"
    r"|(?:@|\bat)\s+ultra\b"
    r")",
    re.IGNORECASE,
)

YT_MUSIC_HEADER = "YouTube Music"
# YouTube Data API categoryId for Music
MUSIC_CATEGORY_ID = "10"

# Auto-generated Topic channels ("Artist - Topic") and VEVO label channels
TOPIC_CHANNEL_RE = re.compile(r"\s+-\s+Topic$", re.IGNORECASE)
VEVO_CHANNEL_RE = re.compile(r"VEVO$", re.IGNORECASE)

SONG_MAX_SECONDS = 12 * 60
LIVE_SET_MIN_SECONDS = 25 * 60


def is_live_set(
    *,
    duration_seconds: int | None,
    title: str,
    description: str,
) -> bool:
    if duration_seconds is None or duration_seconds <= LIVE_SET_MIN_SECONDS:
        return False
    blob = f"{title}\n{description or ''}"
    return bool(LIVE_KEYWORDS.search(blob))


def _is_vevo_or_topic_channel(channel_title: str | None) -> bool:
    name = (channel_title or "").strip()
    if not name:
        return False
    return bool(TOPIC_CHANNEL_RE.search(name) or VEVO_CHANNEL_RE.search(name))


def is_song_like(
    *,
    header: str | None,
    title_url: str | None,
    duration_seconds: int | None,
    category_id: str | None = None,
    channel_title: str | None = None,
) -> bool:
    """
    Cheap song-like signal for plain YouTube + YouTube Music.

    Requires duration < 12m AND at least one of:
    - Takeout header / music.youtube.com URL
    - snippet.categoryId == 10 (Music)
    - strong VEVO / Topic channel heuristics
    """
    if duration_seconds is None or duration_seconds >= SONG_MAX_SECONDS:
        return False
    if (header or "") == YT_MUSIC_HEADER:
        return True
    url = (title_url or "").lower()
    if "music.youtube.com" in url:
        return True
    if str(category_id or "") == MUSIC_CATEGORY_ID:
        return True
    if _is_vevo_or_topic_channel(channel_title):
        return True
    return False


# Back-compat alias used by older call sites / docs
def is_yt_music(
    *,
    header: str | None,
    title_url: str | None,
    duration_seconds: int | None,
    category_id: str | None = None,
    channel_title: str | None = None,
) -> bool:
    return is_song_like(
        header=header,
        title_url=title_url,
        duration_seconds=duration_seconds,
        category_id=category_id,
        channel_title=channel_title,
    )


def classify_video(
    *,
    duration_seconds: int | None,
    title: str,
    description: str,
    header: str | None,
    title_url: str | None,
    category_id: str | None = None,
    channel_title: str | None = None,
) -> str:
    # live_set always wins over song-like
    if is_live_set(
        duration_seconds=duration_seconds, title=title, description=description
    ):
        return "live_set"
    if is_song_like(
        header=header,
        title_url=title_url,
        duration_seconds=duration_seconds,
        category_id=category_id,
        channel_title=channel_title,
    ):
        # Keep yt_music as the persisted song-like classification for stats/API
        return "yt_music"
    return "other"
