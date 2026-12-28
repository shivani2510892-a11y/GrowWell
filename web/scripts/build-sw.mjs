// Writes sw.js with the list of files a student's phone needs to open the app offline.
import { createHash } from 'node:crypto'
import { readdirSync, readFileSync, rmSync, writeFileSync } from 'node:fs'
import { join, relative } from 'node:path'

const out = join(import.meta.dirname, '../../server/growwell/web')
const manifest = JSON.parse(readFileSync(join(out, '.vite/manifest.json'), 'utf8'))
rmSync(join(out, '.vite'), { recursive: true })

// The teacher's pages need the hub anyway, so phones don't store them.
const student = new Set()
const add = (key) => {
  const c = manifest[key]
  if (!c || key.startsWith('src/teacher/') || student.has(c.file)) return
  for (const f of [c.file, ...(c.css ?? []), ...(c.assets ?? [])]) student.add(f)
  for (const k of [...(c.imports ?? []), ...(c.dynamicImports ?? [])]) add(k)
}
add('index.html')
const walk = (dir) => readdirSync(dir, { withFileTypes: true }).flatMap((e) => (e.isDirectory() ? walk(join(dir, e.name)) : [join(dir, e.name)]))
const files = walk(out).map((f) => relative(out, f).replaceAll('\\', '/')).filter((f) => f !== 'sw.js')
const wanted = files.filter((f) => !f.startsWith('assets/') || (student.has(f) && !f.includes('latin-ext')))
const version = createHash('sha256').update(wanted.map((f) => readFileSync(join(out, f))).reduce((a, b) => Buffer.concat([a, b]))).digest('hex').slice(0, 12)
const list = wanted.map((f) => (f === 'index.html' ? '/' : '/' + f))
writeFileSync(join(out, 'sw.js'), readFileSync(join(import.meta.dirname, 'sw.template.js'), 'utf8')
  .replace('__VERSION__', version).replace('__FILES__', JSON.stringify(list)))
const kb = wanted.reduce((n, f) => n + readFileSync(join(out, f)).length, 0) / 1024
console.log(`sw.js ${version}: ${list.length} files, ${kb.toFixed(0)} KB`)
