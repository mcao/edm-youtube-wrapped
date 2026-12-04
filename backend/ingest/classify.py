"""Classify enriched videos as live_set, yt_music (song-like), or other."""

from __future__ import annotations

import re

LIVE_TITLE_KEYWORDS = re.compile(
    r"(?:"
    r"\b(?:live[\s-]*set|dj[\s-]*set|festivals?|edc|tomorrowland|"
    r"boilers?\s*room|mix|mixtape|back[\s-]?to[\s-]?back|b2b|f2f|"
    r"mainstage|closing\s*set|opening\s*set|radio\s*show|"
    r"essential\s*mix|recorded\s*live|full[\s-]*set|live\s*from|"
    r"lost\s*lands|lollapalooza|coachella|red\s*rocks|"
    r"a\s*state\s*of\s*trance|asot|secret\s*sky)\b"
    r"|\blive(?:\s*@|\s+(?:at|in|on)\b)"
    r"|\bset\s*\(20\d{2}\)"
    r"|\bultra\s+(?:music(?:\s+festival)?|miami|europe|japan|korea|australia|"
    r"worldwide|mainstage|resistance|live|20\d{2})\b"
    r"|(?:@|\bat)\s+ultra\b"
    r")",
    re.IGNORECASE,
)

# Description-only matching requires unmistakable DJ-set phrases (no bare
# generic English words like "mix", "festival", "live from", or "recorded live").
LIVE_DESC_KEYWORDS = re.compile(
    r"(?:"
    r"\b(?:live[\s-]*set|dj[\s-]*set|full[\s-]*set|"
    r"closing\s*set|opening\s*set|essential\s*mix|"
    r"tomorrowland|edc|lost\s*lands|boilers?\s*room|mainstage|"
    r"1001tracklists|official\s*tracklist|"
    r"back[\s-]?to[\s-]?back|b2b|f2f)\b"
    r"|\bultra\s+(?:music(?:\s+festival)?|miami|europe|japan|korea|australia|"
    r"worldwide|mainstage|resistance|20\d{2})\b"
    r"|(?:@|\bat)\s+ultra\b"
    r")",
    re.IGNORECASE,
)

# Back-compat alias for callers/tests importing LIVE_KEYWORDS directly
LIVE_KEYWORDS = LIVE_TITLE_KEYWORDS

YT_MUSIC_HEADER = "YouTube Music"
# YouTube Data API categoryId for Music
MUSIC_CATEGORY_ID = "10"
# Explicit non-music YouTube categories: Autos (2), Pets (15), Sports (17),
# Travel (19), Gaming (20), Comedy (23), News (25), Howto (26), Education (27),
# Science & Tech (28). Used to reject description-only live_set matches while
# preserving Music (10), Entertainment (24), People & Blogs (22), and None.
NON_MUSIC_CATEGORY_IDS = frozenset(
    {"2", "15", "17", "19", "20", "23", "25", "26", "27", "28"}
)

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
    category_id: str | None = None,
) -> bool:
    if duration_seconds is None or duration_seconds <= LIVE_SET_MIN_SECONDS:
        return False
    if LIVE_TITLE_KEYWORDS.search(title or ""):
        return True
    if category_id is not None and str(category_id).strip() in NON_MUSIC_CATEGORY_IDS:
        return False
    return bool(LIVE_DESC_KEYWORDS.search(description or ""))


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
        duration_seconds=duration_seconds,
        title=title,
        description=description,
        category_id=category_id,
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
