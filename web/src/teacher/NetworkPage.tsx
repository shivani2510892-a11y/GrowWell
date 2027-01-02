// Draws only what the hub reports: devices with an open connection, files being sent, and
// events written when they happened. Nothing here is generated for show.
import { useCallback, useEffect, useRef, useState } from 'react'
import { ago, Icon, initials, plural, Problem, size } from '../ui'
import { api, type Device, type Flow, type NetEvent, type Network, useLive } from './api'

const W = 960, H = 640, HUB = { x: W / 2, y: 320 }, CLOUD = { x: W / 2, y: 52 }
type Point = { x: number; y: number }

/** Rings around the hub, leaving a gap at the top for the internet link. Order is by device
 *  id, so a device keeps its place as others come and go. */
function place(devices: Device[]) {
  const caps = [14]
  if (devices.length > 14) for (caps[0] = 20; caps.reduce((a, b) => a + b) < devices.length;) caps.push(20 + caps.length * 12)
  const room = caps.reduce((a, b) => a + b)
  let left = devices.length
  const rings = caps.map((cap, i) => { const n = i === caps.length - 1 ? left : Math.min(left, Math.round((devices.length * cap) / room)); left -= n; return n })
  const spots = new Map<string, Point>()
  let k = 0
  rings.forEach((n, ring) => {
    const grow = rings.length === 1 ? 0.8 : 0.42 + (0.56 * ring) / (rings.length - 1)
    for (let i = 0; i < n; i++) {
      const a = -Math.PI / 2 + 0.55 + ((2 * Math.PI - 1.1) * (i + 0.5)) / n
      spots.set(devices[k++]!.id, { x: HUB.x + Math.cos(a) * 440 * grow, y: HUB.y + Math.sin(a) * 285 * grow })
    }
  })
  return spots
}
/** Student-to-student links bow away from the hub, so they never cross it. */
const curve = (a: Point, b: Point) => {
  const mx = (a.x + b.x) / 2, my = (a.y + b.y) / 2, len = Math.hypot(b.x - a.x, b.y - a.y) || 1
  let nx = -(b.y - a.y) / len, ny = (b.x - a.x) / len
  const out = nx * (mx - HUB.x) + ny * (my - HUB.y)
  if (Math.abs(out) < 60 ? ny < 0 : out < 0) { nx = -nx; ny = -ny }
  const bow = 40 + len * 0.3
  return `M${a.x} ${a.y}Q${mx + nx * bow} ${my + ny * bow} ${b.x} ${b.y}`
}
interface Pulse { key: number; from: string; to: string; kind: 'file' | 'peer' | 'work' }

