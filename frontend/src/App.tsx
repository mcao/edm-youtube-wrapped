import { AnimatePresence, MotionConfig, motion } from 'framer-motion'
import { useEffect, useState } from 'react'
import { Atmosphere } from './components/Atmosphere'
import { ModeToggle } from './components/ModeToggle'
import { ShareStories } from './components/ShareStories'
import { WrappedStory } from './components/WrappedStory'
import { fetchHealth, fetchWrapped } from './lib/api'
import type { Mode, WrappedResponse } from './lib/types'

const DEFAULT_MODES: Mode[] = ['live_sets', 'combined']

export default function App() {
  const [mode, setMode] = useState<Mode>('live_sets')
  const [availableModes, setAvailableModes] = useState<Mode[]>(DEFAULT_MODES)
  const [data, setData] = useState<WrappedResponse | null>(null)
  const [error, setError] = useState<string | null>(null)
  const [loading, setLoading] = useState(true)
  const [shareOpen, setShareOpen] = useState(false)

  useEffect(() => {
    let cancelled = false
    fetchHealth()
      .then((health) => {
        if (cancelled) return
        const modes =
          health.available_modes?.length > 0 ? health.available_modes : DEFAULT_MODES
        setAvailableModes(modes)
        setMode((current) => (modes.includes(current) ? current : modes[0]))
      })
      .catch(() => {
        if (!cancelled) setAvailableModes(DEFAULT_MODES)
      })
    return () => {
      cancelled = true
    }
  }, [])

  useEffect(() => {
    let cancelled = false
    setLoading(true)
    setError(null)
    fetchWrapped(mode)
      .then((payload) => {
        if (!cancelled) setData(payload)
      })
      .catch((err: Error) => {
        if (!cancelled) {
          setData(null)
          setError(err.message)
        }
      })
      .finally(() => {
        if (!cancelled) setLoading(false)
      })
    return () => {
      cancelled = true
    }
  }, [mode])

  return (
    <MotionConfig reducedMotion="user">
      <div className="relative min-h-screen overflow-x-hidden">
        <Atmosphere />

        <header className="relative mx-auto flex w-full max-w-5xl flex-col gap-8 px-5 pb-6 pt-10 sm:pt-14">
          <div className="flex items-center justify-between gap-4">
            <p className="text-xs font-semibold uppercase tracking-[0.28em] text-fog">
              Year in review
            </p>
            <p className="text-xs text-fog/80">EDM · YouTube · Spotify</p>
          </div>

          <motion.div
            initial={{ opacity: 0, y: 18 }}
            animate={{ opacity: 1, y: 0 }}
            transition={{ duration: 0.7, ease: [0.22, 1, 0.36, 1] }}
            className="max-w-3xl"
          >
            <h1 className="font-display text-[clamp(2.5rem,12vw,4.5rem)] font-extrabold leading-[0.95] tracking-tight text-paper sm:text-7xl">
              2026 Music
              <span className="block pr-1 text-acid">Wrapped</span>
            </h1>
            <p className="mt-5 max-w-xl text-base text-fog sm:text-lg">
              Your festival booths, boiler rooms, and late-night queues — scored from YouTube
              and Spotify listening.
            </p>
          </motion.div>

          <div className="flex flex-col gap-4 sm:flex-row sm:items-center sm:justify-between">
            <ModeToggle mode={mode} onChange={setMode} availableModes={availableModes} />
            <button
              type="button"
              disabled={!data || loading}
              onClick={() => setShareOpen(true)}
              className="shrink-0 rounded-full border border-acid/40 bg-acid/10 px-5 py-2.5 text-xs font-bold tracking-wide text-acid transition enabled:hover:bg-acid enabled:hover:text-ink disabled:cursor-not-allowed disabled:opacity-40"
            >
              Share stories
            </button>
          </div>
        </header>

        <main>
          <AnimatePresence mode="wait">
            {loading && (
              <motion.p
                key="loading"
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
                initial={{ opacity: 0, y: 12 }}
                animate={{ opacity: 1, y: 0 }}
                exit={{ opacity: 0 }}
                className="mx-auto max-w-xl px-5 py-16 text-center"
              >
                <p className="font-display text-2xl font-bold text-ember">Nothing to unwrap yet</p>
                <p className="mt-3 text-fog">{error}</p>
                <pre className="mt-6 overflow-x-auto rounded-xl border border-white/10 bg-black/40 p-4 text-left text-xs text-acid">
                  {`cd backend
python -m venv .venv && source .venv/bin/activate
pip install -r requirements.txt
python -m ingest --fixture
uvicorn app.main:app --reload --port 8000`}
                </pre>
              </motion.div>
            )}

            {!loading && data && (
              <motion.div
                key={`${mode}-story`}
                initial={{ opacity: 0 }}
                animate={{ opacity: 1 }}
                exit={{ opacity: 0 }}
                transition={{ duration: 0.35 }}
              >
                <WrappedStory data={data} mode={mode} />
              </motion.div>
            )}
          </AnimatePresence>
        </main>

        <footer className="mx-auto max-w-5xl px-5 py-12 text-sm text-fog/70">
          Built for local Takeout / Spotify export → enrich → wrap. Drop YouTube history at{' '}
          <code className="text-fog">data/watch-history.json</code> and Spotify JSON under{' '}
          <code className="text-fog">data/spotify/</code>.
        </footer>

        {data && (
          <ShareStories
            open={shareOpen}
            onClose={() => setShareOpen(false)}
            data={data}
            mode={mode}
          />
        )}
      </div>
    </MotionConfig>
  )
}
