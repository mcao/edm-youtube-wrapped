import { fireEvent, render, screen, waitFor } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { MotionGlobalConfig } from 'framer-motion'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import {
  ApiError,
  fetchMissingTracklists,
  fetchStatus,
  submitSetTracklist,
  uploadImport,
} from '../lib/api'
import type {
  DataStatusResponse,
  ImportResponse,
  MissingTracklistSet,
  PasteTracklistResponse,
} from '../lib/types'
import { ImportDrawer } from './ImportDrawer'

vi.mock('../lib/api', async (importOriginal) => {
  const actual = await importOriginal<typeof import('../lib/api')>()
  return {
    ...actual,
    fetchMissingTracklists: vi.fn(),
    fetchStatus: vi.fn(),
    submitSetTracklist: vi.fn(),
    uploadImport: vi.fn(),
  }
})

function makeStatusFixture(overrides: Partial<DataStatusResponse> = {}): DataStatusResponse {
  return {
    db_exists: true,
    youtube_listens: 420,
    live_sets: 18,
    yt_music_songs: 145,
    spotify_listens: 1280,
    spotify_tracks: 390,
    matched_recordings: 37,
    provisional_matches: 4,
    available_modes: ['live_sets', 'combined', 'spotify', 'all'],
    available_years: [2026, 2025],
    last_ingest_at: '2026-11-15T18:30:00Z',
    last_spotify_ingest_at: '2026-11-16T09:15:00Z',
    ...overrides,
  }
}

function makeMissingSetFixture(
  overrides: Partial<MissingTracklistSet> = {},
): MissingTracklistSet {
  return {
    video_id: 'subtronicsEDC26',
    title: 'Subtronics Live at EDC Las Vegas 2026',
    channel_title: 'Subtronics',
    listen_count: 5,
    total_seconds: 5400,
    ...overrides,
  }
}

beforeEach(() => {
  MotionGlobalConfig.skipAnimations = true
  vi.mocked(fetchMissingTracklists).mockReset()
  vi.mocked(fetchStatus).mockReset()
  vi.mocked(submitSetTracklist).mockReset()
  vi.mocked(uploadImport).mockReset()
  vi.mocked(fetchMissingTracklists).mockResolvedValue([])
  vi.mocked(fetchStatus).mockResolvedValue(makeStatusFixture())
})

afterEach(() => {
  MotionGlobalConfig.skipAnimations = false
  vi.restoreAllMocks()
})

