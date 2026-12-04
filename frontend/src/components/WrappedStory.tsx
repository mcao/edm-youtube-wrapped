import { motion } from 'framer-motion'
import { useState } from 'react'
import {
  badgeLabel,
  formatCount,
  formatDuration,
  formatHours,
  formatListens,
  formatPlays,
  formatRemixLabel,
  isCrossPlatformSources,
  normalizeSources,
  resolveWrappedYear,
  sourceLabel,
} from '../lib/format'
import type { Mode, SongBadge, WrappedResponse } from '../lib/types'
import { GenreChart } from './GenreChart'
import { ListeningTimeline } from './ListeningTimeline'
import { Chip, RankList } from './RankList'
import { StorySection } from './StorySection'

function songBadgeTone(badge: SongBadge) {
  if (badge === 'yt_music') return 'teal' as const
  if (badge === 'both' || badge === 'all') return 'ember' as const
  if (badge === 'spotify') return 'teal' as const
  return 'acid' as const
}

function sourceChipTone(source: string) {
  if (source === 'yt_music' || source === 'spotify') return 'teal' as const
  return 'acid' as const
}

function SourceBadges({ sources, keyPrefix }: { sources: readonly string[]; keyPrefix: string }) {
  const normalized = normalizeSources(sources)
  const crossPlatform = isCrossPlatformSources(normalized)

  return (
    <>
      {normalized.map((s) => (
        <Chip key={`${keyPrefix}-${s}`} tone={sourceChipTone(s)}>
          {sourceLabel(s)}
        </Chip>
      ))}
      {crossPlatform && <Chip tone="ember">Cross-platform</Chip>}
    </>
  )
}

function hoursEyebrow(mode: Mode): string {
  if (mode === 'all') return 'All platforms'
  return 'Your year'
}

function hoursSubtitle(mode: Mode, year: number): string {
  if (mode === 'all') {
    return `YouTube Live Sets + Songs + Spotify — your complete ${year} listening picture.`
  }
  if (mode === 'spotify') {
    return 'Spotify streaming history only — ms-accurate plays from your privacy export.'
  }
  if (mode === 'live_sets') {
    return `Live sets only — the long-form nights that defined ${year}.`
  }
  return 'Live sets plus song-like YouTube plays — full listening picture.'
}

function artistSubtitle(mode: Mode): string {
  if (mode === 'all') return 'Unified across YouTube live sets, songs, and Spotify streams.'
  if (mode === 'spotify') return 'From your Spotify privacy streaming history.'
  if (mode === 'combined') return 'From set tracklists and song-like YouTube plays.'
  return 'Pulled from the tracklists inside your live sets.'
}

function songSubtitle(mode: Mode): string {
  if (mode === 'all') return 'Matched across YouTube live sets, songs, and Spotify plays.'
  if (mode === 'spotify') return 'Counted from Spotify plays — not merged with YouTube yet.'
  return 'Where each track showed up in your year.'
}

function rhythmSubtitle(mode: Mode, year: number): string {
  if (mode === 'all') {
    return `How your ${year} YouTube and Spotify listening rose and peaked month by month.`
  }
  if (mode === 'spotify') {
    return `How your ${year} Spotify streams rose and peaked month by month.`
  }
  if (mode === 'live_sets') {
    return `How your ${year} live-set sessions unfolded across the calendar.`
  }
  return `How your ${year} live sets and tracks unfolded month by month.`
}

function SetThumbnail({ url }: { url: string | null }) {
  const [failed, setFailed] = useState(false)

  if (!url || failed) {
    return (
      <div
        aria-hidden="true"
        className="flex h-11 w-[4.8rem] items-center justify-center rounded-lg border border-white/10 bg-white/5 text-xs font-semibold tracking-wider text-fog sm:h-12 sm:w-[5.25rem]"
      >
        SET
      </div>
    )
  }

  return (
    <div className="h-11 w-[4.8rem] overflow-hidden rounded-lg border border-white/10 bg-white/5 sm:h-12 sm:w-[5.25rem]">
      <img
        src={url}
        alt=""
        loading="lazy"
        onError={() => setFailed(true)}
        className="h-full w-full object-cover"
      />
    </div>
  )
}

function EmptyListMessage({ message }: { message: string }) {
  return (
    <p className="rounded-xl border border-white/10 bg-white/[0.03] px-4 py-6 text-sm text-fog">
      {message}
    </p>
  )
}

function versionSummaryLabel(versionCount: number, remixCount: number): string {
  if (remixCount > 0 && remixCount === versionCount) {
    return `${remixCount} ${remixCount === 1 ? 'remix' : 'remixes'}`
  }
  if (remixCount > 0) {
    return `${versionCount} versions · ${remixCount} ${remixCount === 1 ? 'remix' : 'remixes'}`
  }
  return `${versionCount} versions`
}

