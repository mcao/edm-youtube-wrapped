import { DEFAULT_WRAPPED_YEAR } from '../lib/format'
import type { StorySlide } from '../lib/storySlides'
import type { Mode } from '../lib/types'

function defaultSlideFooter(mode: Mode | undefined, year: number): string {
  if (mode === 'all') return `EDM · YouTube + Spotify · ${year}`
  if (mode === 'spotify') return `EDM · Spotify · ${year}`
  return `EDM · YouTube · ${year}`
}

/** Visual story card — 9:16 social frame, matches dashboard palette. */
export function StorySlideCard({
  slide,
  index,
  total,
  year = DEFAULT_WRAPPED_YEAR,
  mode,
}: {
  slide: StorySlide
  index: number
  total: number
  year?: number
  mode?: Mode
}) {
  return (
    <article
      data-story-slide={slide.id}
      className="story-slide relative flex aspect-[9/16] w-full flex-col overflow-hidden rounded-2xl border border-white/10 bg-ink text-paper shadow-[0_24px_80px_rgba(0,0,0,0.45)]"
      style={{
        backgroundImage:
          'radial-gradient(120% 80% at 12% -8%, #1a2233 0%, transparent 55%), radial-gradient(90% 70% at 92% 8%, #2a1a16 0%, transparent 50%), radial-gradient(70% 55% at 50% 108%, #12241f 0%, #0a0c10 72%)',
      }}
    >
      <div
        aria-hidden
        className="pointer-events-none absolute -left-10 top-16 h-40 w-40 rounded-full bg-[radial-gradient(circle,rgba(214,255,60,0.22),transparent_70%)] blur-xl"
      />
      <div
        aria-hidden
        className="pointer-events-none absolute -right-8 top-[38%] h-44 w-44 rounded-full bg-[radial-gradient(circle,rgba(255,107,74,0.18),transparent_70%)] blur-xl"
      />
      <div
        aria-hidden
        className="pointer-events-none absolute inset-0 opacity-[0.06] mix-blend-overlay"
        style={{
          backgroundImage:
            'url("data:image/svg+xml,%3Csvg viewBox=\'0 0 200 200\' xmlns=\'http://www.w3.org/2000/svg\'%3E%3Cfilter id=\'n\'%3E%3CfeTurbulence type=\'fractalNoise\' baseFrequency=\'0.85\' numOctaves=\'4\' stitchTiles=\'stitch\'/%3E%3C/filter%3E%3Crect width=\'100%25\' height=\'100%25\' filter=\'url(%23n)\'/%3E%3C/svg%3E")',
        }}
      />

      <header className="relative z-10 flex items-center justify-between px-6 pt-6">
        <p className="text-[10px] font-semibold uppercase tracking-[0.24em] text-fog">
          Music Wrapped
        </p>
        <p className="text-[10px] font-medium text-fog">
          {index + 1}/{total}
        </p>
      </header>

      <div
        className={`relative z-10 flex flex-1 flex-col justify-between px-6 ${
          slide.kind === 'hours' && (slide.stats?.length ?? 0) >= 3
            ? 'pb-4 pt-5'
            : 'pb-7 pt-10'
        }`}
      >
        <div>
          <p className="mb-2.5 text-xs font-semibold uppercase tracking-[0.22em] text-acid">
            {slide.eyebrow}
          </p>
          <h3 className="font-display text-[1.65rem] font-extrabold leading-[1.05] tracking-tight text-paper">
            {slide.title}
          </h3>

          {slide.kind === 'hours' && slide.accent && (
            <p
              className={`font-display font-extrabold leading-none tracking-tight text-acid ${
                (slide.stats?.length ?? 0) >= 3 ? 'mt-4 text-5xl' : 'mt-8 text-7xl'
              }`}
            >
              {slide.accent}
            </p>
          )}

          {slide.kind !== 'hours' && slide.accent && (
            <p
              className={`mt-8 font-display font-extrabold leading-[1.05] tracking-tight text-acid ${
                slide.accent.length > 28 ? 'text-3xl' : 'text-4xl'
              }`}
            >
              {slide.accent}
            </p>
          )}

          {slide.lines && slide.lines.length > 0 && (
            <ul
              className={
                slide.kind === 'recap' && slide.lines.length > 3
                  ? 'mt-4 space-y-1.5'
                  : slide.kind === 'hours' && (slide.stats?.length ?? 0) >= 3
                    ? 'mt-2 space-y-1'
                    : 'mt-5 space-y-2'
              }
            >
              {slide.lines.map((line, i) => (
                <li
                  key={`${line}-${i}`}
                  className={
                    slide.kind === 'recap' && slide.lines && slide.lines.length > 3
                      ? 'truncate text-xs text-fog sm:text-sm'
                      : 'text-sm text-fog sm:text-base'
                  }
                >
                  {line}
                </li>
              ))}
            </ul>
          )}

          {slide.stats && (
            <dl
              className={`grid ${
                slide.stats.length >= 3
                  ? 'mt-5 grid-cols-2 gap-x-3 gap-y-3.5'
                  : slide.kind === 'rhythm' && slide.stats.length > 1
                    ? 'mt-8 grid-cols-2 gap-4'
                    : 'mt-8 grid-cols-1 gap-4'
              }`}
            >
              {slide.stats.map((stat) => (
                <div key={stat.label} className="border-l border-white/12 pl-2.5">
                  <dt className="text-[10px] uppercase tracking-[0.1em] text-fog">{stat.label}</dt>
                  <dd
                    className={`mt-0.5 font-display font-bold text-paper ${
                      slide.kind === 'rhythm' || (slide.stats?.length ?? 0) >= 3
                        ? 'text-2xl'
                        : 'text-3xl'
                    }`}
                  >
                    {stat.value}
                  </dd>
                </div>
              ))}
            </dl>
          )}

          {slide.ranks && (
            <ol className="mt-8 space-y-3">
              {slide.ranks.map((row) => (
                <li
                  key={`${row.rank}-${row.primary}`}
                  className="grid grid-cols-[2rem_1fr_auto] items-baseline gap-2 border-b border-white/10 pb-2"
                >
                  <span className="font-display text-xl font-bold text-acid/90">
                    {String(row.rank).padStart(2, '0')}
                  </span>
                  <span title={row.primary} className="truncate text-sm font-semibold text-paper">
                    {row.primary}
                  </span>
                  {row.secondary && (
                    <span className="text-xs text-fog">{row.secondary}</span>
                  )}
                </li>
              ))}
            </ol>
          )}
        </div>

        <footer
          className={`flex items-end justify-between gap-3 border-t border-white/10 ${
            slide.kind === 'hours' && (slide.stats?.length ?? 0) >= 3
              ? 'mt-4 pt-3'
              : 'mt-8 pt-4'
          }`}
        >
          <p className="text-xs text-fog">{slide.footnote || defaultSlideFooter(mode, year)}</p>
          <p className="font-display text-sm font-bold tracking-tight text-paper">
            Wrapped<span className="text-acid">.</span>
          </p>
        </footer>
      </div>
    </article>
  )
}
