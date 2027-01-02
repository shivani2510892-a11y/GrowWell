import { useState } from 'react'
import type { LearningRecord } from '../lib/types'
import { ago, Bar, Icon, Problem, useBusy } from '../ui'
import { api, useData } from './api'

interface Detail {
  id: string; name: string; created_at: number; classes: { id: string; name: string }[]
  history: (LearningRecord & { title: string; topic: string })[]
  progress: { resource_id: string; title: string; kind: string; percent: number; completed: boolean }[]
  devices: { id: string; name: string; last_seen: number; last_sync: number | null; pending: number }[]
}
export function ResetPin({ id, name }: { id: string; name: string }) {
  const pin = useBusy(), [fresh, setFresh] = useState('')
  return <>
    {fresh ? <p role="status">The new PIN is <b className="code">{fresh}</b>. Tell {name} now, because it won't be shown again.</p>
      : <button disabled={pin.busy} onClick={() => { if (confirm(`Give ${name} a new PIN? The old one will stop working.`)) void pin.run(async () => setFresh((await api<{ pin: string }>(`students/${id}/pin`, {})).pin)) }}>Reset PIN</button>}
    <Problem>{pin.error}</Problem>
  </>
}
export function StudentPage({ id }: { id: string }) {
  const { data, error } = useData<Detail>(`students/${id}`)
  if (!data) return error ? <Problem>{error}</Problem> : <p>Loading…</p>
  const reading = data.progress.filter((p) => p.kind !== 'quiz')
  return (
    <>
      <a className="back" href={`#/teach/class/${data.classes[0]!.id}`}><Icon name="back" size={18} /> {data.classes[0]!.name}</a>
      <h1>{data.name}</h1>
      <p className="muted">In {data.classes.map((k) => k.name).join(', ')}. You see their work on the lessons of {data.classes.length === 1 ? 'this class' : 'these classes'}.</p>
      <section className="card"><h2>Lessons</h2>
        {!reading.length && <p className="muted">Nothing opened yet.</p>}
        <ul className="topics">{reading.map((p) => <li key={p.resource_id}><span>{p.title}</span><Bar value={p.percent} label={p.title} /><b>{p.completed ? 'Done' : `${p.percent}%`}</b></li>)}</ul>
      </section>
      <section className="card"><h2>History</h2>
        {!data.history.length && <p className="muted">Nothing has synced yet.</p>}
        {data.history.length > 0 && <table><thead><tr><th>What</th><th className="num">Score</th><th>When</th></tr></thead>
          <tbody>{data.history.map((h) => <tr key={h.id}><td>{h.title}</td><td className="num">{h.type === 'attempt' ? `${h.payload.right} of ${h.payload.total}` : 'Finished'}</td><td>{ago(h.created_at)}</td></tr>)}</tbody></table>}
      </section>
      <section className="card"><h2>Devices</h2>
        <ul>{data.devices.map((d) => <li key={d.id}>{d.name}, last seen {ago(d.last_seen)}{d.pending > 0 && `, ${d.pending} waiting to send`}</li>)}</ul>
        <ResetPin id={id} name={data.name} />
      </section>
    </>
  )
}
