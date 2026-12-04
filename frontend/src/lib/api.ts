import type { HealthResponse, Mode, WrappedResponse } from './types'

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

async function requestJson<T>(url: string, fallbackLabel: string, signal?: AbortSignal): Promise<T> {
  let res: Response
  try {
    res = await fetch(url, { signal })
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
  return requestJson<HealthResponse>('/api/health', 'Failed to load health', signal)
}

export async function fetchWrapped(mode: Mode, signal?: AbortSignal): Promise<WrappedResponse> {
  return requestJson<WrappedResponse>(
    `/api/wrapped?mode=${encodeURIComponent(mode)}`,
    'Failed to load wrapped stats',
    signal,
  )
}
