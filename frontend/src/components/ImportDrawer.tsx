import { AnimatePresence, motion } from 'framer-motion'
import { useEffect, useId, useRef, useState } from 'react'
import type { DragEvent } from 'react'
import { fetchStatus, isAbortError, uploadImport } from '../lib/api'
import type { DataStatusResponse, ImportResponse } from '../lib/types'

export interface ImportDrawerProps {
  open: boolean
  onClose: () => void
  defaultYear: number
  onImportComplete: () => void
}

type ImportSource = 'youtube' | 'spotify'

const IMPORT_COUNT_KEYS = [
  'listens_inserted',
  'new_listens',
  'listens',
  'inserted',
  'imported',
  'total_listens',
  'spotify_listens',
  'youtube_listens',
] as const

function extractImportedCount(stats: Record<string, unknown>): number | null {
  for (const key of IMPORT_COUNT_KEYS) {
    const val = stats[key]
    if (typeof val === 'number' && Number.isFinite(val)) {
      return val
    }
  }
  return null
}

function formatImportSummary(result: ImportResponse): string {
  const sourceName = result.source === 'spotify' ? 'Spotify' : 'YouTube'
  const importedCount = extractImportedCount(result.stats)
  const parts: string[] = [
    importedCount !== null
      ? `Imported ${importedCount.toLocaleString()} ${sourceName} listen${importedCount === 1 ? '' : 's'} for ${result.year}.`
      : `Imported ${sourceName} data for ${result.year}.`,
  ]
  if (result.matches) {
    const { auto_linked, provisional } = result.matches
    if (auto_linked > 0 || provisional > 0) {
      const matchBits: string[] = []
      if (auto_linked > 0) {
        matchBits.push(`${auto_linked} cross-platform match${auto_linked === 1 ? '' : 'es'} linked`)
      }
      if (provisional > 0) {
        matchBits.push(`${provisional} provisional match${provisional === 1 ? '' : 'es'} to review`)
      }
      parts.push(matchBits.join(' · ') + '.')
    }
  }
  return parts.join(' ')
}

function formatTimestamp(iso: string | null): string | null {
  if (!iso) return null
  const date = new Date(iso)
  if (Number.isNaN(date.getTime())) return iso
  return date.toLocaleString(undefined, {
    month: 'short',
    day: 'numeric',
    hour: 'numeric',
    minute: '2-digit',
  })
}

function UploadCard({
  source,
  title,
  description,
  inputLabel,
  busy,
  onSelectFile,
}: {
  source: ImportSource
  title: string
  description: string
  inputLabel: string
  busy: boolean
  onSelectFile: (source: ImportSource, file: File) => void
}) {
  const inputId = useId()
  const [dragOver, setDragOver] = useState(false)
  const inputRef = useRef<HTMLInputElement | null>(null)

  function handleDragOver(e: DragEvent<HTMLDivElement>) {
    e.preventDefault()
    if (!busy) setDragOver(true)
  }

  function handleDragLeave(e: DragEvent<HTMLDivElement>) {
    e.preventDefault()
    setDragOver(false)
  }

  function handleDrop(e: DragEvent<HTMLDivElement>) {
    e.preventDefault()
    setDragOver(false)
    if (busy) return
    const file = e.dataTransfer.files?.[0]
    if (file) {
      onSelectFile(source, file)
    }
  }

  return (
    <div
      onDragOver={handleDragOver}
      onDragLeave={handleDragLeave}
      onDrop={handleDrop}
      className={`rounded-2xl border p-4 transition ${
        dragOver
          ? 'border-acid bg-acid/10'
          : 'border-white/12 bg-white/[0.03] hover:border-white/25'
      }`}
    >
      <div className="flex items-start justify-between gap-3">
        <div>
          <h3 className="font-display text-base font-bold text-paper">{title}</h3>
          <p className="mt-1 text-xs text-fog">{description}</p>
        </div>
        <span
          className={`shrink-0 rounded-md border px-2 py-0.5 text-xs font-medium ${
            source === 'spotify'
              ? 'border-teal/35 bg-teal/10 text-teal'
              : 'border-acid/35 bg-acid/10 text-acid'
          }`}
        >
          {source === 'spotify' ? 'Spotify' : 'YouTube'}
        </span>
      </div>

      <div className="mt-4 flex flex-wrap items-center justify-between gap-3">
        <p className="text-xs text-fog">Drag &amp; drop a .json or .zip file, or choose one:</p>
        <label
          htmlFor={inputId}
          className={`inline-flex cursor-pointer items-center rounded-full border border-white/20 bg-white/8 px-3.5 py-1.5 text-xs font-semibold text-paper transition focus-within:ring-2 focus-within:ring-acid focus-within:ring-offset-2 focus-within:ring-offset-ink-soft hover:border-acid/50 hover:text-acid ${
            busy ? 'pointer-events-none opacity-45' : ''
          }`}
        >
          <span>Choose file</span>
          <input
            ref={inputRef}
            id={inputId}
            type="file"
            accept=".json,.zip"
            disabled={busy}
            aria-label={inputLabel}
            onChange={(e) => {
              const file = e.target.files?.[0]
              if (file) {
                onSelectFile(source, file)
                e.target.value = ''
              }
            }}
            className="sr-only"
          />
        </label>
      </div>
    </div>
  )
}

