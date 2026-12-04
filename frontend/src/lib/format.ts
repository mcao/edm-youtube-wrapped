export function formatHours(hours: number): string {
  if (hours >= 10) return hours.toFixed(0)
  return hours.toFixed(1)
}

export function formatPlays(n: number): string {
  return n === 1 ? '1 play' : `${n} plays`
}

export function badgeLabel(badge: 'live_sets' | 'yt_music' | 'both'): string {
  switch (badge) {
    case 'live_sets':
      return 'Live sets'
    case 'yt_music':
      // yt_music = song-like bucket (YT Music + Music category + VEVO/Topic)
      return 'Song'
    case 'both':
      return 'Both'
  }
}
