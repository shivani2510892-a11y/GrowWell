import { type FormEvent, useState } from 'react'
import { Field, plural, Problem, useBusy } from '../ui'
import { api, useData } from './api'
import { ResetPin } from './StudentPage'

interface School {
  teachers: { id: string; name: string; lead: boolean; from_other_hub: boolean; classes: string[]; students: number }[]
  students: { id: string; name: string; from_other_hub: boolean; classes: string[] }[]
}
const SHOWN = 50

/** For the lead teacher: who teaches here, and every student's name. Results stay with each class's teacher. */
export function SchoolPage() {
  const { data, error, load } = useData<School>('school'), [name, setName] = useState(''), [find, setFind] = useState('')
  const [fresh, setFresh] = useState<{ name: string; passcode: string }>(), [picked, setPicked] = useState(''), act = useBusy()
  if (!data) return error ? <Problem>{error}</Problem> : <p>Loading…</p>
  const add = (e: FormEvent) => { e.preventDefault(); void act.run(async () => { setFresh(await api('teachers', { name })); setName(''); load() }) }
  const found = data.students.filter((s) => s.name.toLowerCase().includes(find.trim().toLowerCase()))
  return (
    <>
      <h1>School</h1>
      <section className="card"><h2>{plural(data.teachers.length, 'teacher')}</h2>
        {fresh && <p role="status">{fresh.name} can sign in with the passcode <b className="code">{fresh.passcode}</b>. Write it down now, because it won't be shown again. They can change it after signing in.</p>}
        <Problem>{act.error}</Problem>
        <div className="scroll"><table>
          <thead><tr><th>Name</th><th>Classes</th><th className="num">Students</th><th /></tr></thead>
          <tbody>{data.teachers.map((t) => (
            <tr key={t.id}><td>{t.name}{t.lead && <small> lead teacher, you</small>}{t.from_other_hub && <small> from another hub</small>}</td><td>{t.classes.join(', ') || '–'}</td><td className="num">{t.students}</td>
              <td>{!t.lead && <div className="row">
                <button disabled={act.busy} onClick={() => { if (confirm(`Give ${t.name} a new passcode? The old one will stop working.`)) void act.run(async () => setFresh({ name: t.name, ...(await api<{ passcode: string }>(`teachers/${t.id}/passcode`, {})) })) }}>New passcode</button>
                <button className="danger" disabled={act.busy} onClick={() => { if (confirm(`Remove ${t.name}? They can no longer sign in, and their classes move to you. Students keep their lessons and work.`)) void act.run(async () => { await api(`teachers/${t.id}`, undefined, 'DELETE'); load() }) }}>Remove</button></div>}</td></tr>))}</tbody>
        </table></div>
        <form onSubmit={add}>
          <Field label="Add a teacher" hint="Use the name students know them by. They get a passcode to sign in with."><input value={name} onChange={(e) => setName(e.target.value)} required maxLength={60} placeholder="Mr Khan" /></Field>
          <div><button className="primary" disabled={act.busy || !name.trim()}>Add teacher</button></div>
        </form>
      </section>
      <section className="card"><h2>{plural(data.students.length, 'student')}</h2>
        <p className="muted">Everyone who has joined, in case someone forgets their PIN. Results are only shown to the teacher of each class.</p>
        <Field label="Find a student"><input type="search" value={find} onChange={(e) => setFind(e.target.value)} /></Field>
        <div className="scroll"><table>
          <thead><tr><th>Name</th><th>Classes</th><th /></tr></thead>
          <tbody>{found.slice(0, SHOWN).map((s) => <tr key={s.id}><td>{s.name}{s.from_other_hub && <small> from another hub</small>}</td><td>{s.classes.join(', ') || <span className="muted">No class yet</span>}</td>
            <td>{picked === s.id ? <ResetPin id={s.id} name={s.name} /> : <button onClick={() => setPicked(s.id)}>PIN</button>}</td></tr>)}</tbody>
        </table></div>
        {found.length > SHOWN && <p className="muted">Showing {SHOWN} of {found.length}. Type part of a name to find someone.</p>}
      </section>
    </>
  )
}
