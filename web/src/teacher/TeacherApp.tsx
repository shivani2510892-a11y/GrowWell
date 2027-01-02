import { useEffect, useState } from 'react'
import { call } from '../lib/api'
import { engine, useApp } from '../lib/engine'
import { Field, go, Icon, Problem, useBusy } from '../ui'
import { api, type Me, onSignedOut, token, useData } from './api'
import { Account } from './Account'
import { ClassPage } from './ClassPage'
import { Connect } from './Connect'
import { ContentPage } from './ContentPage'
import { Editor } from './Editor'
import { NetworkPage } from './NetworkPage'
import { Overview } from './Overview'
import { SchoolPage } from './SchoolPage'
import { StudentPage } from './StudentPage'

export default function TeacherApp({ route: [page = '', id = ''] }: { route: string[] }) {
  const { info, hub } = useApp()
  const [signedIn, setSignedIn] = useState(!!token.get())
  useEffect(() => onSignedOut(() => setSignedIn(false)), [])
  if (hub === 'checking') return <p className="loading">Finding the hub…</p>
  if (hub === 'offline' && !info) return <main className="welcome"><section className="card"><h1>The hub isn't answering</h1><p>Check that GrowWell is running on the hub computer and that you're on its Wi-Fi.</p><button className="primary" onClick={() => void engine.check()}>Try again</button></section></main>
  if (!info!.ready) return <Setup here={info!.can_set_up} done={() => { setSignedIn(true); void engine.check(); go('teach') }} />
  if (info!.claim && !signedIn) return <Claim done={() => { setSignedIn(true); void engine.check(); go('teach') }} />
  if (!signedIn) return <SignIn hub={info!.name} done={() => setSignedIn(true)} />
  return <Pages page={page} id={id} hub={info!.name} offline={hub === 'offline'} leave={() => setSignedIn(false)} />
}

function Pages({ page, id, hub, offline, leave }: { page: string; id: string; hub: string; offline: boolean; leave(): void }) {
  const { data: me, error } = useData<Me>('me')
  if (!me) return error ? <main className="welcome"><Problem>{error}</Problem></main> : <p className="loading">Opening…</p>
  const tabs = [['', 'people', 'Classes'], ['content', 'library', 'Lessons'], ['network', 'wifi', 'Network'], ['connect', 'phone', 'Connect'], ...(me.lead ? [['school', 'home', 'School']] : [])]
  return (
    <div className="teacher">
      <aside>
        <a className="brand" href="#/teach">GrowWell</a>
        <p className="hubname">{hub}<br /><a href="#/teach/account">{me.name}</a></p>
        <nav aria-label="Teacher">
          {tabs.map(([to, icon, label]) => (
            <a key={to} href={`#/teach/${to}`} aria-current={page === to || (!to && ['class', 'student'].includes(page)) ? 'page' : undefined}><Icon name={icon!} />{label}</a>
          ))}
        </nav>
        <button className="quiet" onClick={() => void api('logout', {}).catch(() => {}).finally(() => { token.clear(); leave() })}>Sign out</button>
      </aside>
      <main>
        {offline && <p className="problem" role="alert">The hub has stopped answering. What you see may be out of date.</p>}
        {page === 'content' ? <ContentPage /> : page === 'edit' ? <Editor key={id} id={id} /> : page === 'network' ? <NetworkPage /> : page === 'connect' ? <Connect />
          : page === 'student' ? <StudentPage key={id} id={id} /> : page === 'class' ? <ClassPage key={id} id={id} /> : page === 'account' ? <Account me={me} />
          : page === 'school' && me.lead ? <SchoolPage /> : <Overview />}
      </main>
    </div>
  )
}

