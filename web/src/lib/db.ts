// Everything a student needs offline: lessons, history, and work waiting to be sent.
import { type DBSchema, type IDBPDatabase, openDB } from 'idb'
import { newId } from './ids'
import type { Held, LearningRecord, OutboxItem, Progress, PushResult, Resource, Session } from './types'

interface Schema extends DBSchema {
  kv: { key: string; value: unknown }
  sessions: { key: string; value: Session }
  resources: { key: string; value: Resource }
  held: { key: string; value: Held }
  blobs: { key: string; value: { sha: string; data: ArrayBuffer } }
  /** Pieces of unfinished downloads. Any source, hub or classmate, can supply the rest. */
  parts: { key: [string, number]; value: { sha: string; offset: number; data: ArrayBuffer } }
  outbox: { key: string; value: OutboxItem; indexes: { user: string } }
  records: { key: [string, string]; value: LearningRecord & { userId: string }; indexes: { user: string } }
  progress: { key: [string, string]; value: Progress & { userId: string }; indexes: { user: string } }
}
let opened: Promise<IDBPDatabase<Schema>> | undefined

export const db = () => (opened ??= openDB<Schema>('growwell', 1, {
  upgrade(d) {
    d.createObjectStore('kv')
    d.createObjectStore('sessions', { keyPath: 'id' })
    d.createObjectStore('resources', { keyPath: 'id' })
    d.createObjectStore('held', { keyPath: 'id' })
    d.createObjectStore('blobs', { keyPath: 'sha' })
    d.createObjectStore('parts', { keyPath: ['sha', 'offset'] })
    d.createObjectStore('outbox', { keyPath: 'key' }).createIndex('user', 'userId')
    d.createObjectStore('records', { keyPath: ['userId', 'id'] }).createIndex('user', 'userId')
    d.createObjectStore('progress', { keyPath: ['userId', 'resource_id'] }).createIndex('user', 'userId')
  },
}))

const partRange = (sha: string) => IDBKeyRange.bound([sha, 0], [sha, Infinity])

export const kv = {
  get: async <T>(key: string) => (await (await db()).get('kv', key)) as T | undefined,
  set: async (key: string, value: unknown) => { await (await db()).put('kv', value, key) },
  del: async (key: string) => { await (await db()).delete('kv', key) },
}
export async function deviceId(): Promise<string> {
  const tx = (await db()).transaction('kv', 'readwrite')
  let id = (await tx.store.get('device')) as string | undefined
  if (!id) await tx.store.put((id = newId()), 'device')
  await tx.done
  return id
}

// Learning ------------------------------------------------------------------

/** Saves finished work and queues it in one step, so neither can happen without the other. */
export async function saveRecord(userId: string, record: LearningRecord) {
  const tx = (await db()).transaction(['records', 'progress', 'outbox'], 'readwrite')
  await tx.objectStore('records').put({ ...record, userId })
  const key = [userId, record.resource_id] as [string, string]
  const old = await tx.objectStore('progress').get(key)
  await tx.objectStore('progress').put({
    position: 1, position_at: record.created_at, position_device: record.device_id, ...old, userId, resource_id: record.resource_id, percent: 100, completed: true,
  })
  await tx.objectStore('outbox').put(queued(userId, record.id, record))
  await tx.done
}
const queued = (userId: string, key: string, r: LearningRecord): OutboxItem => ({
  key, userId, rev: newId(), queuedAt: r.created_at, state: 'queued',
  item: { type: r.type, id: r.id, resource_id: r.resource_id, created_at: r.created_at, payload: r.payload as Record<string, unknown> },
})

/** Reading progress changes constantly, so each lesson keeps one queue entry that is replaced. */
export async function saveProgress(userId: string, device: string, resourceId: string, percent: number, position: number, at: number) {
  const tx = (await db()).transaction(['progress', 'outbox'], 'readwrite')
  const old = await tx.objectStore('progress').get([userId, resourceId])
  const next = {
    userId, resource_id: resourceId, percent: Math.max(old?.percent ?? 0, Math.round(percent)), completed: old?.completed ?? false,
    position, position_at: at, position_device: device,
  }
  await tx.objectStore('progress').put(next)
  await tx.objectStore('outbox').put({
    key: `progress:${userId}:${resourceId}`, userId, rev: newId(), queuedAt: at, state: 'queued',
    item: { type: 'progress', resource_id: resourceId, created_at: at, payload: { percent: next.percent, position } },
  })
  await tx.done
}
export async function queueTransfer(userId: string, id: string, resourceId: string, at: number, payload: Record<string, unknown>) {
  await (await db()).put('outbox', {
    key: id, userId, rev: newId(), queuedAt: at, state: 'queued', item: { type: 'transfer', id, resource_id: resourceId, created_at: at, payload },
  })
}

// Sync --------------------------------------------------------------------------

export async function nextBatch(userId: string, size: number) {
  const all = await (await db()).getAllFromIndex('outbox', 'user', userId)
  return all.filter((o) => o.state === 'queued').sort((a, b) => a.queuedAt - b.queuedAt).slice(0, size)
}

