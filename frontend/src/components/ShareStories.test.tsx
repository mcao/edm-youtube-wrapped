import { render, screen, waitFor, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { MotionGlobalConfig } from 'framer-motion'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { downloadElementPng } from '../lib/exportImage'
import type { WrappedResponse } from '../lib/types'
import { ShareStories } from './ShareStories'

vi.mock('../lib/exportImage', async (importOriginal) => {
  const actual = await importOriginal<typeof import('../lib/exportImage')>()
  return {
    ...actual,
    downloadElementPng: vi.fn(),
  }
})

function makeWrappedFixture(overrides: Partial<WrappedResponse> = {}): WrappedResponse {
  return {
    summary: {
      mode: 'live_sets',
      year: 2025,
      total_hours: 15.2,
      total_listens: 11,
      sets_played: 4,
      tracks_played: 38,
      unique_artists: 16,
      unique_songs: 29,
    },
    top_sets: [
      {
        video_id: 'set123',
        title: 'Anyma @ Afterlife Full Set',
        event_name: 'Afterlife Tulum',
        channel_title: 'Afterlife',
        thumbnail_url: null,
        listen_count: 3,
        total_seconds: 5400,
        performing_djs: ['Anyma'],
      },
    ],
    top_djs: [
      {
        name: 'Anyma',
        set_count: 2,
        listen_count: 5,
        total_seconds: 7200,
      },
    ],
    top_artists: [
      {
        name: 'Anyma',
        play_count: 7,
        total_seconds: 2100,
        sources: ['live_set'],
      },
    ],
    top_songs: [
      {
        artist: 'Anyma',
        title: 'Consciousness',
        remix_artist: 'Eric Prydz Remix',
        play_count: 4,
        total_seconds: 1200,
        badge: 'live_sets',
      },
    ],
    top_genres: [{ genre: 'Melodic Techno', weight: 10, share: 0.65 }],
    ...overrides,
  }
}

function getStage(): HTMLElement {
  const stage = document.querySelector<HTMLElement>('.share-stories-stage')
  if (!stage) {
    throw new Error('Expected .share-stories-stage element to be rendered')
  }
  return stage
}

beforeEach(() => {
  MotionGlobalConfig.skipAnimations = true
  vi.mocked(downloadElementPng).mockReset()
  vi.mocked(downloadElementPng).mockResolvedValue(undefined)
})

afterEach(() => {
  MotionGlobalConfig.skipAnimations = false
  vi.restoreAllMocks()
})

describe('ShareStories', () => {
  it('renders nothing when closed and opens dialog with accessible attributes when open', () => {
    const onClose = vi.fn()
    const data = makeWrappedFixture()

    const { rerender } = render(
      <ShareStories open={false} onClose={onClose} data={data} mode="live_sets" />,
    )

    expect(screen.queryByRole('dialog')).not.toBeInTheDocument()

    rerender(<ShareStories open onClose={onClose} data={data} mode="live_sets" />)

    const dialog = screen.getByRole('dialog', { name: 'Story slides' })
    expect(dialog).toBeInTheDocument()
    expect(dialog).toHaveAttribute('aria-modal', 'true')
  })

  it('closes on Close button click, backdrop click, and Escape key', async () => {
    const user = userEvent.setup()
    const onClose = vi.fn()

    render(<ShareStories open onClose={onClose} data={makeWrappedFixture()} mode="live_sets" />)

    await user.click(screen.getByRole('button', { name: 'Close' }))
    expect(onClose).toHaveBeenCalledTimes(1)

    await user.click(screen.getByRole('button', { name: 'Close share stories' }))
    expect(onClose).toHaveBeenCalledTimes(2)

    await user.keyboard('{Escape}')
    expect(onClose).toHaveBeenCalledTimes(3)
  })

  it('switches slides via dot buttons, Next/Prev buttons, and keyboard arrows, showing dynamic year in footer', async () => {
    const user = userEvent.setup()

    render(<ShareStories open onClose={vi.fn()} data={makeWrappedFixture()} mode="live_sets" />)

    // Starts on slide 1 (cover)
    expect(screen.getByRole('button', { name: 'Go to slide 1' })).toHaveAttribute(
      'aria-current',
      'true',
    )
    expect(screen.getByRole('button', { name: 'Prev' })).toBeDisabled()
    expect(within(getStage()).getByText('2025 Music Wrapped')).toBeInTheDocument()

    // Advance with Next button to slide 2 (hours), which uses default dynamic-year footer
    await user.click(screen.getByRole('button', { name: 'Next' }))
    expect(screen.getByRole('button', { name: 'Go to slide 2' })).toHaveAttribute(
      'aria-current',
      'true',
    )
    await waitFor(() => {
      const stage = getStage()
      expect(within(stage).getByText('Hours in the booth')).toBeInTheDocument()
      expect(within(stage).getByText('EDM · YouTube · 2025')).toBeInTheDocument()
      expect(within(stage).queryByText('EDM · YouTube · 2026')).not.toBeInTheDocument()
    })

    // Jump directly to slide 6 (top-song) via slide indicator dot
    await user.click(screen.getByRole('button', { name: 'Go to slide 6' }))
    expect(screen.getByRole('button', { name: 'Go to slide 6' })).toHaveAttribute(
      'aria-current',
      'true',
    )
    await waitFor(() => {
      const stage = getStage()
      expect(within(stage).getByText('Top song')).toBeInTheDocument()
      expect(within(stage).getByText('Consciousness (Eric Prydz Remix)')).toBeInTheDocument()
      expect(within(stage).getByText('EDM · YouTube · 2025')).toBeInTheDocument()
    })

    // Navigate with ArrowLeft back to slide 5 (top-artist)
    await user.keyboard('{ArrowLeft}')
    expect(screen.getByRole('button', { name: 'Go to slide 5' })).toHaveAttribute(
      'aria-current',
      'true',
    )
    await waitFor(() => {
      expect(within(getStage()).getByText('Top artist')).toBeInTheDocument()
    })

    // Navigate with Prev button back to slide 4 (top-dj)
    await user.click(screen.getByRole('button', { name: 'Prev' }))
    expect(screen.getByRole('button', { name: 'Go to slide 4' })).toHaveAttribute(
      'aria-current',
      'true',
    )
  })

  it('triggers PNG export for the active slide with the dynamic-year filename and reports success', async () => {
    const user = userEvent.setup()

    render(<ShareStories open onClose={vi.fn()} data={makeWrappedFixture()} mode="live_sets" />)

    // Navigate to slide 2 (hours) before exporting
    await user.click(screen.getByRole('button', { name: 'Go to slide 2' }))
    await user.click(screen.getByRole('button', { name: 'Download PNG' }))

    await waitFor(() => {
      expect(downloadElementPng).toHaveBeenCalledTimes(1)
    })

    const [exportedNode, exportedFilename] = vi.mocked(downloadElementPng).mock.calls[0]
    expect(exportedNode).toBeInstanceOf(HTMLElement)
    expect(exportedFilename).toBe('wrapped-2025-02-hours.png')
    expect(await screen.findByText('PNG saved')).toBeInTheDocument()
    expect(screen.getByRole('button', { name: 'Download PNG' })).toBeEnabled()
  })

  it('displays a clean error status and re-enables actions when PNG export fails', async () => {
    const user = userEvent.setup()
    vi.mocked(downloadElementPng).mockRejectedValueOnce(new Error('Canvas tainted by CORS'))

    render(<ShareStories open onClose={vi.fn()} data={makeWrappedFixture()} mode="live_sets" />)

    await user.click(screen.getByRole('button', { name: 'Download PNG' }))

    expect(await screen.findByText('Canvas tainted by CORS')).toBeInTheDocument()
    expect(screen.getByRole('button', { name: 'Download PNG' })).toBeEnabled()
    expect(screen.getByRole('button', { name: 'Download all' })).toBeEnabled()

    // Non-Error rejection falls back to generic message
    vi.mocked(downloadElementPng).mockRejectedValueOnce('unknown failure')
    await user.click(screen.getByRole('button', { name: 'Download PNG' }))
    expect(await screen.findByText('Export failed')).toBeInTheDocument()
  })

  it('exports all slides sequentially via Download all', async () => {
    const user = userEvent.setup()
    const minimalData = makeWrappedFixture({
      top_sets: [],
      top_djs: [],
      top_artists: [],
      top_songs: [],
      top_genres: [],
    })

    render(<ShareStories open onClose={vi.fn()} data={minimalData} mode="live_sets" />)

    await user.click(screen.getByRole('button', { name: 'Download all' }))

    expect(await screen.findByText('Saved 3 PNGs')).toBeInTheDocument()
    expect(downloadElementPng).toHaveBeenCalledTimes(3)
    expect(vi.mocked(downloadElementPng).mock.calls.map(([, name]) => name)).toEqual([
      'wrapped-2025-01-cover.png',
      'wrapped-2025-02-hours.png',
      'wrapped-2025-03-recap.png',
    ])
  })

  it('renders unified YouTube + Spotify story footer in all mode', async () => {
    const user = userEvent.setup()
    const data = makeWrappedFixture({
      summary: {
        mode: 'all',
        year: 2025,
        total_hours: 40.5,
        total_listens: 240,
        sets_played: 6,
        tracks_played: 210,
        unique_artists: 42,
        unique_songs: 98,
      },
    })

    render(<ShareStories open onClose={vi.fn()} data={data} mode="all" />)

    expect(within(getStage()).getByText('Year in review · EDM · YouTube + Spotify')).toBeInTheDocument()
    expect(within(getStage()).getByText('All Music')).toBeInTheDocument()

    await user.click(screen.getByRole('button', { name: 'Next' }))
    await waitFor(() => {
      expect(within(getStage()).getByText('EDM · YouTube + Spotify · 2025')).toBeInTheDocument()
    })
  })
})
