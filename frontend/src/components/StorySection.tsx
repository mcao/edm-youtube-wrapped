import { motion } from 'framer-motion'
import type { ReactNode } from 'react'

export function StorySection({
  eyebrow,
  title,
  subtitle,
  children,
}: {
  eyebrow?: string
  title: string
  subtitle?: string
  children: ReactNode
}) {
  return (
    <motion.section
      initial={{ opacity: 0, y: 36 }}
      whileInView={{ opacity: 1, y: 0 }}
      viewport={{ once: true, amount: 0.25 }}
      transition={{ duration: 0.55, ease: [0.22, 1, 0.36, 1] }}
      className="mx-auto w-full max-w-5xl px-5 py-16 sm:py-20"
    >
      <div className="mb-8 max-w-2xl">
        {eyebrow && (
          <p className="mb-3 text-xs font-semibold uppercase tracking-[0.22em] text-acid">
            {eyebrow}
          </p>
        )}
        <h2 className="font-display text-3xl font-extrabold leading-tight tracking-tight text-paper sm:text-4xl">
          {title}
        </h2>
        {subtitle && <p className="mt-3 text-base text-fog sm:text-lg">{subtitle}</p>}
      </div>
      {children}
    </motion.section>
  )
}