export function WrappedStory({
  data,
  mode,
  includeFeatured = false,
  onToggleIncludeFeatured,
}: {
  data: WrappedResponse
  mode: Mode
  includeFeatured?: boolean
  onToggleIncludeFeatured?: (value: boolean) => void
}) {
  const { summary } = data
  const year = resolveWrappedYear(summary.year)
  const isSpotify = mode === 'spotify'
  const showSetThumbnails = data.top_sets.some((set) => Boolean(set.thumbnail_url))
  const [expandedSongs, setExpandedSongs] = useState<Record<string, boolean>>({})

  function toggleSongVersions(key: string) {
    setExpandedSongs((prev) => ({ ...prev, [key]: !prev[key] }))
  }

  return (
    <div>
      <StorySection
        eyebrow={hoursEyebrow(mode)}
        title="Hours in the booth"
        subtitle={hoursSubtitle(mode, year)}
      >
        <div className="grid gap-8 sm:grid-cols-2">
          <motion.div
            initial={{ scale: 0.94, opacity: 0 }}
            whileInView={{ scale: 1, opacity: 1 }}
            viewport={{ once: true }}
            transition={{ type: 'spring', stiffness: 220, damping: 18 }}
          >
            <p className="font-display text-7xl font-extrabold tracking-tight text-acid sm:text-8xl">
              {formatHours(summary.total_hours)}
            </p>
            <p className="mt-2 text-lg text-fog">hours listened</p>
          </motion.div>
          <div className="grid grid-cols-2 gap-x-6 gap-y-5 border-t border-white/10 pt-6 sm:grid-cols-3 sm:border-l sm:border-t-0 sm:pl-8 sm:pt-0">
            {!isSpotify ? (
              <>
                <div>
                  <p className="font-display text-4xl font-bold text-paper">
                    {formatCount(summary.sets_played)}
                  </p>
                  <p className="text-sm text-fog">unique sets</p>
                  {summary.total_listens > 0 && (
                    <p className="mt-0.5 text-xs text-fog/70">
                      {formatListens(summary.total_listens)}
                    </p>
                  )}
                </div>
                <div>
                  <p className="font-display text-4xl font-bold text-paper">
                    {formatCount(summary.unique_djs ?? data.top_djs.length)}
                  </p>
                  <p className="text-sm text-fog">performing DJs</p>
                </div>
                <div>
                  <p className="font-display text-4xl font-bold text-paper">
                    {formatCount(summary.unique_songs)}
                  </p>
                  <p className="text-sm text-fog">unique songs</p>
                </div>
              </>
            ) : (
              <>
                <div>
                  <p className="font-display text-4xl font-bold text-paper">
                    {formatCount(summary.total_listens)}
                  </p>
                  <p className="text-sm text-fog">plays kept (≥45s)</p>
                </div>
                <div>
                  <p className="font-display text-4xl font-bold text-paper">
                    {formatCount(summary.unique_songs)}
                  </p>
                  <p className="text-sm text-fog">unique songs</p>
                </div>
                <div>
                  <p className="font-display text-4xl font-bold text-paper">
                    {formatCount(summary.unique_artists)}
                  </p>
                  <p className="text-sm text-fog">unique artists</p>
                  <p className="mt-0.5 text-xs text-fog/70">
                    {includeFeatured ? 'incl. featured' : 'primary artists'}
                  </p>
                </div>
              </>
            )}
          </div>
        </div>
      </StorySection>

      {data.monthly_listening !== undefined && (
        <StorySection
          eyebrow="Cadence"
          title="Monthly listening rhythm"
          subtitle={rhythmSubtitle(mode, year)}
        >
          <ListeningTimeline
            data={data.monthly_listening}
            rhythm={data.listening_rhythm}
            year={year}
          />
        </StorySection>
      )}

      {!isSpotify && (
        <>
          <StorySection
            eyebrow="Stage lights"
            title="Top sets"
            subtitle="The rooms and festivals you kept coming back to."
          >
            {data.top_sets.length === 0 ? (
              <EmptyListMessage message="No live sets recorded for this mode yet." />
            ) : (
              <RankList
                initialLimit={5}
                items={data.top_sets.map((set, i) => {
                  const displayName = set.event_name || set.title
                  const youtubeUrl = `https://www.youtube.com/watch?v=${encodeURIComponent(set.video_id)}`
                  return {
                    key: set.video_id,
                    rank: i + 1,
                    leading: showSetThumbnails ? <SetThumbnail url={set.thumbnail_url} /> : undefined,
                    primaryTitle: displayName,
                    primary: (
                      <a
                        href={youtubeUrl}
                        target="_blank"
                        rel="noopener noreferrer"
                        aria-label={`Watch ${displayName} on YouTube (opens in a new tab)`}
                        className="inline-flex items-baseline gap-1.5 rounded-sm transition-colors hover:text-acid focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-acid focus-visible:ring-offset-2 focus-visible:ring-offset-ink"
                      >
                        <span>{displayName}</span>
                        <span aria-hidden="true" className="text-xs text-fog">
                          ↗
                        </span>
                      </a>
                    ),
                    secondary: (
                      <>
                        {set.performing_djs.map((dj, idx) => (
                          <Chip key={`${set.video_id}-${dj}-${idx}`} tone="acid">
                            {dj}
                          </Chip>
                        ))}
                        {set.event_name && set.event_name !== set.title && (
                          <Chip>{set.title}</Chip>
                        )}
                      </>
                    ),
                    meta: (
                      <div className="space-y-0.5">
                        <div className="font-medium text-paper">{formatPlays(set.listen_count)}</div>
                        {set.total_seconds > 0 && (
                          <div className="text-xs text-fog">{formatDuration(set.total_seconds)}</div>
                        )}
                      </div>
                    ),
                  }
                })}
              />
            )}
          </StorySection>

          <StorySection
            eyebrow="Headliners"
            title="Top performing DJs"
            subtitle="Who held the decks across your saved sets."
          >
            {data.top_djs.length === 0 ? (
              <EmptyListMessage message="No performing DJs identified from your sets yet." />
            ) : (
              <RankList
                initialLimit={5}
                items={data.top_djs.map((dj, i) => ({
                  key: dj.name,
                  rank: i + 1,
                  primary: dj.name,
                  secondary: (
                    <Chip tone="ember">
                      {dj.set_count} set{dj.set_count === 1 ? '' : 's'}
                    </Chip>
                  ),
                  meta: (
                    <div className="space-y-0.5">
                      <div className="font-medium text-paper">{formatPlays(dj.listen_count)}</div>
                      {dj.total_seconds > 0 && (
                        <div className="text-xs text-fog">{formatDuration(dj.total_seconds)}</div>
                      )}
                    </div>
                  ),
                }))}
              />
            )}
          </StorySection>

          {data.top_festivals !== undefined && (
            <StorySection
              eyebrow="Circuit"
              title="Top festivals & venues"
              subtitle="The festival stages, clubs, and rooms you kept returning to."
            >
              {data.top_festivals.length === 0 ? (
                <EmptyListMessage message="No festivals or venues detected from your live sets yet." />
              ) : (
                <RankList
                  initialLimit={5}
                  items={data.top_festivals.map((fest, i) => {
                    const yearEntries = Object.entries(fest.year_counts ?? {}).sort(([a], [b]) =>
                      b.localeCompare(a),
                    )
                    const festDisplayName =
                      yearEntries.length === 1 ? `${fest.name} ${yearEntries[0][0]}` : fest.name
                    return {
                      key: fest.name,
                      rank: i + 1,
                      primary: festDisplayName,
                      secondary: (
                        <>
                          <Chip tone="ember">
                            {fest.set_count} set{fest.set_count === 1 ? '' : 's'}
                          </Chip>
                          {yearEntries.length > 1 &&
                            yearEntries.slice(0, 5).map(([yr, count]) => (
                              <Chip key={`${fest.name}-yr-${yr}`} tone="teal">
                                {yr}: {count}
                              </Chip>
                            ))}
                          {fest.djs.map((dj, idx) => (
                            <Chip key={`${fest.name}-${dj}-${idx}`} tone="acid">
                              {dj}
                            </Chip>
                          ))}
                        </>
                      ),
                      meta: (
                        <div className="space-y-0.5">
                          <div className="font-medium text-paper">
                            {formatListens(fest.listen_count)}
                          </div>
                          {fest.total_seconds > 0 && (
                            <div className="text-xs text-fog">
                              {formatDuration(fest.total_seconds)}
                            </div>
                          )}
                        </div>
                      ),
                    }
                  })}
                />
              )}
            </StorySection>
          )}
        </>
      )}

      <StorySection eyebrow="Catalog" title="Top artists" subtitle={artistSubtitle(mode)}>
        <div className="mb-4 flex flex-wrap items-center gap-3">
          <span className="inline-flex items-baseline gap-1.5 rounded-full border border-white/12 bg-white/[0.04] px-3.5 py-1.5 text-xs text-fog">
            <strong className="font-display text-sm font-bold text-paper">
              {formatCount(summary.unique_artists)}
            </strong>
            <span>unique artists</span>
            <span className="text-fog/70">
              ({includeFeatured ? 'incl. featured & mashups' : 'primary only'})
            </span>
          </span>
          {onToggleIncludeFeatured && (
            <label className="inline-flex cursor-pointer items-center gap-2.5 rounded-full border border-white/12 bg-white/[0.03] px-3.5 py-1.5 text-xs text-fog transition hover:border-white/25 hover:text-paper">
              <input
                type="checkbox"
                checked={includeFeatured}
                onChange={(e) => onToggleIncludeFeatured(e.target.checked)}
                className="h-3.5 w-3.5 rounded border-white/30 bg-ink accent-acid focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-acid"
              />
              <span>Include featured &amp; mashup artists (vocalists, ft., vs.)</span>
            </label>
          )}
        </div>
        {data.top_artists.length === 0 ? (
          <EmptyListMessage message="No artists found for this listening mode yet." />
        ) : (
          <RankList
            initialLimit={5}
            items={data.top_artists.map((artist, i) => ({
              key: artist.name,
              rank: i + 1,
              primary: artist.name,
              secondary: <SourceBadges sources={artist.sources} keyPrefix={`artist-${artist.name}`} />,
              meta: formatPlays(artist.play_count),
            }))}
          />
        )}
      </StorySection>

      <StorySection
        eyebrow="On repeat"
        title="Top songs"
        subtitle={`${songSubtitle(mode)} Remixes are grouped under your most-played version.`}
      >
        {data.top_songs.length === 0 ? (
          <EmptyListMessage message="No individual songs found for this listening mode yet." />
        ) : (
          <RankList
            initialLimit={5}
            items={data.top_songs.map((song, i) => {
              const remixLabel = song.remix_artist ? formatRemixLabel(song.remix_artist) : ''
              const fullTitle = remixLabel ? `${song.title} ${remixLabel}` : song.title
              const hasSources = Boolean(song.sources && song.sources.length > 0)
              const songKey = `${song.artist}-${song.title}-${i}`
              const versions = song.versions ?? []
              const versionCount = song.version_count ?? versions.length
              const remixCount =
                song.remix_count ?? versions.filter((v) => Boolean(v.remix_artist)).length
              const hasMultipleVersions = versionCount > 1 && versions.length > 1
              const isExpanded = Boolean(expandedSongs[songKey])

              return {
                key: songKey,
                rank: i + 1,
                primaryTitle: fullTitle,
                primary: (
                  <>
                    {song.title}
                    {remixLabel ? <span className="text-fog"> {remixLabel}</span> : null}
                  </>
                ),
                secondary: (
                  <>
                    <span>{song.artist}</span>
                    {hasSources && song.sources ? (
                      <SourceBadges
                        sources={song.sources}
                        keyPrefix={`song-${song.artist}-${song.title}-${i}`}
                      />
                    ) : (
                      <Chip tone={songBadgeTone(song.badge)}>{badgeLabel(song.badge)}</Chip>
                    )}
                    {hasMultipleVersions && (
                      <button
                        type="button"
                        aria-expanded={isExpanded}
                        onClick={() => toggleSongVersions(songKey)}
                        className="inline-flex items-center gap-1 rounded-md border border-acid/35 bg-acid/10 px-2 py-0.5 text-xs font-medium tracking-wide text-acid transition hover:border-acid/60 hover:bg-acid/20 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-acid focus-visible:ring-offset-1 focus-visible:ring-offset-ink"
                      >
                        <span>{versionSummaryLabel(versionCount, remixCount)}</span>
                        <span aria-hidden="true">{isExpanded ? '▴' : '▾'}</span>
                      </button>
                    )}
                  </>
                ),
                meta: formatPlays(song.play_count),
                details:
                  hasMultipleVersions && isExpanded ? (
                    <ul className="space-y-1.5 rounded-xl border border-white/10 bg-white/[0.03] px-3.5 py-2.5 text-xs">
                      {versions.map((ver, idx) => (
                        <li
                          key={`${songKey}-ver-${ver.label}-${idx}`}
                          className="flex items-center justify-between gap-3 border-b border-white/6 pb-1.5 last:border-b-0 last:pb-0"
                        >
                          <div className="flex min-w-0 items-center gap-2">
                            <span className="truncate font-medium text-paper">{ver.label}</span>
                            {ver.is_master && (
                              <span className="shrink-0 rounded border border-acid/40 bg-acid/10 px-1.5 py-0.5 text-[10px] font-semibold uppercase tracking-wider text-acid">
                                Master
                              </span>
                            )}
                          </div>
                          <div className="flex shrink-0 items-center gap-2 text-fog">
                            <span className="font-medium text-paper">
                              {formatPlays(ver.play_count)}
                            </span>
                            {ver.total_seconds > 0 && (
                              <span>· {formatDuration(ver.total_seconds)}</span>
                            )}
                          </div>
                        </li>
                      ))}
                    </ul>
                  ) : undefined,
              }
            })}
          />
        )}
      </StorySection>

      <StorySection
        eyebrow="Frequency"
        title="Top genres"
        subtitle="Normalized from MusicBrainz & Gemini tags into clean EDM lanes."
      >
        <GenreChart genres={data.top_genres} />
      </StorySection>
    </div>
  )
}
