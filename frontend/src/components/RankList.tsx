import { motion } from 'framer-motion'
import type { ReactNode } from 'react'

export interface RankListItem {
  key: string
  rank: number
  primary: ReactNode
  primaryTitle?: string
  leading?: ReactNode
  secondary?: ReactNode
  meta?: ReactNode
}

export function RankList({ items }: { items: RankListItem[] }) {
  return (
    <ol className="space-y-3">
      {items.map((item, i) => {
        const tooltip =
          item.primaryTitle ?? (typeof item.primary === 'string' ? item.primary : undefined)
        return (
          <motion.li
            key={item.key}
            initial={{ opacity: 0, x: -12 }}
            whileInView={{ opacity: 1, x: 0 }}
            viewport={{ once: true, amount: 0.4 }}
            transition={{ delay: i * 0.05, duration: 0.35 }}
            className="grid grid-cols-[2.5rem_1fr_auto] items-center gap-3 border-b border-white/8 py-3 sm:grid-cols-[3rem_1fr_auto]"
          >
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
          </motion.li>
        )
      })}
    </ol>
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
