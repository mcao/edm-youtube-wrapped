import {
  badgeLabel,
  formatHours,
  formatPlays,
  formatRemixLabel,
  modeLabel,
  resolveWrappedYear,
} from './format'
import type { Mode, WrappedResponse } from './types'

export type StorySlideKind =
  | 'cover'
  | 'hours'
  | 'top_set'
  | 'top_dj'
  | 'top_artist'
  | 'top_song'
  | 'genres'
  | 'recap'

export interface StorySlide {
  id: string
  kind: StorySlideKind
  eyebrow: string
  title: string
  accent?: string
  lines?: string[]
  stats?: { label: string; value: string }[]
  ranks?: { rank: number; primary: string; secondary?: string }[]
  footnote?: string
}

export function buildStorySlides(data: WrappedResponse, mode: Mode): StorySlide[] {
  const { summary } = data
  const year = resolveWrappedYear(summary.year)
  const isSpotify = mode === 'spotify'
  const slides: StorySlide[] = [
    {
      id: 'cover',
      kind: 'cover',
      eyebrow: isSpotify
        ? 'Year in review · EDM · Spotify'
        : 'Year in review · EDM · YouTube',
      title: `${year} Music Wrapped`,
      accent: modeLabel(mode),
      footnote: 'Share your booth year',
    },
    {
      id: 'hours',
      kind: 'hours',
      eyebrow: 'Your year',
      title: 'Hours in the booth',
      accent: formatHours(summary.total_hours),
      lines: ['hours listened'],
      stats: isSpotify
        ? [
            { label: 'plays kept', value: String(summary.total_listens) },
            { label: 'tracks streamed', value: String(summary.tracks_played) },
          ]
        : [
            { label: 'sets played', value: String(summary.sets_played) },
            {
              label: mode === 'combined' ? 'tracks in rotation' : 'tracks from setlists',
              value: String(summary.tracks_played),
            },
          ],
    },
  ]

  const topSet = data.top_sets[0]
  if (topSet) {
    slides.push({
      id: 'top-set',
      kind: 'top_set',
      eyebrow: 'Stage lights',
      title: 'Your #1 set',
      accent: topSet.event_name || topSet.title,
      lines: [
        topSet.performing_djs.length ? topSet.performing_djs.join(' · ') : 'Unknown DJ',
        formatPlays(topSet.listen_count),
      ],
      footnote: topSet.event_name && topSet.event_name !== topSet.title ? topSet.title : undefined,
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

  const topArtist = data.top_artists[0]
  if (topArtist) {
    slides.push({
      id: 'top-artist',
      kind: 'top_artist',
      eyebrow: 'Catalog',
      title: 'Top artist',
      accent: topArtist.name,
      lines: [formatPlays(topArtist.play_count)],
    })
  }

  const topSong = data.top_songs[0]
  if (topSong) {
    const remixLabel = topSong.remix_artist ? formatRemixLabel(topSong.remix_artist) : ''
    const remix = remixLabel ? ` ${remixLabel}` : ''
    slides.push({
      id: 'top-song',
      kind: 'top_song',
      eyebrow: 'On repeat',
      title: 'Top song',
      accent: `${topSong.title}${remix}`,
      lines: [topSong.artist, badgeLabel(topSong.badge), formatPlays(topSong.play_count)],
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
        ? [{ label: 'plays', value: String(summary.total_listens) }]
        : [{ label: 'sets', value: String(summary.sets_played) }]),
      { label: 'artists', value: String(summary.unique_artists) },
      { label: 'songs', value: String(summary.unique_songs) },
    ],
    lines: [
      topDj ? `#1 DJ · ${topDj.name}` : undefined,
      topArtist ? `#1 artist · ${topArtist.name}` : undefined,
      topSong ? `#1 song · ${topSong.title}` : undefined,
    ].filter((line): line is string => Boolean(line)),
    footnote: modeLabel(mode),
  })

  return slides
}