export function NetworkPage() {
  const [net, setNet] = useState<Network>(), [error, setError] = useState('')
  const [flows, setFlows] = useState<Map<string, Flow>>(new Map()), [events, setEvents] = useState<NetEvent[]>([]), [pulses, setPulses] = useState<Pulse[]>([])
  const [picked, setPicked] = useState(''), [file, setFile] = useState('')
  const count = useRef(0), waiting = useRef(false)
  const load = useCallback(() => {
    api<Network>('network').then((n) => {
      setNet(n); setError('')
      setEvents((old) => [...new Map([...n.events, ...old].map((e) => [e.id, e])).values()].sort((a, b) => b.at - a.at || b.id! - a.id!).slice(0, 100))
      setFlows(new Map(n.flows.map((f) => [f.id, f])))
    }, (e: Error) => setError(e.message))
  }, [])
  useEffect(load, [load])
  useLive(useCallback((m) => {
    if (m.t === 'changed') { if (!waiting.current) { waiting.current = true; setTimeout(() => { waiting.current = false; load() }, 400) } }
    else if (m.t === 'flow') setFlows((old) => { const next = new Map(old); if (m.flow.state === 'moving') next.set(m.flow.id, m.flow); else next.delete(m.flow.id); return next })
    else {
      setEvents((old) => [m.event, ...old].sort((a, b) => b.at - a.at || b.id! - a.id!).slice(0, 100))
      const p = pulseFor(m.event)
      if (p) { const key = ++count.current; setPulses((old) => [...old.slice(-30), { ...p, key }]); setTimeout(() => setPulses((old) => old.filter((x) => x.key !== key)), 1500) }
    }
  }, [load]))
  if (!net) return error ? <Problem>{error}</Problem> : <p>Loading…</p>

  const spots = place(net.devices)
  const at = (id: string): Point | undefined => (id === 'hub' ? HUB : id === 'cloud' ? CLOUD : spots.get(id))
  const titles = new Map(net.resources.map((r) => [r.sha256, r.title]))
  const people = new Map(net.devices.map((d) => [d.id, d.user_name]))
  const online = net.devices.filter((d) => d.online), pending = net.devices.reduce((n, d) => n + d.pending, 0)
  const chosen = net.devices.find((d) => d.id === picked), dense = net.devices.length > 30, r = dense ? 13 : 23
  const holds = (d: Device) => !file || d.have.includes(file)

  return (
    <>
      <h1>Network</h1>
      <div className="stats">
        <p><b>{online.length}</b> of {plural(net.devices.length, 'device')} connected</p>
        <p><b>{pending}</b> waiting to sync</p>
        <p><b>{flows.size}</b> {flows.size === 1 ? 'file' : 'files'} moving now</p>
        <p><b>{net.links.length}</b> direct {net.links.length === 1 ? 'link' : 'links'}</p>
      </div>
      <label className="filter">Show who has <select value={file} onChange={(e) => setFile(e.target.value)}><option value="">any file</option>{net.resources.map((x) => <option key={x.id} value={x.sha256}>{x.title}</option>)}</select>
        {file && <span>{plural(net.devices.filter(holds).length, 'device')}</span>}</label>
      <div className="map">
        <svg viewBox={`0 0 ${W} ${H}`} role="group" aria-label={`Network map. ${online.length} of ${net.devices.length} devices connected.`}>
          {net.upstream.configured && <line className={`wire ${net.upstream.online ? 'on' : ''}`} x1={HUB.x} y1={HUB.y} x2={CLOUD.x} y2={CLOUD.y} />}
          {net.devices.map((d) => <line key={d.id} className={`wire ${d.online ? 'on' : ''} ${holds(d) ? '' : 'dim'}`} x1={HUB.x} y1={HUB.y} x2={spots.get(d.id)!.x} y2={spots.get(d.id)!.y} />)}
          {net.links.map(([a, b]) => spots.has(a) && spots.has(b) && <path key={a + b} className="wire peer" d={curve(spots.get(a)!, spots.get(b)!)} />)}
          {[...flows.values()].map((f) => {
            const a = at(f.source), b = at(f.target)
            if (!a || !b) return null
            const d = f.via === 'hub' ? `M${a.x} ${a.y}L${b.x} ${b.y}` : curve(a, b)
            return <g key={f.id}><path className={`flow ${f.via}`} d={d} pathLength={100} strokeDasharray={`${Math.max(3, (100 * f.got) / f.size)} 100`} /><title>{titles.get(f.sha)}: {Math.round((100 * f.got) / f.size)}%</title></g>
          })}
          {pulses.map((p) => {
            const a = at(p.from), b = at(p.to)
            if (!a || !b) return null
            const straight = p.from === 'hub' || p.to === 'hub'
            return <circle key={p.key} className={`pulse ${p.kind}`} r="7" style={{ offsetPath: `path("${straight ? `M${a.x} ${a.y}L${b.x} ${b.y}` : curve(a, b)}")` }} />
          })}
          <g className={`node cloud ${net.upstream.online ? 'on' : ''}`} transform={`translate(${CLOUD.x} ${CLOUD.y})`}><circle r="30" /><g transform="translate(-14 -14)"><Icon name="cloud" size={28} /></g>
            <text x="42" y="-2">{net.upstream.configured ? net.upstream.name || 'Cloud' : 'No cloud linked'}</text><text className="sub" x="42" y="16">{net.upstream.configured ? (net.upstream.online ? (net.upstream.pending ? `${net.upstream.pending} to send` : 'Up to date') : `Offline, ${net.upstream.pending} to send`) : 'This hub works on its own'}</text></g>
          <g className="node hub on" transform={`translate(${HUB.x} ${HUB.y})`}><circle r="42" /><g transform="translate(-19 -21)"><Icon name="hub" size={38} /></g><text y="62" textAnchor="middle">{net.hub.name}</text></g>
          {net.devices.map((d) => {
            const p = spots.get(d.id)!
            const label = `${d.user_name}, ${d.online ? 'connected' : `last seen ${ago(d.last_seen)}`}, ${plural(d.have.length, 'file')}, ${d.pending} waiting to sync`
            return (
              <g key={d.id} className={`node device ${d.online ? 'on' : ''} ${holds(d) ? '' : 'dim'} ${picked === d.id ? 'picked' : ''}`} transform={`translate(${p.x} ${p.y})`} role="button" tabIndex={0} aria-label={label} aria-pressed={picked === d.id}
                onClick={() => setPicked(picked === d.id ? '' : d.id)} onKeyDown={(e) => { if (e.key === 'Enter' || e.key === ' ') { e.preventDefault(); setPicked(picked === d.id ? '' : d.id) } }}>
                <title>{label}</title>
                <circle r={r} />{!dense && <text className="initials" y="6" textAnchor="middle">{initials(d.user_name)}</text>}
                {d.pending > 0 && <g transform={`translate(${r * 0.75} ${-r * 0.75})`}><circle className="badge" r={dense ? 8 : 11} /><text className="count" y="4" textAnchor="middle">{d.pending}</text></g>}
                {!dense && <text y={r + 18} textAnchor="middle">{d.user_name.split(' ')[0]}</text>}
              </g>
            )
          })}
        </svg>
        <ul className="legend"><li><i className="l-on" />Connected</li><li><i className="l-off" />Away</li><li><i className="l-badge" />Waiting to sync</li><li><i className="l-hub" />File from the hub</li><li><i className="l-peer" />File between students</li></ul>
      </div>
      <div className="columns">
        <section className="card">
          {chosen ? <>
            <h2>{chosen.user_name}</h2>
            <p>{chosen.name}{chosen.ip && `, ${chosen.ip}`}. {chosen.online ? 'Connected now' : `Last seen ${ago(chosen.last_seen)}`}. Last synced {ago(chosen.last_sync)}. {chosen.pending ? `${plural(chosen.pending, 'item')} waiting to sync.` : 'Nothing waiting.'}</p>
            <h3>Files on this device</h3>
            <ul>{chosen.have.map((s) => titles.get(s)).filter(Boolean).sort().map((t) => <li key={t}>{t}</li>)}</ul>{!chosen.have.length && <p className="muted">None yet.</p>}
          </> : <>
            <h2>Hubs</h2>
            <ul className="list"><li><span className="what"><Icon name="hub" /><span><b>{net.hub.name}</b><small>This hub, {plural(net.resources.length, 'file')} in the library</small></span></span></li>
              {net.other_hubs.map((h) => <li key={h.id}><span className="what"><Icon name="hub" /><span><b>{h.name}</b><small>On this network at {h.url}</small></span></span></li>)}</ul>
            <p className="muted">Choose a device on the map to see what it holds.</p>
          </>}
        </section>
        <section className="card"><h2>What happened</h2>
          {!events.length && <p className="muted">Activity appears here as devices connect.</p>}
          <ol className="feed">{events.slice(0, 40).map((e) => <li key={e.id}><time>{new Date(e.at).toLocaleTimeString([], { hour: '2-digit', minute: '2-digit', second: '2-digit' })}</time><span>{describe(e, titles, people)}</span></li>)}</ol>
        </section>
      </div>
    </>
  )
}

