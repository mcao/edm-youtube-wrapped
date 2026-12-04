import { describe, expect, it } from 'vitest'
import { buildStorySlides } from './storySlides'
import type { WrappedResponse } from './types'

function makeWrappedData(overrides: Partial<WrappedResponse> = {}): WrappedResponse {
  return {
    summary: {
      mode: 'live_sets',
      year: 2025,
      total_hours: 18.4,
      total_listens: 14,
      sets_played: 6,
      tracks_played: 52,
      unique_artists: 23,
      unique_songs: 41,
    },
    top_sets: [
      {
        video_id: 'abc123',
        title: 'Charlotte de Witte @ Awakenings Full Set',
        event_name: 'Awakenings Summer 2025',
        channel_title: 'Awakenings',
        thumbnail_url: null,
        listen_count: 4,
        total_seconds: 5400,
        performing_djs: ['Charlotte de Witte', 'Enrico Sangiuliano'],
      },
    ],
    top_djs: [
      {
        name: 'Charlotte de Witte',
        set_count: 3,
        listen_count: 6,
        total_seconds: 10800,
      },
    ],
    top_artists: [
      {
        name: 'Fred again..',
        play_count: 9,
        total_seconds: 2700,
        sources: ['live_set'],
      },
    ],
    top_songs: [
      {
        artist: 'Dom Dolla',
        title: 'Rhyme Dust',
        remix_artist: 'John Summit',
        play_count: 5,
        total_seconds: 1500,
        badge: 'live_sets',
      },
    ],
    top_genres: [
      { genre: 'Melodic Techno', weight: 10, share: 0.3336 },
      { genre: 'Tech House', weight: 8, share: 0.25 },
      { genre: 'Drum & Bass', weight: 5, share: 0.1664 },
      { genre: 'Progressive House', weight: 4, share: 0.125 },
      { genre: 'Trance', weight: 2, share: 0.075 },
      { genre: 'UK Garage', weight: 1, share: 0.05 },
    ],
    ...overrides,
  }
}

