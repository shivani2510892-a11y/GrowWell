import QRCode from 'qrcode'
import { useEffect, useState } from 'react'
import { ago, Field, Problem, useBusy } from '../ui'
import { api, type ConnectInfo, useData } from './api'

export function useQr(text: string) {
  const [qr, setQr] = useState('')
  useEffect(() => { if (text) void QRCode.toString(text, { type: 'svg', margin: 2 }).then((s) => setQr(`data:image/svg+xml,${encodeURIComponent(s)}`)) }, [text])
  return qr
}

export function Connect() {
  const { data, error, load } = useData<ConnectInfo>('connect'), [ip, setIp] = useState('')
  const address = data?.ips.includes(ip) ? ip : data?.ips[0]
  const url = address ? `http://${address}:${data!.http_port}` : ''
  const qr = useQr(url)
  if (!data) return error ? <Problem>{error}</Problem> : <p>Loading…</p>
  return (
    <>
      <h1>Connect students</h1>
      {url ? (
        <section className="card join">
          {qr && <img src={qr} alt={`QR code for ${url}`} width="220" height="220" />}
          <div>
            <ol><li>Join the same Wi-Fi as this computer. It doesn't need internet.</li><li>Scan the code, or type this address into a browser:</li></ol>
            <p className="address">{url}</p>
            <p className="muted">To bring students straight into a class, use the code on that class's page.</p>
            <p>On the student's home page, <b>Use GrowWell without Wi-Fi</b> sets the device up for offline use. Do this once per device.</p>
            {data.ips.length > 1 && <Field label="Address to share" hint="This computer is on more than one network. Pick the one students use."><select value={address} onChange={(e) => setIp(e.target.value)}>{data.ips.map((x) => <option key={x}>{x}</option>)}</select></Field>}
            <p className="muted">{data.discovery ? `Set-up devices find this hub at https://${data.hostname}:${data.https_port}.` : 'Automatic discovery is off, so students need the address above. Check that the firewall allows UDP port 5353.'}</p>
          </div>
        </section>
      ) : <section className="card"><h2>This computer isn't on a network</h2><p>Connect it to a Wi-Fi router or turn on its hotspot. The router doesn't need internet.</p></section>}
      {data.community_key !== null && <Link data={data} load={load} />}
    </>
  )
}

function Link({ data, load }: { data: ConnectInfo; load(): void }) {
  const up = data.upstream, { busy, error, run } = useBusy(), [url, setUrl] = useState(up.url), [key, setKey] = useState(''), [show, setShow] = useState(false)
  const save = (u: string) => run(async () => { await api('upstream', { url: u, key }, 'PUT'); setKey(''); load() })
  return (
    <section className="card">
      <h2>Share with other hubs</h2>
      <p>Link to a GrowWell cloud, or to another hub, to exchange lessons and back up progress whenever a connection is available.</p>
      {up.configured && <p role="status"><b>{up.syncing ? 'Syncing now.' : up.online ? `Connected to ${up.name}.` : 'Not reachable right now.'}</b> {up.pending ? `${up.pending} changes waiting. ` : ''}Last synced {ago(up.last_sync)}. {up.error && <span className="problem">{up.error}</span>}</p>}
      <form onSubmit={(e) => { e.preventDefault(); void save(url) }}>
        <Field label="Address"><input type="url" value={url} onChange={(e) => setUrl(e.target.value)} placeholder="https://" required list="hubs" /></Field>
        <datalist id="hubs">{data.other_hubs.map((h) => <option key={h.id} value={h.url}>{h.name}</option>)}</datalist>
        <Field label="Community key" hint={up.configured ? 'Leave empty to keep the current key.' : 'Copy this from the other hub or cloud.'}><input value={key} onChange={(e) => setKey(e.target.value)} required={!up.configured} autoComplete="off" /></Field>
        <Problem>{error}</Problem>
        <div className="row"><button className="primary" disabled={busy}>{up.configured ? 'Save' : 'Link'}</button>{up.configured && <button type="button" disabled={busy} onClick={() => { setUrl(''); void save('') }}>Unlink</button>}</div>
      </form>
      {data.other_hubs.length > 0 && <p>Found on this network: {data.other_hubs.map((h) => <button key={h.id} type="button" onClick={() => setUrl(h.url)}>{h.name}</button>)}</p>}
      <p className="muted">To let another hub link to this one, give its teacher this community key. Anyone with it can read and add to this hub's records. {show ? <b className="code">{data.community_key}</b> : <button type="button" onClick={() => setShow(true)}>Show key</button>}</p>
    </section>
  )
}
