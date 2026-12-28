import { getDocument, GlobalWorkerOptions, type PDFDocumentProxy } from 'pdfjs-dist/legacy/build/pdf.mjs'
import workerUrl from 'pdfjs-dist/legacy/build/pdf.worker.min.mjs?url'
import { useEffect, useRef, useState } from 'react'
import { getBlob } from '../lib/db'
import { engine } from '../lib/engine'
import type { Resource } from '../lib/types'
import { Icon, Problem } from '../ui'
import { useFile } from './LessonPage'

GlobalWorkerOptions.workerSrc = workerUrl

/** Drawn here because Chrome on Android can't show a PDF inside a page. */
export default function PdfPage({ r, sha }: { r: Resource; sha: string }) {
  const [doc, setDoc] = useState<PDFDocumentProxy>(), [error, setError] = useState('')
  const url = useFile(sha, 'application/pdf'), furthest = useRef(0)
  useEffect(() => {
    let gone = false
    void getBlob(sha).then(async (d) => {
      if (!d) return setError('This file is no longer saved. Go back and save it again.')
      const opened = await getDocument({ data: new Uint8Array(d.slice(0)) }).promise
      if (gone) void opened.loadingTask.destroy()
      else setDoc(opened)
    }).catch(() => setError('This PDF could not be opened.'))
    return () => { gone = true }
  }, [sha])
  const seen = (n: number) => { if (doc && n > furthest.current) { furthest.current = n; void engine.read(r, (100 * n) / doc.numPages, n / doc.numPages) } }
  return (
    <article className="pdf">
      <a className="back" href="#/library"><Icon name="back" size={18} /> Library</a>
      <h1>{r.title}</h1>
      {url && <a className="button" href={url} download={`${r.title}.pdf`}><Icon name="down" size={18} /> Save a copy to print</a>}
      <Problem>{error}</Problem>
      {doc && Array.from({ length: doc.numPages }, (_, i) => <Page key={i} doc={doc} n={i + 1} seen={seen} />)}
    </article>
  )
}

function Page({ doc, n, seen }: { doc: PDFDocumentProxy; n: number; seen(n: number): void }) {
  const ref = useRef<HTMLCanvasElement>(null)
  useEffect(() => {
    const canvas = ref.current!
    let started = false
    // Pages are drawn as they come into view, which keeps long books usable on small phones.
    const watch = new IntersectionObserver(([e]) => {
      if (!e!.isIntersecting || started) return
      started = true
      void doc.getPage(n).then(async (page) => {
        const base = page.getViewport({ scale: 1 })
        const viewport = page.getViewport({ scale: (canvas.clientWidth / base.width) * Math.min(devicePixelRatio, 2) })
        canvas.width = viewport.width; canvas.height = viewport.height
        canvas.style.aspectRatio = `${base.width}/${base.height}`
        await page.render({ canvas, viewport }).promise
        seen(n)
      })
    }, { rootMargin: '200px' })
    watch.observe(canvas)
    return () => watch.disconnect()
  }, [doc, n])
  return <canvas ref={ref} role="img" aria-label={`Page ${n}`} />
}
