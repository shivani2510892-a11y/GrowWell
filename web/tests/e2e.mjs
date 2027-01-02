// Runs a real hub and real browsers through the story GrowWell exists for, stopping the
// hub process to go offline. Usage: node tests/e2e.mjs [screenshot folder]
import { execFileSync, spawn } from 'node:child_process'
import { randomBytes } from 'node:crypto'
import { mkdirSync, mkdtempSync, writeFileSync } from 'node:fs'
import { networkInterfaces, tmpdir } from 'node:os'
import { join } from 'node:path'
import { chromium } from 'playwright-core'

const shots = process.argv[2], python = process.env.PYTHON ?? 'python3', chrome = process.env.CHROME ?? '/usr/bin/google-chrome'
if (shots) mkdirSync(shots, { recursive: true })
const data = mkdtempSync(join(tmpdir(), 'growwell-')), server = join(import.meta.dirname, '../../server')
const ip = process.env.HUB_IP ?? Object.values(networkInterfaces()).flat().find((n) => n.family === 'IPv4' && /^(10|172|192\.168)\./.test(n.address))?.address
if (!ip) throw new Error('This machine has no private network address. Set HUB_IP.')
const HTTP = 18080, HTTPS = 18443, SITE = `https://growwell.local:${HTTPS}`, LOCAL = `http://localhost:${HTTP}`
let hub
const startHub = async () => {
  hub = spawn(python, ['-m', 'growwell'], { cwd: server, stdio: ['ignore', 'ignore', 'inherit'], env: { ...process.env, GROWWELL_DATA: data, GROWWELL_HTTP_PORT: HTTP, GROWWELL_HTTPS_PORT: HTTPS } })
  for (let i = 0; i < 100; i++) { try { if ((await fetch(`${LOCAL}/api/ping`)).ok) return } catch { await new Promise((r) => setTimeout(r, 100)) } }
  throw new Error('the hub did not start')
}
const stopHub = () => new Promise((r) => { hub.once('exit', r); hub.kill('SIGKILL') }) // Like a power cut.
let step = 0
const deadline = setTimeout(() => { console.error('Gave up after 100 seconds.'); hub?.kill('SIGKILL'); process.exit(1) }, 100_000)
const ok = (what, pass = true) => { console.log(`${pass ? 'ok  ' : 'FAIL'} ${++step} ${what}`); if (!pass) throw new Error(what) }

