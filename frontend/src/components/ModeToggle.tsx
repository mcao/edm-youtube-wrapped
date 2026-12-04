import { motion } from 'framer-motion'
import type { Mode } from '../lib/types'

const OPTIONS: { id: Mode; label: string }[] = [
  { id: 'live_sets', label: 'YouTube Live Sets Only' },
  { id: 'combined', label: 'Live Sets + YT Music' },
]

export function ModeToggle({
  mode,
  onChange,
}: {
  mode: Mode
  onChange: (mode: Mode) => void
}) {
  return (
    <div
      role="tablist"
      aria-label="Listening mode"
      className="relative mx-auto flex w-full max-w-xl rounded-full border border-white/10 bg-black/35 p-1 backdrop-blur-md"
    >
      {OPTIONS.map((opt) => {
        const active = mode === opt.id
        return (
          <button
            key={opt.id}
            role="tab"
            aria-selected={active}
            onClick={() => onChange(opt.id)}
            className={`relative z-10 flex-1 rounded-full px-3 py-2.5 text-center text-xs font-semibold tracking-wide transition-colors sm:text-sm ${
              active ? 'text-ink' : 'text-fog hover:text-paper'
            }`}
          >
            {active && (
              <motion.span
                layoutId="mode-pill"
                className="absolute inset-0 -z-10 rounded-full bg-acid shadow-[0_0_24px_rgba(214,255,60,0.25)]"
                transition={{ type: 'spring', stiffness: 380, damping: 32 }}
              />
            )}
            {opt.label}
          </button>
        )
      })}
    </div>
  )
}