function pulseFor(e: NetEvent): Omit<Pulse, 'key'> | null {
  switch (e.kind) {
    case 'download': return { from: 'hub', to: e.data.device, kind: 'file' }
    case 'peer_transfer': return { from: e.data.source, to: e.data.device, kind: 'peer' }
    case 'sync': return { from: e.data.device, to: 'hub', kind: 'work' }
    case 'upstream_sync': return e.data.sent ? { from: 'hub', to: 'cloud', kind: 'work' } : { from: 'cloud', to: 'hub', kind: 'file' }
    default: return null
  }
}
function describe({ kind, data: d }: NetEvent, titles: Map<string, string>, people: Map<string, string>) {
  const what = `“${titles.get(d.sha) ?? d.title ?? 'an older file'}”`
  switch (kind) {
    case 'device_online': return `${d.name} connected`
    case 'device_offline': return `${d.name} disconnected`
    case 'download': return `${d.name} saved ${what} from the hub (${size(d.bytes)}${d.resumed ? ', resumed' : ''})`
    case 'download_cut': return `${d.name}'s download of ${what} was interrupted after ${size(d.bytes)}`
    case 'peer_transfer': return `${d.name} got ${what} from ${people.get(d.source) ?? d.source_name} (${size(d.size)}${d.resumed ? ', resumed' : ''})`
    case 'sync': return `${d.name} sent ${plural(d.items, 'item')} of work`
    case 'published': return `${d.teacher ?? 'A teacher'} published “${d.title}”, version ${d.version}`
    case 'removed': return `${d.teacher ?? 'A teacher'} removed “${d.title}”`
    case 'fetched': return `The hub downloaded “${d.title}” from the web (${size(d.size)})`
    case 'upstream_online': return `Connected to ${d.name}`
    case 'upstream_offline': return `Lost the connection to ${d.name}`
    case 'upstream_sync': return `Synced with ${d.name}: ${d.sent} sent, ${d.received} received`
    case 'received': return `${plural(d.items, 'change')} arrived from a linked hub`
    default: return kind
  }
}
