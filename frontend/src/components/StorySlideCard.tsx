import { DEFAULT_WRAPPED_YEAR } from '../lib/format'
import type { StorySlide } from '../lib/storySlides'
import type { Mode } from '../lib/types'

function defaultSlideFooter(mode: Mode | undefined, year: number): string {
  if (mode === 'all') return `EDM · YouTube + Spotify · ${year}`
  if (mode === 'spotify') return `EDM · Spotify · ${year}`
  return `EDM · YouTube · ${year}`
}

function accentFontClass(slide: StorySlide): string {
  const accent = slide.accent ?? ''
  const longestWord = Math.max(0, ...accent.split(/\s+/).map((w) => w.length))

  if (slide.kind === 'top_artist' && slide.sections?.length) {
    return accent.length > 22 ? 'mt-3 text-2xl' : 'mt-3 text-[1.75rem]'
  }
  if (slide.kind === 'top_set') {
    if (accent.length > 34) return 'mt-5 text-[1.4rem] leading-[1.12]'
    if (accent.length > 22) return 'mt-6 text-[1.6rem] leading-[1.1]'
    return 'mt-6 text-3xl'
  }
  if (slide.kind === 'rhythm' || longestWord >= 8) {
    if (longestWord >= 10 || accent.length > 24) return 'mt-6 text-[1.35rem]'
    if (longestWord >= 8) return 'mt-6 text-2xl'
    return 'mt-6 text-3xl'
  }
  if (accent.length > 28) return 'mt-7 text-3xl'
  return 'mt-8 text-4xl'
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
  const isCompactCard =
    (slide.kind === 'hours' && (slide.stats?.length ?? 0) >= 3) ||
    slide.kind === 'recap' ||
    (slide.kind === 'top_artist' && (slide.sections?.length ?? 0) > 0) ||
    (slide.kind === 'genres' && Boolean(slide.ranks?.some((r) => Boolean(r.subtext))))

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

      <header className="relative z-10 flex items-center justify-between px-6 pt-5">
        <p className="text-[10px] font-semibold uppercase tracking-[0.24em] text-fog">
          Music Wrapped
        </p>
        <p className="text-[10px] font-medium text-fog">
          {index + 1}/{total}
        </p>
      </header>

      <div
        className={`relative z-10 flex min-h-0 flex-1 flex-col justify-between px-6 ${
          isCompactCard ? 'pb-4 pt-4' : 'pb-6 pt-8'
        }`}
      >
        <div className="min-w-0">
          <p className="mb-2 text-xs font-semibold uppercase tracking-[0.22em] text-acid">
            {slide.eyebrow}
          </p>
          <h3 className="font-display text-[1.55rem] font-extrabold leading-[1.05] tracking-tight text-paper">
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
              className={`break-words font-display font-extrabold leading-[1.05] tracking-tight text-acid ${accentFontClass(slide)}`}
            >
              {slide.accent}
            </p>
          )}

          {slide.lines && slide.lines.length > 0 && (
            <ul
              className={
                slide.kind === 'recap'
                  ? 'mt-3 space-y-1'
                  : slide.kind === 'top_artist' && slide.sections?.length
                    ? 'mt-1.5 space-y-0.5'
                    : slide.kind === 'hours' && (slide.stats?.length ?? 0) >= 3
                      ? 'mt-2 space-y-1'
                      : 'mt-4 space-y-1.5'
              }
            >
              {slide.lines.map((line, i) => (
                <li
                  key={`${line}-${i}`}
                  className={
                    slide.kind === 'recap'
                      ? 'truncate text-xs text-fog'
                      : slide.kind === 'top_artist' && slide.sections?.length
                        ? 'text-xs font-medium text-fog'
                        : 'text-sm text-fog'
                  }
                >
                  {line}
                </li>
              ))}
            </ul>
          )}

          {slide.sections && slide.sections.length > 0 && (
            <div className="mt-3.5 space-y-3">
              {slide.sections.map((section) => (
                <div key={section.heading}>
                  <p className="mb-1 text-[10px] font-semibold uppercase tracking-[0.18em] text-acid/85">
                    {section.heading}
                  </p>
                  <ul className="space-y-1">
                    {section.items.map((item, itemIdx) => (
                      <li
                        key={`${section.heading}-${item.primary}-${itemIdx}`}
                        className="flex items-baseline justify-between gap-2 border-b border-white/8 pb-1 text-[11px]"
                      >
                        <span
                          title={item.primary}
                          className="min-w-0 truncate font-medium text-paper"
                        >
                          {item.primary}
                        </span>
                        {item.secondary && (
                          <span className="shrink-0 font-semibold text-fog">{item.secondary}</span>
                        )}
                      </li>
                    ))}
                  </ul>
                </div>
              ))}
            </div>
          )}

          {slide.stats && (
            <dl
              className={`grid ${
                slide.stats.length >= 3
                  ? slide.kind === 'recap'
                    ? 'mt-3.5 grid-cols-2 gap-x-3 gap-y-2.5'
                    : 'mt-5 grid-cols-2 gap-x-3 gap-y-3.5'
                  : slide.kind === 'rhythm' && slide.stats.length > 1
                    ? 'mt-7 grid-cols-2 gap-4'
                    : 'mt-7 grid-cols-1 gap-4'
              }`}
            >
              {slide.stats.map((stat) => (
                <div key={stat.label} className="min-w-0 border-l border-white/12 pl-2.5">
                  <dt className="text-[10px] uppercase tracking-[0.1em] text-fog">{stat.label}</dt>
                  <dd
                    className={`mt-0.5 truncate font-display font-bold text-paper ${
                      slide.kind === 'rhythm'
                        ? 'text-xl'
                        : slide.kind === 'recap'
                          ? 'text-xl'
                          : (slide.stats?.length ?? 0) >= 3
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
            <ol
              className={
                slide.ranks.some((r) => Boolean(r.subtext))
                  ? 'mt-4 space-y-2'
                  : 'mt-7 space-y-3'
              }
            >
              {slide.ranks.map((row) => (
                <li
                  key={`${row.rank}-${row.primary}`}
                  className="grid grid-cols-[1.85rem_1fr_auto] items-baseline gap-x-2 border-b border-white/10 pb-1.5"
                >
                  <span className="font-display text-lg font-bold text-acid/90">
                    {String(row.rank).padStart(2, '0')}
                  </span>
                  <div className="min-w-0">
                    <span
                      title={row.primary}
                      className="block truncate text-[13px] font-semibold leading-tight text-paper"
                    >
                      {row.primary}
                    </span>
                    {row.subtext && (
                      <span
                        title={row.subtext}
                        className="mt-0.5 block truncate text-[10px] leading-tight text-fog/85"
                      >
                        {row.subtext}
                      </span>
                    )}
                  </div>
                  {row.secondary && (
                    <span className="text-xs font-medium text-fog">{row.secondary}</span>
                  )}
                </li>
              ))}
            </ol>
          )}
        </div>

        <footer
          className={`flex items-end justify-between gap-3 border-t border-white/10 ${
            isCompactCard ? 'mt-3 pt-2.5' : 'mt-6 pt-3.5'
          }`}
        >
          <p className="truncate text-xs text-fog">
            {slide.footnote || defaultSlideFooter(mode, year)}
          </p>
          <p className="shrink-0 font-display text-sm font-bold tracking-tight text-paper">
            Wrapped<span className="text-acid">.</span>
          </p>
        </footer>
      </div>
    </article>
  )
}
