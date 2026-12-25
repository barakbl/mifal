import { useEffect, useState } from 'react'
import { useRepoId } from '@/lib/repo'
import { ExperimentPane } from './ExperimentPane'
import { useExperiment } from './hooks'
import { PrintContext } from './print'
import { useLabToggle } from './toggle'
import { useParams } from 'react-router'

type PrintState = { state: 'loading' | 'ready' } | { state: 'error'; message: string }

/** `main` of the print view. `data-print-state` is the sign the server waits for before it prints (server/src/mifal/lab_pdf.py). */
function Root({ status, children }: { status: PrintState; children?: React.ReactNode }) {
  return (
    <main
      data-print-root
      data-print-state={status.state}
      data-print-error={status.state === 'error' ? status.message : undefined}
      aria-busy={status.state === 'loading' || undefined}
    >
      {children}
    </main>
  )
}

/** True one frame after `on` turned true and the fonts are in: the page is then drawn, so nothing moves while it is printed. */
function useDrawn(on: boolean): boolean {
  const [drawn, setDrawn] = useState(false)
  useEffect(() => {
    if (!on) return
    let cancelled = false
    let second = 0
    const first = requestAnimationFrame(() => {
      void (document.fonts?.ready ?? Promise.resolve()).then(() => {
        if (cancelled) return
        second = requestAnimationFrame(() => { if (!cancelled) setDrawn(true) })
      })
    })
    return () => { cancelled = true; cancelAnimationFrame(first); cancelAnimationFrame(second) }
  }, [on])
  return drawn
}

function PrintExperiment({ repo, id }: { repo: string; id: string }) {
  const q = useExperiment(repo, id, undefined)
  const e = q.data
  const ended = e?.state === 'counted' || e?.state === 'decided'
  const noResult = !!e && ended && (!e.verdict || !e.result)
  const drawn = useDrawn(!!e && !noResult)
  let status: PrintState = { state: 'loading' }
  if (q.isError && !e) status = { state: 'error', message: q.error.message }
  else if (noResult) status = { state: 'error', message: 'error: the server sent no result' }
  else if (drawn) status = { state: 'ready' }
  return (
    <Root status={status}>
      <ExperimentPane repo={repo} id={id} item={undefined} items={undefined} />
    </Root>
  )
}

/**
 * The print view of one experiment (`?print=1`): the pane of the page with nothing around it (no header, no list), every stage open and
 * no action, in the print context. Always light: the server prints it in a light browser. Not a second layout.
 */
export default function PrintPage() {
  const repo = useRepoId()
  const id = useParams().id ?? ''
  const toggle = useLabToggle()
  if (toggle.state === 'loading') return <Root status={{ state: 'loading' }} />
  if (toggle.state === 'error') return <Root status={{ state: 'error', message: toggle.error.message }} />
  if (toggle.state === 'off') return <Root status={{ state: 'error', message: 'error: the Lab is off. next: turn on mifal-1384-lab on the Toggles page' }} />
  return (
    <PrintContext.Provider value>
      <PrintExperiment repo={repo} id={id} />
    </PrintContext.Provider>
  )
}
