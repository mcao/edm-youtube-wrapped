import type { SongBadge } from './types'

export const DEFAULT_WRAPPED_YEAR = 2026

export function resolveWrappedYear(year?: number): number {
  return typeof year === 'number' && Number.isFinite(year) && year > 0
    ? year
    : DEFAULT_WRAPPED_YEAR
}

export function formatHours(hours: number): string {
  if (hours >= 10) return hours.toFixed(0)
  return hours.toFixed(1)
}

export function formatDuration(totalSeconds: number): string {
  if (!Number.isFinite(totalSeconds) || totalSeconds <= 0) return '0m'
  if (totalSeconds < 60) return '<1m'
  const totalMinutes = Math.round(totalSeconds / 60)
  if (totalMinutes < 60) return `${totalMinutes}m`
  const hours = Math.floor(totalMinutes / 60)
  const minutes = totalMinutes % 60
  return minutes === 0 ? `${hours}h` : `${hours}h ${minutes}m`
}

export function formatPlays(n: number): string {
  return n === 1 ? '1 play' : `${n} plays`
}

export function formatListens(n: number): string {
  return n === 1 ? '1 listen' : `${n} listens`
}

export function formatCompactHours(hours: number): string {
  if (!Number.isFinite(hours) || hours <= 0) return '0h'
  const rounded = Math.round(hours * 10) / 10
  return `${rounded}h`
}

const MONTH_NAMES = [
  'January',
  'February',
  'March',
  'April',
  'May',
  'June',
  'July',
  'August',
  'September',
  'October',
  'November',
  'December',
] as const

const SHORT_MONTH_TO_FULL: Record<string, string> = {
  jan: 'January',
  feb: 'February',
  mar: 'March',
  apr: 'April',
  may: 'May',
  jun: 'June',
  jul: 'July',
  aug: 'August',
  sep: 'September',
  oct: 'October',
  nov: 'November',
  dec: 'December',
}

export function formatMonthName(value: string): string {
  const trimmed = value.trim()
  const isoMatch = /^\d{4}-(\d{2})$/.exec(trimmed)
  if (isoMatch) {
    const idx = Number(isoMatch[1]) - 1
    if (idx >= 0 && idx < MONTH_NAMES.length) {
      return MONTH_NAMES[idx]
    }
  }
  const mapped = SHORT_MONTH_TO_FULL[trimmed.toLowerCase()]
  return mapped ?? trimmed
}

export function formatUtcHour(hour: number): string {
  const normalized = ((Math.trunc(hour) % 24) + 24) % 24
  const period = normalized >= 12 ? 'PM' : 'AM'
  const hour12 = normalized % 12 === 0 ? 12 : normalized % 12
  return `${hour12} ${period} UTC`
}

const REMIX_SUFFIX_RE = /\b(remix|edit|bootleg)\s*$/i

export function formatRemixLabel(remixArtist: string): string {
  const trimmed = remixArtist.trim()
  if (!trimmed) return ''
  return REMIX_SUFFIX_RE.test(trimmed) ? `(${trimmed})` : `(${trimmed} Remix)`
}

export function badgeLabel(badge: SongBadge): string {
  switch (badge) {
    case 'live_sets':
      return 'Live sets'
    case 'yt_music':
      // yt_music = song-like bucket (YT Music + Music category + VEVO/Topic)
      return 'Song'
    case 'both':
      return 'Both'
    case 'spotify':
      return 'Spotify'
  }
}

export function modeLabel(mode: 'live_sets' | 'combined' | 'spotify'): string {
  switch (mode) {
    case 'live_sets':
      return 'Live sets only'
    case 'combined':
      return 'Live sets + YT Music'
    case 'spotify':
      return 'Spotify'
  }
}
