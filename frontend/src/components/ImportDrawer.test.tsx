import { fireEvent, render, screen, waitFor } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { MotionGlobalConfig } from 'framer-motion'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { ApiError, fetchStatus, uploadImport } from '../lib/api'
import type { DataStatusResponse, ImportResponse } from '../lib/types'
import { ImportDrawer } from './ImportDrawer'

vi.mock('../lib/api', async (importOriginal) => {
  const actual = await importOriginal<typeof import('../lib/api')>()
  return {
    ...actual,
    fetchStatus: vi.fn(),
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

beforeEach(() => {
  MotionGlobalConfig.skipAnimations = true
  vi.mocked(fetchStatus).mockReset()
  vi.mocked(uploadImport).mockReset()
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
})
