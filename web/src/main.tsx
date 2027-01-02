import '@fontsource-variable/atkinson-hyperlegible-next/wght.css'
import '@fontsource-variable/baloo-2/wght.css'
import './styles.css'
import { lazy, StrictMode, Suspense, useEffect, useState } from 'react'
import { createRoot } from 'react-dom/client'
import { engine, useApp } from './lib/engine'
import { StudentApp } from './student/StudentApp'
import { PhoneSetup } from './student/PhoneSetup'
import { Welcome } from './student/Welcome'
import { useRoute } from './ui'

const TeacherApp = lazy(() => import('./teacher/TeacherApp'))

function App() {
  const route = useRoute(), app = useApp()
  if (route[0] === 'teach') {
    return <Suspense fallback={<p className="loading">Opening the teacher's pages…</p>}><TeacherApp route={route.slice(1)} /></Suspense>
  }
  if (!app.ready) return <p className="loading">Opening your lessons…</p>
  if (route[0] === 'phone') return <PhoneSetup />
  return app.session ? <StudentApp route={route} /> : <Welcome code={route[0] === 'join' ? route[1] : ''} />
}

function UpdateNotice() {
  const [waiting, setWaiting] = useState<ServiceWorker | null>(null)
  useEffect(() => {
    if (!('serviceWorker' in navigator) || import.meta.env.DEV) return
    void navigator.serviceWorker.register('/sw.js').then((reg) => {
      const look = () => { if (reg.waiting && navigator.serviceWorker.controller) setWaiting(reg.waiting) }
      look()
      reg.addEventListener('updatefound', () => reg.installing?.addEventListener('statechange', look))
    }).catch(() => {}) // Not trusted yet on this device. PhoneSetup explains how to fix it.
  }, [])
  if (!waiting) return null
  return (
    <div className="notice" role="status">
      <span>A new version of GrowWell is ready.</span>
      <button onClick={() => { navigator.serviceWorker.addEventListener('controllerchange', () => location.reload()); waiting.postMessage('update') }}>Update</button>
    </div>
  )
}

void engine.start()
createRoot(document.getElementById('root')!).render(<StrictMode><App /><UpdateNotice /></StrictMode>)
