import { render, screen, waitFor } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { afterEach, describe, expect, it, vi } from 'vitest'
import App from './App'
import type { Mode, WrappedResponse } from './lib/types'

function jsonResponse(body: unknown, status = 200): Response {
  return new Response(JSON.stringify(body), {
    status,
    headers: { 'Content-Type': 'application/json' },
  })
}

function makeWrappedPayload(mode: Mode, markerEvent: string, year = 2026): WrappedResponse {
  return {
    summary: {
      mode,
      year,
      total_hours: mode === 'live_sets' ? 14.2 : 22.8,
      total_listens: mode === 'live_sets' ? 8 : 34,
      sets_played: 3,
      tracks_played: mode === 'live_sets' ? 20 : 45,
      unique_artists: 12,
      unique_songs: 18,
    },
    top_sets: [
      {
        video_id: `Vid_${mode}`,
        title: `${markerEvent} Full Set`,
        event_name: markerEvent,
        channel_title: 'Festival',
        thumbnail_url: null,
        listen_count: 3,
        total_seconds: 3600,
        performing_djs: ['Charlotte de Witte'],
      },
    ],
    top_djs: [
      {
        name: 'Charlotte de Witte',
        set_count: 2,
        listen_count: 4,
        total_seconds: 3600,
      },
    ],
    top_artists: [
      {
        name: 'Charlotte de Witte',
        play_count: 6,
        total_seconds: 1800,
        sources: mode === 'live_sets' ? ['live_set'] : ['live_set', 'yt_music'],
      },
    ],
    top_songs: [
      {
        artist: 'Charlotte de Witte',
        title: `Track for ${mode}`,
        remix_artist: null,
        play_count: 4,
        total_seconds: 900,
        badge: mode === 'live_sets' ? 'live_sets' : 'both',
      },
    ],
    top_genres: [{ genre: 'Techno', weight: 10, share: 1 }],
  }
}

interface Deferred<T> {
  promise: Promise<T>
  resolve: (value: T) => void
  reject: (reason?: unknown) => void
}

function createDeferred<T>(): Deferred<T> {
  let resolve!: (value: T) => void
  let reject!: (reason?: unknown) => void
  const promise = new Promise<T>((res, rej) => {
    resolve = res
    reject = rej
  })
  return { promise, resolve, reject }
}

function makeHealthPayload(
  availableModes: Mode[] = ['live_sets', 'combined'],
  availableYears?: number[],
) {
  return {
    ok: true,
    status: 'ok',
    db_exists: true,
    listen_count: 20,
    spotify_listen_count: availableModes.includes('spotify') ? 40 : 0,
    available_modes: availableModes,
    ...(availableYears !== undefined ? { available_years: availableYears } : {}),
  }
}

afterEach(() => {
  vi.restoreAllMocks()
})

