import { AnimatePresence, MotionConfig, motion } from 'framer-motion'
import { useEffect, useId, useRef, useState } from 'react'
import { Atmosphere } from './components/Atmosphere'
import { ImportDrawer } from './components/ImportDrawer'
import { ModeToggle } from './components/ModeToggle'
import { ShareStories } from './components/ShareStories'
import { WrappedStory } from './components/WrappedStory'
import { ApiError, fetchHealth, fetchWrapped, isAbortError } from './lib/api'
import { detectBrowserTimezone, resolveWrappedYear } from './lib/format'
import type { Mode, WrappedResponse } from './lib/types'

const DEFAULT_MODES: Mode[] = ['live_sets', 'combined']

const EMPTY_DB_COMMANDS = `cd backend
python -m venv .venv
# macOS / Linux:
source .venv/bin/activate
# Windows (PowerShell / cmd):
.venv\\Scripts\\activate
pip install -r requirements.txt
python -m ingest --fixture
uvicorn app.main:app --reload --port 8000`

const START_BACKEND_COMMANDS = `cd backend
# macOS / Linux:
source .venv/bin/activate
# Windows (PowerShell / cmd):
.venv\\Scripts\\activate
uvicorn app.main:app --reload --port 8000`

function toApiError(err: unknown): ApiError {
  if (err instanceof ApiError) return err
  if (err instanceof Error) return new ApiError(err.message, 'server')
  return new ApiError('Unexpected error while loading wrapped stats.', 'server')
}

function makeCacheKey(
  mode: Mode,
  selectedYear: number | undefined,
  includeFeatured: boolean,
  timezone?: string,
): string {
  return `${mode}:${selectedYear ?? 'default'}:${includeFeatured ? 'featured' : 'primary'}:${timezone ?? 'UTC'}`
}

function normalizeAvailableYears(years?: number[]): number[] {
  if (!Array.isArray(years) || years.length === 0) return []
  return Array.from(
    new Set(years.filter((y) => typeof y === 'number' && Number.isFinite(y) && y > 0)),
  ).sort((a, b) => b - a)
}

