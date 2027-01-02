import { useEffect, useRef, useState } from 'react'
import Markdown from 'react-markdown'
import remarkGfm from 'remark-gfm'
import { getBlob } from '../lib/db'
import { engine, useApp } from '../lib/engine'
import type { Resource } from '../lib/types'
import { Book, Icon, Problem } from '../ui'

export function useFile(sha?: string, mime = 'application/octet-stream') {
  const [url, setUrl] = useState<string>()
  useEffect(() => {
    let made: string | undefined, gone = false
    if (sha) void getBlob(sha).then((d) => { if (d && !gone) setUrl((made = URL.createObjectURL(new Blob([d], { type: mime })))) })
    return () => { gone = true; if (made) URL.revokeObjectURL(made) }
  }, [sha, mime])
  return url
}

function Picture({ id, alt }: { id: string; alt: string }) {
  const app = useApp(), r = app.resources.find((x) => x.id === id), url = useFile(app.held.get(id)?.sha, r?.mime)
  return url ? <img src={url} alt={alt} /> : <span className="nopicture">Picture: {alt}</span>
}

/** Lessons are Markdown. Raw HTML is shown as text, so a lesson can't run code. */
export const LessonBody = ({ body }: { body: string }) => (
  <Markdown remarkPlugins={[remarkGfm]} urlTransform={(u) => (/^(res:|https?:|#)/.test(u) ? u : '')} components={{
    img: ({ src, alt }) => (typeof src === 'string' && src.startsWith('res:') ? <Picture id={src.slice(4)} alt={alt ?? ''} /> : null),
    a: ({ href, children }) => <a href={href} target="_blank" rel="noreferrer">{children}</a>,
    table: ({ children }) => <div className="scroll"><table>{children}</table></div>,
  }}>{body}</Markdown>
)

export function LessonPage({ r, sha: latest }: { r: Resource; sha: string }) {
  const app = useApp()
  const [sha] = useState(latest)
  const [body, setBody] = useState<string>(), [error, setError] = useState('')
  const p = app.progress.get(r.id), startAt = useRef(p && !p.completed ? p.position : 0)
  const quiz = app.resources.find((x) => x.kind === 'quiz' && x.lesson_id === r.id)
  const sheets = r.attachments.map((id) => app.resources.find((x) => x.id === id)).filter((x): x is Resource => x?.kind === 'pdf')
  const url = useFile(r.kind === 'image' ? sha : undefined, r.mime)

  useEffect(() => {
    if (r.kind !== 'lesson') return
    void getBlob(sha).then((d) => (d ? setBody(JSON.parse(new TextDecoder().decode(d)).body) : setError('This lesson is no longer saved. Go back and save it again.')))
  }, [sha, r.kind])

  useEffect(() => {
    if (body === undefined) return
    const room = () => document.documentElement.scrollHeight - innerHeight
    if (startAt.current > 0.05) requestAnimationFrame(() => scrollTo({ top: startAt.current * room() }))
    let timer: ReturnType<typeof setTimeout> | undefined
    const save = () => { timer = undefined; const at = room() < 40 ? 1 : Math.min(1, scrollY / room()); if (at > 0.02) void engine.read(r, at * 95, at) }
    const on = () => { clearTimeout(timer); timer = setTimeout(save, 1200) }
    addEventListener('scroll', on, { passive: true })
    return () => { removeEventListener('scroll', on); clearTimeout(timer) }
  }, [body, r.id])

  return (
    <article className="lesson">
      <a className="back" href="#/library"><Icon name="back" size={18} /> Library</a>
      <p className="muted">{r.subject}, {r.topic}</p>
      <h1>{r.title}</h1>
      {sha !== latest && <p className="card">Your teacher updated this lesson. <button onClick={() => location.reload()}>Show the new version</button></p>}
      <Problem>{error}</Problem>
      {url && <img src={url} alt={r.description || r.title} />}
      {body !== undefined && <LessonBody body={body} />}
      {sheets.length > 0 && <ul className="list">{sheets.map((s) => <li key={s.id}><a className="what" href={`#/open/${s.id}`}><Book subject={s.subject} kind="pdf" /><span><b>{s.title}</b><small>{s.description}</small></span></a></li>)}</ul>}
      {r.kind === 'lesson' && body !== undefined && (
        <footer className="stack">
          {p?.completed ? <p className="saved"><Icon name="check" /> You finished this lesson</p> : <button className={quiz ? '' : 'primary'} onClick={() => void engine.finishLesson(r)}>I've finished this lesson</button>}
          {quiz && <a className="button primary" href={`#/open/${quiz.id}`}>Take the quiz</a>}
        </footer>
      )}
    </article>
  )
}
