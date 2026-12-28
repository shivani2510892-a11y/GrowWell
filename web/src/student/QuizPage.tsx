import { useEffect, useRef, useState } from 'react'
import { getBlob, kv } from '../lib/db'
import { engine, useApp } from '../lib/engine'
import { grade } from '../lib/grading'
import { PASS } from '../lib/recommend'
import type { Answer, Marked, Question, Quiz, Resource } from '../lib/types'
import { Icon, Problem } from '../ui'

interface Draft { sha: string; answers: Record<string, Answer>; started: number }

export function QuizPage({ r, sha: latest }: { r: Resource; sha: string }) {
  const app = useApp()
  const [sha, setSha] = useState(latest) // An update that arrives mid-quiz must not change the questions.
  const [quiz, setQuiz] = useState<Quiz>(), [answers, setAnswers] = useState<Record<string, Answer>>({})
  const [marked, setMarked] = useState<Marked>(), [error, setError] = useState(''), [saving, setSaving] = useState(false)
  const started = useRef(Date.now()), draftKey = `draft:${app.session!.id}:${r.id}`

  useEffect(() => {
    void (async () => {
      const [data, draft] = await Promise.all([getBlob(sha), kv.get<Draft>(draftKey)])
      if (!data) return setError('This quiz is no longer saved. Go back and save it again.')
      if (draft?.sha === sha) { setAnswers(draft.answers); started.current = draft.started }
      setQuiz(JSON.parse(new TextDecoder().decode(data)))
    })()
  }, [sha, draftKey])

  if (error) return <Problem>{error}</Problem>
  if (!quiz) return <p>Opening…</p>

  const set = (id: string, a: Answer) => {
    const next = { ...answers, [id]: a }
    setAnswers(next)
    void kv.set(draftKey, { sha, answers: next, started: started.current } satisfies Draft)
  }
  const has = (a: Answer | undefined) => a !== undefined && a !== null && a !== '' && !(Array.isArray(a) && !a.length)
  const left = quiz.questions.filter((q) => !has(answers[q.id])).length
  const finish = async () => {
    setSaving(true)
    const m = grade(quiz, answers)
    try {
      await engine.finishQuiz(r, sha, answers, m, Math.round((Date.now() - started.current) / 1000))
      await kv.del(draftKey)
      setMarked(m)
      scrollTo(0, 0)
    } catch { setError('Your answers could not be saved. The device may be out of space.') } finally { setSaving(false) }
  }
  const again = () => { setMarked(undefined); setAnswers({}); started.current = Date.now(); setQuiz(undefined); setSha(latest); if (latest === sha) setQuiz(quiz); scrollTo(0, 0) }

  return (
    <article className="quiz">
      <a className="back" href="#/library"><Icon name="back" size={18} /> Library</a>
      <h1>{r.title}</h1>
      {marked && (
        <section className="card result" role="status">
          <p className="score">{marked.right} of {marked.total} right</p>
          <p>{marked.score === 100 ? 'All correct. Well done!' : marked.score >= PASS ? 'Good work. The notes below cover what you missed.' : 'This one needs more practice. Read the notes below, then go back to the lesson.'}</p>
          <p className="muted">{app.hub === 'online' ? 'Your answers are on their way to the hub.' : 'Saved on this device. It will be sent when you next reach the hub.'}</p>
          <div className="row">
            {r.lesson_id && marked.score < PASS && <a className="button primary" href={`#/open/${r.lesson_id}`}>Read the lesson again</a>}
            <button onClick={again}>Try again</button><a className="button" href="#/">What's next</a>
          </div>
        </section>
      )}
      <ol className="questions">
        {quiz.questions.map((q, n) => <Ask key={q.id} q={q} n={n + 1} answer={answers[q.id]} set={(a) => set(q.id, a)} right={marked?.results[q.id]} />)}
      </ol>
      {!marked && <footer className="stack"><button className="primary" disabled={left > 0 || saving} onClick={() => void finish()}>{left ? `${left} still to answer` : 'Finish'}</button></footer>}
    </article>
  )
}

function Ask({ q, n, answer, set, right }: { q: Question; n: number; answer: Answer | undefined; set(a: Answer): void; right?: boolean }) {
  const done = right !== undefined
  const picked = Array.isArray(answer) ? answer : []
  const key = q.type === 'multi' ? (q.answer as number[]).map((i) => q.options![i]).join(', ') : q.type === 'single' ? q.options![q.answer as number]
    : String(Array.isArray(q.answer) ? q.answer[0] : q.answer)
  return (
    <li className={done ? (right ? 'right' : 'wrong') : ''}>
      <fieldset disabled={done}>
        <legend>{n}. {q.prompt}</legend>
        {q.options ? q.options.map((o, i) => (
          <label className="choice" key={i}>
            <input type={q.type === 'multi' ? 'checkbox' : 'radio'} name={q.id} checked={q.type === 'multi' ? picked.includes(i) : answer === i}
              onChange={() => set(q.type === 'multi' ? (picked.includes(i) ? picked.filter((x) => x !== i) : [...picked, i]) : i)} />{o}
          </label>
        )) : <input aria-label="Your answer" value={(answer as string) ?? ''} onChange={(e) => set(e.target.value)} autoComplete="off" autoCapitalize="off" spellCheck={false} />}
        {q.type === 'multi' && !done && <small>Choose every correct answer.</small>}
      </fieldset>
      {done && <p className="mark"><b>{right ? 'Correct.' : `Not quite. The answer is ${key}.`}</b> {q.explain}</p>}
    </li>
  )
}
