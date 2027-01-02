// The student's side of the network: finds out what is reachable, syncs, downloads, and
// keeps the screens up to date.
import { useSyncExternalStore } from 'react'
import { ApiError, call, ping, type Ping, Unreachable } from './api'
import * as store from './db'
import { db, kv } from './db'
import { checksum, lockPin, newId, pinMatches } from './ids'
import { Peers } from './peers'
import type { Answer, ClassInfo, Held, LearningRecord, Marked, OutboxItem, Progress, PushResult, Resource, Session } from './types'

const PING_EVERY = 10_000
const BATCH = 25
const PART = 256 * 1024

export interface Peer { device_id: string; user_name: string; device_name: string; have: string[] }
export interface Transfer { sha: string; got: number; size: number; via: 'hub' | 'peer'; from?: string }
export interface Offer { from: string; name: string; resource: Resource }

export interface State {
  ready: boolean
  hub: 'checking' | 'online' | 'offline'
  info: Ping | null
  live: boolean
  session: Session | null
  sessions: Session[]
  classes: ClassInfo[]
  resources: Resource[]
  held: Map<string, Held>
  records: LearningRecord[]
  progress: Map<string, Progress>
  pending: OutboxItem[]
  rejected: OutboxItem[]
  syncing: boolean
  lastSync: number | null
  peers: Peer[]
  /** Devices with an open direct connection. */
  linked: Set<string>
  transfers: Map<string, Transfer>
  wanted: Set<string>
  failed: Map<string, string>
  offers: Offer[]
}

class Engine {
  state: State = {
    ready: false, hub: 'checking', info: null, live: false, session: null, sessions: [], classes: [], resources: [], held: new Map(), records: [],
    progress: new Map(), pending: [], rejected: [], syncing: false, lastSync: null, peers: [], linked: new Set(), transfers: new Map(),
    wanted: new Set(), failed: new Map(), offers: [],
  }
  device = ''
  private listeners = new Set<() => void>()
  private ws: WebSocket | null = null
  private clockOffset = 0
  private syncJob: Promise<void> | null = null
  private syncAgain = false
  private inflight = new Map<string, Promise<void>>()
  private replacedByOtherTab = false
  private lastState = ''
  private checking = false
  private tabs = 'BroadcastChannel' in globalThis ? new BroadcastChannel('growwell') : null
  peers = new Peers({
    me: () => this.device,
    send: (to, data) => this.wsSend({ t: 'signal', to, data }),
    blob: (sha) => store.getBlob(sha),
    myShas: () => [...this.state.held.values()].map((h) => h.sha),
    changed: () => this.peersChanged(),
    offered: (from, resourceId) => this.offered(from, resourceId),
  })

  subscribe = (fn: () => void) => { this.listeners.add(fn); return () => this.listeners.delete(fn) }
  private set(patch: Partial<State>) {
    this.state = { ...this.state, ...patch }
    this.listeners.forEach((fn) => fn())
  }

  /** Village phones often have wrong clocks, so times follow the hub's clock once it is known. */
  now = () => Date.now() + this.clockOffset

  private started = false
  async start() {
    if (this.started) return
    this.started = true
    this.device = await store.deviceId()
    this.clockOffset = (await kv.get<number>('clock')) ?? 0
    this.set({ wanted: new Set((await kv.get<string[]>('wanted')) ?? []), lastSync: (await kv.get<number>('lastSync')) ?? null })
    await this.reload()
    this.set({ ready: true })
    this.tabs?.addEventListener('message', () => void this.reload())
    addEventListener('online', () => void this.check())
    addEventListener('offline', () => void this.check())
    document.addEventListener('visibilitychange', () => {
      if (document.visibilityState === 'visible') { this.replacedByOtherTab = false; void this.check() }
    })
    setInterval(() => { if (document.visibilityState === 'visible' || this.state.wanted.size) void this.check() }, PING_EVERY)
    await this.check()
  }

