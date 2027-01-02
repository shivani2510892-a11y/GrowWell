import { useEffect, useState } from 'react'
import { newId } from '../lib/ids'
import type { Question, Quiz, Resource } from '../lib/types'
import { ago, Field, go, Icon, Problem, useBusy } from '../ui'
import { api, type ContentList, type OverviewData, useData } from './api'

type Full = Resource & { can_edit: boolean; classes: string[]; content: { body: string } | Quiz | null; versions: { sha256: string; version: number; title: string; at: number }[] }
type Draft = Pick<Resource, 'kind' | 'title' | 'subject' | 'topic' | 'level' | 'description' | 'requires' | 'attachments' | 'lesson_id'>
const blank: Draft = { kind: 'lesson', title: '', subject: '', topic: '', level: 1, description: '', requires: [], attachments: [], lesson_id: null }
const newQuestion = (): Question => ({ id: newId().slice(0, 8), type: 'single', prompt: '', options: ['', ''], answer: 0, explain: '' })

export function Editor({ id }: { id: string }) {
  const isNew = id.startsWith('new-')
  const { data: all } = useData<ContentList>('content'), { data: mine } = useData<OverviewData>('overview')
  const [rooms, setRooms] = useState<string[]>([])
  const [d, setD] = useState<Draft>({ ...blank, kind: id === 'new-quiz' ? 'quiz' : 'lesson' })
  const [body, setBody] = useState(''), [questions, setQuestions] = useState<Question[]>([newQuestion()])
  const [loaded, setLoaded] = useState<Full>(), { busy, error, run, setError } = useBusy()
  useEffect(() => {
    if (isNew) return
    api<Full>(`content/${id}`).then((r) => {
      setLoaded(r); setD(r); setRooms(r.classes)
      if (r.kind === 'lesson') setBody((r.content as { body: string }).body)
      if (r.kind === 'quiz') setQuestions((r.content as Quiz).questions)
    }, (e: Error) => setError(e.message))
  }, [id])
  const only = mine?.classes.length === 1 ? mine.classes[0]!.id : ''
  useEffect(() => { if (isNew && only) setRooms([only]) }, [isNew, only]) // With a single class, a new lesson is almost always for it.
  if (!isNew && !loaded) return error ? <Problem>{error}</Problem> : <p>Loading…</p>

  const set = (p: Partial<Draft>) => setD({ ...d, ...p })
  const lessons = all?.resources.filter((r) => r.kind === 'lesson' && r.id !== id) ?? []
  const files = all?.resources.filter((r) => r.kind === 'pdf' || r.kind === 'image') ?? []
  const toggle = (list: string[], x: string) => (list.includes(x) ? list.filter((y) => y !== x) : [...list, x])
  const publish = () => run(async () => {
    const { kind, title, subject, topic, level, description, requires, attachments, lesson_id } = d
    await api('content', {
      id: loaded?.id, base_version: loaded?.version, kind, title, subject, topic, level, description, requires, attachments, lesson_id,
      content: kind === 'lesson' ? { body } : kind === 'quiz' ? { questions } : null, classes: rooms,
    })
    go('teach/content')
  })
  const locked = !!loaded && !loaded.can_edit
  const what = { lesson: 'lesson', quiz: 'quiz', pdf: 'file', image: 'picture' }[d.kind]

  return (
    <form className="editor" onSubmit={(e) => { e.preventDefault(); void publish() }}>
      <a className="back" href="#/teach/content"><Icon name="back" size={18} /> Lessons</a>
      <h1>{isNew ? `New ${what}` : locked ? d.title : `Edit ${what}`}</h1>
      {locked && <p className="card">You can use this in your classes, but only the teacher who made it, or the lead teacher, can change it. Choose it on your class's page.</p>}
      <fieldset className="editor" disabled={locked}>
      <section className="card">
        <Field label="Title"><input value={d.title} onChange={(e) => set({ title: e.target.value })} required maxLength={200} /></Field>
        <div className="pair">
          <Field label="Subject"><input value={d.subject} onChange={(e) => set({ subject: e.target.value })} required maxLength={60} list="subjects" /></Field>
          <Field label="Topic"><input value={d.topic} onChange={(e) => set({ topic: e.target.value })} required maxLength={60} list="topics" /></Field>
          <Field label="Level"><input type="number" min={1} max={12} value={d.level} onChange={(e) => set({ level: Number(e.target.value) || 1 })} /></Field>
        </div>
        <datalist id="subjects">{[...new Set(all?.resources.map((r) => r.subject))].map((s) => <option key={s} value={s} />)}</datalist>
        <datalist id="topics">{[...new Set(all?.resources.map((r) => r.topic))].map((s) => <option key={s} value={s} />)}</datalist>
        <Field label="Short description"><input value={d.description} onChange={(e) => set({ description: e.target.value })} maxLength={300} /></Field>
        {d.kind === 'quiz' && <Field label="Lesson this quiz checks" hint="Suggestions use this link to send students back to the right lesson."><select value={d.lesson_id ?? ''} onChange={(e) => set({ lesson_id: e.target.value || null })}><option value="">None</option>{lessons.map((l) => <option key={l.id} value={l.id}>{l.title}</option>)}</select></Field>}
      </section>
      {d.kind === 'lesson' && <>
        <section className="card">
          <Field label="Lesson" hint="Start a line with ## for a heading or - for a list. Put **two stars** around words to make them bold."><textarea rows={18} value={body} onChange={(e) => setBody(e.target.value)} required /></Field>
        </section>
        <section className="card">
          <h2>Files that go with it</h2>
          <p className="muted">These are saved to a student's device along with the lesson.</p>
          {!files.length && <p>Add a PDF or picture from the Lessons page first.</p>}
          {files.map((f) => <div className="choice" key={f.id}><label><input type="checkbox" checked={d.attachments.includes(f.id)} onChange={() => set({ attachments: toggle(d.attachments, f.id) })} />{f.title}</label>
            {f.kind === 'image' && !body.includes(`res:${f.id}`) && <button type="button" onClick={() => { setBody(`${body.trimEnd()}\n\n![${f.title}](res:${f.id})\n`); if (!d.attachments.includes(f.id)) set({ attachments: [...d.attachments, f.id] }) }}>Show in the lesson</button>}</div>)}
        </section>
        <section className="card">
          <h2>Lessons to finish first</h2>
          {!lessons.length && <p>There are no other lessons yet.</p>}
          {lessons.map((l) => <label className="choice" key={l.id}><input type="checkbox" checked={d.requires.includes(l.id)} onChange={() => set({ requires: toggle(d.requires, l.id) })} />{l.title}</label>)}
        </section>
      </>}
      {d.kind === 'quiz' && <>
        {questions.map((q, i) => <QuestionCard key={q.id} q={q} n={i + 1} set={(x) => setQuestions(questions.map((y) => (y.id === q.id ? x : y)))} remove={questions.length > 1 ? () => setQuestions(questions.filter((y) => y.id !== q.id)) : undefined} />)}
        <button type="button" onClick={() => setQuestions([...questions, newQuestion()])}><Icon name="plus" size={18} /> Add a question</button>
      </>}
      {!locked && !!mine?.classes.length && !(d.kind === 'quiz' && d.lesson_id) && (
        <section className="card"><h2>Classes that get this</h2>
          {mine.classes.map((k) => <label className="choice" key={k.id}><input type="checkbox" checked={rooms.includes(k.id)} onChange={() => setRooms(toggle(rooms, k.id))} />{k.name}</label>)}
        </section>)}
      </fieldset>
      {loaded && loaded.versions.length > 1 && <details className="card"><summary>Earlier versions</summary><ul>{loaded.versions.map((v) => <li key={v.sha256}>Version {v.version}, “{v.title}”{v.at > 1 && `, ${ago(v.at)}`}{v.sha256 === loaded.sha256 && ' (current)'}</li>)}</ul></details>}
      <Problem>{error}</Problem>
      {!locked && <div className="row">
        <button className="primary" disabled={busy}>{loaded ? 'Publish changes' : 'Publish'}</button>
        {loaded && <button type="button" className="danger" disabled={busy} onClick={() => { if (confirm(`Remove “${d.title}”? It will also be removed from students' devices. Their results are kept.`)) void run(async () => { await api(`content/${id}`, undefined, 'DELETE'); go('teach/content') }) }}>Remove</button>}
      </div>}
    </form>
  )
}

function QuestionCard({ q, n, set, remove }: { q: Question; n: number; set(q: Question): void; remove?: () => void }) {
  const options = q.options ?? [], multi = q.type === 'multi', right = multi ? (q.answer as number[]) : [q.answer as number]
  const change = (type: Question['type']) => set({ ...q, type, options: type === 'single' || type === 'multi' ? (options.length ? options : ['', '']) : undefined, answer: type === 'single' ? 0 : type === 'multi' ? [0] : '' })
  const drop = (i: number) => {
    const keep = right.filter((x) => x !== i).map((x) => (x > i ? x - 1 : x))
    set({ ...q, options: options.filter((_, j) => j !== i), answer: multi ? keep : (keep[0] ?? 0) })
  }
  return (
    <fieldset className="card">
      <legend className="sr">Question {n}</legend>
      <header className="row between"><h2>Question {n}</h2>{remove && <button type="button" onClick={remove}><Icon name="trash" size={18} /> Remove</button>}</header>
      <div className="pair wide"><Field label="Question"><input value={q.prompt} onChange={(e) => set({ ...q, prompt: e.target.value })} required /></Field>
        <Field label="Answer type"><select value={q.type} onChange={(e) => change(e.target.value as Question['type'])}><option value="single">One choice</option><option value="multi">Several choices</option><option value="number">Number</option><option value="text">Word or phrase</option></select></Field></div>
      {options.length > 0 && <><p className="muted">Mark the correct {multi ? 'choices' : 'choice'}.</p>
        {options.map((o, i) => <div className="option" key={i}><input type={multi ? 'checkbox' : 'radio'} name={`right-${q.id}`} checked={right.includes(i)} aria-label={`Choice ${i + 1} is correct`} onChange={() => set({ ...q, answer: multi ? (right.includes(i) ? right.filter((x) => x !== i) : [...right, i]) : i })} />
          <input value={o} aria-label={`Choice ${i + 1}`} required onChange={(e) => set({ ...q, options: options.map((x, j) => (j === i ? e.target.value : x)) })} />
          {options.length > 2 && <button type="button" aria-label={`Remove choice ${i + 1}`} onClick={() => drop(i)}><Icon name="trash" size={18} /></button>}</div>)}
        <button type="button" onClick={() => set({ ...q, options: [...options, ''] })}>Add a choice</button></>}
      {q.type === 'number' && <Field label="Correct answer" hint="Students can also write it as a fraction, such as 3/4."><input value={String(q.answer)} onChange={(e) => set({ ...q, answer: e.target.value })} required /></Field>}
      {q.type === 'text' && <Field label="Accepted answers" hint="Separate different spellings with commas."><input value={Array.isArray(q.answer) ? q.answer.join(',') : String(q.answer)} onChange={(e) => set({ ...q, answer: e.target.value.split(',') })} required /></Field>}
      <Field label="Explanation" hint="Shown after the quiz is marked."><input value={q.explain} onChange={(e) => set({ ...q, explain: e.target.value })} /></Field>
    </fieldset>
  )
}
