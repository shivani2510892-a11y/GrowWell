// Direct browser-to-browser connections over the local network (WebRTC data channels).
// The hub introduces two devices. After that, files go straight between them, and an open
// connection keeps working if the hub goes away.
const CHUNK = 16 * 1024 // The largest message every browser handles.
const HIGH_WATER = 1024 * 1024
const CONNECT_TIMEOUT = 12_000
const STALL = 10_000

interface Hooks {
  me(): string
  send(to: string, data: unknown): boolean
  blob(sha: string): Promise<ArrayBuffer | undefined>
  myShas(): string[]
  changed(): void
  offered(from: string, resourceId: string): void
}
interface Incoming { sha: string; got: number; size: number; onChunk(c: Uint8Array): Promise<void>; done(): void; fail(e: Error): void; busy: Promise<void>; timer: ReturnType<typeof setTimeout> }
interface Link {
  id: string; name: string; pc: RTCPeerConnection; dc: RTCDataChannel | null; mine: boolean
  have: string[]; announced: string; opened: Promise<void>; resolve(): void; reject(e: Error): void
  ice: RTCIceCandidateInit[]; incoming: Incoming | null; turn: Promise<unknown>
}

export class Peers {
  private links = new Map<string, Link>()
  constructor(private hooks: Hooks) {}

  open(): Map<string, Link> { return new Map([...this.links].filter(([, l]) => l.dc?.readyState === 'open')) }

  connect(id: string, name: string): Promise<void> {
    const old = this.links.get(id)
    if (old) return old.opened
    const link = this.make(id, name, true)
    this.use(link, link.pc.createDataChannel('growwell'))
    void (async () => {
      await link.pc.setLocalDescription(await link.pc.createOffer())
      if (!this.hooks.send(id, { sdp: link.pc.localDescription })) this.drop(id, new Error('Two phones need the hub nearby to find each other the first time.'))
    })().catch((e) => this.drop(id, e))
    return link.opened
  }

  private make(id: string, name: string, mine: boolean): Link {
    // No STUN or TURN servers: both devices are on the same Wi-Fi and may have no internet.
    const pc = new RTCPeerConnection({ iceServers: [] })
    let resolve!: () => void, reject!: (e: Error) => void
    const opened = new Promise<void>((a, b) => { resolve = a; reject = b })
    opened.catch(() => {})
    const link: Link = { id, name, pc, dc: null, mine, have: [], announced: '', opened, resolve, reject, ice: [], incoming: null, turn: Promise.resolve() }
    this.links.set(id, link)
    pc.onicecandidate = (e) => { if (e.candidate) this.hooks.send(id, { ice: e.candidate.toJSON() }) }
    pc.ondatachannel = (e) => this.use(link, e.channel)
    pc.onconnectionstatechange = () => {
      if (['failed', 'closed'].includes(pc.connectionState) && this.links.get(id) === link) this.drop(id)
    }
    setTimeout(() => {
      if (link.dc?.readyState !== 'open' && this.links.get(id) === link) this.drop(id, new Error(`Couldn't connect straight to ${name}. Some Wi-Fi routers keep phones apart.`))
    }, CONNECT_TIMEOUT)
    return link
  }

  drop(id: string, error = new Error('The connection to your classmate ended.')) {
    const l = this.links.get(id)
    if (!l) return
    this.links.delete(id)
    l.reject(error)
    l.incoming?.fail(error)
    l.pc.close()
    this.hooks.changed()
  }

  async signal(from: string, name: string, ip: string, data: { sdp?: RTCSessionDescriptionInit; ice?: RTCIceCandidateInit }) {
    try {
      let link = this.links.get(from)
      if (data.sdp?.type === 'offer') {
        // Both asked at the same moment. The lower device id's offer stands on both sides.
        if (link?.mine && link.dc?.readyState !== 'open' && this.hooks.me() < from) return
        if (link) { const waiting = link; this.links.delete(from); waiting.pc.close(); link = this.make(from, name, false); void link.opened.then(waiting.resolve, waiting.reject) }
        else link = this.make(from, name, false)
        await link.pc.setRemoteDescription(data.sdp)
        await link.pc.setLocalDescription(await link.pc.createAnswer())
        this.hooks.send(from, { sdp: link.pc.localDescription })
      } else if (data.sdp && link?.mine && link.pc.signalingState === 'have-local-offer') {
        await link.pc.setRemoteDescription(data.sdp)
      } else if (data.ice && link) {
        link.ice.push(...withRealAddress(data.ice, ip))
      }
      if (link?.pc.remoteDescription) for (const c of link.ice.splice(0)) await link.pc.addIceCandidate(c).catch(() => {})
    } catch (e) { this.drop(from, e as Error) }
  }

