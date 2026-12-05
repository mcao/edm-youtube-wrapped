import {
  badgeLabel,
  cleanSetTitle,
  formatCompactHours,
  formatCount,
  formatDuration,
  formatHour,
  formatHours,
  formatListens,
  formatMonthName,
  formatPlays,
  formatRemixLabel,
  formatSourceSummary,
  modeLabel,
  resolveWrappedYear,
} from './format'
import type { Mode, WrappedResponse } from './types'

export type StorySlideKind =
  | 'cover'
  | 'hours'
  | 'rhythm'
  | 'top_set'
  | 'top_dj'
  | 'top_festival'
  | 'top_artist'
  | 'top_song'
  | 'genres'
  | 'recap'

export interface StorySlideRank {
  rank: number
  primary: string
  secondary?: string
  subtext?: string
}

export interface StorySlideSection {
  heading: string
  items: { primary: string; secondary?: string }[]
}

export interface StorySlide {
  id: string
  kind: StorySlideKind
  eyebrow: string
  title: string
  accent?: string
  lines?: string[]
  stats?: { label: string; value: string }[]
  ranks?: StorySlideRank[]
  sections?: StorySlideSection[]
  footnote?: string
}

export function buildStorySlides(data: WrappedResponse, mode: Mode): StorySlide[] {
  const { summary } = data
  const year = resolveWrappedYear(summary.year)
  const isSpotify = mode === 'spotify'
  const rhythm = data.listening_rhythm ?? null
  const topFestival = !isSpotify ? data.top_festivals?.[0] : undefined
  const coverEyebrow =
    mode === 'all'
      ? 'Year in review · EDM · YouTube + Spotify'
      : isSpotify
        ? 'Year in review · EDM · Spotify'
        : 'Year in review · EDM · YouTube'
  const slides: StorySlide[] = [
    {
      id: 'cover',
      kind: 'cover',
      eyebrow: coverEyebrow,
      title: `${year} Music Wrapped`,
      accent: modeLabel(mode),
      footnote: 'Share your booth year',
    },
    {
      id: 'hours',
      kind: 'hours',
      eyebrow: mode === 'all' ? 'All platforms' : 'Your year',
      title: 'Hours in the booth',
      accent: formatHours(summary.total_hours),
      lines: ['hours listened'],
      stats: isSpotify
        ? [
            { label: 'plays kept', value: formatCount(summary.total_listens) },
            { label: 'unique songs', value: formatCount(summary.unique_songs) },
            { label: 'unique artists', value: formatCount(summary.unique_artists) },
          ]
        : [
            { label: 'unique sets', value: formatCount(summary.sets_played) },
            {
              label: 'performing DJs',
              value: formatCount(summary.unique_djs ?? data.top_djs.length),
            },
            { label: 'unique songs', value: formatCount(summary.unique_songs) },
          ],
    },
  ]

  const hasRhythmData = Boolean(
    rhythm &&
      (rhythm.peak_month ||
        rhythm.peak_period ||
        rhythm.peak_weekday ||
        rhythm.peak_hour !== null ||
        rhythm.active_days > 0),
  )

  if (rhythm && hasRhythmData) {
    const rhythmLines: string[] = []
    if (rhythm.peak_month) {
      rhythmLines.push(`Peak month · ${formatCompactHours(rhythm.peak_month_hours)}`)
    }
    if (rhythm.peak_period && rhythm.peak_hour !== null) {
      rhythmLines.push(`${rhythm.peak_period} · ${formatHour(rhythm.peak_hour, rhythm.timezone)}`)
    } else if (rhythm.peak_period) {
      rhythmLines.push(rhythm.peak_period)
    } else if (rhythm.peak_hour !== null) {
      rhythmLines.push(`Peak hour · ${formatHour(rhythm.peak_hour, rhythm.timezone)}`)
    }

    const rhythmStats: { label: string; value: string }[] = []
    if (rhythm.active_days > 0) {
      rhythmStats.push({ label: 'active days', value: String(rhythm.active_days) })
    }
    if (rhythm.peak_weekday) {
      rhythmStats.push({ label: 'peak day', value: rhythm.peak_weekday })
    }

    slides.push({
      id: 'rhythm',
      kind: 'rhythm',
      eyebrow: 'Cadence',
      title: 'Listening rhythm',
      accent: rhythm.peak_month
        ? formatMonthName(rhythm.peak_month)
        : (rhythm.peak_period ?? undefined),
      lines: rhythmLines.length > 0 ? rhythmLines : undefined,
      stats: rhythmStats.length > 0 ? rhythmStats : undefined,
    })
  }

  const topSet = data.top_sets[0]
  if (topSet) {
    const fullSetTitle = cleanSetTitle(topSet.title || topSet.event_name || '')
    const setLines: string[] = [formatPlays(topSet.listen_count)]
    if (topSet.total_seconds > 0) {
      setLines.push(`${formatDuration(topSet.total_seconds)} listened`)
    }
    slides.push({
      id: 'top-set',
      kind: 'top_set',
      eyebrow: 'Stage lights',
      title: 'Your #1 set',
      accent: fullSetTitle,
      lines: setLines,
    })
  }

  const topDj = data.top_djs[0]
  if (topDj) {
    slides.push({
      id: 'top-dj',
      kind: 'top_dj',
      eyebrow: 'Headliners',
      title: 'Top performing DJ',
      accent: topDj.name,
      lines: [
        `${topDj.set_count} set${topDj.set_count === 1 ? '' : 's'}`,
        formatPlays(topDj.listen_count),
      ],
    })
  }

  if (topFestival) {
    const yearEntries = Object.entries(topFestival.year_counts ?? {}).sort(([a], [b]) =>
      b.localeCompare(a),
    )
    const festivalAccent =
      yearEntries.length === 1 ? `${topFestival.name} ${yearEntries[0][0]}` : topFestival.name
    const festivalLines: string[] = [
      `${topFestival.set_count} set${topFestival.set_count === 1 ? '' : 's'}`,
      topFestival.total_seconds > 0
        ? `${formatListens(topFestival.listen_count)} · ${formatDuration(topFestival.total_seconds)}`
        : formatListens(topFestival.listen_count),
    ]
    if (yearEntries.length > 1) {
      const breakdown = yearEntries
        .slice(0, 5)
        .map(([yr, count]) => `${yr} (${count})`)
        .join(' · ')
      festivalLines.push(`Years · ${breakdown}`)
    }
    if (topFestival.djs.length > 0) {
      festivalLines.push(topFestival.djs.slice(0, 3).join(' · '))
    }

    slides.push({
      id: 'top-festival',
      kind: 'top_festival',
      eyebrow: 'Circuit',
      title: 'Top festival',
      accent: festivalAccent,
      lines: festivalLines,
    })
  }

  const topArtist = data.top_artists[0]
  if (topArtist) {
    const artistLines = [formatPlays(topArtist.play_count)]
    if (mode === 'all' && topArtist.sources.length > 0) {
      artistLines.unshift(formatSourceSummary(topArtist.sources))
    }
    const artistSections: StorySlideSection[] = []
    if (topArtist.top_songs && topArtist.top_songs.length > 0) {
      artistSections.push({
        heading: 'Top songs',
        items: topArtist.top_songs.slice(0, 3).map((song) => ({
          primary: song.title,
          secondary: `${song.play_count}×`,
        })),
      })
    }
    if (!isSpotify && topArtist.top_sets && topArtist.top_sets.length > 0) {
      const escapedArtist = topArtist.name.replace(/[.*+?^${}()|[\]\\]/g, '\\$&')
      const leadingArtistPrefixRe = new RegExp(
        `^${escapedArtist}(?:\\s+live)?\\s*(?:@|at|\\||[-–—])\\s*`,
        'i',
      )
      artistSections.push({
        heading: 'Top sets',
        items: topArtist.top_sets.slice(0, 3).map((set) => {
          const cleaned = cleanSetTitle(set.title)
          const concise = cleaned.replace(leadingArtistPrefixRe, '').trim()
          return {
            primary: concise || cleaned,
            secondary: `${set.play_count}×`,
          }
        }),
      })
    }

    slides.push({
      id: 'top-artist',
      kind: 'top_artist',
      eyebrow: 'Catalog',
      title: 'Top artist',
      accent: topArtist.name,
      lines: artistLines,
      sections: artistSections.length > 0 ? artistSections : undefined,
    })
  }

  const topSong = data.top_songs[0]
  if (topSong) {
    const remixLabel = topSong.remix_artist ? formatRemixLabel(topSong.remix_artist) : ''
    const remix = remixLabel ? ` ${remixLabel}` : ''
    const songOrigin =
      topSong.sources && topSong.sources.length > 0
        ? formatSourceSummary(topSong.sources)
        : badgeLabel(topSong.badge)
    slides.push({
      id: 'top-song',
      kind: 'top_song',
      eyebrow: 'On repeat',
      title: 'Top song',
      accent: `${topSong.title}${remix}`,
      lines: [topSong.artist, songOrigin, formatPlays(topSong.play_count)],
    })
  }

  if (data.top_genres.length) {
    slides.push({
      id: 'genres',
      kind: 'genres',
      eyebrow: 'Frequency',
      title: 'Your sound',
      ranks: data.top_genres.slice(0, 5).map((g, i) => ({
        rank: i + 1,
        primary: g.genre,
        secondary: `${Math.round(g.share * 1000) / 10}%`,
        subtext:
          g.top_artists && g.top_artists.length > 0
            ? g.top_artists.slice(0, 3).join(' · ')
            : undefined,
      })),
    })
  }

  slides.push({
    id: 'recap',
    kind: 'recap',
    eyebrow: 'The wrap',
    title: `${year} in one hit`,
    stats: [
      { label: 'hours', value: formatHours(summary.total_hours) },
      ...(isSpotify
        ? [{ label: 'plays', value: formatCount(summary.total_listens) }]
        : [{ label: 'unique sets', value: formatCount(summary.sets_played) }]),
      { label: 'artists', value: formatCount(summary.unique_artists) },
      { label: 'unique songs', value: formatCount(summary.unique_songs) },
    ],
    lines: [
      topDj ? `#1 DJ · ${topDj.name}` : undefined,
      topFestival ? `#1 festival · ${topFestival.name}` : undefined,
      topArtist ? `#1 artist · ${topArtist.name}` : undefined,
      topSong ? `#1 song · ${topSong.title}` : undefined,
      rhythm?.peak_month
        ? `Peak month · ${formatMonthName(rhythm.peak_month)} (${formatCompactHours(rhythm.peak_month_hours)})`
        : undefined,
    ].filter((line): line is string => Boolean(line)),
    footnote: modeLabel(mode),
  })

  return slides
}
