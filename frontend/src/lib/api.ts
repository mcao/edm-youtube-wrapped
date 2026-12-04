import type {
  DataStatusResponse,
  HealthResponse,
  ImportResponse,
  MissingTracklistSet,
  Mode,
  PasteTracklistResponse,
  WrappedResponse,
} from './types'

export type ApiErrorKind = 'not_found' | 'server' | 'network'

export class ApiError extends Error {
  readonly kind: ApiErrorKind
  readonly status?: number

  constructor(message: string, kind: ApiErrorKind, status?: number) {
    super(message)
    this.name = 'ApiError'
    this.kind = kind
    this.status = status
  }
}

export function isAbortError(err: unknown): boolean {
  return (
    (err instanceof DOMException && err.name === 'AbortError') ||
    (err instanceof Error && err.name === 'AbortError')
  )
}

async function parseErrorDetail(res: Response): Promise<string | null> {
  try {
    const body: unknown = await res.json()
    if (
      body !== null &&
      typeof body === 'object' &&
      'detail' in body &&
      typeof (body as { detail: unknown }).detail === 'string'
    ) {
      return (body as { detail: string }).detail
    }
  } catch {
    // Response body was not JSON
  }
  return null
}

async function requestJson<T>(
  url: string,
  fallbackLabel: string,
  init?: RequestInit,
): Promise<T> {
  let res: Response
  try {
    res = await fetch(url, init)
  } catch (err) {
    if (isAbortError(err)) throw err
    throw new ApiError(
      'Could not reach the backend API. Make sure the FastAPI server is running on port 8000.',
      'network',
    )
  }

  if (!res.ok) {
    const detail = await parseErrorDetail(res)
    if (res.status === 404) {
      throw new ApiError(detail || `${fallbackLabel} (${res.status})`, 'not_found', res.status)
    }
    throw new ApiError(
      detail || `${fallbackLabel} (HTTP ${res.status})`,
      'server',
      res.status,
    )
  }

  return (await res.json()) as T
}

export async function fetchHealth(signal?: AbortSignal): Promise<HealthResponse> {
  return requestJson<HealthResponse>('/api/health', 'Failed to load health', { signal })
}

export async function fetchWrapped(
  mode: Mode,
  signal?: AbortSignal,
  year?: number,
  includeFeatured = false,
  tz?: string,
): Promise<WrappedResponse> {
  const params = new URLSearchParams({ mode })
  if (year !== undefined) {
    params.set('year', String(year))
  }
  if (includeFeatured) {
    params.set('include_featured', 'true')
  }
  if (tz && tz.toUpperCase() !== 'UTC') {
    params.set('tz', tz)
  }
  return requestJson<WrappedResponse>(
    `/api/wrapped?${params.toString()}`,
    'Failed to load wrapped stats',
    { signal },
  )
}

export async function fetchStatus(signal?: AbortSignal): Promise<DataStatusResponse> {
  return requestJson<DataStatusResponse>('/api/status', 'Failed to load data status', { signal })
}

export async function uploadImport(
  source: 'youtube' | 'spotify',
  file: File,
  options?: { year?: number; offline?: boolean; signal?: AbortSignal },
): Promise<ImportResponse> {
  const formData = new FormData()
  formData.append('file', file)
  if (options?.year !== undefined) {
    formData.append('year', String(options.year))
  }
  if (options?.offline !== undefined) {
    formData.append('offline', String(options.offline))
  }

  return requestJson<ImportResponse>(
    `/api/import/${encodeURIComponent(source)}`,
    `Failed to import ${source} data`,
    {
      method: 'POST',
      body: formData,
      signal: options?.signal,
    },
  )
}

export async function fetchMissingTracklists(
  signal?: AbortSignal,
): Promise<MissingTracklistSet[]> {
  return requestJson<MissingTracklistSet[]>(
    '/api/sets/missing-tracklists',
    'Failed to load sets missing tracklists',
    { signal },
  )
}

export async function submitSetTracklist(
  videoId: string,
  tracklistText: string,
  options?: { useGemini?: boolean; signal?: AbortSignal },
): Promise<PasteTracklistResponse> {
  return requestJson<PasteTracklistResponse>(
    `/api/sets/${encodeURIComponent(videoId)}/tracklist`,
    'Failed to save tracklist',
    {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({
        tracklist_text: tracklistText,
        use_gemini: options?.useGemini ?? true,
      }),
      signal: options?.signal,
    },
  )
}
