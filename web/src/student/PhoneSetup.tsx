import { useState } from 'react'
import { useApp } from '../lib/engine'
import { Icon } from '../ui'

/** Browsers only keep an app for offline use on a secure page. This walks a phone through
 *  trusting the hub once, then moves it to the secure address. */
export function PhoneSetup() {
  const { info } = useApp()
  const [state, setState] = useState<'' | 'checking' | 'no' | string>('')
  const byName = info?.secure_url ?? '', port = byName.split(':')[2] ?? '8443'
  const byAddress = `https://${location.hostname}:${port}`
  const check = async () => {
    setState('checking')
    for (const url of [byName, byAddress]) {
      try { await fetch(`${url}/api/ping`, { mode: 'no-cors', signal: AbortSignal.timeout(5000) }); return setState(url) } catch { /* try the next one */ }
    }
    setState('no')
  }
  const ua = navigator.userAgent
  const steps = /iPhone|iPad/.test(ua) ? [
    'Tap “Get the hub certificate”, then Allow.', 'Open Settings, tap “Profile Downloaded”, then Install.',
    'In Settings, open General, About, Certificate Trust Settings. Turn on GrowWell Hub.', 'Come back here and tap Check.',
  ] : /Android/.test(ua) ? [
    'Tap “Get the hub certificate”.', 'Open Settings and search for “CA certificate”. Tap it, then “Install anyway”.',
    'Choose growwell-hub.crt from Downloads.', 'Come back here in Chrome and tap Check.',
  ] : /Windows/.test(ua) ? [
    'Click “Get the hub certificate”, then open the file.', 'Click Install Certificate, choose Current User, then Next.',
    'Choose “Place all certificates in the following store”, Browse, “Trusted Root Certification Authorities”. Finish.', 'Restart the browser, come back here and click Check.',
  ] : ['Download the hub certificate.', 'Add it to your system or browser as a trusted authority.', 'Come back here and choose Check.']

  if (window.isSecureContext) {
    return <main className="welcome"><section className="card"><h1>This device is ready</h1><p>GrowWell opens here without a connection. To add it to your home screen, open the browser menu and choose “Install app” or “Add to Home Screen”.</p><a className="button primary" href="#/">Go to my lessons</a></section></main>
  }
  return (
    <main className="welcome">
      <section className="card">
        <h1>Keep GrowWell on this device</h1>
        <p>Do this once. After that the app opens anywhere, even with no Wi-Fi.</p>
        <ol className="steps">{steps.map((s) => <li key={s}>{s}</li>)}</ol>
        <p className="muted">The certificate only works for addresses on a local network, so it can't be used to imitate a website on the internet. Install it only from a hub you know.</p>
        <div className="stack">
          <a className="button" href="/growwell-hub.crt" download><Icon name="down" /> Get the hub certificate</a>
          {state.startsWith('https') ? <a className="button primary" href={state}>Open the offline version</a>
            : <button className="primary" disabled={state === 'checking'} onClick={() => void check()}>{state === 'checking' ? 'Checking…' : 'Check'}</button>}
          {state === 'no' && <p className="problem" role="alert">This device doesn't trust the hub yet. Go through the steps again, or ask your teacher for help.</p>}
          <a className="quiet" href="#/">Not now</a>
        </div>
      </section>
    </main>
  )
}