function ImportDrawerDialog({
  onClose,
  defaultYear,
  onImportComplete,
}: {
  onClose: () => void
  defaultYear: number
  onImportComplete: () => void
}) {
  const titleId = useId()
  const yearInputId = useId()
  const offlineInputId = useId()

  const [status, setStatus] = useState<DataStatusResponse | null>(null)
  const [statusError, setStatusError] = useState<string | null>(null)
  const [statusNonce, setStatusNonce] = useState(0)
  const statusLoading = !status && !statusError

  const [yearInput, setYearInput] = useState(String(defaultYear))
  const [offline, setOffline] = useState(false)
  const [uploadingFile, setUploadingFile] = useState<string | null>(null)
  const [importSuccess, setImportSuccess] = useState<string | null>(null)
  const [importError, setImportError] = useState<string | null>(null)

  const uploadControllerRef = useRef<AbortController | null>(null)

  useEffect(() => {
    const onKey = (e: KeyboardEvent) => {
      if (e.key === 'Escape') onClose()
    }
    window.addEventListener('keydown', onKey)
    const prevOverflow = document.body.style.overflow
    document.body.style.overflow = 'hidden'
    return () => {
      window.removeEventListener('keydown', onKey)
      document.body.style.overflow = prevOverflow
      uploadControllerRef.current?.abort()
    }
  }, [onClose])

  useEffect(() => {
    const controller = new AbortController()
    fetchStatus(controller.signal)
      .then((payload) => {
        setStatus(payload)
        setStatusError(null)
      })
      .catch((err: unknown) => {
        if (isAbortError(err)) return
        setStatusError(
          err instanceof Error ? err.message : 'Could not load current database status.',
        )
      })
    return () => {
      controller.abort()
    }
  }, [statusNonce])

  async function handleSelectFile(source: ImportSource, file: File) {
    uploadControllerRef.current?.abort()
    const controller = new AbortController()
    uploadControllerRef.current = controller

    setUploadingFile(file.name)
    setImportSuccess(null)
    setImportError(null)

    const parsedYear = Number.parseInt(yearInput, 10)
    const year = Number.isFinite(parsedYear) && parsedYear >= 2000 && parsedYear <= 2100
      ? parsedYear
      : defaultYear

    try {
      const result = await uploadImport(source, file, {
        year,
        offline,
        signal: controller.signal,
      })
      setImportSuccess(formatImportSummary(result))
      setStatusNonce((n) => n + 1)
      onImportComplete()
    } catch (err: unknown) {
      if (isAbortError(err)) return
      setImportError(err instanceof Error ? err.message : 'Import failed.')
    } finally {
      if (uploadControllerRef.current === controller) {
        setUploadingFile(null)
      }
    }
  }

  const lastYt = formatTimestamp(status?.last_ingest_at ?? null)
  const lastSpotify = formatTimestamp(status?.last_spotify_ingest_at ?? null)

  return (
    <motion.div
      className="fixed inset-0 z-50 flex items-end justify-end sm:items-stretch"
      initial={{ opacity: 0 }}
      animate={{ opacity: 1 }}
      exit={{ opacity: 0 }}
      role="dialog"
      aria-modal="true"
      aria-labelledby={titleId}
    >
      <button
        type="button"
        className="absolute inset-0 bg-black/70 backdrop-blur-sm"
        aria-label="Close data and import drawer"
        onClick={onClose}
      />

      <motion.div
        initial={{ opacity: 0, x: 32 }}
        animate={{ opacity: 1, x: 0 }}
        exit={{ opacity: 0, x: 24 }}
        transition={{ duration: 0.3, ease: [0.22, 1, 0.36, 1] }}
        className="relative z-10 flex max-h-[92vh] w-full max-w-xl flex-col overflow-hidden rounded-t-3xl border border-white/10 bg-ink-soft shadow-2xl sm:max-h-none sm:rounded-none sm:border-y-0 sm:border-l sm:border-r-0"
      >
        <div className="flex items-start justify-between gap-4 border-b border-white/10 px-6 py-5">
          <div>
            <p className="text-xs font-semibold uppercase tracking-[0.22em] text-acid">
              Local library
            </p>
            <h2 id={titleId} className="font-display text-2xl font-extrabold text-paper">
              Data &amp; Import
            </h2>
            <p className="mt-1 text-sm text-fog">
              Inspect ingested listening stats or upload new Takeout and Spotify exports.
            </p>
          </div>
          <button
            type="button"
            onClick={onClose}
            className="rounded-full border border-white/15 px-3 py-1.5 text-xs font-semibold text-fog transition hover:border-white/30 hover:text-paper focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-acid focus-visible:ring-offset-2 focus-visible:ring-offset-ink-soft"
          >
            Close
          </button>
        </div>

        <div className="flex-1 space-y-6 overflow-y-auto px-6 py-5">
          <section aria-label="Database status">
            <div className="flex items-center justify-between gap-3">
              <h3 className="text-xs font-semibold uppercase tracking-[0.2em] text-fog">
                Current data status
              </h3>
              {status && status.available_years.length > 0 && (
                <p className="text-xs text-fog">
                  Years: <span className="text-paper">{status.available_years.join(', ')}</span>
                </p>
              )}
            </div>

            {statusLoading && !status && (
              <p role="status" aria-live="polite" className="mt-3 text-sm text-fog">
                Loading database status…
              </p>
            )}

            {statusError && (
              <div
                role="alert"
                className="mt-3 rounded-xl border border-ember/40 bg-ember/10 p-3.5 text-xs text-paper"
              >
                <p>{statusError}</p>
                <button
                  type="button"
                  onClick={() => {
                    setStatusError(null)
                    setStatusNonce((n) => n + 1)
                  }}
                  className="mt-2 rounded-full border border-white/20 px-3 py-1 text-xs font-semibold text-paper hover:border-acid hover:text-acid focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-acid"
                >
                  Retry status
                </button>
              </div>
            )}

            {status && (
              <>
                <dl className="mt-3 grid grid-cols-2 gap-3 sm:grid-cols-3">
                  {[
                    { label: 'YouTube listens', value: status.youtube_listens, accent: false },
                    { label: 'Live sets', value: status.live_sets, accent: false },
                    { label: 'Songs', value: status.yt_music_songs, accent: false },
                    { label: 'Spotify listens', value: status.spotify_listens, accent: false },
                    { label: 'Matched tracks', value: status.matched_recordings, accent: true },
                    {
                      label: 'Provisional matches',
                      value: status.provisional_matches,
                      accent: false,
                    },
                  ].map((tile) => (
                    <div
                      key={tile.label}
                      className="rounded-xl border border-white/10 bg-white/[0.03] px-3.5 py-3"
                    >
                      <dt className="text-xs text-fog">{tile.label}</dt>
                      <dd
                        className={`mt-1 font-display text-2xl font-bold ${
                          tile.accent ? 'text-acid' : 'text-paper'
                        }`}
                      >
                        {tile.value.toLocaleString()}
                      </dd>
                    </div>
                  ))}
                </dl>

                {status.provisional_matches > 0 && (
                  <p className="mt-3 rounded-xl border border-ember/35 bg-ember/10 px-3.5 py-2.5 text-xs text-paper">
                    {status.provisional_matches} provisional cross-platform match
                    {status.provisional_matches === 1 ? '' : 'es'} awaiting review. Run{' '}
                    <code className="rounded bg-black/40 px-1.5 py-0.5 text-acid">
                      python -m ingest --review-matches
                    </code>{' '}
                    to confirm or skip them.
                  </p>
                )}

                {(lastYt || lastSpotify) && (
                  <p className="mt-2.5 text-xs text-fog">
                    {[
                      lastYt ? `YouTube updated ${lastYt}` : null,
                      lastSpotify ? `Spotify updated ${lastSpotify}` : null,
                    ]
                      .filter(Boolean)
                      .join(' · ')}
                  </p>
                )}
              </>
            )}
          </section>

          <section aria-label="Import listening exports" className="space-y-4">
            <h3 className="text-xs font-semibold uppercase tracking-[0.2em] text-fog">
              Upload exports
            </h3>

            <div className="flex flex-wrap items-center gap-4 rounded-xl border border-white/10 bg-white/[0.02] px-4 py-3">
              <div className="flex items-center gap-2.5">
                <label htmlFor={yearInputId} className="text-xs font-medium text-fog">
                  Import year
                </label>
                <input
                  id={yearInputId}
                  type="number"
                  min={2000}
                  max={2100}
                  value={yearInput}
                  disabled={uploadingFile !== null}
                  onChange={(e) => setYearInput(e.target.value)}
                  className="w-24 rounded-lg border border-white/15 bg-ink px-2.5 py-1 text-xs font-semibold text-paper focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-acid disabled:opacity-50"
                />
              </div>

              <label
                htmlFor={offlineInputId}
                className="flex cursor-pointer items-center gap-2 text-xs text-fog hover:text-paper"
              >
                <input
                  id={offlineInputId}
                  type="checkbox"
                  checked={offline}
                  disabled={uploadingFile !== null}
                  onChange={(e) => setOffline(e.target.checked)}
                  className="h-4 w-4 rounded border-white/25 bg-ink accent-acid focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-acid"
                />
                <span>Offline mode (skip online API enrichment)</span>
              </label>
            </div>

            <div className="space-y-3">
              <UploadCard
                source="youtube"
                title="Google Takeout (YouTube)"
                description="Upload watch-history.json or a Takeout .zip archive."
                inputLabel="Upload Google Takeout file"
                busy={uploadingFile !== null}
                onSelectFile={handleSelectFile}
              />

              <UploadCard
                source="spotify"
                title="Spotify Privacy Export"
                description="Upload Streaming_History_Audio_*.json, StreamingHistory*.json, or a .zip archive."
                inputLabel="Upload Spotify export file"
                busy={uploadingFile !== null}
                onSelectFile={handleSelectFile}
              />
            </div>

            {uploadingFile && (
              <p
                role="status"
                aria-live="polite"
                className="rounded-xl border border-acid/30 bg-acid/10 px-4 py-3 text-xs font-medium text-acid"
              >
                Importing {uploadingFile}…
              </p>
            )}

            {importSuccess && (
              <div
                role="status"
                aria-live="polite"
                className="rounded-xl border border-teal/35 bg-teal/10 px-4 py-3 text-xs font-medium text-paper"
              >
                {importSuccess}
              </div>
            )}

            {importError && (
              <div
                role="alert"
                className="rounded-xl border border-ember/45 bg-ember/12 px-4 py-3 text-xs font-medium text-paper"
              >
                {importError}
              </div>
            )}
          </section>
        </div>
      </motion.div>
    </motion.div>
  )
}

export function ImportDrawer({
  open,
  onClose,
  defaultYear,
  onImportComplete,
}: ImportDrawerProps) {
  return (
    <AnimatePresence>
      {open && (
        <ImportDrawerDialog
          onClose={onClose}
          defaultYear={defaultYear}
          onImportComplete={onImportComplete}
        />
      )}
    </AnimatePresence>
  )
}