describe('ImportDrawer', () => {
  it('renders nothing when closed, opens accessible dialog, and displays /api/status metrics and provisional hint', async () => {
    const { rerender } = render(
      <ImportDrawer
        open={false}
        onClose={vi.fn()}
        defaultYear={2026}
        onImportComplete={vi.fn()}
      />,
    )

    expect(screen.queryByRole('dialog')).not.toBeInTheDocument()

    rerender(
      <ImportDrawer open onClose={vi.fn()} defaultYear={2026} onImportComplete={vi.fn()} />,
    )

    const dialog = screen.getByRole('dialog', { name: 'Data & Import' })
    expect(dialog).toBeInTheDocument()
    expect(dialog).toHaveAttribute('aria-modal', 'true')

    expect(await screen.findByText('420')).toBeInTheDocument()
    expect(screen.getByText('18')).toBeInTheDocument()
    expect(screen.getByText('145')).toBeInTheDocument()
    expect(screen.getByText('1,280')).toBeInTheDocument()
    expect(screen.getByText('37')).toBeInTheDocument()
    expect(screen.getByText('4')).toBeInTheDocument()
    expect(screen.getByText('python -m ingest --review-matches')).toBeInTheDocument()
    expect(screen.getByText('2026, 2025')).toBeInTheDocument()
  })

  it('closes on Close button click, backdrop click, and Escape key', async () => {
    const user = userEvent.setup()
    const onClose = vi.fn()

    render(
      <ImportDrawer open onClose={onClose} defaultYear={2026} onImportComplete={vi.fn()} />,
    )

    await screen.findByText('420')

    await user.click(screen.getByRole('button', { name: 'Close' }))
    expect(onClose).toHaveBeenCalledTimes(1)

    await user.click(screen.getByRole('button', { name: 'Close data and import drawer' }))
    expect(onClose).toHaveBeenCalledTimes(2)

    await user.keyboard('{Escape}')
    expect(onClose).toHaveBeenCalledTimes(3)
  })

  it('uploads a Spotify JSON export, shows success summary, refreshes status, and notifies onImportComplete', async () => {
    const user = userEvent.setup()
    const onImportComplete = vi.fn()

    const importResult: ImportResponse = {
      ok: true,
      source: 'spotify',
      year: 2025,
      stats: { listens_inserted: 312 },
      matches: {
        auto_linked: 14,
        provisional: 2,
        unmatched: 40,
      },
    }
    vi.mocked(uploadImport).mockResolvedValueOnce(importResult)

    render(
      <ImportDrawer
        open
        onClose={vi.fn()}
        defaultYear={2026}
        onImportComplete={onImportComplete}
      />,
    )

    await screen.findByText('420')

    const yearInput = screen.getByLabelText('Import year')
    await user.clear(yearInput)
    await user.type(yearInput, '2025')
    await user.click(screen.getByLabelText(/Offline mode/i))

    const spotifyFile = new File(['[]'], 'Streaming_History_Audio_2025.json', {
      type: 'application/json',
    })
    const spotifyInput = screen.getByLabelText('Upload Spotify export file')
    await user.upload(spotifyInput, spotifyFile)

    await waitFor(() => {
      expect(uploadImport).toHaveBeenCalledTimes(1)
    })
    expect(uploadImport).toHaveBeenCalledWith(
      'spotify',
      spotifyFile,
      expect.objectContaining({ year: 2025, offline: true }),
    )

    const statusMsg = await screen.findByRole('status')
    expect(statusMsg).toHaveTextContent('Imported 312 Spotify listens for 2025.')
    expect(statusMsg).toHaveTextContent('14 cross-platform matches linked')
    expect(statusMsg).toHaveTextContent('2 provisional matches to review')

    expect(onImportComplete).toHaveBeenCalledTimes(1)
    // Initial status load + post-import status refresh
    expect(fetchStatus).toHaveBeenCalledTimes(2)
  })

  it('supports drag-and-drop upload for Google Takeout files', async () => {
    const onImportComplete = vi.fn()
    vi.mocked(uploadImport).mockResolvedValueOnce({
      ok: true,
      source: 'youtube',
      year: 2026,
      stats: { listens_inserted: 95 },
    })

    render(
      <ImportDrawer
        open
        onClose={vi.fn()}
        defaultYear={2026}
        onImportComplete={onImportComplete}
      />,
    )

    await screen.findByText('420')

    const ytHeading = screen.getByText('Google Takeout (YouTube)')
    const card = ytHeading.closest('div.rounded-2xl')
    expect(card).not.toBeNull()

    const ytFile = new File(['[]'], 'watch-history.json', { type: 'application/json' })
    fireEvent.drop(card!, {
      dataTransfer: {
        files: [ytFile],
      },
    })

    await waitFor(() => {
      expect(uploadImport).toHaveBeenCalledWith(
        'youtube',
        ytFile,
        expect.objectContaining({ year: 2026, offline: false }),
      )
    })
    expect(await screen.findByRole('status')).toHaveTextContent(
      'Imported 95 YouTube listens for 2026.',
    )
    expect(onImportComplete).toHaveBeenCalledTimes(1)
  })

  it('displays an accessible error alert when upload fails without calling onImportComplete', async () => {
    const user = userEvent.setup()
    const onImportComplete = vi.fn()
    vi.mocked(uploadImport).mockRejectedValueOnce(
      new ApiError('Unsupported Spotify JSON format.', 'server', 400),
    )

    render(
      <ImportDrawer
        open
        onClose={vi.fn()}
        defaultYear={2026}
        onImportComplete={onImportComplete}
      />,
    )

    await screen.findByText('420')

    const badFile = new File(['{}'], 'broken.json', { type: 'application/json' })
    await user.upload(screen.getByLabelText('Upload Spotify export file'), badFile)

    const alert = await screen.findByRole('alert')
    expect(alert).toHaveTextContent('Unsupported Spotify JSON format.')
    expect(onImportComplete).not.toHaveBeenCalled()
  })

  it('renders the Missing Tracklists section with set title, YouTube link, listen count, and duration', async () => {
    vi.mocked(fetchMissingTracklists).mockResolvedValueOnce([
      makeMissingSetFixture({
        video_id: 'subtronicsEDC26',
        title: 'Subtronics Live at EDC Las Vegas 2026',
        channel_title: 'Subtronics',
        listen_count: 5,
        total_seconds: 5400,
      }),
      makeMissingSetFixture({
        video_id: 'noChannelSet',
        title: 'Fred again.. Boiler Room',
        channel_title: null,
        listen_count: 1,
        total_seconds: 2700,
      }),
    ])

    render(
      <ImportDrawer open onClose={vi.fn()} defaultYear={2026} onImportComplete={vi.fn()} />,
    )

    expect(await screen.findByText('Missing Tracklists (2 sets)')).toBeInTheDocument()
    expect(
      screen.getByText(
        'Paste a tracklist from 1001Tracklists or YouTube comments to parse tracks for sets without one.',
      ),
    ).toBeInTheDocument()

    const ytLink = screen.getByRole('link', { name: 'Subtronics Live at EDC Las Vegas 2026' })
    expect(ytLink).toHaveAttribute('href', 'https://www.youtube.com/watch?v=subtronicsEDC26')
    expect(ytLink).toHaveAttribute('target', '_blank')
    expect(ytLink).toHaveAttribute('rel', 'noopener noreferrer')
    expect(screen.getByText('Subtronics · 5 listens · 1h 30m')).toBeInTheDocument()

    const secondLink = screen.getByRole('link', { name: 'Fred again.. Boiler Room' })
    expect(secondLink).toHaveAttribute('href', 'https://www.youtube.com/watch?v=noChannelSet')
    expect(screen.getByText('1 listen · 45m')).toBeInTheDocument()
  })

  it('expands a missing set, submits pasted tracklist, removes it from the list, shows success, and calls onImportComplete', async () => {
    const user = userEvent.setup()
    const onImportComplete = vi.fn()
    const pasteResponse: PasteTracklistResponse = {
      ok: true,
      video_id: 'subtronicsEDC26',
      tracks_saved: 44,
      performing_djs: ['Subtronics'],
      genres_written: 3,
    }
    vi.mocked(fetchMissingTracklists).mockResolvedValueOnce([
      makeMissingSetFixture({
        video_id: 'subtronicsEDC26',
        title: 'Subtronics Live at EDC Las Vegas 2026',
      }),
      makeMissingSetFixture({
        video_id: 'isoKnock26',
        title: 'ISOxo b2b Knock2 Shrine Expo',
        channel_title: 'ISOxo',
        listen_count: 2,
        total_seconds: 3600,
      }),
    ])
    vi.mocked(submitSetTracklist).mockResolvedValueOnce(pasteResponse)

    render(
      <ImportDrawer
        open
        onClose={vi.fn()}
        defaultYear={2026}
        onImportComplete={onImportComplete}
      />,
    )

    expect(await screen.findByText('Missing Tracklists (2 sets)')).toBeInTheDocument()

    const toggleButtons = screen.getAllByRole('button', { name: 'Paste tracklist' })
    expect(toggleButtons[0]).toHaveAttribute('aria-expanded', 'false')

    await user.click(toggleButtons[0])
    expect(toggleButtons[0]).toHaveAttribute('aria-expanded', 'true')

    const textarea = screen.getByLabelText('Tracklist for Subtronics Live at EDC Las Vegas 2026')
    const saveButton = screen.getByRole('button', { name: 'Save tracklist' })
    expect(saveButton).toBeDisabled()

    const tracklistText = '01:13 Subtronics - Scream Saver\n02:13 Alice Deejay - Better Off Alone'
    await user.type(textarea, tracklistText)
    expect(saveButton).toBeEnabled()

    await user.click(saveButton)

    await waitFor(() => {
      expect(submitSetTracklist).toHaveBeenCalledTimes(1)
    })
    expect(submitSetTracklist).toHaveBeenCalledWith(
      'subtronicsEDC26',
      tracklistText,
      expect.objectContaining({ signal: expect.any(AbortSignal) }),
    )

    const statusBanner = await screen.findByRole('status')
    expect(statusBanner).toHaveTextContent(
      'Saved 44 tracks for Subtronics Live at EDC Las Vegas 2026 (3 genres written).',
    )

    expect(
      screen.queryByRole('link', { name: 'Subtronics Live at EDC Las Vegas 2026' }),
    ).not.toBeInTheDocument()
    expect(screen.getByText('Missing Tracklists (1 set)')).toBeInTheDocument()
    expect(screen.getByRole('link', { name: 'ISOxo b2b Knock2 Shrine Expo' })).toBeInTheDocument()
    expect(onImportComplete).toHaveBeenCalledTimes(1)
    expect(fetchStatus).toHaveBeenCalledTimes(2)
  })

  it('shows an accessible error alert when tracklist submit fails without clearing pasted text', async () => {
    const user = userEvent.setup()
    const onImportComplete = vi.fn()
    vi.mocked(fetchMissingTracklists).mockResolvedValueOnce([
      makeMissingSetFixture({
        video_id: 'subtronicsEDC26',
        title: 'Subtronics Live at EDC Las Vegas 2026',
      }),
    ])
    vi.mocked(submitSetTracklist).mockRejectedValueOnce(
      new ApiError('Could not parse any tracks from the pasted text.', 'server', 422),
    )

    render(
      <ImportDrawer
        open
        onClose={vi.fn()}
        defaultYear={2026}
        onImportComplete={onImportComplete}
      />,
    )

    expect(await screen.findByText('Missing Tracklists (1 set)')).toBeInTheDocument()

    await user.click(screen.getByRole('button', { name: 'Paste tracklist' }))
    const textarea = screen.getByLabelText('Tracklist for Subtronics Live at EDC Las Vegas 2026')
    const draftText = 'not a real tracklist'
    await user.type(textarea, draftText)
    await user.click(screen.getByRole('button', { name: 'Save tracklist' }))

    const alert = await screen.findByRole('alert')
    expect(alert).toHaveTextContent('Could not parse any tracks from the pasted text.')
    expect(textarea).toHaveValue(draftText)
    expect(onImportComplete).not.toHaveBeenCalled()
    expect(
      screen.getByRole('link', { name: 'Subtronics Live at EDC Las Vegas 2026' }),
    ).toBeInTheDocument()
  })

  it('hides the Missing Tracklists section when 0 sets are missing or the endpoint fails', async () => {
    vi.mocked(fetchMissingTracklists).mockResolvedValueOnce([])

    const { unmount } = render(
      <ImportDrawer open onClose={vi.fn()} defaultYear={2026} onImportComplete={vi.fn()} />,
    )

    expect(await screen.findByText('420')).toBeInTheDocument()
    expect(screen.queryByText(/Missing Tracklists/i)).not.toBeInTheDocument()
    unmount()

    vi.mocked(fetchMissingTracklists).mockRejectedValueOnce(
      new ApiError('Not found', 'not_found', 404),
    )

    render(
      <ImportDrawer open onClose={vi.fn()} defaultYear={2026} onImportComplete={vi.fn()} />,
    )

    expect(await screen.findByText('420')).toBeInTheDocument()
    expect(screen.queryByText(/Missing Tracklists/i)).not.toBeInTheDocument()
    expect(screen.queryByRole('alert')).not.toBeInTheDocument()
  })

  it('shows incomplete track coverage counts for sparse live sets', async () => {
    vi.mocked(fetchMissingTracklists).mockResolvedValueOnce([
      makeMissingSetFixture({
        video_id: 'SWaxRkQyJaE',
        title: 'Martin Garrix LIVE @ Storm Festival',
        channel_title: 'Martin Garrix',
        listen_count: 26,
        total_seconds: 106200,
        track_count: 3,
        expected_min_tracks: 22,
      }),
    ])

    render(
      <ImportDrawer open onClose={vi.fn()} defaultYear={2026} onImportComplete={vi.fn()} />,
    )

    expect(await screen.findByText('Missing Tracklists (1 set)')).toBeInTheDocument()
    expect(
      screen.getByText(/Martin Garrix · 26 listens · 29h 30m · 3 \/ ~22 tracks \(incomplete\)/),
    ).toBeInTheDocument()
  })
})

