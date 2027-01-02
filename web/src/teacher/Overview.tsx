import { useState } from 'react'
import { Book, Dialog, Field, go, Icon, plural, Problem, useBusy } from '../ui'
import { api, type ContentList, type OverviewData, useData } from './api'

export const spaced = (code: string) => `${code.slice(0, 3)} ${code.slice(3)}`

export function Overview() {
  const { data, error } = useData<OverviewData>('overview'), [adding, setAdding] = useState(false), [find, setFind] = useState('')
  if (!data) return error ? <Problem>{error}</Problem> : <p>Loading…</p>
  const wanted = find.trim().toLowerCase(), found = wanted ? data.students.filter((s) => s.name.toLowerCase().includes(wanted)) : []
  return (
    <>
      <h1>Your classes</h1>
      {!data.classes.length && <section className="card"><h2>Make your first class</h2><p>Each class has a code. Students type it once, and then you see how they're doing. A student can be in several teachers' classes with one account.</p></section>}
      {data.classes.length > 0 && <ul className="classes">{data.classes.map((k) => (
        <li key={k.id}><a className="card" href={`#/teach/class/${k.id}`}>
          <span className="what"><Book subject={k.subject} kind="people" /><h2>{k.name}</h2></span>
          <p>{plural(k.students, 'student')}, {plural(k.lessons, 'lesson')}</p>
          <p>{k.average === null ? <span className="muted">No quizzes taken yet</span> : <><b>{k.average}%</b> average. {k.struggling ? `${plural(k.struggling, 'student')} below 60%.` : 'Nobody below 60%.'}</>}</p>
          <p className="muted">Code <b className="code">{spaced(k.code)}</b></p>
        </a></li>))}</ul>}
      <div className="row"><button className="primary" onClick={() => setAdding(true)}><Icon name="plus" size={18} /> New class</button></div>
      {adding && <NewClass close={() => setAdding(false)} />}
      {data.students.length > 0 && <section className="card"><h2>{plural(data.students.length, 'student')} across your classes</h2>
        <Field label="Find a student"><input type="search" value={find} onChange={(e) => setFind(e.target.value)} /></Field>
        {wanted && !found.length && <p className="muted">Nobody in your classes has that name.</p>}
        {found.length > 0 && <ul className="list">{found.slice(0, 20).map((s) => <li key={s.id}><a className="what" href={`#/teach/student/${s.id}`}><span><b>{s.name}</b><small>{s.classes.join(', ')}</small></span></a></li>)}</ul>}
      </section>}
    </>
  )
}

function NewClass({ close }: { close(): void }) {
  const { data } = useData<ContentList>('content'), { busy, error, run } = useBusy(), [name, setName] = useState(''), [subject, setSubject] = useState('')
  return (
    <Dialog title="New class" onClose={close}>
      <form onSubmit={(e) => { e.preventDefault(); void run(async () => { const made = await api<{ id: string }>('classes', { name, subject }); go(`teach/class/${made.id}`) }) }}>
        <Field label="Class name" hint="Such as Maths 9A. Students see this."><input value={name} onChange={(e) => setName(e.target.value)} required maxLength={60} /></Field>
        <Field label="Subject" hint="The class starts with every lesson on this subject. You can change that."><input value={subject} onChange={(e) => setSubject(e.target.value)} list="class-subjects" maxLength={60} /></Field>
        <datalist id="class-subjects">{[...new Set(data?.resources.map((r) => r.subject))].map((s) => <option key={s} value={s} />)}</datalist>
        <Problem>{error}</Problem>
        <div className="row"><button type="button" onClick={close}>Cancel</button><button className="primary" disabled={busy || !name.trim()}>Make class</button></div>
      </form>
    </Dialog>
  )
}
