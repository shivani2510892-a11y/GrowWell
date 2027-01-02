import { lazy, Suspense, useState } from 'react'
import { engine, type State, useApp } from '../lib/engine'
import { mastery, recommend, type Suggestion } from '../lib/recommend'
import type { Resource } from '../lib/types'
import { ago, Bar, Book, Brand, Field, go, Icon, initials, plural, Problem, size, useBusy } from '../ui'
import { LessonPage } from './LessonPage'
import { QuizPage } from './QuizPage'
import { Code, SignInAgain } from './Welcome'

const PdfPage = lazy(() => import('./PdfPage'))

export function StudentApp({ route }: { route: string[] }) {
  const app = useApp(), [page = '', id] = route
  const r = id ? app.resources.find((x) => x.id === id) : undefined
  const tab = page || 'home'
  return (
    <div className="student">
      <header className="top">
        <Brand href="#/" />
        <Chain app={app} />
        <a href="#/me" className="face" aria-label={`${app.session!.name}: your page`}>{initials(app.session!.name)}</a>
      </header>
      <main>
        {app.session!.needsSignIn && app.hub === 'online' && <SignInAgain session={app.session!} />}
        {app.offers.map((o) => (
          <div className="card offer" key={o.from + o.resource.id} role="status">
            <p><b>{o.name}</b> wants to share “{o.resource.title}” with you ({size(engine.missing(o.resource).reduce((n, x) => n + x.size, 0))}).</p>
            <div className="row"><button onClick={() => engine.answer(o, false)}>No thanks</button><button className="primary" onClick={() => engine.answer(o, true)}>Get it</button></div>
          </div>
        ))}
        {page === 'open' ? (r ? <Open r={r} /> : <p>This is no longer in the library. <a href="#/library">Go to the library</a></p>)
          : tab === 'library' ? <Library /> : tab === 'nearby' ? <Nearby /> : tab === 'me' ? <Me /> : tab === 'join' ? <JoinClass given={id} /> : <Home />}
      </main>
      <nav className="tabs" aria-label="Main">
        {([['', 'home', 'Home'], ['library', 'library', 'Library'], ['nearby', 'people', 'Nearby'], ['me', 'chart', 'My work']] as const).map(([to, icon, label]) => (
          <a key={to} href={`#/${to}`} aria-current={page === to ? 'page' : undefined}><Icon name={icon} />{label}</a>
        ))}
      </nav>
    </div>
  )
}

/** This device, the hub, and the internet, with each link drawn only while it is really there. */
function Chain({ app }: { app: State }) {
  const hub = app.hub === 'online', cloud = hub && app.info!.upstream, waiting = app.pending.length
  const text = app.syncing ? 'Sending your work' : waiting ? `${waiting} waiting to send` : hub ? 'Everything is saved' : 'Offline, still working'
  return (
    <a href="#/me" className="chain" aria-label={`${text}. Hub ${hub ? 'connected' : 'not connected'}. Internet ${cloud ? 'connected' : 'not connected'}.`}>
      <span className="on"><Icon name="phone" size={18} /></span><i className={hub ? (app.syncing ? 'on busy' : 'on') : ''} />
      <span className={hub ? 'on' : ''}><Icon name="hub" size={18} /></span><i className={cloud ? 'on' : ''} />
      <span className={cloud ? 'on' : ''}><Icon name="cloud" size={18} /></span>
      <em>{text}</em>
    </a>
  )
}

function Open({ r }: { r: Resource }) {
  const { held } = useApp(), h = held.get(r.id)
  if (!h) return <article className="card"><h1>{r.title}</h1><p>{r.description}</p><GetButton r={r} /></article>
  // `key` keeps an open lesson in place if a newer version arrives while it is being read.
  if (r.kind === 'quiz') return <QuizPage key={r.id} r={r} sha={h.sha} />
  if (r.kind === 'pdf') return <Suspense fallback={<p>Opening…</p>}><PdfPage key={r.id} r={r} sha={h.sha} /></Suspense>
  return <LessonPage key={r.id} r={r} sha={h.sha} />
}

function useSuggestions(): Suggestion[] {
  const app = useApp()
  return recommend({ resources: app.resources, progress: app.progress, records: app.records, held: new Set(app.held.keys()), now: engine.now(), mine: engine.mine() })
}

