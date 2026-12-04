import { AnimatePresence, motion } from 'framer-motion'
import { useEffect, useId, useRef, useState } from 'react'
import { downloadElementPng, slideFilename } from '../lib/exportImage'
import { resolveWrappedYear } from '../lib/format'
import { buildStorySlides } from '../lib/storySlides'
import type { Mode, WrappedResponse } from '../lib/types'
import { StorySlideCard } from './StorySlideCard'

function ShareStoriesDialog({
  onClose,
  data,
  mode,
}: {
  onClose: () => void
  data: WrappedResponse
  mode: Mode
}) {
  const year = resolveWrappedYear(data.summary.year)
  const slides = buildStorySlides(data, mode)
  const [index, setIndex] = useState(0)
  const [busy, setBusy] = useState<'one' | 'all' | null>(null)
  const [status, setStatus] = useState<string | null>(null)
  const exportRefs = useRef<(HTMLDivElement | null)[]>([])
  const titleId = useId()
  const active = slides[index]

  useEffect(() => {
    const onKey = (e: KeyboardEvent) => {
      if (e.key === 'Escape') onClose()
      if (e.key === 'ArrowRight') setIndex((i) => Math.min(slides.length - 1, i + 1))
      if (e.key === 'ArrowLeft') setIndex((i) => Math.max(0, i - 1))
    }
    window.addEventListener('keydown', onKey)
    const prev = document.body.style.overflow
    document.body.style.overflow = 'hidden'
    return () => {
      window.removeEventListener('keydown', onKey)
      document.body.style.overflow = prev
    }
  }, [onClose, slides.length])

  async function exportCurrent() {
    const node = exportRefs.current[index]
    if (!node || !active) return
    setBusy('one')
    setStatus(null)
    try {
      await downloadElementPng(node, slideFilename(active.id, index, year))
      setStatus('PNG saved')
    } catch (err) {
      setStatus(err instanceof Error ? err.message : 'Export failed')
    } finally {
      setBusy(null)
    }
  }

  async function exportAll() {
    setBusy('all')
    setStatus(null)
    try {
      for (let i = 0; i < slides.length; i += 1) {
        const node = exportRefs.current[i]
        const slide = slides[i]
        if (!node || !slide) continue
        await downloadElementPng(node, slideFilename(slide.id, i, year))
        await new Promise((r) => setTimeout(r, 160))
      }
      setStatus(`Saved ${slides.length} PNGs`)
    } catch (err) {
      setStatus(err instanceof Error ? err.message : 'Export failed')
    } finally {
      setBusy(null)
    }
  }

  function printSlides() {
    document.documentElement.classList.add('printing-stories')
    const cleanup = () => {
      document.documentElement.classList.remove('printing-stories')
      window.removeEventListener('afterprint', cleanup)
    }
    window.addEventListener('afterprint', cleanup)
    window.print()
    // Safari / some browsers may not fire afterprint reliably
    window.setTimeout(cleanup, 1000)
  }

  return (
    <motion.div
      className="share-stories-root fixed inset-0 z-50 flex items-end justify-center sm:items-center"
      initial={{ opacity: 0 }}
      animate={{ opacity: 1 }}
      exit={{ opacity: 0 }}
      role="dialog"
      aria-modal="true"
      aria-labelledby={titleId}
    >
      <button
        type="button"
        className="absolute inset-0 bg-black/70 backdrop-blur-sm print:hidden"
        aria-label="Close share stories"
        onClick={onClose}
      />

      <motion.div
        initial={{ opacity: 0, y: 28, scale: 0.98 }}
        animate={{ opacity: 1, y: 0, scale: 1 }}
        exit={{ opacity: 0, y: 16, scale: 0.98 }}
        transition={{ duration: 0.35, ease: [0.22, 1, 0.36, 1] }}
        className="share-stories-panel relative z-10 flex max-h-[min(94vh,920px)] w-full max-w-lg flex-col overflow-hidden rounded-t-3xl border border-white/10 bg-ink-soft shadow-2xl sm:mx-4 sm:rounded-3xl print:hidden"
      >
        <div className="flex items-start justify-between gap-4 border-b border-white/10 px-5 py-4">
          <div>
            <p className="text-xs font-semibold uppercase tracking-[0.22em] text-acid">Share</p>
            <h2 id={titleId} className="font-display text-2xl font-extrabold text-paper">
              Story slides
            </h2>
            <p className="mt-1 text-sm text-fog">
              Vertical 9:16 cards for IG / Discord — PNG or print.
            </p>
          </div>
          <button
            type="button"
            onClick={onClose}
            className="rounded-full border border-white/15 px-3 py-1.5 text-xs font-semibold text-fog hover:border-white/30 hover:text-paper focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-acid focus-visible:ring-offset-2 focus-visible:ring-offset-ink-soft"
          >
            Close
          </button>
        </div>

        <div className="flex items-center justify-between gap-3 px-5 py-3">
          <button
            type="button"
            disabled={index === 0}
            onClick={() => setIndex((i) => Math.max(0, i - 1))}
            className="rounded-full border border-white/15 px-3 py-1.5 text-xs font-semibold text-fog enabled:hover:border-white/30 enabled:hover:text-paper focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-acid focus-visible:ring-offset-2 focus-visible:ring-offset-ink-soft disabled:opacity-35"
          >
            Prev
          </button>
          <div className="flex flex-wrap justify-center gap-1.5">
            {slides.map((s, i) => (
              <button
                key={s.id}
                type="button"
                aria-label={`Go to slide ${i + 1}`}
                aria-current={i === index}
                onClick={() => setIndex(i)}
                className={`h-1.5 w-1.5 rounded-full transition focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-acid ${
                  i === index ? 'scale-125 bg-acid' : 'bg-white/25 hover:bg-white/45'
                }`}
              />
            ))}
          </div>
          <button
            type="button"
            disabled={index >= slides.length - 1}
            onClick={() => setIndex((i) => Math.min(slides.length - 1, i + 1))}
            className="rounded-full border border-white/15 px-3 py-1.5 text-xs font-semibold text-fog enabled:hover:border-white/30 enabled:hover:text-paper focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-acid focus-visible:ring-offset-2 focus-visible:ring-offset-ink-soft disabled:opacity-35"
          >
            Next
          </button>
        </div>

        <div className="share-stories-stage relative mx-auto w-full max-w-[320px] flex-1 overflow-y-auto px-5 pb-2">
          <AnimatePresence mode="wait">
            <motion.div
              key={active?.id ?? index}
              initial={{ opacity: 0, x: 18 }}
              animate={{ opacity: 1, x: 0 }}
              exit={{ opacity: 0, x: -18 }}
              transition={{ duration: 0.28 }}
            >
              {active && (
                <StorySlideCard
                  slide={active}
                  index={index}
                  total={slides.length}
                  year={year}
                  mode={mode}
                />
              )}
            </motion.div>
          </AnimatePresence>
        </div>

        <div className="share-stories-actions shrink-0 space-y-3 border-t border-white/10 px-5 py-4">
          <div className="flex flex-wrap gap-2">
            <button
              type="button"
              disabled={busy !== null}
              onClick={exportCurrent}
              className="rounded-full bg-acid px-4 py-2.5 text-xs font-bold tracking-wide text-ink shadow-[0_0_24px_rgba(214,255,60,0.22)] focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-acid focus-visible:ring-offset-2 focus-visible:ring-offset-ink-soft disabled:opacity-50"
            >
              {busy === 'one' ? 'Saving…' : 'Download PNG'}
            </button>
            <button
              type="button"
              disabled={busy !== null}
              onClick={exportAll}
              className="rounded-full border border-acid/40 bg-acid/10 px-4 py-2.5 text-xs font-semibold tracking-wide text-acid focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-acid focus-visible:ring-offset-2 focus-visible:ring-offset-ink-soft disabled:opacity-50"
            >
              {busy === 'all' ? 'Saving all…' : 'Download all'}
            </button>
            <button
              type="button"
              disabled={busy !== null}
              onClick={printSlides}
              className="rounded-full border border-white/15 px-4 py-2.5 text-xs font-semibold tracking-wide text-fog hover:border-white/30 hover:text-paper focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-acid focus-visible:ring-offset-2 focus-visible:ring-offset-ink-soft disabled:opacity-50"
            >
              Print / PDF
            </button>
          </div>
          <p className="min-h-4 text-xs text-fog" aria-live="polite">
            {status ?? '\u00a0'}
          </p>
        </div>
      </motion.div>

      {/* Capture + print targets (off-screen on screen, full layout in print) */}
      <div className="share-export-bank" aria-hidden="false">
        {slides.map((slide, i) => (
          <div
            key={`export-${slide.id}`}
            className="share-export-slide"
            ref={(el) => {
              exportRefs.current[i] = el
            }}
          >
            <StorySlideCard
              slide={slide}
              index={i}
              total={slides.length}
              year={year}
              mode={mode}
            />
          </div>
        ))}
      </div>
    </motion.div>
  )
}

export function ShareStories({
  open,
  onClose,
  data,
  mode,
}: {
  open: boolean
  onClose: () => void
  data: WrappedResponse
  mode: Mode
}) {
  return (
    <AnimatePresence>
      {open && (
        <ShareStoriesDialog
          key={`${mode}:${data.summary.year ?? 'default'}`}
          onClose={onClose}
          data={data}
          mode={mode}
        />
      )}
    </AnimatePresence>
  )
}
