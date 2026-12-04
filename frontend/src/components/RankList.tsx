import { motion } from 'framer-motion'
import { useState, type ReactNode } from 'react'

export interface RankListItem {
  key: string
  rank: number
  primary: ReactNode
  primaryTitle?: string
  leading?: ReactNode
  secondary?: ReactNode
  meta?: ReactNode
  details?: ReactNode
}

export function RankList({
  items,
  initialLimit,
  expandLabel,
}: {
  items: RankListItem[]
  initialLimit?: number
  expandLabel?: string
}) {
  const [expanded, setExpanded] = useState(false)
  const canExpand = Boolean(initialLimit && items.length > initialLimit)
  const visibleItems =
    canExpand && !expanded && initialLimit ? items.slice(0, initialLimit) : items

  return (
    <div>
      <ol className="space-y-3">
        {visibleItems.map((item, i) => {
          const tooltip =
            item.primaryTitle ?? (typeof item.primary === 'string' ? item.primary : undefined)
          return (
            <motion.li
              key={item.key}
              initial={{ opacity: 0, x: -12 }}
              whileInView={{ opacity: 1, x: 0 }}
              viewport={{ once: true, amount: 0.2 }}
              transition={{ delay: Math.min(i, 8) * 0.04, duration: 0.3 }}
              className="border-b border-white/8 py-3"
            >
              <div className="grid grid-cols-[2.5rem_1fr_auto] items-center gap-3 sm:grid-cols-[3rem_1fr_auto]">
                <span className="font-display text-2xl font-bold text-acid/90 sm:text-3xl">
                  {String(item.rank).padStart(2, '0')}
                </span>
                <div className="flex min-w-0 items-center gap-3">
                  {item.leading && <div className="shrink-0">{item.leading}</div>}
                  <div className="min-w-0 flex-1">
                    <div
                      title={tooltip}
                      className="break-words text-base font-semibold leading-snug text-paper sm:text-lg"
                    >
                      {item.primary}
                    </div>
                    {item.secondary && (
                      <div className="mt-1 flex flex-wrap items-center gap-2 text-sm text-fog">
                        {item.secondary}
                      </div>
                    )}
                  </div>
                </div>
                {item.meta && (
                  <div className="shrink-0 text-right text-sm text-fog">{item.meta}</div>
                )}
              </div>
              {item.details && (
                <div className="mt-3 pl-[3.25rem] sm:pl-[3.75rem]">{item.details}</div>
              )}
            </motion.li>
          )
        })}
      </ol>

      {canExpand && initialLimit && (
        <div className="mt-4 flex justify-center sm:justify-start">
          <button
            type="button"
            aria-expanded={expanded}
            onClick={() => setExpanded((prev) => !prev)}
            className="inline-flex items-center gap-1.5 rounded-full border border-white/15 bg-white/[0.04] px-4 py-1.5 text-xs font-semibold tracking-wide text-fog transition hover:border-acid/50 hover:bg-acid/10 hover:text-acid focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-acid focus-visible:ring-offset-2 focus-visible:ring-offset-ink"
          >
            {expanded
              ? `Show top ${initialLimit}`
              : expandLabel ?? `+ Expand to top ${items.length}`}
          </button>
        </div>
      )}
    </div>
  )
}

export function Chip({
  children,
  tone = 'neutral',
}: {
  children: ReactNode
  tone?: 'neutral' | 'acid' | 'ember' | 'teal'
}) {
  const tones = {
    neutral: 'border-white/20 bg-white/8 text-paper',
    acid: 'border-acid/35 bg-acid/10 text-acid',
    ember: 'border-ember/40 bg-ember/12 text-ember',
    teal: 'border-teal/35 bg-teal/10 text-teal',
  }
  return (
    <span
      className={`inline-flex max-w-full rounded-md border px-2 py-0.5 text-xs font-medium tracking-wide ${tones[tone]}`}
    >
      {children}
    </span>
  )
}