let browser
try {
  await startHub()
  execFileSync('certutil', ['-d', `sql:${process.env.HOME}/.pki/nssdb`, '-A', '-t', 'C,,', '-n', `growwell-e2e-${process.pid}`, '-i', join(data, 'certificates/ca.crt')])
  browser = await chromium.launch({ executablePath: chrome, args: ['--no-sandbox', '--no-proxy-server', `--host-resolver-rules=MAP growwell.local ${ip}`] })
  const device = async (mobile = true) => {
    const c = await browser.newContext(mobile ? { viewport: { width: 390, height: 844 }, deviceScaleFactor: 2, isMobile: true, hasTouch: true } : { viewport: { width: 1280, height: 860 } })
    const p = await c.newPage()
    p.setDefaultTimeout(10_000)
    p.on('console', (m) => { if (m.type() === 'error' && !m.text().includes('ERR_')) console.log('console:', m.text()) })
    p.on('pageerror', (e) => { console.log('page error:', e.message); process.exitCode = 1 })
    return p
  }
  const shot = async (p, name, fullPage = false) => { if (shots) await p.screenshot({ path: join(shots, `${name}.png`), fullPage }) }
  const join_ = async (p, name, code) => {
    await p.goto(`${SITE}/#/join/${code}`)
    await p.click('text=I\'m new here')
    await p.fill('input >> nth=0', name)
    await p.fill('.pin', '1234')
    if ((await p.inputValue('.classcode')) !== code) throw new Error('the class code from the link is missing')
    await p.click('button.primary')
    await p.waitForSelector('text=Hello,')
    await p.evaluate(() => navigator.serviceWorker.ready)
  }

  const teacher = await device(false)
  await teacher.goto(LOCAL)
  await teacher.waitForSelector('text=Set up your hub')
  await shot(teacher, '01-setup')
  await teacher.fill('input >> nth=0', 'Riverside School')
  await teacher.fill('input >> nth=1', 'Ms Rao')
  await teacher.fill('input[type=password]', 'marigold')
  await teacher.click('text=Start the hub')
  await teacher.waitForSelector('text=Make your first class')
  ok('teacher sets up the hub on localhost')
  const makeClass = async (p, name, subject) => {
    await p.goto(`${LOCAL}/#/teach`)
    await p.click('text=New class')
    await p.fill('dialog input >> nth=0', name); await p.fill('dialog input >> nth=1', subject)
    await p.click('text=Make class')
    await p.waitForSelector(`h1:text-is("${name}")`)
    return (await p.innerText('.address')).replace(' ', '')
  }
  const maths = await makeClass(teacher, 'Maths 9A', 'Maths')
  await teacher.waitForSelector('.join img')
  await shot(teacher, '02-class-code')
  await teacher.goto(`${LOCAL}/#/teach/school`)
  await teacher.fill('input[placeholder="Mr Khan"]', 'Mr Khan')
  await teacher.click('button:text-is("Add teacher")')
  const passcode = await teacher.innerText('p[role=status] .code')
  const khan = await device(false)
  await khan.goto(`${LOCAL}/#/teach`)
  await khan.fill('input >> nth=0', 'Mr Khan'); await khan.fill('input[type=password]', passcode)
  await khan.click('button:text-is("Sign in")')
  const science = await makeClass(khan, 'Science 9', 'Science')
  ok('the lead adds a teacher, who signs in and makes a class')
  ok('only the lead has the School page', !(await khan.locator('nav >> text=School').count()) && await teacher.locator('nav >> text=School').count() === 1)
  await khan.click('summary:has-text("Lessons for this class")')
  await khan.click('label:has-text("Making water safe to drink")')
  await khan.click('button:text-is("Save")')
  await khan.waitForSelector('summary:has-text("Lessons for this class: 3 of")')
  await shot(khan, '02-class-lessons')

  const asha = await device()
  await asha.goto(`http://${ip}:${HTTP}`)
  ok('plain address opens the app but is not secure', await asha.evaluate(() => !window.isSecureContext))
  await asha.click('text=I\'m new here'); await asha.click('text=Back')
  await asha.goto(`http://${ip}:${HTTP}/#/phone`)
  await asha.click('button:text-is("Check")')
  await asha.waitForSelector('text=Open the offline version')
  ok('phone setup detects the trusted certificate')
  await join_(asha, 'Asha Devi', maths)
  ok('trusted certificate gives a secure page with a service worker')
  await asha.goto(`${SITE}/#/me`); await asha.click('text=Join a class')
  await asha.fill('.classcode', science.toLowerCase()); await asha.click('button:text-is("Join")')
  await asha.waitForSelector("text=You're in Science 9")
  ok('one student account is in two teachers\' classes')
  await asha.goto(`${SITE}/#/`)
  await asha.click('text=Save all')
  await asha.waitForFunction(() => !document.querySelector('.getting') && !document.body.innerText.includes('Save all'), null, { timeout: 20_000 })
  await shot(asha, '03-home')
  await asha.click('nav >> text=Library')
  await asha.waitForSelector('text=13 of 13 saved')
  ok('every lesson, sheet and quiz is saved')
  await shot(asha, '04-library')

  await stopHub()
  await asha.goto(`${SITE}/#/`); await asha.reload()
  await asha.waitForSelector('text=Hello, Asha')
  ok('app opens after the hub is switched off')
  await asha.goto(`${SITE}/#/open/equal-fractions`)
  await asha.waitForFunction(() => document.querySelector('.lesson img')?.naturalWidth > 0)
  await shot(asha, '05-lesson-offline', true)
  await asha.click("text=I've finished this lesson")
  await asha.click('text=Take the quiz')
  for (const [n, pick] of [[0, '4/8'], [2, '1/5'], [4, 'Ravi']]) await asha.locator('.questions > li').nth(n).locator('label', { hasText: new RegExp(`^${pick}$`) }).click()
  await asha.locator('.questions > li').nth(1).locator('input').fill('8')
  await asha.locator('.questions > li').nth(3).locator('label', { hasText: '6/8' }).click()
  await asha.waitForTimeout(300)
  await asha.reload()
  ok('answers survive a reload', (await asha.locator('.questions > li').nth(1).locator('input').inputValue()) === '8')
  await asha.click('button:text-is("Finish")')
  await asha.waitForSelector('text=2 of 5 right')
  ok('quiz is marked offline')
  await shot(asha, '06-quiz-offline')
  await asha.goto(`${SITE}/#/`)
  await asha.waitForSelector('text=Worth another look')
  ok('weak score brings the lesson back, still offline')
  await shot(asha, '07-suggestion-offline')
  await asha.goto(`${SITE}/#/open/fractions-practice`)
  await asha.waitForFunction(() => document.querySelector('canvas')?.width > 400)
  ok('PDF opens offline')
  await shot(asha, '08-pdf-offline')
  await asha.goto(`${SITE}/#/me`)
  await asha.waitForSelector('text=waiting to send')
  await shot(asha, '09-waiting')

  await startHub()
  await asha.waitForSelector('text=All your work is on the hub', { timeout: 20_000 })
  ok('work syncs by itself when the hub returns')
  await teacher.goto(`${LOCAL}/#/teach`); await teacher.reload()
  await teacher.waitForSelector('text=40% average')
  await shot(teacher, '10-classes')
  await teacher.click('text=Maths 9A')
  await teacher.waitForSelector('td:has-text("40%")')
  ok('teacher sees the synced score')
  await shot(teacher, '10-class', true)
  await khan.goto(`${LOCAL}/#/teach`); await khan.click('a:has-text("Science 9")')
  await khan.waitForSelector('td:has-text("Asha Devi")')
  await khan.click('a:text-is("Asha Devi")'); await khan.waitForSelector('text=Nothing has synced yet')
  ok('the science teacher sees the same student without the maths score')
  await shot(khan, '10-student')
  await khan.goto(`${LOCAL}/#/teach/edit/equal-fractions-quiz`); await khan.waitForSelector('text=only the teacher who made it')
  ok('and cannot change a lesson that is not theirs', await khan.locator('.editor input').first().isDisabled() && !(await khan.locator('text=Publish changes').count()))

  // A file big enough to interrupt.
  const big = join(data, 'atlas.png')
  writeFileSync(big, Buffer.concat([Buffer.from('89504e470d0a1a0a', 'hex'), randomBytes(60_000_000)]))
  await teacher.goto(`${LOCAL}/#/teach/content`)
  await teacher.click('text=Add a file')
  await teacher.setInputFiles('input[type=file]', big)
  await teacher.fill('[name=subject]', 'Geography'); await teacher.fill('[name=topic]', 'Maps')
  await teacher.click('dialog button:text-is("Add")')
  await teacher.waitForSelector('dialog', { state: 'detached' })
  await teacher.goto(`${LOCAL}/#/teach/network`)
  await teacher.waitForSelector('text=1 of 1 device connected')
  const seenFlow = teacher.waitForSelector('path.flow', { state: 'attached', timeout: 20_000 })
  seenFlow.catch(() => {})
  const atlas = () => asha.evaluate(async () => {
    const d = await new Promise((r) => { const q = indexedDB.open('growwell'); q.onsuccess = () => r(q.result) })
    const all = (s) => new Promise((r) => { const q = d.transaction(s).objectStore(s).getAll(); q.onsuccess = () => r(q.result) })
    const out = { parts: (await all('parts')).reduce((n, p) => n + p.data.byteLength, 0), blob: (await all('blobs')).some((b) => b.data.byteLength > 5e7) }
    d.close(); return out
  })
  const resource = await asha.evaluate(async () => {
    for (let i = 0; i < 100; i++) {
      const d = await new Promise((r) => { const q = indexedDB.open('growwell'); q.onsuccess = () => r(q.result) })
      const got = await new Promise((r) => { const q = d.transaction('resources').objectStore('resources').getAll(); q.onsuccess = () => r(q.result.find((x) => x.title === 'atlas')) })
      d.close()
      if (got) return got.id
      await new Promise((r) => setTimeout(r, 100))
    }
  })
  ok('new file reaches the student without a refresh', !!resource)
  await asha.goto(`${SITE}/#/open/${resource}`)
  // Loopback is far faster than Wi-Fi, so slow this device to about 80 Mbit/s.
  const net = await asha.context().newCDPSession(asha)
  await net.send('Network.enable')
  await net.send('Network.emulateNetworkConditions', { offline: false, latency: 5, downloadThroughput: 10_000_000, uploadThroughput: 10_000_000 })
  await asha.click('button:has-text("Save")')
  for (let i = 0; i < 100 && (await atlas()).parts < 5_000_000; i++) await asha.waitForTimeout(50)
  await stopHub()
  await asha.waitForTimeout(500)
  const partial = (await atlas()).parts
  ok(`download cut at ${(partial / 1e6).toFixed(1)} of 60 MB, and that part is kept`, partial > 0 && partial < 60_000_000)
  await seenFlow
  ok('network view showed the transfer while it was running')
  await startHub()
  await asha.waitForFunction(() => document.querySelector('.lesson img'), null, { timeout: 30_000 })
  ok('download finishes by itself')
  await teacher.waitForSelector('.feed >> text=/saved .atlas. from the hub .*resumed/', { timeout: 20_000 })
  ok('and carried on from where it stopped')

  // Phone to phone.
  const ravi = await device()
  await join_(ravi, 'Ravi Kumar', science)
  await ravi.click('nav >> text=Nearby')
  await ravi.waitForSelector('h2:text("Asha Devi")')
  await shot(ravi, '11-nearby')
  await ravi.locator('li', { hasText: 'Equal' }).first().waitFor({ state: 'attached', timeout: 1 }).catch(() => {})
  await ravi.locator('.peer li', { hasText: 'Fractions that are equal' }).first().locator('button').click()
  await ravi.waitForSelector('text=connected directly')
  await teacher.waitForSelector('.feed >> text=/Ravi Kumar got .Fractions that are equal. from Asha Devi/', { timeout: 20_000 })
  ok('a lesson goes from phone to phone and the teacher sees it')
  const link = teacher.waitForSelector('path.flow.peer', { state: 'attached' })
  link.catch(() => {})
  await ravi.locator('.peer li', { hasText: 'atlas' }).locator('button').click()
  await link
  await shot(teacher, '12-network-live')
  await stopHub()
  await ravi.waitForSelector('text=You both have the same things saved', { timeout: 1 }).catch(() => {})
  await ravi.locator('.peer li', { hasText: 'atlas' }).locator('button').waitFor({ state: 'detached', timeout: 30_000 })
  await ravi.waitForFunction(() => !document.querySelector('.getting'), null, { timeout: 30_000 })
  await ravi.locator('.peer li', { hasText: 'Making water safe to drink' }).first().locator('button').click()
  await ravi.locator('.peer li', { hasText: 'Making water safe to drink' }).first().waitFor({ state: 'detached' })
  ok('phones keep sharing after the hub is switched off')
  await ravi.goto(`${SITE}/#/open/safe-water`)
  await ravi.waitForSelector('text=rolling boil')
  ok('and the shared lesson opens')

  await startHub()
  await teacher.waitForSelector('.feed >> text=/Ravi Kumar got .Making water safe to drink. from Asha Devi/', { timeout: 30_000 })
  ok('sharing done without the hub is reported afterwards')
  await teacher.waitForSelector('text=2 of 2 devices connected')
  await teacher.waitForSelector('.stats >> text=1 direct link')
  ok('the hub shows the direct link that outlived it')
  await shot(teacher, '13-network', true)
  await teacher.goto(`${LOCAL}/#/teach/school`); await teacher.waitForSelector('td:has-text("Ravi Kumar")'); await shot(teacher, '16-school', true)
  await teacher.goto(`${LOCAL}/#/teach/content`); await teacher.waitForSelector('text=New lesson'); await shot(teacher, '14-lessons')
  await teacher.goto(`${LOCAL}/#/teach/edit/water-cycle-quiz`); await teacher.waitForSelector('text=Question 1'); await shot(teacher, '15-edit-quiz')
  console.log(`\nAll ${step} checks passed.`)
} catch (e) {
  console.error('\n', e.message); process.exitCode = 1
  let i = 0
  for (const c of browser?.contexts() ?? []) for (const p of c.pages()) { await p.screenshot({ path: `/tmp/fail-${i}.png` }).catch(() => {}); console.error(`fail-${i++}`, p.url(), (await p.innerText('body').catch(() => '')).slice(0, 1500).replaceAll('\n', ' | ')) }
} finally {
  clearTimeout(deadline); await browser?.close(); hub?.kill('SIGKILL')
  try { execFileSync('certutil', ['-d', `sql:${process.env.HOME}/.pki/nssdb`, '-D', '-n', `growwell-e2e-${process.pid}`]) } catch { /* never added */ }
}
