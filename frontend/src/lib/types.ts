export type Mode = 'live_sets' | 'combined' | 'spotify' | 'all'
export type SongBadge = 'live_sets' | 'yt_music' | 'both' | 'spotify' | 'all'

export interface SummaryStats {
  mode: Mode
  year?: number
  total_hours: number
  total_listens: number
  sets_played: number
  tracks_played: number
  unique_artists: number
  unique_songs: number
  unique_djs?: number
}

export interface TopSet {
  video_id: string
  title: string
  event_name: string | null
  channel_title: string | null
  thumbnail_url: string | null
  listen_count: number
  total_seconds: number
  performing_djs: string[]
}

export interface TopDJ {
  name: string
  set_count: number
  listen_count: number
  total_seconds: number
}

export interface ArtistHighlight {
  title: string
  play_count: number
}

export interface TopArtist {
  name: string
  play_count: number
  total_seconds: number
  sources: string[]
  top_songs?: ArtistHighlight[]
  top_sets?: ArtistHighlight[]
}

export interface SongVersion {
  label: string
  remix_artist: string | null
  artist: string
  title: string
  play_count: number
  total_seconds: number
  is_master: boolean
  badge: SongBadge
  sources?: string[]
}

export interface TopSong {
  artist: string
  title: string
  remix_artist: string | null
  play_count: number
  total_seconds: number
  badge: SongBadge
  sources?: string[]
  remix_count?: number
  version_count?: number
  versions?: SongVersion[]
}

export interface GenreSlice {
  genre: string
  weight: number
  share: number
  top_artists?: string[]
}

export interface TopFestival {
  name: string
  set_count: number
  listen_count: number
  total_seconds: number
  djs: string[]
  year_counts?: Record<string, number>
}

export interface MonthlyListening {
  month: string // "YYYY-01" .. "YYYY-12"
  label: string // "Jan" .. "Dec"
  hours: number // rounded to 1 decimal
  listen_count: number
}

export interface ListeningRhythm {
  peak_month: string | null
  peak_month_hours: number
  peak_hour: number | null // 0..23
  peak_period: string | null // "Late Night" | "Morning" | "Afternoon" | "Evening" | "Night Owl"
  peak_weekday: string | null // "Monday" .. "Sunday"
  active_days: number
  timezone?: string
}

export interface WrappedResponse {
  summary: SummaryStats
  top_sets: TopSet[]
  top_djs: TopDJ[]
  top_artists: TopArtist[]
  top_songs: TopSong[]
  top_genres: GenreSlice[]
  top_festivals?: TopFestival[]
  monthly_listening?: MonthlyListening[]
  listening_rhythm?: ListeningRhythm | null
}

export interface HealthResponse {
  ok: boolean
  db_path: string
  db_exists: boolean
  listen_count: number
  spotify_listen_count: number
  available_modes: Mode[]
  available_years?: number[]
}

export interface DataStatusResponse {
  db_exists: boolean
  youtube_listens: number
  live_sets: number
  yt_music_songs: number
  spotify_listens: number
  spotify_tracks: number
  matched_recordings: number
  provisional_matches: number
  available_modes: Mode[]
  available_years: number[]
  last_ingest_at: string | null
  last_spotify_ingest_at: string | null
}

export interface ImportResponse {
  ok: boolean
  source: 'youtube' | 'spotify'
  year: number
  stats: Record<string, unknown>
  matches?: {
    auto_linked: number
    provisional: number
    unmatched: number
  }
}

export interface MissingTracklistSet {
  video_id: string
  title: string
  channel_title: string | null
  listen_count: number
  total_seconds: number
  track_count?: number
  expected_min_tracks?: number
}

export interface PasteTracklistResponse {
  ok: boolean
  video_id: string
  tracks_saved: number
  performing_djs: string[]
  genres_written: number
}
