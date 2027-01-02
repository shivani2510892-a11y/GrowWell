export class ApiError extends Error {
  constructor(public status: number, message: string) { super(message) }
}
/** The hub could not be reached at all, as opposed to answering with an error. */
export class Unreachable extends Error {
  constructor() { super("Can't reach the hub. Check that you're on its Wi-Fi.") }
}

export async function call<T>(path: string, opts: { method?: string; token?: string | null; body?: unknown; timeout?: number } = {}): Promise<T> {
  const headers: Record<string, string> = {}
  if (opts.token) headers.Authorization = `Bearer ${opts.token}`
  const form = opts.body instanceof FormData
  if (opts.body !== undefined && !form) headers['Content-Type'] = 'application/json'
  let r: Response
  try {
    r = await fetch(path, {
      method: opts.method ?? (opts.body === undefined ? 'GET' : 'POST'), headers,
      body: form ? (opts.body as FormData) : opts.body === undefined ? undefined : JSON.stringify(opts.body),
      signal: AbortSignal.timeout(opts.timeout ?? 20_000),
    })
  } catch { throw new Unreachable() }
  const data = await r.json().catch(() => null)
  if (!r.ok) {
    const d = data?.detail
    throw new ApiError(r.status, typeof d === 'string' ? d : 'Please check what you entered and try again.')
  }
  return data as T
}
export interface Ping { hub_id: string; name: string; role: string; now: number; ready: boolean; claim?: boolean; can_set_up: boolean; upstream: boolean; secure_url: string | null }
export const ping = () => call<Ping>('/api/ping', { timeout: 4000 })
