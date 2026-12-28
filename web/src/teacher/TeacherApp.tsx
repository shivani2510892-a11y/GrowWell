import { useEffect, useState } from 'react'
import { call } from '../lib/api'
import { engine, useApp } from '../lib/engine'
import { Field, go, Icon, Problem, useBusy } from '../ui'
import { api, onSignedOut, token } from './api'
import { Connect } from './Connect'
import { ContentPage } from './ContentPage'
import { Editor } from './Editor'
import { NetworkPage } from './NetworkPage'
import { Overview } from './Overview'
import { StudentPage } from './StudentPage'

export default function TeacherApp({ route: [page = '', id = ''] }: { route: string[] }) {
  const { info, hub } = useApp()
  const [signedIn, setSignedIn] = useState(!!token.get())
  useEffect(() => onSignedOut(() => setSignedIn(false)), [])
  if (hub === 'checking') return <p className="loading">Finding the hub…</p>
  if (hub === 'offline' && !info) return <main className="welcome"><section className="card"><h1>The hub isn't answering</h1><p>Check that GrowWell is running on the hub computer and that you're on its Wi-Fi.</p><button className="primary" onClick={() => void engine.check()}>Try again</button></section></main>
  if (!info!.ready) return <Setup here={info!.can_set_up} done={() => { setSignedIn(true); void engine.check(); go('teach/connect') }} />
  if (!signedIn) return <SignIn name={info!.name} done={() => setSignedIn(true)} />
  return (
    <div className="teacher">
      <aside>
        <a className="brand" href="#/teach">GrowWell</a>
        <p className="hubname">{info!.name}</p>
        <nav aria-label="Teacher">
          {([['', 'chart', 'Class'], ['content', 'library', 'Lessons'], ['network', 'wifi', 'Network'], ['connect', 'phone', 'Connect']] as const).map(([to, icon, label]) => (
            <a key={to} href={`#/teach/${to}`} aria-current={page === to ? 'page' : undefined}><Icon name={icon} />{label}</a>
          ))}
        </nav>
        <button className="quiet" onClick={() => void api('logout', {}).catch(() => {}).finally(() => { token.clear(); setSignedIn(false) })}>Sign out</button>
      </aside>
      <main>
        {hub === 'offline' && <p className="problem" role="alert">The hub has stopped answering. What you see may be out of date.</p>}
        {page === 'content' ? <ContentPage /> : page === 'edit' ? <Editor key={id} id={id} /> : page === 'network' ? <NetworkPage /> : page === 'connect' ? <Connect />
          : page === 'student' ? <StudentPage id={id} /> : <Overview />}
      </main>
    </div>
  )
}

function Setup({ here, done }: { here: boolean; done(): void }) {
  const [name, setName] = useState(''), [passcode, setPasscode] = useState(''), [starter, setStarter] = useState(true), { busy, error, run } = useBusy()
  if (!here) return <main className="welcome"><section className="card"><h1>This hub isn't set up yet</h1><p>On the hub computer itself, open <b>http://localhost:{location.port}</b> to choose a name and passcode.</p></section></main>
  return (
    <main className="welcome">
      <form className="card" onSubmit={(e) => {
        e.preventDefault()
        void run(async () => { token.set((await call<{ token: string }>('/api/setup', { body: { hub_name: name, passcode, starter_lessons: starter } })).token); done() })
      }}>
        <h1>Set up your hub</h1>
        <p>This computer will hold the lessons and share them over Wi-Fi.</p>
        <Field label="Hub name" hint="Students see this when they connect."><input value={name} onChange={(e) => setName(e.target.value)} placeholder="Riverside School" required maxLength={60} autoFocus /></Field>
        <Field label="Teacher passcode" hint="At least 6 characters. You need it to manage lessons and see progress."><input type="password" value={passcode} onChange={(e) => setPasscode(e.target.value)} minLength={6} required autoComplete="new-password" /></Field>
        <label className="choice"><input type="checkbox" checked={starter} onChange={(e) => setStarter(e.target.checked)} /> Add the starter lessons (maths, science and health)</label>
        <Problem>{error}</Problem>
        <button className="primary" disabled={busy}>Start the hub</button>
      </form>
    </main>
  )
}
function SignIn({ name, done }: { name: string; done(): void }) {
  const [passcode, setPasscode] = useState(''), { busy, error, run } = useBusy()
  return (
    <main className="welcome">
      <form className="card" onSubmit={(e) => { e.preventDefault(); void run(async () => { token.set((await call<{ token: string }>('/api/teacher/login', { body: { passcode } })).token); done() }) }}>
        <h1>Teacher sign-in</h1><p>{name}</p>
        <Field label="Passcode"><input type="password" value={passcode} onChange={(e) => setPasscode(e.target.value)} autoFocus autoComplete="current-password" /></Field>
        <Problem>{error}</Problem>
        <button className="primary" disabled={busy || !passcode}>Sign in</button>
        <a className="quiet" href="#/">I'm a student</a>
      </form>
    </main>
  )
}
