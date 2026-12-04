"""API response models."""

from __future__ import annotations

from typing import Any, Literal

from pydantic import BaseModel, Field

Mode = Literal["live_sets", "combined", "spotify", "all"]
SongBadge = Literal["live_sets", "yt_music", "both", "spotify"]


class SummaryStats(BaseModel):
    mode: Mode
    year: int = 2026
    total_hours: float
    total_listens: int
    sets_played: int
    tracks_played: int
    unique_artists: int
    unique_songs: int
    unique_djs: int = 0


class TopSet(BaseModel):
    video_id: str
    title: str
    event_name: str | None = None
    channel_title: str | None = None
    thumbnail_url: str | None = None
    listen_count: int
    total_seconds: int
    performing_djs: list[str] = Field(default_factory=list)


class TopDJ(BaseModel):
    name: str
    set_count: int
    listen_count: int
    total_seconds: int


class ArtistHighlight(BaseModel):
    title: str
    play_count: int


class TopArtist(BaseModel):
    name: str
    play_count: int
    total_seconds: int
    sources: list[str] = Field(default_factory=list)
    top_songs: list[ArtistHighlight] = Field(default_factory=list)
    top_sets: list[ArtistHighlight] = Field(default_factory=list)


class SongVersion(BaseModel):
    label: str
    remix_artist: str | None = None
    artist: str
    title: str
    play_count: int
    total_seconds: int
    is_master: bool = False
    badge: SongBadge
    sources: list[str] = Field(default_factory=list)


class TopSong(BaseModel):
    artist: str
    title: str
    remix_artist: str | None = None
    play_count: int
    total_seconds: int
    badge: SongBadge
    sources: list[str] = Field(default_factory=list)
    remix_count: int = 0
    version_count: int = 1
    versions: list[SongVersion] = Field(default_factory=list)


class GenreSlice(BaseModel):
    genre: str
    weight: float
    share: float
    top_artists: list[str] = Field(default_factory=list)


class TopFestival(BaseModel):
    name: str
    set_count: int
    listen_count: int
    total_seconds: int
    djs: list[str] = Field(default_factory=list)
    year_counts: dict[str, int] = Field(default_factory=dict)


class MonthlyListening(BaseModel):
    month: str        # "YYYY-01" .. "YYYY-12"
    label: str        # "Jan" .. "Dec"
    hours: float      # rounded to 1 decimal
    listen_count: int


class ListeningRhythm(BaseModel):
    peak_month: str | None = None          # full month name e.g. "July"
    peak_month_hours: float = 0.0
    peak_hour: int | None = None           # 0..23
    peak_period: str | None = None         # "Late Night" (0-4), "Morning" (5-11), "Afternoon" (12-16), "Evening" (17-20), "Night Owl" (21-23)
    peak_weekday: str | None = None        # "Monday" .. "Sunday"
    active_days: int = 0                   # distinct YYYY-MM-DD days listened
    timezone: str = "UTC"                  # IANA timezone used to bucket hours/days/months


class WrappedResponse(BaseModel):
    summary: SummaryStats
    top_sets: list[TopSet]
    top_djs: list[TopDJ]
    top_artists: list[TopArtist]
    top_songs: list[TopSong]
    top_genres: list[GenreSlice]
    top_festivals: list[TopFestival] = Field(default_factory=list)
    monthly_listening: list[MonthlyListening] = Field(default_factory=list)
    listening_rhythm: ListeningRhythm | None = None


class DataStatusResponse(BaseModel):
    db_exists: bool
    youtube_listens: int = 0
    live_sets: int = 0
    yt_music_songs: int = 0
    spotify_listens: int = 0
    spotify_tracks: int = 0
    matched_recordings: int = 0
    provisional_matches: int = 0
    available_modes: list[str] = Field(default_factory=list)
    available_years: list[int] = Field(default_factory=list)
    last_ingest_at: str | None = None
    last_spotify_ingest_at: str | None = None


class MatchSummary(BaseModel):
    auto_linked: int = 0
    provisional: int = 0
    unmatched: int = 0


class ImportResponse(BaseModel):
    ok: bool = True
    source: Literal["spotify", "youtube"]
    year: int
    stats: dict[str, Any] = Field(default_factory=dict)
    matches: MatchSummary = Field(default_factory=MatchSummary)


class MissingTracklistSet(BaseModel):
    video_id: str
    title: str
    channel_title: str | None = None
    listen_count: int = 0
    total_seconds: int = 0
    track_count: int = 0
    expected_min_tracks: int = 0


class PasteTracklistRequest(BaseModel):
    tracklist_text: str = Field(..., min_length=1, max_length=50000)
    use_gemini: bool = True


class PasteTracklistResponse(BaseModel):
    ok: bool = True
    video_id: str
    tracks_saved: int
    performing_djs: list[str] = Field(default_factory=list)
    genres_written: int = 0
