import { useEffect, useState } from 'react'
import { engine, useApp } from '../lib/engine'
import type { Session } from '../lib/types'
import { Field, go, Icon, initials, Problem, useBusy } from '../ui'

export function Welcome({ code = '' }: { code?: string }) {
  const { hub, info, sessions } = useApp()
  const [picked, setPicked] = useState<Session | null>(null)
  const [adding, setAdding] = useState<'new' | 'existing' | null>(null)
  useEffect(() => { if (info?.can_set_up && !info.ready) go('teach') }, [info])

  return (
    <main className="welcome">
      <header>
        <img src="/icon.svg" alt="" width="64" height="64" />
        <h1>GrowWell</h1>
        <p>{hub === 'online' ? <>You're connected to <b>{info!.name}</b>. Lessons you save here keep working when you leave.</>
          : hub === 'checking' ? 'Looking for your learning hub…'
          : sessions.length ? 'No hub nearby. Your saved lessons still work.' : 'Join the hub’s Wi-Fi to get started.'}</p>
      </header>

      {!picked && !adding && sessions.length > 0 && (
        <section className="card">
          <h2>Who's learning?</h2>
          <div className="who">
            {sessions.map((s) => <button key={s.id} onClick={() => setPicked(s)}><b className="face">{initials(s.name)}</b>{s.name}</button>)}
          </div>
        </section>
      )}
      {picked && <Unlock session={picked} back={() => setPicked(null)} />}
      {adding && <Join isNew={adding === 'new'} code={code} back={() => setAdding(null)} />}
      {!picked && !adding && (
        <div className="stack">
          <button className="primary" disabled={hub !== 'online' || !info?.ready} onClick={() => setAdding('new')}>I'm new here</button>
          <button disabled={hub !== 'online' || !info?.ready} onClick={() => setAdding('existing')}>I've joined before</button>
          {hub === 'online' && !info!.ready && <p className="muted">Your teacher is still setting up this hub.</p>}
          <a className="quiet" href="#/teach">I'm the teacher</a>
        </div>
      )}
    </main>
  )
}

function Unlock({ session, back }: { session: Session; back(): void }) {
  const [pin, setPin] = useState(''), { busy, error, run } = useBusy()
  return (
    <form className="card" onSubmit={(e) => { e.preventDefault(); void run(() => engine.switchTo(session, pin)) }}>
      <h2>Hello, {session.name}</h2>
      <Field label="Your PIN"><Pin value={pin} set={setPin} /></Field>
      <Problem>{error}</Problem>
      <div className="row"><button type="button" onClick={back}>Back</button><button className="primary" disabled={busy || pin.length < 4}>Open my lessons</button></div>
    </form>
  )
}

function Join({ isNew, code: given, back }: { isNew: boolean; code: string; back(): void }) {
  const [code, setCode] = useState(given), [name, setName] = useState(''), [pin, setPin] = useState(''), { busy, error, run } = useBusy()
  return (
    <form className="card" onSubmit={(e) => { e.preventDefault(); void run(async () => { await engine.join(name, pin, isNew, code); if (given) go('') }) }}>
      <h2>{isNew ? 'Join the hub' : 'Welcome back'}</h2>
      <Field label="Your name" hint={isNew ? 'Add your family name if someone else has the same first name.' : undefined}>
        <input value={name} onChange={(e) => setName(e.target.value)} autoComplete="off" autoFocus required maxLength={60} />
      </Field>
      <Field label={isNew ? 'Choose a PIN' : 'Your PIN'} hint={isNew ? 'At least 4 digits. You need it to open your lessons on any device.' : 'If you forgot it, ask your teacher to reset it.'}><Pin value={pin} set={setPin} /></Field>
      {(isNew || given) && <Field label="Class code" hint="From your teacher. You can add it later, and join more classes."><Code value={code} set={setCode} /></Field>}
      <Problem>{error}</Problem>
      <div className="row"><button type="button" onClick={back}>Back</button><button className="primary" disabled={busy || !name.trim() || pin.length < 4}>{isNew ? 'Join' : 'Sign in'}</button></div>
    </form>
  )
}
export const Pin = ({ value, set }: { value: string; set(v: string): void }) => (
  <input className="pin" type="password" inputMode="numeric" autoComplete="off" value={value} maxLength={8} onChange={(e) => set(e.target.value.replace(/\D/g, ''))} />
)

export const Code = ({ value, set }: { value: string; set(v: string): void }) => (
  <input className="classcode" value={value} maxLength={8} autoComplete="off" autoCapitalize="characters" spellCheck={false} onChange={(e) => set(e.target.value.toUpperCase())} />
)

/** Shown when a hub stops recognising this student, for example after it is replaced. */
export function SignInAgain({ session }: { session: Session }) {
  const [pin, setPin] = useState(''), { busy, error, run } = useBusy()
  return (
    <form className="card" onSubmit={(e) => { e.preventDefault(); void run(() => engine.join(session.name, pin, false, '', session)) }}>
      <h2><Icon name="wifi" /> Reconnect to this hub</h2>
      <p>This hub needs your PIN again. Everything you did is safe on this device and will be sent once you reconnect.</p>
      <Field label="Your PIN"><Pin value={pin} set={setPin} /></Field>
      <Problem>{error}</Problem>
      <button className="primary" disabled={busy || pin.length < 4}>Reconnect</button>
    </form>
  )
}