  /** Re-read everything the screens show from the device's own storage. */
  async reload() {
    const d = await db()
    const activeId = await kv.get<string>('active')
    const [sessions, resources, held] = await Promise.all([d.getAll('sessions'), d.getAll('resources'), d.getAll('held')])
    const session = sessions.find((s) => s.id === activeId) ?? null
    const classes = (session && (await kv.get<ClassInfo[]>(`classes:${session.id}`))) ?? []
    const [records, progress, outbox] = session ? await Promise.all([
      d.getAllFromIndex('records', 'user', session.id), d.getAllFromIndex('progress', 'user', session.id), d.getAllFromIndex('outbox', 'user', session.id),
    ]) : [[], [], []]
    this.set({
      sessions, session, classes, resources: resources.filter((r) => !r.deleted), held: new Map(held.map((h) => [h.id, h])),
      records: records.sort((a, b) => b.created_at - a.created_at), progress: new Map(progress.map((p) => [p.resource_id, p])),
      pending: outbox.filter((o) => o.state === 'queued'), rejected: outbox.filter((o) => o.state === 'rejected'),
    })
    this.tellHub()
  }
  private async changed() { this.tabs?.postMessage('changed'); await this.reload() }

  // Connection ----------------------------------------------------------------

  async check() {
    if (this.checking) return
    this.checking = true
    try {
      // navigator.onLine only says whether Wi-Fi is on, so ask the hub itself.
      const info = await ping()
      this.clockOffset = info.now - Date.now()
      void kv.set('clock', this.clockOffset)
      const known = await kv.get<string>('hub')
      if (known && known !== info.hub_id) { await store.hubReplaced(info.hub_id); await this.reload() }
      else if (!known) await kv.set('hub', info.hub_id)
      const back = this.state.hub !== 'online'
      this.set({ hub: 'online', info })
      this.connect()
      if (back || this.state.pending.length) void this.sync()
      if (back) void this.resumeDownloads()
    } catch {
      this.set({ hub: 'offline' })
    } finally { this.checking = false }
  }

  private connect() {
    const { session } = this.state
    if (!session || session.needsSignIn || this.ws || this.replacedByOtherTab) return
    const ws = new WebSocket(`${location.protocol === 'https:' ? 'wss' : 'ws'}://${location.host}/api/live`)
    this.ws = ws
    ws.onopen = () => {
      ws.send(JSON.stringify({ token: session.token, deltas: true }))
      this.lastState = ''
      this.set({ live: true })
      this.tellHub()
      // Direct links outlive a hub restart, so tell the new hub process about them.
      for (const id of this.state.linked) this.wsSend({ t: 'link', peer: id, open: true })
    }
    ws.onmessage = (e) => {
      const m = JSON.parse(e.data as string)
      if (m.t === 'peers') { this.hubPeers = m.peers; this.peersChanged() }
      else if (m.t === 'peer_changes') {
        const list = new Map(this.hubPeers.map((p) => [p.device_id, p]))
        for (const id of m.gone as string[]) list.delete(id)
        for (const p of m.set as Peer[]) list.set(p.device_id, p)
        this.hubPeers = [...list.values()]
        this.peersChanged()
      }
      else if (m.t === 'signal') void this.peers.signal(m.from, m.name, m.ip, m.data)
      else if (m.t === 'gone') this.peers.drop(m.device_id)
      else if (m.t === 'content') void this.sync()
    }
    ws.onclose = (e) => {
      if (this.ws !== ws) return
      this.ws = null
      this.hubPeers = []
      if (e.code === 4000) this.replacedByOtherTab = true
      this.set({ live: false })
      this.peersChanged()
      void this.check()
    }
  }
  private disconnect() { const ws = this.ws; this.ws = null; ws?.close(); this.set({ live: false }) }
  private wsSend(m: unknown) {
    if (this.ws?.readyState !== WebSocket.OPEN) return false
    this.ws.send(JSON.stringify(m))
    return true
  }
  private tellHub() {
    const have = [...this.state.held.values()].map((h) => h.sha).sort()
    const msg = JSON.stringify({ t: 'state', have, pending: this.state.pending.length })
    if (msg !== this.lastState && this.wsSend(JSON.parse(msg))) this.lastState = msg
    this.peers.announce()
  }

  // Sync --------------------------------------------------------------------------

  sync(): Promise<void> {
    if (this.syncJob) { this.syncAgain = true; return this.syncJob }
    this.syncJob = (async () => {
      do { this.syncAgain = false; await this.syncOnce() } while (this.syncAgain)
    })().catch((e) => {
      if (!(e instanceof Unreachable)) console.error(e)
    }).finally(() => { this.syncJob = null; this.set({ syncing: false }) })
    return this.syncJob
  }

