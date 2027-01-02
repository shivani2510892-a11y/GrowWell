import { type ReactNode, useEffect, useRef, useState } from 'react'

const parse = () => location.hash.replace(/^#\/?/, '').split('/').map(decodeURIComponent)
export function useRoute() {
  const [route, set] = useState(parse)
  useEffect(() => {
    const on = () => { set(parse()); scrollTo(0, 0) }
    addEventListener('hashchange', on)
    return () => removeEventListener('hashchange', on)
  }, [])
  return route
}
export const go = (path: string) => { location.hash = '/' + path }

export function size(n: number) {
  if (n < 1000) return `${n} B`
  return n < 1e6 ? `${Math.round(n / 1000)} KB` : `${(n / 1e6).toFixed(1)} MB`
}
export function ago(at: number | null | undefined, now = Date.now()) {
  if (!at) return 'never'
  const s = Math.max(0, Math.round((now - at) / 1000))
  if (s < 45) return 'just now'
  if (s < 3600) return `${Math.max(1, Math.round(s / 60))} min ago`
  if (s < 86400) return `${Math.round(s / 3600)} h ago`
  return new Date(at).toLocaleDateString(undefined, { day: 'numeric', month: 'short' })
}
export const plural = (n: number, one: string, many = one + 's') => `${n} ${n === 1 ? one : many}`
export const initials = (name: string) => name.split(' ').filter(Boolean).slice(0, 2).map((w) => [...w][0]!.toUpperCase()).join('')

export function useBusy() {
  const [busy, setBusy] = useState(false), [error, setError] = useState('')
  const run = async (fn: () => Promise<unknown>) => {
    setBusy(true); setError('')
    try { await fn() } catch (e) { setError((e as Error).message) } finally { setBusy(false) }
  }
  return { busy, error, run, setError }
}
export const Problem = ({ children }: { children: ReactNode }) => (children ? <p className="problem" role="alert">{children}</p> : null)
export const Bar = ({ value, label }: { value: number; label: string }) => (
  <div className="bar" role="progressbar" aria-valuenow={Math.round(value)} aria-valuemin={0} aria-valuemax={100} aria-label={label}><i style={{ width: `${Math.min(100, value)}%` }} /></div>
)
export function Field({ label, hint, children }: { label: string; hint?: string; children: ReactNode }) {
  return <label className="field"><span>{label}</span>{children}{hint && <small>{hint}</small>}</label>
}

const ICONS: Record<string, string> = {
  lesson: 'M4 5c3-1 6-1 8 1 2-2 5-2 8-1v14c-3-1-6-1-8 1-2-2-5-2-8-1zM12 6v14',
  quiz: 'M9 9a3 3 0 1 1 4 3c-1 .5-1 1-1 2M12 17.5v.5M3 12a9 9 0 1 0 18 0a9 9 0 1 0-18 0',
  pdf: 'M6 3h8l4 4v14H6zM14 3v4h4M9 12h6M9 16h6',
  image: 'M4 5h16v14H4zM4 16l5-5 4 4 3-3 4 4M15 9h.01',
  home: 'M4 11l8-7 8 7v9h-5v-6H9v6H4z', library: 'M5 4v16M9 4v16M13 5l5 15',
  people: 'M9 11a3.5 3.5 0 1 0 0-7a3.5 3.5 0 0 0 0 7M3 20c0-4 2.5-6 6-6s6 2 6 6M16 4.5a3.5 3.5 0 0 1 0 6M18 14.5c2 .7 3 2.6 3 5.5',
  chart: 'M4 20h16M7 16v-5M12 16V6M17 16v-8', phone: 'M7 3h10v18H7zM11 18h2', hub: 'M3 17h18M5 5h14v9H5z', cloud: 'M7 18a4.5 4.5 0 0 1 0-9a6 6 0 0 1 11.5 1.5A3.8 3.8 0 0 1 18 18z',
  check: 'M5 12.5l4.5 4.5L19 7', down: 'M12 4v11M7 11l5 5 5-5M5 20h14', back: 'M15 5l-7 7 7 7', wifi: 'M3 9c5-5 13-5 18 0M6 12.5c3.500-3.500 8.500-3.500 12 0M9 16c2-2 4-2 6 0M12 19.500h.01',
  plus: 'M12 5v14M5 12h14', link: 'M10 14a4 4 0 0 0 6 0l3-3a4 4 0 0 0-6-6l-1 1M14 10a4 4 0 0 0-6 0l-3 3a4 4 0 0 0 6 6l1-1', trash: 'M5 7h14M10 7V4h4v3M7 7l1 13h8l1-13',
}
export const Icon = ({ name, size: s = 22 }: { name: string; size?: number }) => (
  <svg className="icon" width={s} height={s} viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round" aria-hidden="true"><path d={ICONS[name]} /></svg>
)

/** A small exercise book in the subject's colour, so a subject looks the same on every screen. */
const COVERS: Record<string, number> = { maths: 0, math: 0, mathematics: 0, science: 1, health: 2, geography: 3, english: 4, history: 5 }
export function Book({ subject, kind }: { subject: string; kind: string }) {
  const s = subject.trim().toLowerCase(), cover = COVERS[s] ?? [...s].reduce((n, c) => n + c.codePointAt(0)!, 0) % 6
  return <span className={`book cover-${cover}`} aria-hidden="true"><Icon name={kind} size={18} /></span>
}
export const Brand = ({ href }: { href: string }) => <a href={href} className="brand"><img src="/icon.svg" alt="" width="28" height="28" />GrowWell</a>

export function Dialog({ title, onClose, children }: { title: string; onClose(): void; children: ReactNode }) {
  const ref = useRef<HTMLDialogElement>(null)
  useEffect(() => { ref.current?.showModal() }, [])
  return (
    <dialog ref={ref} onClose={onClose} aria-label={title}>
      <h2>{title}</h2>
      {children}
    </dialog>
  )
}
