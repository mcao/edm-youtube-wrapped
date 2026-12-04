import type { Mode, WrappedResponse } from './types'

export async function fetchWrapped(mode: Mode): Promise<WrappedResponse> {
  const res = await fetch(`/api/wrapped?mode=${mode}`)
  if (!res.ok) {
    const body = await res.json().catch(() => ({}))
    throw new Error(body.detail || `Failed to load wrapped stats (${res.status})`)
  }
  return res.json()
}
