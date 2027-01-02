import { useState } from 'react'
import { Book, Dialog, Field, go, Icon, Problem, size, useBusy } from '../ui'
import { api, type ContentList, useData } from './api'

export function ContentPage() {
  const { data, error, load } = useData<ContentList>('content'), [adding, setAdding] = useState<'file' | 'link' | null>(null)
  if (!data) return error ? <Problem>{error}</Problem> : <p>Loading…</p>
  const subjects = [...new Set(data.resources.map((r) => r.subject))]
  const jobs = data.links.filter((l) => l.status !== 'done')
  return (
    <>
      <h1>Lessons</h1>
      <p className="muted">Every teacher here can use these in their classes. Only the teacher who made one, or the lead teacher, can change it.</p>
      <div className="row">
        <a className="button primary" href="#/teach/edit/new-lesson"><Icon name="plus" size={18} /> New lesson</a>
        <a className="button" href="#/teach/edit/new-quiz"><Icon name="plus" size={18} /> New quiz</a>
        <button onClick={() => setAdding('file')}><Icon name="pdf" size={18} /> Add a file</button>
        <button onClick={() => setAdding('link')}><Icon name="link" size={18} /> Add from the web</button>
      </div>
      {adding && <Add kind={adding} subjects={subjects} close={() => setAdding(null)} done={() => { setAdding(null); load() }} />}
      {jobs.length > 0 && <section className="card"><h2>From the web</h2><ul className="list">{jobs.map((j) => (
        <li key={j.id}><span className="what"><Icon name="cloud" /><span><b>{j.fields.title}</b><small className={j.status === 'failed' ? 'problem' : ''}>{j.status === 'waiting' ? 'The hub will download this when it has internet' : j.detail}</small></span></span>
          <button onClick={() => void api(`links/${j.id}`, undefined, 'DELETE').then(load)}>{j.status === 'failed' ? 'Dismiss' : 'Cancel'}</button></li>))}</ul></section>}
      {!data.resources.length && <section className="card"><h2>The library is empty</h2><p>Write a lesson or add a PDF, and students on this Wi-Fi can save it straight away.</p></section>}
      {subjects.map((s) => (
        <section className="card" key={s}><h2>{s}</h2><ul className="list">
          {data.resources.filter((r) => r.subject === s).map((r) => (
            <li key={r.id}><a className="what" href={`#/teach/edit/${r.id}`}><Book subject={r.subject} kind={r.kind} /><span><b>{r.title}</b><small>{r.topic}, level {r.level}, {size(r.size)}{r.owner ? `, by ${r.owner}` : ''}</small></span></a></li>))}
        </ul></section>
      ))}
    </>
  )
}

function Add({ kind, subjects, close, done }: { kind: 'file' | 'link'; subjects: string[]; close(): void; done(): void }) {
  const { busy, error, run } = useBusy(), [title, setTitle] = useState('')
  return (
    <Dialog title={kind === 'file' ? 'Add a file' : 'Add from the web'} onClose={close}>
      <form onSubmit={(e) => {
        e.preventDefault()
        const form = new FormData(e.currentTarget)
        void run(async () => { await api(kind === 'file' ? 'files' : 'links', kind === 'file' ? form : Object.fromEntries(form)); done(); if (kind === 'file') go('teach/content') })
      }}>
        {kind === 'file' ? <Field label="File" hint="A PDF or picture, up to 100 MB."><input type="file" name="file" accept=".pdf,image/*" required onChange={(e) => { if (!title) setTitle(e.target.files?.[0]?.name.replace(/\.\w+$/, '').replace(/[-_]+/g, ' ') ?? '') }} /></Field>
          : <Field label="Web address" hint="A link straight to a PDF or picture. If the hub is offline, it downloads later."><input type="url" name="url" required placeholder="https://" /></Field>}
        <Field label="Title"><input name="title" value={title} onChange={(e) => setTitle(e.target.value)} required maxLength={200} /></Field>
        <div className="pair"><Field label="Subject"><input name="subject" list="subjects" required maxLength={60} /></Field><Field label="Topic"><input name="topic" required maxLength={60} /></Field></div>
        <datalist id="subjects">{subjects.map((s) => <option key={s} value={s} />)}</datalist>
        <p className="muted">To give it to a class, tick it on that class's page afterwards.</p>
        <Problem>{error}</Problem>
        <div className="row"><button type="button" onClick={close}>Cancel</button><button className="primary" disabled={busy}>{busy ? 'Adding…' : 'Add'}</button></div>
      </form>
    </Dialog>
  )
}