function Home() {
  const app = useApp(), all = useSuggestions()
  const usable = app.hub === 'online' ? all : all.filter((s) => app.held.has(s.resource.id))
  const [first, ...rest] = usable
  const nothingSaved = app.held.size === 0 && app.resources.length > 0
  return (
    <>
      <h1>Hello, {app.session!.name.split(' ')[0]}</h1>
      {!window.isSecureContext && <a className="card setup" href="#/phone"><Icon name="phone" /><span><b>Use GrowWell without Wi-Fi</b>Set up this device once, while you're near the hub.</span></a>}
      {!app.classes.length && app.hub === 'online' && !app.session!.needsSignIn && <a className="card setup" href="#/join"><Icon name="people" /><span><b>Join a class</b>Enter the code from your teacher.</span></a>}
      {first ? (
        <section className="card next">
          <h2>{first.why === 'review' ? 'Worth another look' : first.why === 'continue' ? 'Carry on' : 'Up next'}</h2>
          <h3>{first.resource.title}</h3>
          <p>{first.reason}.{classOf(app, first.resource) && ` For ${classOf(app, first.resource)}.`}</p>
          {app.held.has(first.resource.id) ? <a className="button primary" href={`#/open/${first.resource.id}`}>{first.resource.kind === 'quiz' ? 'Start the quiz' : 'Open the lesson'}</a> : <GetButton r={first.resource} />}
        </section>
      ) : (
        <section className="card"><h2>{app.resources.length ? "You're up to date" : 'No lessons yet'}</h2>
          <p>{app.resources.length ? (app.hub === 'online' ? 'You have finished everything on this hub. New lessons will show up here.' : 'You have finished what is saved here. Connect to the hub to get more.') : 'Lessons appear here once you connect to the hub.'}</p></section>
      )}
      {nothingSaved && app.hub === 'online' && <SaveAll />}
      {rest.length > 0 && <section><h2>Also good for you</h2><ul className="list">{rest.slice(0, 4).map((s) => <Row key={s.resource.id} r={s.resource} note={s.reason} />)}</ul></section>}
      <Topics />
    </>
  )
}

const classOf = (app: State, r: Resource) => app.classes.find((k) => k.resource_ids.includes(r.id))?.name

function SaveAll() {
  const app = useApp(), mine = engine.mine()
  const lessons = app.resources.filter((r) => r.kind === 'lesson' && (!mine || mine.has(r.id)) && engine.missing(r).length)
  const files = new Map(lessons.flatMap((r) => engine.missing(r)).map((r) => [r.sha256, r.size]))
  if (!lessons.length) return null
  return (
    <button onClick={() => void (async () => { for (const r of lessons) await engine.download(r) })()} disabled={app.wanted.size > 0 || app.hub !== 'online'}>
      <Icon name="down" /> Save all {plural(lessons.length, 'lesson')} to this device ({size([...files.values()].reduce((a, b) => a + b, 0))})
    </button>
  )
}

function Topics() {
  const app = useApp()
  const rows = app.resources.filter((r) => r.kind === 'quiz').flatMap((q) => { const m = mastery(app.records, q.id); return m === null ? [] : [{ q, m }] })
  if (!rows.length) return null
  return (
    <section><h2>How you're doing</h2>
      <ul className="topics">{rows.sort((a, b) => a.m - b.m).map(({ q, m }) => <li key={q.id}><span>{q.title.replace(/^Quiz: /, '')}</span><Bar value={m} label={q.title} /><b>{Math.round(m)}%</b></li>)}</ul>
    </section>
  )
}

function Library() {
  const app = useApp()
  const shown = engine.listed()
  const mine = engine.mine(), rest = mine ? shown.filter((r) => !mine.has(r.id)) : shown
  const subjects = [...new Set(rest.map((r) => r.subject))].sort()
  const order = { lesson: 0, pdf: 1, quiz: 2, image: 3 }
  const saved = shown.filter((r) => app.held.has(r.id)).length
  const list = (rs: Resource[]) => <ul className="list">{[...rs].sort((a, b) => a.level - b.level || a.topic.localeCompare(b.topic) || order[a.kind] - order[b.kind] || a.title.localeCompare(b.title)).map((r) => <Row key={r.id} r={r} />)}</ul>
  const others = subjects.map((s) => <section key={s}><header className="ruled"><h2>{s}</h2></header>{list(rest.filter((r) => r.subject === s))}</section>)
  return (
    <>
      <h1>Library</h1>
      <p className="muted">{saved} of {shown.length} saved on this device. {saved === shown.length ? '' : app.hub === 'online' ? 'The rest can be saved now.' : 'Connect to the hub, or a classmate, for the rest.'}</p>
      <SaveAll />
      {app.classes.map((k) => {
        const theirs = shown.filter((r) => k.resource_ids.includes(r.id))
        return <section key={k.id}><header className="ruled"><h2>{k.name}</h2>{k.teacher && <small>{k.teacher}</small>}</header>{theirs.length ? list(theirs) : <p className="muted">No lessons here yet.</p>}</section>
      })}
      {!mine ? others : rest.length > 0 && <details><summary>More in the library ({rest.length})</summary><div className="stack">{others}</div></details>}
    </>
  )
}

function Row({ r, note }: { r: Resource; note?: string }) {
  const app = useApp(), saved = app.held.has(r.id), p = app.progress.get(r.id)
  const m = r.kind === 'quiz' ? mastery(app.records, r.id) : null
  const status = m !== null ? `Score ${Math.round(m)}%` : p?.completed ? 'Finished' : p?.percent ? `${p.percent}% read` : ''
  return (
    <li>
      <a className="what" href={`#/open/${r.id}`}>
        <Book subject={r.subject} kind={r.kind} />
        <span><b>{r.title}</b><small>{[status, note ?? r.description].filter(Boolean).join('. ')}</small></span>
      </a>
      {saved && !engine.missing(r).length ? <span className="saved"><Icon name="check" size={18} /> Saved</span> : <GetButton r={r} compact />}
    </li>
  )
}

function GetButton({ r, compact }: { r: Resource; compact?: boolean }) {
  const app = useApp(), missing = engine.missing(r), total = missing.reduce((n, x) => n + x.size, 0)
  const moving = missing.map((x) => app.transfers.get(x.sha256)).find(Boolean)
  const error = app.failed.get(r.id)
  const near = app.peers.some((p) => app.linked.has(p.device_id) && p.have.includes(r.sha256))
  const update = app.held.has(r.id)
  if (app.wanted.has(r.id)) {
    return <span className="getting">{moving ? <><Bar value={(100 * moving.got) / moving.size} label={`Saving ${r.title}`} /><small>{moving.from ? `From ${moving.from}` : 'From the hub'}</small></>
      : <small>{app.hub === 'online' ? 'Starting…' : 'Carries on at the hub'}</small>}</span>
  }
  const reachable = app.hub === 'online' || near
  return (
    <span className="get">
      <button className={compact ? '' : 'primary'} disabled={!reachable} onClick={() => void engine.download(r)} aria-label={`${update ? 'Update' : 'Save'} ${r.title}`}>
        <Icon name="down" size={18} /> {!reachable ? 'At the hub' : update ? 'Update' : 'Save'} {reachable && <small>{size(total)}</small>}
      </button>
      {error && <small className="problem" role="alert">{error}</small>}
    </span>
  )
}

function Nearby() {
  const app = useApp()
  const listed = engine.listed(), titles = new Map(listed.map((r) => [r.sha256, r]))
  return (
    <>
      <h1>Nearby</h1>
      <p className="muted">Files go straight from one device to the other over Wi-Fi. Each one is checked before it's kept.</p>
      {!app.peers.length && <section className="card"><h2>No classmates here yet</h2><p>{app.hub === 'online' ? 'When someone else opens GrowWell on this Wi-Fi, they appear here.' : 'Two devices meet through the hub. Once connected, they can keep sharing without it.'}</p></section>}
      {app.peers.map((p) => {
        const theirs = p.have.map((s) => titles.get(s)).filter((r): r is Resource => !!r)
        const get = theirs.filter((r) => app.held.get(r.id)?.sha !== r.sha256)
        const give = listed.filter((r) => app.held.get(r.id)?.sha === r.sha256 && !p.have.includes(r.sha256))
        const on = app.linked.has(p.device_id)
        return (
          <section className="card peer" key={p.device_id}>
            <header><b className="face">{initials(p.user_name)}</b><div><h2>{p.user_name}</h2><small>{p.device_name}{on ? ', connected directly' : ''}</small></div></header>
            {get.length > 0 && <><h3>You can get</h3><ul className="list">{get.map((r) => (
              <li key={r.id}><span className="what"><Book subject={r.subject} kind={r.kind} /><span><b>{r.title}</b>{app.failed.get(r.id) && <small className="problem" role="alert">{app.failed.get(r.id)}</small>}</span></span>
                {app.wanted.has(r.id) ? <span className="getting">{app.transfers.get(r.sha256) ? <Bar value={(100 * app.transfers.get(r.sha256)!.got) / r.size} label={r.title} /> : <small>Connecting…</small>}</span>
                  : <button onClick={() => void engine.download(r, p.device_id)}>Get <small>{size(r.size)}</small></button>}</li>))}</ul></>}
            {give.length > 0 && <Share peer={p} items={give} />}
            {!get.length && !give.length && <p className="muted">You both have the same things saved.</p>}
          </section>
        )
      })}
    </>
  )
}
function Share({ peer, items }: { peer: State['peers'][number]; items: Resource[] }) {
  return (
    <details><summary>Share something with {peer.user_name.split(' ')[0]}</summary>
      <ul className="list">{items.map((r) => <li key={r.id}><span className="what"><Book subject={r.subject} kind={r.kind} /><span><b>{r.title}</b></span></span>
        <button onClick={(e) => { const b = e.currentTarget; b.disabled = true; b.textContent = 'Connecting…'; engine.offer(peer, r).then(() => { b.textContent = 'Offered' }, (x: Error) => { b.disabled = false; b.textContent = 'Try again'; b.title = x.message }) }}>Offer</button></li>)}</ul>
    </details>
  )
}

function JoinClass({ given = '' }: { given?: string }) {
  const app = useApp(), [code, setCode] = useState(given), [joined, setJoined] = useState(''), { busy, error, run } = useBusy()
  if (joined) return <section className="card" role="status"><h1>You're in {joined}</h1><p>Its lessons are now at the top of your library.</p><div className="row"><button onClick={() => { setJoined(''); setCode('') }}>Join another class</button><a className="button primary" href="#/">See my lessons</a></div></section>
  return (
    <form className="card" onSubmit={(e) => { e.preventDefault(); void run(async () => setJoined(await engine.joinClass(code))) }}>
      <h1>Join a class</h1>
      <p>Each teacher has a code for their class. You can join as many as you need with this one account.</p>
      <Field label="Class code"><Code value={code} set={setCode} /></Field>
      {app.hub !== 'online' && <p className="muted">Connect to the hub to join a class.</p>}
      <Problem>{error}</Problem>
      <button className="primary" disabled={busy || app.hub !== 'online' || code.trim().length < 6}>Join</button>
    </form>
  )
}

function Me() {
  const app = useApp(), titles = new Map(app.resources.map((r) => [r.id, r]))
  const waiting = new Set(app.pending.map((o) => o.key))
  return (
    <>
      <h1>{app.session!.name}</h1>
      <section className="card sync">
        <h2>{app.syncing ? 'Sending your work…' : app.pending.length ? `${plural(app.pending.length, 'thing')} waiting to send` : 'All your work is on the hub'}</h2>
        <p>{app.hub === 'online' ? `Connected to ${app.info!.name}.` : 'No hub nearby. Your work is safe on this device and will be sent when you reconnect.'} Last sent {ago(app.lastSync, engine.now())}.</p>
        {app.hub === 'online' && <button disabled={app.syncing} onClick={() => void engine.sync()}>Send now</button>}
        {app.rejected.length > 0 && <p className="problem">{plural(app.rejected.length, 'thing')} couldn't be accepted by the hub. Show this to your teacher.</p>}
      </section>
      <section><h2>Your classes</h2>
        {app.classes.length ? <ul className="list">{app.classes.map((k) => <li key={k.id}><span className="what"><Book subject={k.subject} kind="people" /><span><b>{k.name}</b><small>{k.teacher}</small></span></span></li>)}</ul> : <p className="muted">You aren't in a class yet.</p>}
        <div className="row"><a className="button" href="#/join"><Icon name="plus" size={18} /> Join a class</a></div>
      </section>
      <section><h2>What you've done</h2>
        {!app.records.length && <p className="muted">Finished lessons and quizzes are listed here.</p>}
        <ul className="list history">{app.records.map((r) => (
          <li key={r.id}><span className="what"><Book subject={titles.get(r.resource_id)?.subject ?? ''} kind={r.type === 'attempt' ? 'quiz' : 'lesson'} /><span><b>{titles.get(r.resource_id)?.title ?? 'Removed lesson'}</b>
            <small>{r.type === 'attempt' ? `${r.payload.right} of ${r.payload.total} right` : 'Finished'}, {ago(r.created_at, engine.now())}</small></span></span>
            <small className={waiting.has(r.id) ? 'waiting' : 'saved'}>{waiting.has(r.id) ? 'On this device' : <><Icon name="check" size={16} /> Sent</>}</small></li>))}</ul>
      </section>
      <section><h2>This device</h2>
        <p>{plural([...app.held.keys()].length, 'file')} saved.</p>
        <div className="row">
          <button onClick={() => void engine.leave().then(() => go(''))}>Switch student</button>
          {!window.isSecureContext && <a className="button" href="#/phone">Set up offline use</a>}
        </div>
      </section>
    </>
  )
}
