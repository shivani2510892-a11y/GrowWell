import { useCallback, useEffect, useRef, useState } from 'react'
import { ApiError, call } from '../lib/api'
import type { Kind, Resource } from '../lib/types'

const KEY = 'growwell-teacher'
export const token = { get: () => localStorage.getItem(KEY), set: (t: string) => localStorage.setItem(KEY, t), clear: () => localStorage.removeItem(KEY) }
const signedOut = new Set<() => void>()
export const onSignedOut = (fn: () => void) => { signedOut.add(fn); return () => { signedOut.delete(fn) } }

export async function api<T>(path: string, body?: unknown, method?: string): Promise<T> {
  try { return await call<T>(`/api/teacher/${path}`, { token: token.get(), body, method, timeout: body instanceof FormData ? 300_000 : 20_000 }) } catch (e) {
    if (e instanceof ApiError && e.status === 401) { token.clear(); signedOut.forEach((fn) => fn()) }
    throw e
  }
}

// One live connection feeds every teacher page.
export type LiveMessage = { t: 'changed' } | { t: 'event'; event: NetEvent } | { t: 'flow'; flow: Flow }
const listeners = new Set<(m: LiveMessage) => void>()
let ws: WebSocket | null = null
function open() {
  if (ws || !token.get()) return
  const mine = (ws = new WebSocket(`${location.protocol === 'https:' ? 'wss' : 'ws'}://${location.host}/api/live`))
  mine.onopen = () => mine.send(JSON.stringify({ token: token.get() }))
  mine.onmessage = (e) => { const m = JSON.parse(e.data as string); listeners.forEach((fn) => fn(m)) }
  mine.onclose = () => { ws = null; if (listeners.size) setTimeout(() => { open(); listeners.forEach((fn) => fn({ t: 'changed' })) }, 3000) }
}
export function useLive(fn: (m: LiveMessage) => void) {
  useEffect(() => {
    listeners.add(fn); open()
    return () => { listeners.delete(fn) }
  }, [fn])
}
export function useData<T>(path: string) {
  const [data, setData] = useState<T>(), [error, setError] = useState('')
  const load = useCallback(() => { api<T>(path).then((d) => { setData(d); setError('') }, (e: Error) => setError(e.message)) }, [path])
  useEffect(load, [load])
  const waiting = useRef(false)
  // While a whole school syncs, changes arrive several times a second. Once a second is enough.
  useLive(useCallback((m) => { if (m.t === 'changed' && !waiting.current) { waiting.current = true; setTimeout(() => { waiting.current = false; load() }, 1000) } }, [load]))
  return { data, error, load }
}

export interface NetEvent { id?: number; at: number; kind: string; data: Record<string, any> }
export interface Flow { id: string; via: 'hub' | 'peer'; source: string; target: string; sha: string; got: number; size: number; state: 'moving' | 'done' | 'failed' }
export interface Device { id: string; name: string; user_id: string; user_name: string; online: boolean; ip?: string; pending: number; have: string[]; last_seen: number | null; last_sync: number | null }
export interface UpstreamStatus { configured: boolean; url: string; name: string; online: boolean; syncing: boolean; pending: number; last_sync: number | null; error: string }
export interface Network {
  hub: { id: string; name: string; role: string }; upstream: UpstreamStatus; other_hubs: { id: string; name: string; url: string }[]
  devices: Device[]; links: [string, string][]; flows: Flow[]; events: NetEvent[]; resources: { id: string; title: string; kind: Kind; sha256: string; size: number; topic: string }[]
}
export interface Me { id: string; name: string; lead: boolean }
export interface Student { id: string; name: string; from_other_hub: boolean; lessons_done: number; attempts: number; average: number | null; last_sync: number | null; pending: number }
export interface OverviewData {
  classes: { id: string; name: string; subject: string; code: string; students: number; lessons: number; average: number | null; struggling: number }[]
  students: { id: string; name: string; classes: string[] }[]
}
export interface ClassData {
  id: string; name: string; subject: string; code: string; resource_ids: string[]
  lesson_total: number; students: Student[]
  topics: { subject: string; topic: string; average: number; students: number; struggling: string[] }[]
  questions: { quiz: string; quiz_id: string; topic: string; prompt: string; right: number; total: number }[]
}
export interface LinkJob { id: string; url: string; status: 'waiting' | 'done' | 'failed'; detail: string; fields: { title: string } }
export type Owned = Resource & { owner: string | null; can_edit: boolean }
export interface ContentList { resources: Owned[]; links: LinkJob[] }
export interface ConnectInfo { hostname: string; ips: string[]; http_port: number; https_port: number; discovery: boolean; community_key: string | null; upstream: UpstreamStatus; other_hubs: Network['other_hubs'] }