describe('App', () => {
  it('caches wrapped responses across mode toggles without refetching or flashing loading state', async () => {
    const user = userEvent.setup()
    const livePayload = makeWrappedPayload('live_sets', 'Awakenings Live Mode', 2025)
    const combinedPayload = makeWrappedPayload('combined', 'Tomorrowland Combined Mode', 2025)

    const wrappedCalls: string[] = []
    const fetchMock = vi.spyOn(globalThis, 'fetch').mockImplementation((input) => {
      const url = typeof input === 'string' ? input : input instanceof URL ? input.href : input.url
      if (url.startsWith('/api/health')) {
        return Promise.resolve(jsonResponse(makeHealthPayload()))
      }
      wrappedCalls.push(url)
      if (url.includes('mode=live_sets')) {
        return Promise.resolve(jsonResponse(livePayload))
      }
      if (url.includes('mode=combined')) {
        return Promise.resolve(jsonResponse(combinedPayload))
      }
      return Promise.resolve(jsonResponse({ detail: 'Unexpected mode' }, 404))
    })

    render(<App />)

    // Initial live_sets load
    expect(await screen.findByText('Awakenings Live Mode')).toBeInTheDocument()
    expect(wrappedCalls).toEqual(['/api/wrapped?mode=live_sets'])

    // Toggle live_sets -> combined
    await user.click(screen.getByRole('button', { name: 'Live Sets + Songs' }))
    expect(await screen.findByText('Tomorrowland Combined Mode')).toBeInTheDocument()
    expect(wrappedCalls).toEqual(['/api/wrapped?mode=live_sets', '/api/wrapped?mode=combined'])

    // Toggle combined -> live_sets (must hit cache: no extra fetch, no loading flash)
    await user.click(screen.getByRole('button', { name: 'YouTube Live Sets Only' }))
    expect(screen.queryByText('Loading your wrap…')).not.toBeInTheDocument()
    expect(await screen.findByText('Awakenings Live Mode')).toBeInTheDocument()

    expect(wrappedCalls).toEqual(['/api/wrapped?mode=live_sets', '/api/wrapped?mode=combined'])
    expect(fetchMock).toHaveBeenCalled()
  })

  it('aborts stale in-flight requests when switching modes quickly and renders only the latest response', async () => {
    const user = userEvent.setup()
    const liveDeferred = createDeferred<Response>()
    const combinedDeferred = createDeferred<Response>()
    let liveSignal: AbortSignal | undefined
    let combinedSignal: AbortSignal | undefined

    vi.spyOn(globalThis, 'fetch').mockImplementation((input, init) => {
      const url = typeof input === 'string' ? input : input instanceof URL ? input.href : input.url
      if (url.startsWith('/api/health')) {
        return Promise.resolve(jsonResponse(makeHealthPayload()))
      }
      if (url.includes('mode=live_sets')) {
        liveSignal = init?.signal ?? undefined
        liveSignal?.addEventListener('abort', () => {
          liveDeferred.reject(new DOMException('The operation was aborted.', 'AbortError'))
        })
        return liveDeferred.promise
      }
      if (url.includes('mode=combined')) {
        combinedSignal = init?.signal ?? undefined
        return combinedDeferred.promise
      }
      return Promise.resolve(jsonResponse({ detail: 'Not found' }, 404))
    })

    render(<App />)

    // First request is still pending
    await waitFor(() => {
      expect(liveSignal).toBeDefined()
    })
    expect(liveSignal?.aborted).toBe(false)

    // Switch mode before live_sets resolves -> must abort live_sets request
    await user.click(screen.getByRole('button', { name: 'Live Sets + Songs' }))

    await waitFor(() => {
      expect(liveSignal?.aborted).toBe(true)
      expect(combinedSignal).toBeDefined()
    })
    expect(combinedSignal?.aborted).toBe(false)

    // Resolve only the latest request (combined)
    combinedDeferred.resolve(
      jsonResponse(makeWrappedPayload('combined', 'Fresh Combined Winner')),
    )

    expect(await screen.findByText('Fresh Combined Winner')).toBeInTheDocument()
    expect(screen.queryByRole('alert')).not.toBeInTheDocument()
    expect(screen.queryByText('Track for live_sets')).not.toBeInTheDocument()
  })

  it('renders an alert on server error and recovers to render the story after clicking Retry', async () => {
    const user = userEvent.setup()
    let wrappedAttempt = 0

    vi.spyOn(globalThis, 'fetch').mockImplementation((input) => {
      const url = typeof input === 'string' ? input : input instanceof URL ? input.href : input.url
      if (url.startsWith('/api/health')) {
        return Promise.resolve(jsonResponse(makeHealthPayload()))
      }
      wrappedAttempt += 1
      if (wrappedAttempt === 1) {
        return Promise.resolve(jsonResponse({ detail: 'Database temporarily unavailable.' }, 503))
      }
      return Promise.resolve(jsonResponse(makeWrappedPayload('live_sets', 'Recovered Festival Set')))
    })

    render(<App />)

    const alert = await screen.findByRole('alert')
    expect(alert).toHaveTextContent('Something went wrong')
    expect(alert).toHaveTextContent('Database temporarily unavailable.')
    expect(alert).not.toHaveTextContent('python -m ingest --fixture')

    await user.click(screen.getByRole('button', { name: 'Retry' }))

    expect(await screen.findByText('Recovered Festival Set')).toBeInTheDocument()
    expect(screen.queryByRole('alert')).not.toBeInTheDocument()
    expect(wrappedAttempt).toBe(2)
  })

  it('renders distinct empty-DB setup instructions on 404 vs network failure and recovers on Retry', async () => {
    const user = userEvent.setup()
    let phase: 'not_found' | 'network' | 'ok' = 'not_found'

    vi.spyOn(globalThis, 'fetch').mockImplementation((input) => {
      const url = typeof input === 'string' ? input : input instanceof URL ? input.href : input.url
      if (url.startsWith('/api/health')) {
        return Promise.resolve(jsonResponse(makeHealthPayload()))
      }
      if (phase === 'not_found') {
        return Promise.resolve(
          jsonResponse({ detail: 'No listens in wrapped.db. Run: python -m ingest --fixture' }, 404),
        )
      }
      if (phase === 'network') {
        return Promise.reject(new TypeError('Failed to fetch'))
      }
      return Promise.resolve(jsonResponse(makeWrappedPayload('live_sets', 'Post-Ingest Festival')))
    })

    render(<App />)

    // 404 empty-DB error shows ingest setup commands
    const notFoundAlert = await screen.findByRole('alert')
    expect(notFoundAlert).toHaveTextContent('Nothing to unwrap yet')
    expect(notFoundAlert).toHaveTextContent('python -m ingest --fixture')

    // Retry while backend is unreachable shows distinct network error copy
    phase = 'network'
    await user.click(screen.getByRole('button', { name: 'Retry' }))

    await waitFor(() => {
      const networkAlert = screen.getByRole('alert')
      expect(networkAlert).toHaveTextContent('Backend server unreachable')
      expect(networkAlert).toHaveTextContent('uvicorn app.main:app --reload --port 8000')
      expect(networkAlert).not.toHaveTextContent('python -m ingest --fixture')
    })

    // Retry after backend comes back recovers to render the wrapped story
    phase = 'ok'
    await user.click(screen.getByRole('button', { name: 'Retry' }))

    expect(await screen.findByText('Post-Ingest Festival')).toBeInTheDocument()
    expect(screen.queryByRole('alert')).not.toBeInTheDocument()
  })

  it('renders year selector when multiple years exist, fetches per mode:year, updates document.title, and caches per mode:year', async () => {
    const user = userEvent.setup()
    const wrappedCalls: string[] = []

    vi.spyOn(globalThis, 'fetch').mockImplementation((input) => {
      const url = typeof input === 'string' ? input : input instanceof URL ? input.href : input.url
      if (url.startsWith('/api/health')) {
        return Promise.resolve(
          jsonResponse(makeHealthPayload(['live_sets', 'combined', 'spotify', 'all'], [2025, 2026])),
        )
      }
      wrappedCalls.push(url)
      if (url === '/api/wrapped?mode=live_sets') {
        return Promise.resolve(jsonResponse(makeWrappedPayload('live_sets', 'Awakenings 2026', 2026)))
      }
      if (url === '/api/wrapped?mode=live_sets&year=2025') {
        return Promise.resolve(jsonResponse(makeWrappedPayload('live_sets', 'Time Warp 2025', 2025)))
      }
      if (url === '/api/wrapped?mode=all&year=2025') {
        return Promise.resolve(jsonResponse(makeWrappedPayload('all', 'Unified All 2025', 2025)))
      }
      return Promise.resolve(jsonResponse({ detail: `Unexpected ${url}` }, 404))
    })

    render(<App />)

    expect(await screen.findByText('Awakenings 2026')).toBeInTheDocument()
    expect(document.title).toBe('2026 Music Wrapped')

    const yearSelect = await screen.findByLabelText('Wrapped year')
    expect(yearSelect).toHaveValue('2026')

    // Switch to 2025 -> fetches with &year=2025 and updates document.title
    await user.selectOptions(yearSelect, '2025')
    expect(await screen.findByText('Time Warp 2025')).toBeInTheDocument()
    expect(document.title).toBe('2025 Music Wrapped')
    expect(wrappedCalls).toEqual(['/api/wrapped?mode=live_sets', '/api/wrapped?mode=live_sets&year=2025'])

    // Switch mode to All Music while staying in 2025
    await user.click(screen.getByRole('button', { name: 'All Music' }))
    expect(await screen.findByText('Unified All 2025')).toBeInTheDocument()
    expect(wrappedCalls).toEqual([
      '/api/wrapped?mode=live_sets',
      '/api/wrapped?mode=live_sets&year=2025',
      '/api/wrapped?mode=all&year=2025',
    ])

    // Switch back to YouTube Live Sets Only in 2025 -> hits cache
    await user.click(screen.getByRole('button', { name: 'YouTube Live Sets Only' }))
    expect(await screen.findByText('Time Warp 2025')).toBeInTheDocument()

    // Switch back to 2026 -> hits cache without refetch
    await user.selectOptions(yearSelect, '2026')
    expect(await screen.findByText('Awakenings 2026')).toBeInTheDocument()
    expect(document.title).toBe('2026 Music Wrapped')

    expect(wrappedCalls).toEqual([
      '/api/wrapped?mode=live_sets',
      '/api/wrapped?mode=live_sets&year=2025',
      '/api/wrapped?mode=all&year=2025',
    ])
  })

  it('opens ImportDrawer, invalidates cache on import completion, and refreshes health and wrapped data', async () => {
    const user = userEvent.setup()
    let imported = false
    let healthCalls = 0
    let wrappedCalls = 0

    vi.spyOn(globalThis, 'fetch').mockImplementation((input, init) => {
      const url = typeof input === 'string' ? input : input instanceof URL ? input.href : input.url
      if (url.startsWith('/api/health')) {
        healthCalls += 1
        return Promise.resolve(
          jsonResponse(
            imported
              ? makeHealthPayload(['live_sets', 'combined', 'spotify', 'all'], [2026, 2025])
              : makeHealthPayload(['live_sets', 'combined'], [2026]),
          ),
        )
      }
      if (url.startsWith('/api/status')) {
        return Promise.resolve(
          jsonResponse({
            db_exists: true,
            youtube_listens: 120,
            live_sets: 5,
            yt_music_songs: 40,
            spotify_listens: imported ? 250 : 0,
            spotify_tracks: imported ? 90 : 0,
            matched_recordings: imported ? 11 : 0,
            provisional_matches: 0,
            available_modes: imported
              ? ['live_sets', 'combined', 'spotify', 'all']
              : ['live_sets', 'combined'],
            available_years: imported ? [2026, 2025] : [2026],
            last_ingest_at: null,
            last_spotify_ingest_at: null,
          }),
        )
      }
      if (url.startsWith('/api/import/spotify') && init?.method === 'POST') {
        imported = true
        return Promise.resolve(
          jsonResponse({
            ok: true,
            source: 'spotify',
            year: 2026,
            stats: { listens_inserted: 250 },
            matches: { auto_linked: 11, provisional: 0, unmatched: 10 },
          }),
        )
      }
      if (url.startsWith('/api/wrapped')) {
        wrappedCalls += 1
        return Promise.resolve(
          jsonResponse(
            makeWrappedPayload(
              'live_sets',
              imported ? 'Post-Import Refreshed Set' : 'Pre-Import Initial Set',
              2026,
            ),
          ),
        )
      }
      return Promise.resolve(jsonResponse({ detail: `Unexpected ${url}` }, 404))
    })

    render(<App />)

    expect(await screen.findByText('Pre-Import Initial Set')).toBeInTheDocument()
    expect(screen.queryByLabelText('Wrapped year')).not.toBeInTheDocument()
    expect(screen.queryByRole('button', { name: 'All Music' })).not.toBeInTheDocument()

    // Open Data / Import drawer from header
    await user.click(screen.getByRole('button', { name: 'Data / Import' }))
    expect(await screen.findByRole('dialog', { name: 'Data & Import' })).toBeInTheDocument()

    // Upload Spotify export file
    const file = new File(['[]'], 'Streaming_History_Audio_2026.json', {
      type: 'application/json',
    })
    await user.upload(screen.getByLabelText('Upload Spotify export file'), file)

    // Cache is invalidated -> wrapped & health refetch, exposing All Music and year selector
    expect(await screen.findByText('Post-Import Refreshed Set')).toBeInTheDocument()
    expect(await screen.findByRole('button', { name: 'All Music' })).toBeInTheDocument()
    expect(await screen.findByLabelText('Wrapped year')).toBeInTheDocument()
    expect(healthCalls).toBeGreaterThanOrEqual(2)
    expect(wrappedCalls).toBeGreaterThanOrEqual(2)
  })
})