  private async syncOnce() {
    this.set({ syncing: true })
    const active = this.state.session?.id
    // Work left by everyone who uses this phone goes out, not only the current student's.
    for (const s of this.state.sessions) {
      if (s.needsSignIn) continue
      try {
        for (;;) {
          const batch = await store.nextBatch(s.id, BATCH)
          if (!batch.length) break
          const { results } = await call<{ results: PushResult[] }>('/api/sync/push', { token: s.token, body: { items: batch.map((b) => ({ key: b.key, ...b.item })) } })
          await store.settle(batch, results)
        }
        if (s.id === active) await this.pull(s)
      } catch (e) {
        if (!(e instanceof ApiError && e.status === 401)) throw e
        await (await db()).put('sessions', { ...s, needsSignIn: true })
        if (s.id === active) this.disconnect()
      }
    }
    const at = this.now()
    await kv.set('lastSync', at)
    this.set({ lastSync: at })
    await this.changed()
  }
  private async pull(s: Session) {
    for (let more = true; more;) {
      const since = (await kv.get<number>(`cursor:${s.id}`)) ?? 0
      const r = await call<{ changes: store.Page; cursor: number; more: boolean; classes?: ClassInfo[] }>(`/api/sync/pull?since=${since}`, { token: s.token })
      await store.applyPage(s.id, r.changes, r.cursor)
      if (r.classes) await kv.set(`classes:${s.id}`, r.classes) // A hub that hasn't been updated sends none.
      more = r.more
    }
  }

  // Students ----------------------------------------------------------------------

  async join(name: string, pin: string, isNew: boolean, code = '', returning?: Session) {
    const r = await call<{ token: string; user: { id: string; name: string }; hub_id: string }>('/api/join', {
      body: { name, pin, new: isNew, device_id: this.device, device_name: deviceName(), user_id: returning?.id, class_code: code },
    })
    await (await db()).put('sessions', { id: r.user.id, name: r.user.name, token: r.token, hubId: r.hub_id, pin: lockPin(pin), needsSignIn: false })
    await this.activate(r.user.id)
    void navigator.storage?.persist?.().catch(() => {}) // Asks the browser not to clear lessons when space runs low.
  }
  /** Adds this student to a class. Returns its name. */
  async joinClass(code: string) {
    const s = this.state.session!
    const r = await call<{ name: string; classes: ClassInfo[] }>('/api/classes/join', { token: s.token, body: { code } })
    await kv.set(`classes:${s.id}`, r.classes)
    await this.changed()
    return r.name
  }
  /** Everything this student's classes cover, or null if they aren't in one and the whole library is theirs. */
  mine(): Set<string> | null {
    return this.state.classes.length ? new Set(this.state.classes.flatMap((k) => k.resource_ids)) : null
  }
  async switchTo(s: Session, pin: string) {
    if (!pinMatches(pin, s.pin)) throw new Error("That PIN doesn't match.")
    await this.activate(s.id)
  }
  private async activate(id: string) {
    this.disconnect()
    await kv.set('active', id)
    await this.changed()
    await this.check()
    void this.sync()
  }
  async leave() {
    this.disconnect()
    await kv.del('active')
    await this.changed()
  }

  // Learning ------------------------------------------------------------------------

  async finishLesson(r: Resource) {
    await this.record({ type: 'completion', resource_id: r.id, payload: {} })
  }
  async finishQuiz(r: Resource, sha: string, answers: Record<string, Answer>, marked: Marked, seconds: number) {
    await this.record({ type: 'attempt', resource_id: r.id, payload: { ...marked, quiz_sha: sha, answers, seconds } })
  }
  private async record(r: Pick<LearningRecord, 'type' | 'resource_id' | 'payload'>) {
    await store.saveRecord(this.state.session!.id, { ...r, id: newId(), created_at: this.now(), device_id: this.device })
    await this.changed()
    if (this.state.hub === 'online') void this.sync()
  }
  async read(r: Resource, percent: number, position: number) {
    await store.saveProgress(this.state.session!.id, this.device, r.id, percent, position, this.now())
    await this.changed()
  }

  // Downloads -----------------------------------------------------------------------

  /** A lesson comes with its pictures, sheets and quiz, so nothing is missing once offline. */
  bundle(r: Resource): Resource[] {
    const all = new Map(this.state.resources.map((x) => [x.id, x]))
    const extra = r.kind === 'lesson' ? [...r.attachments.map((id) => all.get(id)), ...this.state.resources.filter((x) => x.kind === 'quiz' && x.lesson_id === r.id)] : []
    return [r, ...extra.filter((x): x is Resource => !!x)]
  }
  /** Pictures that belong to a lesson come with it, so lists show only the others. */
  listed(): Resource[] {
    const inside = new Set(this.state.resources.filter((x) => x.kind === 'lesson').flatMap((x) => x.attachments))
    return this.state.resources.filter((x) => x.kind !== 'image' || !inside.has(x.id))
  }
  missing = (r: Resource) => this.bundle(r).filter((x) => this.state.held.get(x.id)?.sha !== x.sha256)

