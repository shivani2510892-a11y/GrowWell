import { PASS } from '../lib/recommend'
import { ago, Bar, plural, Problem } from '../ui'
import { type OverviewData, useData } from './api'

export function Overview() {
  const { data, error } = useData<OverviewData>('overview')
  if (!data) return error ? <Problem>{error}</Problem> : <p>Loading…</p>
  const names = new Map(data.students.map((s) => [s.id, s.name]))
  if (!data.students.length) return <><h1>Class</h1><section className="card"><h2>No students yet</h2><p>Show your class how to join from the Connect page. Their work appears here as soon as it reaches the hub.</p><a className="button primary" href="#/teach/connect">Connect students</a></section></>
  return (
    <>
      <h1>Class</h1>
      <section className="card">
        <h2>Where the class needs help</h2>
        {!data.topics.length && <p className="muted">Topics appear here once students have taken a quiz.</p>}
        <ul className="gaps">
          {data.topics.map((t) => (
            <li key={t.subject + t.topic} title={`${t.topic}: ${t.average}% average from ${plural(t.students, 'student')}`}>
              <span><b>{t.topic}</b><small>{t.subject}</small></span>
              <Bar value={t.average} label={`${t.topic} average`} /><b className="value">{t.average}%</b>
              <small>{t.struggling.length ? <><b>Needs support:</b> {t.struggling.map((id, i) => <span key={id}>{i > 0 && ', '}<a href={`#/teach/student/${id}`}>{names.get(id) ?? 'Student'}</a></span>)}</> : `Everyone scored ${PASS}% or more`}</small>
            </li>
          ))}
        </ul>
        {data.topics.length > 0 && <p className="muted">Average of each student's latest score.</p>}
      </section>
      {data.questions.length > 0 && (
        <section className="card"><h2>Hardest questions</h2>
          <table><thead><tr><th>Question</th><th>Quiz</th><th className="num">Got it right</th></tr></thead>
            <tbody>{data.questions.map((q) => <tr key={q.quiz_id + q.prompt}><td>{q.prompt}</td><td><a href={`#/teach/edit/${q.quiz_id}`}>{q.quiz}</a></td><td className="num">{q.right} of {q.total}</td></tr>)}</tbody></table>
        </section>
      )}
      <section className="card"><h2>{plural(data.students.length, 'student')}</h2>
        <div className="scroll"><table>
          <thead><tr><th>Name</th><th className="num">Lessons</th><th className="num">Quizzes taken</th><th className="num">Average</th><th>Last sync</th></tr></thead>
          <tbody>{data.students.map((s) => (
            <tr key={s.id}><td><a href={`#/teach/student/${s.id}`}>{s.name}</a>{s.from_other_hub && <small> from another hub</small>}</td><td className="num">{s.lessons_done} of {data.lesson_total}</td><td className="num">{s.attempts}</td>
              <td className="num">{s.average === null ? '–' : `${s.average}%`}</td><td>{ago(s.last_sync)}{s.pending > 0 && <small className="waiting"> {s.pending} still on their device</small>}</td></tr>))}</tbody>
        </table></div>
      </section>
    </>
  )
}