/** Clears what the hub confirmed. An entry edited while it was being sent stays queued. */
export async function settle(sent: OutboxItem[], results: PushResult[]) {
  const tx = (await db()).transaction(['outbox', 'records'], 'readwrite')
  const byKey = new Map(results.map((r) => [r.key, r]))
  for (const s of sent) {
    const r = byKey.get(s.key), now = await tx.objectStore('outbox').get(s.key)
    if (!r || !now) continue
    if (now.rev === s.rev) {
      if (r.status === 'rejected') await tx.objectStore('outbox').put({ ...now, state: 'rejected', reason: r.reason })
      else await tx.objectStore('outbox').delete(s.key)
    }
    if (r.record && (s.item.type === 'attempt' || s.item.type === 'completion')) {
      await tx.objectStore('records').put({ ...r.record, userId: s.userId })  // carries the hub's marking
    }
  }
  await tx.done
}

export interface Page { resources: Resource[]; records: LearningRecord[]; progress: Progress[] }

/** Stores one page and its cursor together, so an interruption repeats at most one page. */
export async function applyPage(userId: string, page: Page, cursor: number) {
  const d = await db()
  const tx = d.transaction(['resources', 'held', 'blobs', 'records', 'progress', 'outbox', 'kv'], 'readwrite')
  for (const r of page.resources) {
    await tx.objectStore('resources').put(r)
    if (r.deleted) {
      const held = await tx.objectStore('held').get(r.id)
      if (held) { await tx.objectStore('held').delete(r.id); await tx.objectStore('blobs').delete(held.sha) }
    }
  }
  for (const r of page.records) await tx.objectStore('records').put({ ...r, userId })
  for (const p of page.progress) {
    const old = await tx.objectStore('progress').get([userId, p.resource_id])
    // Same rule as the hub: furthest percent, finished stays finished, latest position.
    const latest = old && old.position_at > p.position_at ? old : p
    await tx.objectStore('progress').put({
      userId, resource_id: p.resource_id, percent: Math.max(p.percent, old?.percent ?? 0), completed: p.completed || (old?.completed ?? false),
      position: latest.position, position_at: latest.position_at, position_device: latest.position_device,
    })
  }
  await tx.objectStore('kv').put(cursor, `cursor:${userId}`)
  await tx.done
}

/** A different hub now answers at this address. Send it everything again; ids stop duplicates. */
export async function hubReplaced(hubId: string) {
  const tx = (await db()).transaction(['kv', 'sessions', 'records', 'outbox'], 'readwrite')
  for (const s of await tx.objectStore('sessions').getAll()) {
    await tx.objectStore('kv').put(0, `cursor:${s.id}`)
    for (const r of await tx.objectStore('records').index('user').getAll(s.id)) {
      const { userId, ...record } = r
      await tx.objectStore('outbox').put(queued(userId, r.id, record))
    }
  }
  await tx.objectStore('kv').put(hubId, 'hub')
  await tx.done
}

// Files ---------------------------------------------------------------------------

export async function partsLength(sha: string) {
  const c = await (await db()).transaction('parts').store.openCursor(partRange(sha), 'prev')
  return c ? c.value.offset + c.value.data.byteLength : 0
}
export async function addPart(sha: string, offset: number, data: Uint8Array) {
  await (await db()).put('parts', { sha, offset, data: data.slice().buffer as ArrayBuffer })
}
export async function dropParts(sha: string) { await (await db()).delete('parts', partRange(sha)) }
export async function joinParts(sha: string): Promise<Uint8Array<ArrayBuffer>> {
  const parts = await (await db()).getAll('parts', partRange(sha))
  const out = new Uint8Array(parts.reduce((n, p) => n + p.data.byteLength, 0))
  for (const p of parts) out.set(new Uint8Array(p.data), p.offset)
  return out
}
export const getBlob = async (sha: string) => (await (await db()).get('blobs', sha))?.data
export async function putBlob(sha: string, data: Uint8Array<ArrayBuffer>) {
  const tx = (await db()).transaction(['blobs', 'parts'], 'readwrite')
  await tx.objectStore('blobs').put({ sha, data: data.buffer })
  await tx.objectStore('parts').delete(partRange(sha))
  await tx.done
}

/** Switches a resource to its new file, then deletes the old one unless something else uses it. */
export async function hold(r: Resource) {
  const tx = (await db()).transaction(['held', 'blobs'], 'readwrite')
  const old = await tx.objectStore('held').get(r.id)
  await tx.objectStore('held').put({ id: r.id, sha: r.sha256, version: r.version, at: Date.now() })
  if (old && old.sha !== r.sha256 && !(await tx.objectStore('held').getAll()).some((h) => h.sha === old.sha)) {
    await tx.objectStore('blobs').delete(old.sha)
  }
  await tx.done
}
export async function letGo(ids: string[]) {
  const tx = (await db()).transaction(['held', 'blobs'], 'readwrite')
  for (const id of ids) {
    const h = await tx.objectStore('held').get(id)
    if (!h) continue
    await tx.objectStore('held').delete(id)
    if (!(await tx.objectStore('held').getAll()).some((x) => x.sha === h.sha)) await tx.objectStore('blobs').delete(h.sha)
  }
  await tx.done
}