  async download(r: Resource, peer?: string) {
    const failed = new Map(this.state.failed)
    failed.delete(r.id)
    this.set({ failed })
    await this.want(r.id, true)
    try {
      for (const x of this.missing(r)) {
        await this.fetchFile(x, peer)
        await store.hold(x)
        await this.changed()
      }
      await this.want(r.id, false)
    } catch (e) {
      const waits = e instanceof Unreachable && !peer
      if (!waits) {
        await this.want(r.id, false)
        this.set({ failed: new Map(this.state.failed).set(r.id, (e as Error).message) })
      }
    }
  }
  private async want(id: string, on: boolean) {
    const wanted = new Set(this.state.wanted)
    if (on) wanted.add(id)
    else wanted.delete(id)
    this.set({ wanted })
    await kv.set('wanted', [...wanted])
  }
  private async resumeDownloads() {
    for (const id of this.state.wanted) {
      const r = this.state.resources.find((x) => x.id === id)
      if (r) await this.download(r)
      else await this.want(id, false)
    }
  }
  async remove(r: Resource) {
    const shared = new Set(this.state.resources.filter((x) => x.id !== r.id && x.kind === 'lesson' && this.state.held.has(x.id)).flatMap((x) => x.attachments))
    await store.letGo(this.bundle(r).filter((x) => x.id === r.id || !shared.has(x.id)).map((x) => x.id))
    await this.changed()
  }

  private fetchFile(r: Resource, peer?: string): Promise<void> {
    // Two lessons may need the same file at once. Both wait for the one download.
    let job = this.inflight.get(r.sha256)
    if (!job) {
      job = this.fetchOnce(r, peer).finally(() => {
        this.inflight.delete(r.sha256)
        const transfers = new Map(this.state.transfers)
        transfers.delete(r.sha256)
        this.set({ transfers })
      })
      this.inflight.set(r.sha256, job)
    }
    return job
  }
  private async fetchOnce(r: Resource, peer?: string) {
    if (await store.getBlob(r.sha256)) return
    // A classmate who is already connected saves the hub some work.
    const near = peer ?? this.state.peers.find((p) => this.state.linked.has(p.device_id) && p.have.includes(r.sha256))?.device_id
    if (near) {
      try { return await this.fromPeer(r, near) } catch (e) { if (peer && this.state.hub !== 'online') throw e }
    }
    await this.fromHub(r)
  }
  private moving(r: Resource, got: number, via: Transfer['via'], from?: string) {
    this.set({ transfers: new Map(this.state.transfers).set(r.sha256, { sha: r.sha256, got, size: r.size, via, from }) })
  }

  private async fromHub(r: Resource) {
    for (let attempt = 0; attempt < 2; attempt++) {
      let at = await store.partsLength(r.sha256)
      if (at < r.size) {
        const stalled = new AbortController()
        let timer = setTimeout(() => stalled.abort(), 15_000)
        const alive = () => { clearTimeout(timer); timer = setTimeout(() => stalled.abort(), 15_000) }
        try {
          const res = await fetch(`/api/blobs/${r.sha256}`, {
            headers: { Authorization: `Bearer ${this.state.session!.token}`, ...(at ? { Range: `bytes=${at}-` } : {}) }, signal: stalled.signal, cache: 'no-store',
          })
          if (res.status === 200) at = 0
          else if (res.status !== 206) throw new ApiError(res.status, res.status === 404 ? "The hub doesn't have this file any more." : 'The hub could not send this file.')
          const reader = res.body!.getReader()
          let buffer: Uint8Array[] = [], waiting = 0
          const flush = async () => {
            if (!waiting) return
            await store.addPart(r.sha256, at, concat(buffer, waiting))
            at += waiting; buffer = []; waiting = 0
          }
          try {
            for (;;) {
              const { done, value } = await reader.read()
              if (done) break
              alive()
              buffer.push(value); waiting += value.length
              if (waiting >= PART) await flush()
              this.moving(r, at + waiting, 'hub')
            }
          } finally { await flush() } // Keep what arrived, even if the connection broke.
        } catch (e) {
          if (e instanceof ApiError) throw e
          void this.check()
          throw new Unreachable()
        } finally { clearTimeout(timer) }
      }
      if (await this.finish(r)) return
    }
    throw new Error('This file keeps arriving damaged. Ask your teacher to add it to the hub again.')
  }

