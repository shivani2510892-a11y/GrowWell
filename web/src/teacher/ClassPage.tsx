import { useState } from 'react'
import { PASS } from '../lib/recommend'
import type { Resource } from '../lib/types'
import { ago, Bar, Field, go, Icon, plural, Problem, useBusy } from '../ui'
import { api, type ClassData, type ConnectInfo, type ContentList, useData } from './api'
import { useQr } from './Connect'
import { spaced } from './Overview'

export function ClassPage({ id }: { id: string }) {
  const { data, error, load } = useData<ClassData>(`classes/${id}`), [find, setFind] = useState('')
  if (!data) return error ? <Problem>{error}</Problem> : <p>Loading…</p>
  const names = new Map(data.students.map((s) => [s.id, s.name]))
  const shown = data.students.filter((s) => s.name.toLowerCase().includes(find.trim().toLowerCase()))
  return (
    <>
      <a className="back" href="#/teach"><Icon name="back" size={18} /> Your classes</a>
      <h1>{data.name}</h1>
      <Invite data={data} open={!data.students.length} load={load} />
      <Lessons data={data} load={load} />
      {data.students.length > 0 && <section className="card">
        <h2>Where the class needs help</h2>
        {!data.topics.length && <p className="muted">Topics appear here once students have taken a quiz.</p>}
        <ul className="gaps">
          {data.topics.map((t) => (
            <li key={t.subject + t.topic} title={`${t.topic}: ${t.average}% average from ${plural(t.students, 'student')}`}>
              <span><b>{t.topic}</b><small>{t.subject}</small></span>
              <Bar value={t.average} label={`${t.topic} average`} /><b className="value">{t.average}%</b>
              <small>{t.struggling.length ? <><b>Needs support:</b> {t.struggling.slice(0, 12).map((id, i) => <span key={id}>{i > 0 && ', '}<a href={`#/teach/student/${id}`}>{names.get(id) ?? 'Student'}</a></span>)}{t.struggling.length > 12 && ` and ${t.struggling.length - 12} more`}</> : `Everyone scored ${PASS}% or more`}</small>
            </li>
          ))}
        </ul>
        {data.topics.length > 0 && <p className="muted">Average of each student's latest score.</p>}
      </section>}
      {data.questions.length > 0 && (
        <section className="card"><h2>Hardest questions</h2>
          <table><thead><tr><th>Question</th><th>Quiz</th><th className="num">Got it right</th></tr></thead>
            <tbody>{data.questions.map((q) => <tr key={q.quiz_id + q.prompt}><td>{q.prompt}</td><td><a href={`#/teach/edit/${q.quiz_id}`}>{q.quiz}</a></td><td className="num">{q.right} of {q.total}</td></tr>)}</tbody></table>
        </section>
      )}
      {data.students.length > 0 && <section className="card"><h2>{plural(data.students.length, 'student')}</h2>
        {data.students.length > 15 && <Field label="Find a student"><input type="search" value={find} onChange={(e) => setFind(e.target.value)} /></Field>}
        <div className="scroll"><table>
          <thead><tr><th>Name</th><th className="num">Lessons</th><th className="num">Quizzes taken</th><th className="num">Average</th><th>Last sync</th><th /></tr></thead>
          <tbody>{shown.map((s) => (
            <tr key={s.id}><td><a href={`#/teach/student/${s.id}`}>{s.name}</a>{s.from_other_hub && <small> from another hub</small>}</td><td className="num">{s.lessons_done} of {data.lesson_total}</td><td className="num">{s.attempts}</td>
              <td className="num">{s.average === null ? '–' : `${s.average}%`}</td><td>{ago(s.last_sync)}{s.pending > 0 && <small className="waiting"> {s.pending} still on their device</small>}</td>
              <td><button aria-label={`Remove ${s.name} from this class`} onClick={() => { if (confirm(`Remove ${s.name} from ${data.name}? Their account and work are kept. To stop them joining again, also change the class code.`)) void api(`classes/${id}/students/${s.id}`, undefined, 'DELETE').then(load) }}><Icon name="trash" size={18} /></button></td></tr>))}</tbody>
        </table></div>
      </section>}
      <Settings data={data} load={load} />
    </>
  )
}

function Invite({ data, open, load }: { data: ClassData; open: boolean; load(): void }) {
  const { data: net } = useData<ConnectInfo>('connect'), { busy, error, run } = useBusy()
  const url = net?.ips[0] ? `http://${net.ips[0]}:${net.http_port}/#/join/${data.code}` : '', qr = useQr(url)
  return (
    <details className="card" open={open || undefined}><summary>Add students with the code {spaced(data.code)}</summary>
      <div className="join card">
        {qr && <img src={qr} alt={`QR code to join ${data.name}`} width="200" height="200" />}
        <div>
          <p>On the hub's Wi-Fi, students scan this, or open GrowWell, choose <b>Join a class</b> and type:</p>
          <p className="address">{spaced(data.code)}</p>
          <p className="muted">Students who already have an account use the same one.</p>
          <Problem>{error}</Problem>
          <button disabled={busy} onClick={() => { if (confirm('Change the code? The old one stops working. Students already in the class stay.')) void run(async () => { await api(`classes/${data.id}/code`, {}); load() }) }}>Change the code</button>
        </div>
      </div>
    </details>
  )
}

/** Quizzes and attached files come along with their lesson, so they aren't listed on their own. */
function pickable(all: Resource[]) {
  const lessons = all.filter((r) => r.kind === 'lesson'), ids = new Set(lessons.map((r) => r.id)), inside = new Set(lessons.flatMap((r) => r.attachments))
  return all.filter((r) => !inside.has(r.id) && !(r.kind === 'quiz' && r.lesson_id && ids.has(r.lesson_id)))
}
function Lessons({ data, load }: { data: ClassData; load(): void }) {
  const { data: all } = useData<ContentList>('content'), { busy, error, run } = useBusy(), [picks, setPicks] = useState<string[]>()
  const list = pickable(all?.resources ?? []), now = picks ?? data.resource_ids, subjects = [...new Set(list.map((r) => r.subject))]
  const first = data.subject.trim().toLowerCase()
  subjects.sort((a, b) => Number(b.toLowerCase() === first) - Number(a.toLowerCase() === first) || a.localeCompare(b))
  return (
    <details className="card" open={!data.resource_ids.length || undefined}><summary>{data.resource_ids.length ? `Lessons for this class: ${list.filter((r) => data.resource_ids.includes(r.id)).length} of ${list.length}` : 'Choose lessons for this class'}</summary>
      <p className="muted">Students see these first, and results on this page count only these. Quizzes and files come with their lesson.</p>
      {subjects.map((s) => <section key={s}><h3>{s}</h3>{list.filter((r) => r.subject === s).map((r) => (
        <label className="choice" key={r.id}><input type="checkbox" checked={now.includes(r.id)} onChange={() => setPicks(now.includes(r.id) ? now.filter((x) => x !== r.id) : [...now, r.id])} />{r.title}</label>))}</section>)}
      <Problem>{error}</Problem>
      <div className="row"><button className="primary" disabled={busy || !picks} onClick={() => void run(async () => { await api(`classes/${data.id}`, { resource_ids: now }, 'PATCH'); setPicks(undefined); load() })}>Save</button>
        <a className="button" href="#/teach/edit/new-lesson"><Icon name="plus" size={18} /> New lesson</a></div>
    </details>
  )
}

function Settings({ data, load }: { data: ClassData; load(): void }) {
  const [name, setName] = useState(data.name), { busy, error, run } = useBusy()
  return (
    <details className="card"><summary>Rename or remove this class</summary>
      <form onSubmit={(e) => { e.preventDefault(); void run(async () => { await api(`classes/${data.id}`, { name }, 'PATCH'); load() }) }}>
        <Field label="Class name"><input value={name} onChange={(e) => setName(e.target.value)} required maxLength={60} /></Field>
        <Problem>{error}</Problem>
        <div className="row"><button disabled={busy || !name.trim()}>Rename</button>
          <button type="button" className="danger" disabled={busy} onClick={() => { if (confirm(`Remove ${data.name}? Students keep their accounts, lessons and work, but you will no longer see this class.`)) void run(async () => { await api(`classes/${data.id}`, undefined, 'DELETE'); go('teach') }) }}>Remove class</button></div>
      </form>
    </details>
  )
}
