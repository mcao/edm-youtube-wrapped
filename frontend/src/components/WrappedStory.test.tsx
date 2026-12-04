import { render, screen } from '@testing-library/react'
import { describe, expect, it } from 'vitest'
import type { WrappedResponse } from '../lib/types'
import { WrappedStory } from './WrappedStory'

function makeEmptyWrapped(overrides: Partial<WrappedResponse> = {}): WrappedResponse {
  return {
    summary: {
      mode: 'live_sets',
      year: 2026,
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
    ...overrides,
  }
}

describe('WrappedStory', () => {
  it('renders empty state messages for top_sets, top_djs, top_artists, and top_songs', () => {
    render(<WrappedStory data={makeEmptyWrapped()} mode="live_sets" />)

    expect(screen.getByText('No live sets recorded for this mode yet.')).toBeInTheDocument()
    expect(
      screen.getByText('No performing DJs identified from your sets yet.'),
    ).toBeInTheDocument()
    expect(screen.getByText('No artists found for this listening mode yet.')).toBeInTheDocument()
    expect(
      screen.getByText('No individual songs found for this listening mode yet.'),
    ).toBeInTheDocument()
  })

  it('renders dynamic year from summary rather than hardcoded 2026', () => {
    const data = makeEmptyWrapped({
      summary: {
        mode: 'live_sets',
        year: 2025,
        total_hours: 18.4,
        total_listens: 12,
        sets_played: 5,
        tracks_played: 42,
        unique_artists: 21,
        unique_songs: 33,
      },
    })

    render(<WrappedStory data={data} mode="live_sets" />)

    expect(
      screen.getByText('Live sets only — the long-form nights that defined 2025.'),
    ).toBeInTheDocument()
    expect(screen.queryByText(/defined 2026/)).not.toBeInTheDocument()
  })

  it('formats remix labels without duplicating Remix/Edit/Bootleg suffixes and adds Remix to plain artist names', () => {
    const data = makeEmptyWrapped({
      top_songs: [
        {
          artist: 'Fred again..',
          title: 'Delilah',
          remix_artist: 'Eric Prydz',
          play_count: 5,
          total_seconds: 1200,
          badge: 'live_sets',
        },
        {
          artist: 'Dom Dolla',
          title: 'Rhyme Dust',
          remix_artist: 'John Summit Remix',
          play_count: 4,
          total_seconds: 900,
          badge: 'both',
        },
        {
          artist: 'Anyma',
          title: 'Consciousness',
          remix_artist: 'Chris Avantgarde Edit',
          play_count: 3,
          total_seconds: 700,
          badge: 'yt_music',
        },
        {
          artist: 'Bicep',
          title: 'Glue',
          remix_artist: 'Charlotte Bootleg',
          play_count: 2,
          total_seconds: 500,
          badge: 'live_sets',
        },
      ],
    })

    render(<WrappedStory data={data} mode="combined" />)

    expect(screen.getByText('(Eric Prydz Remix)')).toBeInTheDocument()
    expect(screen.getByText('(John Summit Remix)')).toBeInTheDocument()
    expect(screen.getByText('(Chris Avantgarde Edit)')).toBeInTheDocument()
    expect(screen.getByText('(Charlotte Bootleg)')).toBeInTheDocument()

    const bodyText = document.body.textContent ?? ''
    expect(bodyText).not.toMatch(/Remix Remix/i)
    expect(bodyText).not.toMatch(/Edit Remix/i)
    expect(bodyText).not.toMatch(/Bootleg Remix/i)
  })

  it('renders YouTube set links, durations, and summary unique_artists/unique_songs counts', () => {
    const data = makeEmptyWrapped({
      summary: {
        mode: 'live_sets',
        year: 2026,
        total_hours: 12.6,
        total_listens: 9,
        sets_played: 4,
        tracks_played: 58,
        unique_artists: 19,
        unique_songs: 44,
      },
      top_sets: [
        {
          video_id: 'AbCdEf12345',
          title: 'Charlotte de Witte @ Awakenings Full Set',
          event_name: 'Awakenings 2026',
          channel_title: 'Awakenings',
          thumbnail_url: null,
          listen_count: 3,
          total_seconds: 5400, // 1h 30m
          performing_djs: ['Charlotte de Witte'],
        },
      ],
      top_djs: [
        {
          name: 'Charlotte de Witte',
          set_count: 2,
          listen_count: 5,
          total_seconds: 2700, // 45m
        },
      ],
      top_artists: [
        {
          name: 'Charlotte de Witte',
          play_count: 8,
          total_seconds: 2400,
          sources: ['live_set'],
        },
      ],
    })

    render(<WrappedStory data={data} mode="live_sets" />)

    // Summary stats
    expect(screen.getByText('13')).toBeInTheDocument() // 12.6 >= 10 -> "13"
    expect(screen.getByText('unique sets')).toBeInTheDocument()
    expect(screen.getByText('9 listens total')).toBeInTheDocument()
    expect(screen.getByText('total songs heard')).toBeInTheDocument()
    expect(screen.getByText('incl. repeat listens')).toBeInTheDocument()
    expect(screen.getByText('19')).toBeInTheDocument()
    expect(screen.getByText('unique artists')).toBeInTheDocument()
    expect(screen.getByText('incl. collabs & vocalists')).toBeInTheDocument()
    expect(screen.getByText('44')).toBeInTheDocument()
    expect(screen.getByText('unique songs')).toBeInTheDocument()

    // External YouTube link attributes
    const ytLink = screen.getByRole('link', {
      name: /Watch Awakenings 2026 on YouTube/i,
    })
    expect(ytLink).toHaveAttribute('href', 'https://www.youtube.com/watch?v=AbCdEf12345')
    expect(ytLink).toHaveAttribute('target', '_blank')
    expect(ytLink).toHaveAttribute('rel', 'noopener noreferrer')

    // Durations for sets and DJs
    expect(screen.getByText('1h 30m')).toBeInTheDocument()
    expect(screen.getByText('45m')).toBeInTheDocument()
  })

  it('omits live-set sections in spotify mode and displays Spotify summary labels', () => {
    const data = makeEmptyWrapped({
      summary: {
        mode: 'spotify',
        year: 2026,
        total_hours: 8.5,
        total_listens: 120,
        sets_played: 0,
        tracks_played: 120,
        unique_artists: 35,
        unique_songs: 77,
      },
    })

    render(<WrappedStory data={data} mode="spotify" />)

    expect(screen.queryByText('Top 5 sets')).not.toBeInTheDocument()
    expect(screen.queryByText('Top 5 performing DJs')).not.toBeInTheDocument()
    expect(screen.queryByText('Top festivals & venues')).not.toBeInTheDocument()
    expect(screen.getByText('total songs streamed')).toBeInTheDocument()
    expect(screen.getByText('plays kept (≥45s)')).toBeInTheDocument()
    expect(screen.getByText('8.5')).toBeInTheDocument()
  })

  it('renders Top festivals & venues with set counts, durations, listens, and DJs in live_sets and combined modes', () => {
    const data = makeEmptyWrapped({
      top_festivals: [
        {
          name: 'Tomorrowland',
          set_count: 3,
          listen_count: 9,
          total_seconds: 10800, // 3h
          djs: ['Charlotte de Witte', 'Amelie Lens'],
        },
        {
          name: 'Boiler Room',
          set_count: 1,
          listen_count: 1,
          total_seconds: 2700, // 45m
          djs: ['Fred again..'],
        },
      ],
    })

    const { rerender } = render(<WrappedStory data={data} mode="live_sets" />)

    expect(screen.getByText('Top festivals & venues')).toBeInTheDocument()
    expect(screen.getByText('Tomorrowland')).toBeInTheDocument()
    expect(screen.getByText('3 sets')).toBeInTheDocument()
    expect(screen.getByText('9 listens')).toBeInTheDocument()
    expect(screen.getByText('3h')).toBeInTheDocument()
    expect(screen.getByText('Charlotte de Witte')).toBeInTheDocument()
    expect(screen.getByText('Amelie Lens')).toBeInTheDocument()

    expect(screen.getByText('Boiler Room')).toBeInTheDocument()
    expect(screen.getByText('1 set')).toBeInTheDocument()
    expect(screen.getByText('1 listen')).toBeInTheDocument()
    expect(screen.getByText('45m')).toBeInTheDocument()
    expect(screen.getByText('Fred again..')).toBeInTheDocument()

    // Also shown in combined mode
    rerender(<WrappedStory data={data} mode="combined" />)
    expect(screen.getByText('Top festivals & venues')).toBeInTheDocument()
    expect(screen.getByText('Tomorrowland')).toBeInTheDocument()

    // Hidden in spotify mode even if top_festivals is present
    rerender(<WrappedStory data={data} mode="spotify" />)
    expect(screen.queryByText('Top festivals & venues')).not.toBeInTheDocument()
    expect(screen.queryByText('Tomorrowland')).not.toBeInTheDocument()
  })

  it('renders concise empty state when top_festivals is explicitly empty in live_sets mode', () => {
    render(<WrappedStory data={makeEmptyWrapped({ top_festivals: [] })} mode="live_sets" />)

    expect(screen.getByText('Top festivals & venues')).toBeInTheDocument()
    expect(
      screen.getByText('No festivals or venues detected from your live sets yet.'),
    ).toBeInTheDocument()
  })

  it('renders Monthly listening rhythm timeline across live_sets, combined, and spotify modes', () => {
    const data = makeEmptyWrapped({
      summary: {
        mode: 'spotify',
        year: 2025,
        total_hours: 32.4,
        total_listens: 180,
        sets_played: 0,
        tracks_played: 180,
        unique_artists: 42,
        unique_songs: 98,
      },
      monthly_listening: [
        { month: '2025-01', label: 'Jan', hours: 4.5, listen_count: 25 },
        { month: '2025-07', label: 'Jul', hours: 18.2, listen_count: 95 },
      ],
      listening_rhythm: {
        peak_month: 'July',
        peak_month_hours: 18.2,
        peak_hour: 22,
        peak_period: 'Night Owl',
        peak_weekday: 'Friday',
        active_days: 88,
      },
    })

    const { rerender } = render(<WrappedStory data={data} mode="live_sets" />)
    expect(screen.getByText('Monthly listening rhythm')).toBeInTheDocument()
    expect(screen.getByText('July · 18.2h')).toBeInTheDocument()
    expect(screen.getByText('88 days')).toBeInTheDocument()
    expect(screen.getByText('Night Owl')).toBeInTheDocument()
    expect(screen.getByText('10 PM UTC')).toBeInTheDocument()

    rerender(<WrappedStory data={data} mode="combined" />)
    expect(screen.getByText('Monthly listening rhythm')).toBeInTheDocument()
    expect(
      screen.getByText('How your 2025 live sets and tracks unfolded month by month.'),
    ).toBeInTheDocument()

    rerender(<WrappedStory data={data} mode="spotify" />)
    expect(screen.getByText('Monthly listening rhythm')).toBeInTheDocument()
    expect(
      screen.getByText('How your 2025 Spotify streams rose and peaked month by month.'),
    ).toBeInTheDocument()
    expect(screen.getByText('July · 18.2h')).toBeInTheDocument()
  })

  it('renders unified All Music mode with all sections and cross-platform source badges on Top Artists and Top Songs', () => {
    const data = makeEmptyWrapped({
      summary: {
        mode: 'all',
        year: 2026,
        total_hours: 64.2,
        total_listens: 410,
        sets_played: 12,
        tracks_played: 380,
        unique_artists: 75,
        unique_songs: 190,
      },
      monthly_listening: [
        { month: '2026-07', label: 'Jul', hours: 21.5, listen_count: 130 },
      ],
      listening_rhythm: {
        peak_month: 'July',
        peak_month_hours: 21.5,
        peak_hour: 23,
        peak_period: 'Night Owl',
        peak_weekday: 'Saturday',
        active_days: 152,
      },
      top_sets: [
        {
          video_id: 'allSet1',
          title: 'Fred again.. @ Boiler Room',
          event_name: 'Boiler Room London',
          channel_title: 'Boiler Room',
          thumbnail_url: null,
          listen_count: 5,
          total_seconds: 5400,
          performing_djs: ['Fred again..'],
        },
      ],
      top_djs: [
        {
          name: 'Fred again..',
          set_count: 2,
          listen_count: 7,
          total_seconds: 9000,
        },
      ],
      top_festivals: [
        {
          name: 'Boiler Room',
          set_count: 2,
          listen_count: 7,
          total_seconds: 9000,
          djs: ['Fred again..'],
        },
      ],
      top_artists: [
        {
          name: 'Fred again..',
          play_count: 44,
          total_seconds: 12000,
          sources: ['live_set', 'yt_music', 'spotify'],
        },
        {
          name: 'Peggy Gou',
          play_count: 16,
          total_seconds: 4800,
          sources: ['spotify'],
        },
      ],
      top_songs: [
        {
          artist: 'Fred again..',
          title: 'Delilah (pull me out of this)',
          remix_artist: null,
          play_count: 21,
          total_seconds: 4500,
          badge: 'all',
          sources: ['live_set', 'spotify'],
        },
        {
          artist: 'Dom Dolla',
          title: 'Saving Up',
          remix_artist: null,
          play_count: 14,
          total_seconds: 3200,
          badge: 'both',
          sources: ['yt_music', 'spotify'],
        },
      ],
      top_genres: [{ genre: 'UK Garage', weight: 12, share: 0.6 }],
    })

    render(<WrappedStory data={data} mode="all" />)

    expect(screen.getByText('All platforms')).toBeInTheDocument()
    expect(
      screen.getByText('YouTube Live Sets + Songs + Spotify — your complete 2026 listening picture.'),
    ).toBeInTheDocument()
    expect(screen.getByText('total songs heard')).toBeInTheDocument()
    expect(
      screen.getByText('How your 2026 YouTube and Spotify listening rose and peaked month by month.'),
    ).toBeInTheDocument()
    expect(
      screen.getByText('Unified across YouTube live sets, songs, and Spotify streams.'),
    ).toBeInTheDocument()
    expect(
      screen.getByText('Matched across YouTube live sets, songs, and Spotify plays.'),
    ).toBeInTheDocument()

    // Full sections are visible in unified all mode
    expect(screen.getByText('Top 5 sets')).toBeInTheDocument()
    expect(screen.getByText('Top 5 performing DJs')).toBeInTheDocument()
    expect(screen.getByText('Top festivals & venues')).toBeInTheDocument()
    expect(screen.getByText('Monthly listening rhythm')).toBeInTheDocument()
    expect(screen.getByText('Top genres')).toBeInTheDocument()

    // Multi-platform badges + Cross-platform indicator on artists and songs
    expect(screen.getAllByText('Live Sets').length).toBeGreaterThanOrEqual(2)
    expect(screen.getAllByText('Songs').length).toBeGreaterThanOrEqual(2)
    expect(screen.getAllByText('Spotify').length).toBeGreaterThanOrEqual(4)
    // 1 cross-platform artist (Fred again..) + 2 cross-platform songs
    expect(screen.getAllByText('Cross-platform')).toHaveLength(3)
  })
})
