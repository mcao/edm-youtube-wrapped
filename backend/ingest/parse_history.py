"""Parse Google Takeout watch-history.json for a target year."""

from __future__ import annotations

import json
import re
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Any
from urllib.parse import parse_qs, urlparse

MIN_LISTEN_SECONDS = 45
DEFAULT_SESSION_END_SECONDS = 180
SESSION_GAP_SECONDS = 6 * 3600
VIDEO_ID_RE = re.compile(r"^[A-Za-z0-9_-]{11}$")


@dataclass
class HistoryEntry:
    video_id: str
    title: str
    title_url: str
    listened_at: datetime
    header: str
    estimated_seconds: int
    is_session_end: bool = False


def resolve_listen_seconds(
    entry: HistoryEntry, duration_seconds: int | None
) -> int:
    """Resolve a listen's duration using the video's known duration when available.

    - For session-ending listens (final entry or gap > SESSION_GAP_SECONDS),
      prefer the known video duration (capped at SESSION_GAP_SECONDS) over the
      180s fallback so full live sets are not truncated to 3 minutes.
    - For non-session-end listens, cap the inter-watch delta by the known video
      duration when shorter.
    - When duration is unknown or non-positive, keep ``entry.estimated_seconds``.
    """
    if duration_seconds is not None and duration_seconds > 0:
        duration = int(duration_seconds)
        if entry.is_session_end:
            return min(duration, SESSION_GAP_SECONDS)
        return min(entry.estimated_seconds, duration)
    return entry.estimated_seconds


def _is_youtube_host(host: str) -> bool:
    return host == "youtube.com" or host.endswith(".youtube.com")


def _is_youtu_be_host(host: str) -> bool:
    return host == "youtu.be" or host.endswith(".youtu.be")


def extract_video_id(url: str) -> str | None:
    if not url:
        return None
    parsed = urlparse(url.strip())
    if parsed.scheme not in ("http", "https"):
        return None
    host = (parsed.hostname or "").lower().rstrip(".")
    if not host:
        return None

    segments = [seg for seg in parsed.path.split("/") if seg]

    if _is_youtu_be_host(host):
        if segments and VIDEO_ID_RE.match(segments[0]):
            return segments[0]
        return None

    if _is_youtube_host(host):
        if segments and segments[0] in ("shorts", "live") and len(segments) >= 2:
            if VIDEO_ID_RE.match(segments[1]):
                return segments[1]
            return None
        if not segments or segments[0] == "watch":
            qs = parse_qs(parsed.query)
            vid = (qs.get("v") or [None])[0]
            if vid and VIDEO_ID_RE.match(vid):
                return vid
        return None

    return None


def _parse_time(value: str) -> datetime | None:
    if not value:
        return None
    # Takeout uses ISO-8601 with Z or offset; normalize everything to UTC so
    # mixed naive and offset-aware timestamps can always be sorted safely.
    cleaned = value.strip()
    if cleaned.endswith(("Z", "z")):
        cleaned = f"{cleaned[:-1]}+00:00"
    try:
        dt = datetime.fromisoformat(cleaned)
    except ValueError:
        return None
    if dt.tzinfo is None:
        return dt.replace(tzinfo=timezone.utc)
    return dt.astimezone(timezone.utc)


def load_watch_history(path: Path, year: int = 2026) -> list[HistoryEntry]:
    raw = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(raw, list):
        raise ValueError("watch-history.json must be a JSON array")

    interim: list[dict[str, Any]] = []
    for item in raw:
        if not isinstance(item, dict):
            continue
        title_url = item.get("titleUrl") or item.get("titleurl") or ""
        video_id = extract_video_id(title_url)
        if not video_id:
            continue
        ts = _parse_time(item.get("time") or "")
        if not ts or ts.year != year:
            continue
        header = item.get("header") or ""
        title = item.get("title") or ""
        # Strip "Watched " prefix commonly present in Takeout
        if title.startswith("Watched "):
            title = title[len("Watched ") :]
        interim.append(
            {
                "video_id": video_id,
                "title": title,
                "title_url": title_url,
                "listened_at": ts,
                "header": header,
            }
        )

    # Sort ascending so deltas are consecutive watches in time
    interim.sort(key=lambda x: x["listened_at"])

    entries: list[HistoryEntry] = []
    for i, item in enumerate(interim):
        is_session_end = False
        if i + 1 < len(interim):
            delta = int(
                (interim[i + 1]["listened_at"] - item["listened_at"]).total_seconds()
            )
            # Cap absurd gaps (user left tab open overnight) and mark session end
            if delta > SESSION_GAP_SECONDS:
                delta = DEFAULT_SESSION_END_SECONDS
                is_session_end = True
        else:
            # Last item: assume 3 minutes unless we know better later from duration
            delta = DEFAULT_SESSION_END_SECONDS
            is_session_end = True
        if delta < MIN_LISTEN_SECONDS:
            continue
        entries.append(
            HistoryEntry(
                video_id=item["video_id"],
                title=item["title"],
                title_url=item["title_url"],
                listened_at=item["listened_at"],
                header=item["header"],
                estimated_seconds=delta,
                is_session_end=is_session_end,
            )
        )
    return entries