function Setup({ here, done }: { here: boolean; done(): void }) {
  const [name, setName] = useState(''), [teacher, setTeacher] = useState(''), [passcode, setPasscode] = useState(''), [starter, setStarter] = useState(true), { busy, error, run } = useBusy()
  if (!here) return <main className="welcome"><section className="card"><h1>This hub isn't set up yet</h1><p>On the hub computer itself, open <b>http://localhost:{location.port}</b> to choose a name and passcode.</p></section></main>
  return (
    <main className="welcome">
      <form className="card" onSubmit={(e) => {
        e.preventDefault()
        void run(async () => { token.set((await call<{ token: string }>('/api/setup', { body: { hub_name: name, teacher_name: teacher, passcode, starter_lessons: starter } })).token); done() })
      }}>
        <h1>Set up your hub</h1>
        <p>This computer will hold the lessons and share them over Wi-Fi.</p>
        <Field label="Hub name" hint="Students see this when they connect."><input value={name} onChange={(e) => setName(e.target.value)} placeholder="Riverside School" required maxLength={60} autoFocus /></Field>
        <Field label="Your name" hint="You'll be the lead teacher, who can add others. Students see this name."><input value={teacher} onChange={(e) => setTeacher(e.target.value)} placeholder="Ms Rao" required maxLength={60} autoComplete="username" /></Field>
        <Field label="Your passcode" hint="At least 6 characters. Only you need to know it."><input type="password" value={passcode} onChange={(e) => setPasscode(e.target.value)} minLength={6} required autoComplete="new-password" /></Field>
        <label className="choice"><input type="checkbox" checked={starter} onChange={(e) => setStarter(e.target.checked)} /> Add the starter lessons (maths, science and health)</label>
        <Problem>{error}</Problem>
        <button className="primary" disabled={busy}>Start the hub</button>
      </form>
    </main>
  )
}
/** A hub from before teachers had their own sign-ins. The old passcode proves who runs it. */
function Claim({ done }: { done(): void }) {
  const [name, setName] = useState(''), [passcode, setPasscode] = useState(''), { busy, error, run } = useBusy()
  return (
    <main className="welcome">
      <form className="card" onSubmit={(e) => { e.preventDefault(); void run(async () => { token.set((await call<{ token: string }>('/api/teacher/claim', { body: { name, passcode } })).token); done() }) }}>
        <h1>Teachers now have their own sign-in</h1>
        <p>Enter your name and the passcode you already use for this hub. You'll be the lead teacher, who can add others. Your lessons, students and their work all stay.</p>
        <Field label="Your name" hint="Students see this name."><input value={name} onChange={(e) => setName(e.target.value)} placeholder="Ms Rao" required maxLength={60} autoFocus autoComplete="username" /></Field>
        <Field label="This hub's passcode"><input type="password" value={passcode} onChange={(e) => setPasscode(e.target.value)} required autoComplete="current-password" /></Field>
        <Problem>{error}</Problem>
        <button className="primary" disabled={busy || !name.trim() || !passcode}>Continue</button>
        <a className="quiet" href="#/">I'm a student</a>
      </form>
    </main>
  )
}
function SignIn({ hub, done }: { hub: string; done(): void }) {
  const [name, setName] = useState(''), [passcode, setPasscode] = useState(''), { busy, error, run } = useBusy()
  return (
    <main className="welcome">
      <form className="card" onSubmit={(e) => { e.preventDefault(); void run(async () => { token.set((await call<{ token: string }>('/api/teacher/login', { body: { name, passcode } })).token); done() }) }}>
        <h1>Teacher sign-in</h1><p>{hub}</p>
        <Field label="Your name"><input value={name} onChange={(e) => setName(e.target.value)} autoFocus required maxLength={60} autoComplete="username" /></Field>
        <Field label="Passcode" hint="New here, or forgot it? The lead teacher can give you one."><input type="password" value={passcode} onChange={(e) => setPasscode(e.target.value)} autoComplete="current-password" /></Field>
        <Problem>{error}</Problem>
        <button className="primary" disabled={busy || !name.trim() || !passcode}>Sign in</button>
        <a className="quiet" href="#/">I'm a student</a>
      </form>
    </main>
  )
}