describe('buildStorySlides', () => {
  it('builds the full 8-slide deck for live_sets with dynamic year and rounded top-5 genres', () => {
    const slides = buildStorySlides(makeWrappedData(), 'live_sets')

    expect(slides.map((slide) => slide.id)).toEqual([
      'cover',
      'hours',
      'top-set',
      'top-dj',
      'top-artist',
      'top-song',
      'genres',
      'recap',
    ])

    const [cover, hours, topSet, topDj, topArtist, topSong, genres, recap] = slides

    expect(cover).toMatchObject({
      kind: 'cover',
      eyebrow: 'Year in review · EDM · YouTube',
      title: '2025 Music Wrapped',
      accent: 'Live sets only',
    })

    expect(hours).toMatchObject({
      kind: 'hours',
      accent: '18',
      stats: [
        { label: 'unique sets', value: '6' },
        { label: 'set listens', value: '14' },
        { label: 'total songs heard', value: '52' },
        { label: 'unique songs', value: '41' },
      ],
    })

    expect(topSet).toMatchObject({
      kind: 'top_set',
      accent: 'Awakenings Summer 2025',
      lines: ['Charlotte de Witte · Enrico Sangiuliano', '4 plays'],
      footnote: 'Charlotte de Witte @ Awakenings Full Set',
    })

    expect(topDj).toMatchObject({
      kind: 'top_dj',
      accent: 'Charlotte de Witte',
      lines: ['3 sets', '6 plays'],
    })

    expect(topArtist).toMatchObject({
      kind: 'top_artist',
      accent: 'Fred again..',
      lines: ['9 plays'],
    })

    expect(topSong).toMatchObject({
      kind: 'top_song',
      accent: 'Rhyme Dust (John Summit Remix)',
      lines: ['Dom Dolla', 'Live sets', '5 plays'],
    })

    expect(genres.ranks).toEqual([
      { rank: 1, primary: 'Melodic Techno', secondary: '33.4%' },
      { rank: 2, primary: 'Tech House', secondary: '25%' },
      { rank: 3, primary: 'Drum & Bass', secondary: '16.6%' },
      { rank: 4, primary: 'Progressive House', secondary: '12.5%' },
      { rank: 5, primary: 'Trance', secondary: '7.5%' },
    ])

    expect(recap).toMatchObject({
      kind: 'recap',
      title: '2025 in one hit',
      stats: [
        { label: 'hours', value: '18' },
        { label: 'unique sets', value: '6' },
        { label: 'artists', value: '23' },
        { label: 'unique songs', value: '41' },
      ],
      lines: [
        '#1 DJ · Charlotte de Witte',
        '#1 artist · Fred again..',
        '#1 song · Rhyme Dust',
      ],
      footnote: 'Live sets only',
    })
  })

  it('uses combined mode labels and total-songs-heard wording', () => {
    const data = makeWrappedData({
      summary: {
        mode: 'combined',
        year: 2024,
        total_hours: 7.45,
        total_listens: 30,
        sets_played: 4,
        tracks_played: 68,
        unique_artists: 29,
        unique_songs: 55,
      },
      top_songs: [
        {
          artist: 'Bicep',
          title: 'Glue',
          remix_artist: null,
          play_count: 1,
          total_seconds: 260,
          badge: 'both',
        },
      ],
    })

    const slides = buildStorySlides(data, 'combined')
    const cover = slides.find((s) => s.id === 'cover')
    const hours = slides.find((s) => s.id === 'hours')
    const topSong = slides.find((s) => s.id === 'top-song')
    const recap = slides.find((s) => s.id === 'recap')

    expect(cover).toMatchObject({
      eyebrow: 'Year in review · EDM · YouTube',
      title: '2024 Music Wrapped',
      accent: 'Live sets + YT Music',
    })
    expect(hours).toMatchObject({
      accent: '7.5',
      stats: [
        { label: 'unique sets', value: '4' },
        { label: 'total listens', value: '30' },
        { label: 'total songs heard', value: '68' },
        { label: 'unique songs', value: '55' },
      ],
    })
    expect(topSong).toMatchObject({
      accent: 'Glue',
      lines: ['Bicep', 'Both', '1 play'],
    })
    expect(recap?.footnote).toBe('Live sets + YT Music')
    expect(recap?.title).toBe('2024 in one hit')
  })

  it('builds a 6-slide Spotify deck omitting top_set and top_dj when empty', () => {
    const data = makeWrappedData({
      summary: {
        mode: 'spotify',
        year: 2025,
        total_hours: 42.2,
        total_listens: 310,
        sets_played: 0,
        tracks_played: 310,
        unique_artists: 48,
        unique_songs: 112,
      },
      top_sets: [],
      top_djs: [],
      top_songs: [
        {
          artist: 'Anyma',
          title: 'Consciousness',
          remix_artist: 'Eric Prydz Remix',
          play_count: 14,
          total_seconds: 4200,
          badge: 'spotify',
        },
      ],
    })

    const slides = buildStorySlides(data, 'spotify')

    expect(slides.map((slide) => slide.id)).toEqual([
      'cover',
      'hours',
      'top-artist',
      'top-song',
      'genres',
      'recap',
    ])

    const cover = slides[0]
    const hours = slides[1]
    const topSong = slides[3]
    const recap = slides[5]

    expect(cover).toMatchObject({
      eyebrow: 'Year in review · EDM · Spotify',
      title: '2025 Music Wrapped',
      accent: 'Spotify',
    })
    expect(hours).toMatchObject({
      accent: '42',
      stats: [
        { label: 'plays kept', value: '310' },
        { label: 'total songs streamed', value: '310' },
      ],
    })
    expect(topSong).toMatchObject({
      accent: 'Consciousness (Eric Prydz Remix)',
      lines: ['Anyma', 'Spotify', '14 plays'],
    })
    expect(recap).toMatchObject({
      stats: [
        { label: 'hours', value: '42' },
        { label: 'plays', value: '310' },
        { label: 'artists', value: '48' },
        { label: 'unique songs', value: '112' },
      ],
      lines: ['#1 artist · Fred again..', '#1 song · Consciousness'],
      footnote: 'Spotify',
    })
  })

  it('formats remix labels without duplicating Remix/Edit/Bootleg suffixes', () => {
    const cases: { remixArtist: string | null; expectedAccent: string }[] = [
      { remixArtist: 'John Summit Remix', expectedAccent: 'Rhyme Dust (John Summit Remix)' },
      { remixArtist: 'Chris Avantgarde Edit', expectedAccent: 'Rhyme Dust (Chris Avantgarde Edit)' },
      { remixArtist: 'Charlotte Bootleg', expectedAccent: 'Rhyme Dust (Charlotte Bootleg)' },
      { remixArtist: 'Eric Prydz', expectedAccent: 'Rhyme Dust (Eric Prydz Remix)' },
      { remixArtist: '   ', expectedAccent: 'Rhyme Dust' },
      { remixArtist: null, expectedAccent: 'Rhyme Dust' },
    ]

    for (const { remixArtist, expectedAccent } of cases) {
      const data = makeWrappedData({
        top_songs: [
          {
            artist: 'Dom Dolla',
            title: 'Rhyme Dust',
            remix_artist: remixArtist,
            play_count: 3,
            total_seconds: 900,
            badge: 'yt_music',
          },
        ],
      })
      const topSongSlide = buildStorySlides(data, 'combined').find((s) => s.id === 'top-song')
      expect(topSongSlide?.accent).toBe(expectedAccent)
      expect(topSongSlide?.accent).not.toMatch(/Remix Remix/i)
    }
  })

  it('handles empty collections, singular counts, and missing year gracefully', () => {
    const emptyData: WrappedResponse = {
      summary: {
        mode: 'live_sets',
        total_hours: 0,
        total_listens: 0,
        sets_played: 0,
        tracks_played: 0,
        unique_artists: 0,
        unique_songs: 0,
      },
      top_sets: [],
      top_djs: [],
      top_artists: [],
      top_songs: [],
      top_genres: [],
    }

    const emptySlides = buildStorySlides(emptyData, 'live_sets')
    expect(emptySlides.map((s) => s.id)).toEqual(['cover', 'hours', 'recap'])
    expect(emptySlides[0].title).toBe('2026 Music Wrapped')
    expect(emptySlides[1].accent).toBe('0.0')
    expect(emptySlides[2].title).toBe('2026 in one hit')
    expect(emptySlides[2].lines).toEqual([])

    const fallbackSetData = makeWrappedData({
      top_sets: [
        {
          video_id: 'solo1',
          title: 'Boiler Room Warehouse Session',
          event_name: null,
          channel_title: 'Boiler Room',
          thumbnail_url: null,
          listen_count: 1,
          total_seconds: 3600,
          performing_djs: [],
        },
      ],
      top_djs: [
        {
          name: 'Peggy Gou',
          set_count: 1,
          listen_count: 1,
          total_seconds: 3600,
        },
      ],
    })

    const fallbackSlides = buildStorySlides(fallbackSetData, 'live_sets')
    const topSetSlide = fallbackSlides.find((s) => s.id === 'top-set')
    const topDjSlide = fallbackSlides.find((s) => s.id === 'top-dj')

    expect(topSetSlide).toMatchObject({
      accent: 'Boiler Room Warehouse Session',
      lines: ['Unknown DJ', '1 play'],
      footnote: undefined,
    })
    expect(topDjSlide).toMatchObject({
      accent: 'Peggy Gou',
      lines: ['1 set', '1 play'],
    })
  })

  it('adds rhythm and top-festival slides plus recap highlights when top_festivals and listening_rhythm are populated', () => {
    const data = makeWrappedData({
      top_festivals: [
        {
          name: 'Tomorrowland',
          set_count: 3,
          listen_count: 7,
          total_seconds: 10800,
          djs: ['Charlotte de Witte', 'Amelie Lens'],
        },
      ],
      listening_rhythm: {
        peak_month: '2025-07',
        peak_month_hours: 48.2,
        peak_hour: 21,
        peak_period: 'Night Owl',
        peak_weekday: 'Saturday',
        active_days: 142,
      },
    })

    const slides = buildStorySlides(data, 'live_sets')

    expect(slides.map((s) => s.id)).toEqual([
      'cover',
      'hours',
      'rhythm',
      'top-set',
      'top-dj',
      'top-festival',
      'top-artist',
      'top-song',
      'genres',
      'recap',
    ])

    const rhythmSlide = slides.find((s) => s.id === 'rhythm')
    const festivalSlide = slides.find((s) => s.id === 'top-festival')
    const recapSlide = slides.find((s) => s.id === 'recap')

    expect(rhythmSlide).toMatchObject({
      kind: 'rhythm',
      eyebrow: 'Cadence',
      title: 'Listening rhythm',
      accent: 'July',
      lines: ['Peak month · 48.2h', 'Night Owl · 9 PM UTC'],
      stats: [
        { label: 'active days', value: '142' },
        { label: 'peak day', value: 'Saturday' },
      ],
    })

    expect(festivalSlide).toMatchObject({
      kind: 'top_festival',
      eyebrow: 'Circuit',
      title: 'Top festival',
      accent: 'Tomorrowland',
      lines: ['3 sets', '7 listens · 3h', 'Charlotte de Witte · Amelie Lens'],
    })

    expect(recapSlide?.lines).toEqual([
      '#1 DJ · Charlotte de Witte',
      '#1 festival · Tomorrowland',
      '#1 artist · Fred again..',
      '#1 song · Rhyme Dust',
      'Peak month · July (48.2h)',
    ])
  })

  it('includes rhythm slide and peak-month recap in spotify mode while omitting top-festival', () => {
    const data = makeWrappedData({
      summary: {
        mode: 'spotify',
        year: 2025,
        total_hours: 42.2,
        total_listens: 310,
        sets_played: 0,
        tracks_played: 310,
        unique_artists: 48,
        unique_songs: 112,
      },
      top_sets: [],
      top_djs: [],
      top_festivals: [
        {
          name: 'Should Not Appear',
          set_count: 1,
          listen_count: 2,
          total_seconds: 3600,
          djs: ['Anyma'],
        },
      ],
      listening_rhythm: {
        peak_month: 'October',
        peak_month_hours: 19.5,
        peak_hour: 18,
        peak_period: 'Evening',
        peak_weekday: 'Friday',
        active_days: 95,
      },
    })

    const slides = buildStorySlides(data, 'spotify')

    expect(slides.map((s) => s.id)).toEqual([
      'cover',
      'hours',
      'rhythm',
      'top-artist',
      'top-song',
      'genres',
      'recap',
    ])
    expect(slides.find((s) => s.id === 'top-festival')).toBeUndefined()
    expect(slides.find((s) => s.id === 'recap')?.lines).toEqual([
      '#1 artist · Fred again..',
      '#1 song · Rhyme Dust',
      'Peak month · October (19.5h)',
    ])
  })

  it('builds the full cross-platform deck for all mode with unified eyebrow, sources, and footer labels', () => {
    const data = makeWrappedData({
      summary: {
        mode: 'all',
        year: 2026,
        total_hours: 84.6,
        total_listens: 520,
        sets_played: 10,
        tracks_played: 430,
        unique_artists: 64,
        unique_songs: 175,
      },
      top_artists: [
        {
          name: 'Fred again..',
          play_count: 32,
          total_seconds: 9600,
          sources: ['live_set', 'yt_music', 'spotify'],
        },
      ],
      top_songs: [
        {
          artist: 'Dom Dolla',
          title: 'Rhyme Dust',
          remix_artist: null,
          play_count: 19,
          total_seconds: 4200,
          badge: 'all',
          sources: ['live_set', 'spotify'],
        },
      ],
      top_festivals: [
        {
          name: 'Tomorrowland',
          set_count: 3,
          listen_count: 7,
          total_seconds: 10800,
          djs: ['Charlotte de Witte'],
        },
      ],
    })

    const slides = buildStorySlides(data, 'all')

    expect(slides.map((s) => s.id)).toEqual([
      'cover',
      'hours',
      'top-set',
      'top-dj',
      'top-festival',
      'top-artist',
      'top-song',
      'genres',
      'recap',
    ])

    expect(slides.find((s) => s.id === 'cover')).toMatchObject({
      eyebrow: 'Year in review · EDM · YouTube + Spotify',
      title: '2026 Music Wrapped',
      accent: 'All Music',
    })
    expect(slides.find((s) => s.id === 'hours')).toMatchObject({
      eyebrow: 'All platforms',
      accent: '85',
      stats: [
        { label: 'unique sets', value: '10' },
        { label: 'total listens', value: '520' },
        { label: 'total songs heard', value: '430' },
        { label: 'unique songs', value: '175' },
      ],
    })
    expect(slides.find((s) => s.id === 'top-artist')).toMatchObject({
      accent: 'Fred again..',
      lines: ['Live Sets · Songs · Spotify', '32 plays'],
    })
    expect(slides.find((s) => s.id === 'top-song')).toMatchObject({
      accent: 'Rhyme Dust',
      lines: ['Dom Dolla', 'Live Sets · Spotify', '19 plays'],
    })
    expect(slides.find((s) => s.id === 'recap')).toMatchObject({
      title: '2026 in one hit',
      footnote: 'All Music',
    })
  })

  it('formats large summary counts with thousands separators on Hours and Recap slides', () => {
    const data = makeWrappedData({
      summary: {
        mode: 'live_sets',
        year: 2026,
        total_hours: 498,
        total_listens: 423,
        sets_played: 86,
        tracks_played: 13022,
        unique_artists: 1210,
        unique_songs: 1692,
      },
    })

    const slides = buildStorySlides(data, 'live_sets')
    expect(slides.find((s) => s.id === 'hours')?.stats).toEqual([
      { label: 'unique sets', value: '86' },
      { label: 'set listens', value: '423' },
      { label: 'total songs heard', value: '13,022' },
      { label: 'unique songs', value: '1,692' },
    ])
    expect(slides.find((s) => s.id === 'recap')?.stats).toEqual([
      { label: 'hours', value: '498' },
      { label: 'unique sets', value: '86' },
      { label: 'artists', value: '1,210' },
      { label: 'unique songs', value: '1,692' },
    ])
  })
})
