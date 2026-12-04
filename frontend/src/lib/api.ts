import type { HealthResponse, Mode, WrappedResponse } from './types'

export async function fetchHealth(): Promise<HealthResponse> {
  const res = await fetch('/api/health')
  if (!res.ok) {
    throw new Error(`Failed to load health (${res.status})`)
  }
  return res.json()
}

export async function fetchWrapped(mode: Mode): Promise<WrappedResponse> {
  const res = await fetch(`/api/wrapped?mode=${mode}`)
  if (!res.ok) {
    const body = await res.json().catch(() => ({}))
    throw new Error(body.detail || `Failed to load wrapped stats (${res.status})`)
  }
  return res.json()
}
