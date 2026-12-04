"""Parse Spotify privacy export streaming-history JSON (Account + Extended)."""

from __future__ import annotations

import json
import re
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
from typing import Any, Iterator

# Reuse the same floor as YouTube Takeout ingest.
MIN_LISTEN_MS = 45_000

# Account-data year history (past ~year)
ACCOUNT_NAME_RE = re.compile(
    r"^(StreamingHistory_music_\d+\.json|StreamingHistory\d*\.json)$",
    re.IGNORECASE,
)
# Extended Streaming History audio files (lifetime)
EXTENDED_NAME_RE = re.compile(
    r"^(Streaming_History_Audio_.+\.json|endsong_\d+\.json)$",
    re.IGNORECASE,
)
# Explicitly ignore podcast / video history
IGNORE_NAME_RE = re.compile(
    r"(Streaming_History_Video_|Streaming_History_Episode_|endsong_video|"
    r"StreamingHistory_podcast|StreamingHistory_video)",
    re.IGNORECASE,
)


@dataclass
class SpotifyListen:
    """One kept audio play from a Spotify privacy export."""

    spotify_track_id: str
    track_uri: str | None
    track_name: str
    artist_name: str
    album_name: str | None
    listened_at: datetime
    ms_played: int
    duration_seconds: int
    skipped: bool | None
    platform: str | None
    source_file: str


def _parse_time(value: str) -> datetime | None:
    if not value:
        return None
    cleaned = value.replace("Z", "+00:00")
    # Account-data often uses "YYYY-MM-DD HH:MM" (UTC, no offset)
    if " " in cleaned and "T" not in cleaned:
        cleaned = cleaned.replace(" ", "T", 1)
        if "+" not in cleaned and not cleaned.endswith("Z"):
            cleaned += "+00:00"
    try:
        return datetime.fromisoformat(cleaned)
    except ValueError:
        return None


def track_id_from_uri(uri: str | None) -> str | None:
    if not uri:
        return None
    # spotify:track:<id>
    parts = uri.split(":")
    if len(parts) >= 3 and parts[-2] == "track" and parts[-1]:
        return parts[-1]
    return None


def synthetic_track_id(artist: str, track: str, album: str | None = None) -> str:
    key = f"{artist.strip().lower()}|{track.strip().lower()}|{(album or '').strip().lower()}"
    return f"name:{key}"


def is_spotify_history_filename(name: str) -> bool:
    if IGNORE_NAME_RE.search(name):
        return False
    return bool(ACCOUNT_NAME_RE.match(name) or EXTENDED_NAME_RE.match(name))


def discover_spotify_files(path: Path) -> list[Path]:
    """Return sorted JSON history files under a dir, or [path] if path is a file."""
    if path.is_file():
        return [path]
    if not path.is_dir():
        return []
    found: list[Path] = []
    for child in sorted(path.rglob("*.json")):
        if child.is_file() and is_spotify_history_filename(child.name):
            found.append(child)
    return found


def _is_podcast_or_video_row(item: dict[str, Any]) -> bool:
    # Extended podcast / video rows carry episode or video metadata.
    if item.get("episode_name") or item.get("episode_show_name"):
        return True
    if item.get("spotify_episode_uri"):
        return True
    # Video streaming history uses master_metadata_* null + video fields
    if item.get("spotify_video_uri") or item.get("video_uri"):
        return True
    return False


def _row_to_listen(item: dict[str, Any], source_file: str, year: int) -> SpotifyListen | None:
    if not isinstance(item, dict):
        return None
    if _is_podcast_or_video_row(item):
        return None

    # Extended Streaming History
    if "ts" in item or "master_metadata_track_name" in item or "spotify_track_uri" in item:
        track_name = (item.get("master_metadata_track_name") or "").strip()
        artist_name = (item.get("master_metadata_album_artist_name") or "").strip()
        album_name = item.get("master_metadata_album_album_name")
        if album_name is not None:
            album_name = str(album_name).strip() or None
        uri = item.get("spotify_track_uri")
        if uri is not None:
            uri = str(uri).strip() or None
        ms_played = int(item.get("ms_played") or 0)
        ts = _parse_time(str(item.get("ts") or ""))
        skipped = item.get("skipped")
        if skipped is not None:
            skipped = bool(skipped)
        platform = item.get("platform")
        if platform is not None:
            platform = str(platform)
    else:
        # Account-data StreamingHistory*
        track_name = (item.get("trackName") or item.get("track_name") or "").strip()
        artist_name = (item.get("artistName") or item.get("artist_name") or "").strip()
        album_name = None
        uri = None
        ms_played = int(item.get("msPlayed") or item.get("ms_played") or 0)
        ts = _parse_time(str(item.get("endTime") or item.get("end_time") or ""))
        skipped = None
        platform = None

    if not track_name or not artist_name:
        return None
    if ms_played < MIN_LISTEN_MS:
        return None
    if not ts or ts.year != year:
        return None

    track_id = track_id_from_uri(uri) or synthetic_track_id(artist_name, track_name, album_name)
    return SpotifyListen(
        spotify_track_id=track_id,
        track_uri=uri,
        track_name=track_name,
        artist_name=artist_name,
        album_name=album_name,
        listened_at=ts,
        ms_played=ms_played,
        duration_seconds=max(1, ms_played // 1000),
        skipped=skipped,
        platform=platform,
        source_file=source_file,
    )


def load_spotify_file(path: Path, year: int = 2026) -> list[SpotifyListen]:
    raw = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(raw, list):
        raise ValueError(f"{path.name} must be a JSON array")
    out: list[SpotifyListen] = []
    for item in raw:
        listen = _row_to_listen(item, source_file=path.name, year=year)
        if listen:
            out.append(listen)
    return out


def load_spotify_export(path: Path, year: int = 2026) -> list[SpotifyListen]:
    """Load all recognized streaming-history JSON files from a file or directory."""
    files = discover_spotify_files(path)
    if not files:
        raise FileNotFoundError(
            f"No Spotify streaming-history JSON found at {path}. "
            "Expected Streaming_History_Audio_*.json / endsong_*.json "
            "or StreamingHistory_music_*.json / StreamingHistoryN.json "
            "(see data/spotify/README.md)."
        )
    listens: list[SpotifyListen] = []
    for file in files:
        listens.extend(load_spotify_file(file, year=year))
    # Stable order for deterministic upserts
    listens.sort(key=lambda x: (x.listened_at, x.spotify_track_id, x.ms_played))
    return listens


def iter_spotify_listen_dicts(listens: list[SpotifyListen]) -> Iterator[dict[str, Any]]:
    for listen in listens:
        yield {
            "spotify_track_id": listen.spotify_track_id,
            "track_uri": listen.track_uri,
            "track_name": listen.track_name,
            "artist_name": listen.artist_name,
            "album_name": listen.album_name,
            "listened_at": listen.listened_at.isoformat(),
            "ms_played": listen.ms_played,
            "duration_seconds": listen.duration_seconds,
            "skipped": listen.skipped,
            "platform": listen.platform,
            "source_file": listen.source_file,
        }
