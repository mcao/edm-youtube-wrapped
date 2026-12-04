import { motion } from 'framer-motion'
import { badgeLabel, formatHours, formatPlays } from '../lib/format'
import type { Mode, SongBadge, WrappedResponse } from '../lib/types'
import { GenreChart } from './GenreChart'
import { Chip, RankList } from './RankList'
import { StorySection } from './StorySection'

function songBadgeTone(badge: SongBadge) {
  if (badge === 'yt_music') return 'teal' as const
  if (badge === 'both') return 'ember' as const
  if (badge === 'spotify') return 'teal' as const
  return 'acid' as const
}

function hoursSubtitle(mode: Mode): string {
  if (mode === 'spotify') {
    return 'Spotify streaming history only — ms-accurate plays from your privacy export.'
  }
  if (mode === 'live_sets') {
    return 'Live sets only — the long-form nights that defined 2026.'
  }
  return 'Live sets plus song-like YouTube plays — full listening picture.'
}

function artistSubtitle(mode: Mode): string {
  if (mode === 'spotify') return 'From your Spotify privacy streaming history.'
  if (mode === 'combined') return 'From set tracklists and song-like YouTube plays.'
  return 'Pulled from the tracklists inside your live sets.'
}

export function WrappedStory({ data, mode }: { data: WrappedResponse; mode: Mode }) {
  const { summary } = data
  const isSpotify = mode === 'spotify'

  return (
    <div>
      <StorySection eyebrow="Your year" title="Hours in the booth" subtitle={hoursSubtitle(mode)}>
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
          <div className="flex flex-col justify-end gap-4 border-l border-white/10 pl-0 sm:pl-8">
            {!isSpotify && (
              <div>
                <p className="font-display text-4xl font-bold text-paper">{summary.sets_played}</p>
                <p className="text-fog">sets played</p>
              </div>
            )}
            <div>
              <p className="font-display text-4xl font-bold text-paper">{summary.tracks_played}</p>
              <p className="text-fog">
                {isSpotify
                  ? 'tracks streamed'
                  : mode === 'combined'
                    ? 'tracks in rotation'
                    : 'tracks from setlists'}
              </p>
            </div>
            {isSpotify && (
              <div>
                <p className="font-display text-4xl font-bold text-paper">{summary.total_listens}</p>
                <p className="text-fog">plays kept (≥45s)</p>
              </div>
            )}
          </div>
        </div>
      </StorySection>

      {!isSpotify && (
        <>
          <StorySection
            eyebrow="Stage lights"
            title="Top 5 sets"
            subtitle="The rooms and festivals you kept coming back to."
          >
            <RankList
              items={data.top_sets.map((set, i) => ({
                key: set.video_id,
                rank: i + 1,
                primary: set.event_name || set.title,
                secondary: (
                  <>
                    {set.performing_djs.map((dj) => (
                      <Chip key={dj} tone="acid">
                        {dj}
                      </Chip>
                    ))}
                    {set.event_name && set.event_name !== set.title && (
                      <Chip>{set.title}</Chip>
                    )}
                  </>
                ),
                meta: formatPlays(set.listen_count),
              }))}
            />
          </StorySection>

          <StorySection
            eyebrow="Headliners"
            title="Top 5 performing DJs"
            subtitle="Who held the decks across your saved sets."
          >
            <RankList
              items={data.top_djs.map((dj, i) => ({
                key: dj.name,
                rank: i + 1,
                primary: dj.name,
                secondary: (
                  <Chip tone="ember">
                    {dj.set_count} set{dj.set_count === 1 ? '' : 's'}
                  </Chip>
                ),
                meta: formatPlays(dj.listen_count),
              }))}
            />
          </StorySection>
        </>
      )}

      <StorySection eyebrow="Catalog" title="Top 10 artists" subtitle={artistSubtitle(mode)}>
        <RankList
          items={data.top_artists.map((artist, i) => ({
            key: artist.name,
            rank: i + 1,
            primary: artist.name,
            secondary: artist.sources.map((s) => (
              <Chip
                key={s}
                tone={s === 'yt_music' || s === 'spotify' ? 'teal' : 'acid'}
              >
                {s === 'yt_music' ? 'Song' : s === 'spotify' ? 'Spotify' : 'Live sets'}
              </Chip>
            )),
            meta: formatPlays(artist.play_count),
          }))}
        />
      </StorySection>

      <StorySection
        eyebrow="On repeat"
        title="Top 10 songs"
        subtitle={
          isSpotify
            ? 'Counted from Spotify plays — not merged with YouTube yet.'
            : 'Where each track showed up in your year.'
        }
      >
        <RankList
          items={data.top_songs.map((song, i) => ({
            key: `${song.artist}-${song.title}-${i}`,
            rank: i + 1,
            primary: (
              <>
                {song.title}
                {song.remix_artist ? (
                  <span className="text-fog"> ({song.remix_artist} Remix)</span>
                ) : null}
              </>
            ),
            secondary: (
              <>
                <span>{song.artist}</span>
                <Chip tone={songBadgeTone(song.badge)}>{badgeLabel(song.badge)}</Chip>
              </>
            ),
            meta: formatPlays(song.play_count),
          }))}
        />
      </StorySection>

      <StorySection
        eyebrow="Frequency"
        title="Top genres"
        subtitle="Normalized MusicBrainz / Gemini tags into clean EDM lanes."
      >
        <GenreChart genres={data.top_genres} />
      </StorySection>
    </div>
  )
}
