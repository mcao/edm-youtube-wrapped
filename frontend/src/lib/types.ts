export type Mode = 'live_sets' | 'combined' | 'spotify'
export type SongBadge = 'live_sets' | 'yt_music' | 'both' | 'spotify'

export interface SummaryStats {
  mode: Mode
  year?: number
  total_hours: number
  total_listens: number
  sets_played: number
  tracks_played: number
  unique_artists: number
  unique_songs: number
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

export interface TopArtist {
  name: string
  play_count: number
  total_seconds: number
  sources: string[]
}

export interface TopSong {
  artist: string
  title: string
  remix_artist: string | null
  play_count: number
  total_seconds: number
  badge: SongBadge
}

export interface GenreSlice {
  genre: string
  weight: number
  share: number
}

export interface TopFestival {
  name: string
  set_count: number
  listen_count: number
  total_seconds: number
  djs: string[]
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
}