  private async fromPeer(r: Resource, device: string) {
    const name = this.state.peers.find((p) => p.device_id === device)?.user_name ?? 'classmate'
    const start = await store.partsLength(r.sha256)
    const report = (got: number, state: string) => this.wsSend({ t: 'xfer', peer: device, sha: r.sha256, got, size: r.size, state })
    let at = start, reported = 0
    try {
      await this.peers.connect(device, name)
      let buffer: Uint8Array[] = [], waiting = 0
      const flush = async () => {
        if (!waiting) return
        const data = concat(buffer, waiting), offset = at
        at += waiting; buffer = []; waiting = 0
        await store.addPart(r.sha256, offset, data)
      }
      try {
        await this.peers.request(device, r.sha256, start, r.size, async (chunk) => {
          buffer.push(chunk); waiting += chunk.length
          this.moving(r, at + waiting, 'peer', name)
          if (at + waiting - reported > r.size / 50) { reported = at + waiting; report(reported, 'moving') }
          if (waiting >= PART) await flush()
        })
      } finally { await flush() }
      // Checked against the hub's list, not the sender's word, so an altered file is refused.
      if (!(await this.finish(r))) throw new Error(`The copy from ${name} was damaged, so it was not kept.`)
      report(r.size, 'done')
      await store.queueTransfer(this.state.session!.id, newId(), r.id, this.now(), { sha: r.sha256, size: r.size, from: device, from_name: name, resumed: start > 0 })
      await this.changed()
      if (this.state.hub === 'online') void this.sync()
    } catch (e) { report(at, 'failed'); throw e }
  }

  private async finish(r: Resource): Promise<boolean> {
    const data = await store.joinParts(r.sha256)
    if ((await checksum(data)) !== r.sha256) { await store.dropParts(r.sha256); return false }
    await store.putBlob(r.sha256, data)
    return true
  }

  // Classmates ------------------------------------------------------------------------

  private hubPeers: Peer[] = []
  private known = new Map<string, Peer>()
  private peersChanged() {
    for (const p of this.hubPeers) this.known.set(p.device_id, p)
    const linked = this.peers.open()
    const before = this.state.linked
    for (const id of linked.keys()) if (!before.has(id)) this.wsSend({ t: 'link', peer: id, open: true })
    for (const id of before) if (!linked.has(id)) this.wsSend({ t: 'link', peer: id, open: false })
    // If the hub goes down, classmates who are already connected stay listed.
    const list = new Map(this.hubPeers.map((p) => [p.device_id, p]))
    for (const [id, l] of linked) list.set(id, { ...(this.known.get(id) ?? { device_id: id, user_name: l.name, device_name: '' }), have: l.have })
    this.set({ peers: [...list.values()].sort((a, b) => a.user_name.localeCompare(b.user_name)), linked: new Set(linked.keys()) })
  }
  async link(p: Peer) { await this.peers.connect(p.device_id, p.user_name) }
  async offer(p: Peer, r: Resource) {
    await this.link(p)
    this.peers.offer(p.device_id, r.id)
  }
  private offered(from: string, resourceId: string) {
    const resource = this.state.resources.find((r) => r.id === resourceId)
    if (!resource || !this.missing(resource).length || this.state.offers.some((o) => o.from === from && o.resource.id === resourceId)) return
    const name = this.state.peers.find((p) => p.device_id === from)?.user_name ?? 'A classmate'
    this.set({ offers: [...this.state.offers, { from, name, resource }].slice(-5) })
  }
  answer(o: Offer, yes: boolean) {
    this.set({ offers: this.state.offers.filter((x) => x !== o) })
    if (yes) void this.download(o.resource, o.from)
  }
}

function concat(parts: Uint8Array[], length: number) {
  const out = new Uint8Array(length)
  let n = 0
  for (const p of parts) { out.set(p, n); n += p.length }
  return out
}
function deviceName() {
  const ua = navigator.userAgent
  if (/iPhone/.test(ua)) return 'iPhone'
  if (/iPad/.test(ua)) return 'iPad'
  if (/Android/.test(ua)) return /Mobile/.test(ua) ? 'Android phone' : 'Android tablet'
  if (/Windows/.test(ua)) return 'Windows laptop'
  if (/Mac/.test(ua)) return 'Mac'
  return /CrOS/.test(ua) ? 'Chromebook' : 'Computer'
}

export const engine = new Engine()
export const useApp = () => useSyncExternalStore(engine.subscribe, () => engine.state)