export default function App() {
  const [mode, setMode] = useState<Mode>('live_sets')
  const [availableModes, setAvailableModes] = useState<Mode[]>(DEFAULT_MODES)
  const [availableYears, setAvailableYears] = useState<number[]>([])
  const [selectedYear, setSelectedYear] = useState<number | undefined>(undefined)
  const [includeFeatured, setIncludeFeatured] = useState(false)
  const [browserTimezone] = useState<string | undefined>(() => detectBrowserTimezone())
  const cacheRef = useRef<Record<string, WrappedResponse>>({})
  const [cachedByKey, setCachedByKey] = useState<Record<string, WrappedResponse>>({})
  const [errorsByKey, setErrorsByKey] = useState<Record<string, ApiError>>({})
  const [retryNonce, setRetryNonce] = useState(0)
  const [shareOpen, setShareOpen] = useState(false)
  const [importOpen, setImportOpen] = useState(false)
  const yearSelectId = useId()

  const cacheKey = makeCacheKey(mode, selectedYear, includeFeatured, browserTimezone)
  const data = cachedByKey[cacheKey] ?? null
  const error = data ? null : (errorsByKey[cacheKey] ?? null)
  const loading = !data && !error
  const year = resolveWrappedYear(selectedYear ?? data?.summary.year)

  const activeSelectYear =
    selectedYear ??
    (data?.summary.year && availableYears.includes(data.summary.year)
      ? data.summary.year
      : availableYears[0])

  useEffect(() => {
    document.title = `${year} Music Wrapped`
  }, [year])

  useEffect(() => {
    const controller = new AbortController()
    fetchHealth(controller.signal)
      .then((health) => {
        const modes =
          health.available_modes?.length > 0 ? health.available_modes : DEFAULT_MODES
        setAvailableModes(modes)
        setMode((current) => (modes.includes(current) ? current : modes[0]))

        const years = normalizeAvailableYears(health.available_years)
        setAvailableYears(years)
        setSelectedYear((current) => {
          if (current === undefined) return undefined
          return years.includes(current) ? current : undefined
        })
      })
      .catch((err: unknown) => {
        if (isAbortError(err)) return
        setAvailableModes(DEFAULT_MODES)
        setAvailableYears([])
      })
    return () => {
      controller.abort()
    }
  }, [retryNonce])

  useEffect(() => {
    if (cacheRef.current[cacheKey]) return

    const controller = new AbortController()
    fetchWrapped(mode, controller.signal, selectedYear, includeFeatured, browserTimezone)
      .then((payload) => {
        cacheRef.current[cacheKey] = payload
        const resolvedYearKey =
          selectedYear === undefined && typeof payload.summary.year === 'number'
            ? makeCacheKey(mode, payload.summary.year, includeFeatured, browserTimezone)
            : null
        if (resolvedYearKey) {
          cacheRef.current[resolvedYearKey] = payload
        }

        setCachedByKey((prev) => {
          const next = { ...prev, [cacheKey]: payload }
          if (resolvedYearKey) {
            next[resolvedYearKey] = payload
          }
          return next
        })
        setErrorsByKey((prev) => {
          if (!prev[cacheKey]) return prev
          const next = { ...prev }
          delete next[cacheKey]
          return next
        })
      })
      .catch((err: unknown) => {
        if (isAbortError(err)) return
        setErrorsByKey((prev) => ({ ...prev, [cacheKey]: toApiError(err) }))
      })

    return () => {
      controller.abort()
    }
  }, [cacheKey, mode, selectedYear, includeFeatured, browserTimezone, retryNonce])

  function handleRetry() {
    delete cacheRef.current[cacheKey]
    setCachedByKey((prev) => {
      if (!prev[cacheKey]) return prev
      const next = { ...prev }
      delete next[cacheKey]
      return next
    })
    setErrorsByKey((prev) => {
      if (!prev[cacheKey]) return prev
      const next = { ...prev }
      delete next[cacheKey]
      return next
    })
    setRetryNonce((n) => n + 1)
  }

  function handleImportComplete() {
    cacheRef.current = {}
    setCachedByKey({})
    setErrorsByKey({})
    setRetryNonce((n) => n + 1)
  }

  return (
    <MotionConfig reducedMotion="user">
      <div className="relative min-h-screen overflow-x-hidden">
        <Atmosphere />

        <header className="relative mx-auto flex w-full max-w-5xl flex-col gap-8 px-5 pb-6 pt-10 sm:pt-14">
          <div className="flex items-center justify-between gap-4">
            <p className="text-xs font-semibold uppercase tracking-[0.28em] text-fog">
              Year in review
            </p>
            <p className="text-xs text-fog">EDM · YouTube · Spotify</p>
          </div>

          <motion.div
            initial={{ opacity: 0, y: 18 }}
            animate={{ opacity: 1, y: 0 }}
            transition={{ duration: 0.7, ease: [0.22, 1, 0.36, 1] }}
            className="max-w-3xl"
          >
            <h1 className="font-display text-[clamp(2.5rem,12vw,4.5rem)] font-extrabold leading-[0.95] tracking-tight text-paper sm:text-7xl">
              {year} Music
              <span className="block pr-1 text-acid">Wrapped</span>
            </h1>
            <p className="mt-5 max-w-xl text-base text-fog sm:text-lg">
              Your festival booths, boiler rooms, and late-night queues — scored from YouTube
              and Spotify listening.
            </p>
          </motion.div>

          <div className="flex flex-col gap-4 lg:flex-row lg:items-center lg:justify-between">
            <ModeToggle mode={mode} onChange={setMode} availableModes={availableModes} />

            <div className="flex flex-wrap items-center gap-2.5">
              {availableYears.length > 1 && activeSelectYear !== undefined && (
                <div className="shrink-0">
                  <label htmlFor={yearSelectId} className="sr-only">
                    Wrapped year
                  </label>
                  <select
                    id={yearSelectId}
                    value={activeSelectYear}
                    onChange={(e) => setSelectedYear(Number(e.target.value))}
                    className="rounded-full border border-white/15 bg-ink-soft px-4 py-2.5 text-xs font-semibold tracking-wide text-paper transition hover:border-white/30 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-acid focus-visible:ring-offset-2 focus-visible:ring-offset-ink"
                  >
                    {availableYears.map((y) => (
                      <option key={y} value={y}>
                        {y}
                      </option>
                    ))}
                  </select>
                </div>
              )}

              <button
                type="button"
                onClick={() => setImportOpen(true)}
                className="shrink-0 rounded-full border border-white/15 bg-white/[0.04] px-4 py-2.5 text-xs font-semibold tracking-wide text-paper transition hover:border-white/30 hover:bg-white/10 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-acid focus-visible:ring-offset-2 focus-visible:ring-offset-ink"
              >
                Data / Import
              </button>

              <button
                type="button"
                disabled={!data || loading}
                onClick={() => setShareOpen(true)}
                className="shrink-0 rounded-full border border-acid/40 bg-acid/10 px-5 py-2.5 text-xs font-bold tracking-wide text-acid transition enabled:hover:bg-acid enabled:hover:text-ink focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-acid focus-visible:ring-offset-2 focus-visible:ring-offset-ink disabled:cursor-not-allowed disabled:opacity-40"
              >
                Share stories
              </button>
            </div>
          </div>
        </header>

        <main>
          <AnimatePresence mode="wait">
            {loading && (
              <motion.p
                key="loading"
                role="status"
                aria-live="polite"
                initial={{ opacity: 0 }}
                animate={{ opacity: 1 }}
                exit={{ opacity: 0 }}
                className="px-5 py-24 text-center text-fog"
              >
                Loading your wrap…
              </motion.p>
            )}

            {!loading && error && (
              <motion.div
                key="error"
                role="alert"
                initial={{ opacity: 0, y: 12 }}
                animate={{ opacity: 1, y: 0 }}
                exit={{ opacity: 0 }}
                className="mx-auto max-w-xl px-5 py-16 text-center"
              >
                <p className="font-display text-2xl font-bold text-ember">
                  {error.kind === 'not_found'
                    ? 'Nothing to unwrap yet'
                    : error.kind === 'network'
                      ? 'Backend server unreachable'
                      : 'Something went wrong'}
                </p>
                <p className="mt-3 text-fog">{error.message}</p>

                <div className="mt-6 flex flex-wrap items-center justify-center gap-3">
                  <button
                    type="button"
                    onClick={handleRetry}
                    className="rounded-full bg-acid px-5 py-2.5 text-xs font-bold tracking-wide text-ink transition hover:opacity-90 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-acid focus-visible:ring-offset-2 focus-visible:ring-offset-ink"
                  >
                    Retry
                  </button>
                  {error.kind === 'not_found' && (
                    <button
                      type="button"
                      onClick={() => setImportOpen(true)}
                      className="rounded-full border border-white/20 bg-white/[0.04] px-5 py-2.5 text-xs font-semibold tracking-wide text-paper transition hover:border-acid/50 hover:text-acid focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-acid focus-visible:ring-offset-2 focus-visible:ring-offset-ink"
                    >
                      Import data in browser
                    </button>
                  )}
                </div>

                {error.kind === 'not_found' && (
                  <pre className="mt-6 overflow-x-auto rounded-xl border border-white/10 bg-black/40 p-4 text-left text-xs text-acid">
                    {EMPTY_DB_COMMANDS}
                  </pre>
                )}

                {error.kind === 'network' && (
                  <pre className="mt-6 overflow-x-auto rounded-xl border border-white/10 bg-black/40 p-4 text-left text-xs text-acid">
                    {START_BACKEND_COMMANDS}
                  </pre>
                )}

                {error.kind === 'server' && (
                  <p className="mt-4 text-xs text-fog">
                    Check the FastAPI backend logs for details, then try again.
                  </p>
                )}
              </motion.div>
            )}

            {!loading && data && (
              <motion.div
                key="story"
                initial={{ opacity: 0 }}
                animate={{ opacity: 1 }}
                exit={{ opacity: 0 }}
                transition={{ duration: 0.35 }}
              >
                <WrappedStory
                  data={data}
                  mode={mode}
                  includeFeatured={includeFeatured}
                  onToggleIncludeFeatured={setIncludeFeatured}
                />
              </motion.div>
            )}
          </AnimatePresence>
        </main>

        <footer className="mx-auto max-w-5xl space-y-2 px-5 py-12 text-sm text-fog">
          <p>
            Built for local Takeout / Spotify export → enrich → wrap. Drop YouTube history at{' '}
            <code className="text-paper">data/watch-history.json</code> and Spotify JSON under{' '}
            <code className="text-paper">data/spotify/</code>.
          </p>
          <p className="text-xs text-fog">Genre data via MusicBrainz (CC BY-NC-SA).</p>
        </footer>

        {data && (
          <ShareStories
            open={shareOpen}
            onClose={() => setShareOpen(false)}
            data={data}
            mode={mode}
          />
        )}

        <ImportDrawer
          open={importOpen}
          onClose={() => setImportOpen(false)}
          defaultYear={year}
          onImportComplete={handleImportComplete}
        />
      </div>
    </MotionConfig>
  )
}
