import { useState } from 'react'
import { Field, Problem, useBusy } from '../ui'
import { api, type Me } from './api'

export function Account({ me }: { me: Me }) {
  const [old, setOld] = useState(''), [next, setNext] = useState(''), [saved, setSaved] = useState(false), { busy, error, run } = useBusy()
  return (
    <>
      <h1>{me.name}</h1>
      <form className="card" onSubmit={(e) => { e.preventDefault(); setSaved(false); void run(async () => { await api('passcode', { old, new: next }); setOld(''); setNext(''); setSaved(true) }) }}>
        <h2>Change your passcode</h2>
        <Field label="Current passcode"><input type="password" value={old} onChange={(e) => setOld(e.target.value)} required autoComplete="current-password" /></Field>
        <Field label="New passcode" hint="At least 6 characters. Your other devices will need it too."><input type="password" value={next} onChange={(e) => setNext(e.target.value)} required minLength={6} maxLength={100} autoComplete="new-password" /></Field>
        <Problem>{error}</Problem>
        {saved && <p role="status">Your passcode is changed.</p>}
        <button className="primary" disabled={busy}>Change passcode</button>
      </form>
    </>
  )
}