  private use(link: Link, dc: RTCDataChannel) {
    link.dc = dc
    dc.binaryType = 'arraybuffer'
    dc.bufferedAmountLowThreshold = HIGH_WATER / 4
    dc.onopen = () => { link.resolve(); this.announce(); this.hooks.changed() }
    dc.onclose = () => { if (this.links.get(link.id) === link) this.drop(link.id) }
    dc.onmessage = (e) => { if (typeof e.data === 'string') void this.control(link, JSON.parse(e.data)); else this.chunk(link, new Uint8Array(e.data)) }
    if (dc.readyState === 'open') dc.onopen(new Event('open'))
  }
  private say(link: Link, m: unknown) { if (link.dc?.readyState === 'open') link.dc.send(JSON.stringify(m)) }

  announce() {
    const have = this.hooks.myShas().sort(), text = have.join()
    for (const l of this.open().values()) if (l.announced !== text) { l.announced = text; this.say(l, { t: 'have', have }) }
  }
  offer(id: string, resourceId: string) { const l = this.links.get(id); if (l) this.say(l, { t: 'offer', id: resourceId }) }

  private async control(link: Link, m: { t: string; have?: string[]; sha?: string; offset?: number; id?: string }) {
    if (m.t === 'have' && Array.isArray(m.have)) { link.have = m.have; this.hooks.changed() }
    else if (m.t === 'offer' && m.id) this.hooks.offered(link.id, m.id)
    else if (m.t === 'want' && m.sha) await this.sendFile(link, m.sha, m.offset ?? 0)
    else if (m.t === 'no' && link.incoming) link.incoming.fail(new Error(`${link.name} no longer has this file.`))
  }

  private async sendFile(link: Link, sha: string, offset: number) {
    const data = this.hooks.myShas().includes(sha) ? await this.hooks.blob(sha) : undefined
    if (!data) return this.say(link, { t: 'no', sha })
    const dc = link.dc!
    for (let i = Math.max(0, offset); i < data.byteLength; i += CHUNK) {
      if (dc.readyState !== 'open') return
      if (dc.bufferedAmount > HIGH_WATER) {
        await new Promise<void>((go) => {
          dc.addEventListener('bufferedamountlow', () => go(), { once: true })
          dc.addEventListener('close', () => go(), { once: true })
        })
        if (dc.readyState !== 'open') return
      }
      dc.send(data.slice(i, i + CHUNK))
    }
  }

  /** Ask a classmate for a file from `offset` onwards. One file at a time per classmate. */
  request(id: string, sha: string, offset: number, size: number, onChunk: (c: Uint8Array) => Promise<void>): Promise<void> {
    const link = this.links.get(id)
    if (!link) return Promise.reject(new Error('The connection to your classmate ended.'))
    if (offset >= size) return Promise.resolve()
    const run = () => new Promise<void>((resolve, reject) => {
      if (link.dc?.readyState !== 'open') return reject(new Error('The connection to your classmate ended.'))
      const end = (fn: () => void) => { if (link.incoming !== job) return; clearTimeout(job.timer); link.incoming = null; void job.busy.then(fn, reject) }
      const job: Incoming = {
        sha, got: offset, size, onChunk, busy: Promise.resolve(), timer: setTimeout(() => this.drop(id, new Error(`${link.name}'s phone stopped answering.`)), STALL),
        done: () => end(resolve), fail: (e) => end(() => reject(e)),
      }
      link.incoming = job
      this.say(link, { t: 'want', sha, offset })
    })
    const turn = link.turn.then(run, run)
    link.turn = turn.catch(() => {})
    return turn
  }
  private chunk(link: Link, data: Uint8Array) {
    const job = link.incoming
    if (!job) return
    clearTimeout(job.timer)
    job.timer = setTimeout(() => this.drop(link.id, new Error(`${link.name}'s phone stopped answering.`)), STALL)
    job.got += data.length
    job.busy = job.busy.then(() => job.onChunk(data))
    if (job.got >= job.size) job.done()
  }
}

/** Browsers hide the local address behind a random .local name, which many routers can't
 *  look up. The hub saw the real address, so offer that as well. */
function withRealAddress(c: RTCIceCandidateInit, ip: string): RTCIceCandidateInit[] {
  const parts = (c.candidate ?? '').split(' ')
  if (!parts[4]?.endsWith('.local') || !/^\d+\.\d+\.\d+\.\d+$/.test(ip) || ip.startsWith('127.')) return [c]
  parts[4] = ip
  return [c, { ...c, candidate: parts.join(' ') }]
}
