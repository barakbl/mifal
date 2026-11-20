// SHARED CONTRACT — live updates over Server-Sent Events (docs/phase2.md §10).
// `useServerEvents()` is mounted once (RootLayout). Phase 3: one stream for every repo; events carry `repo`. It invalidates TanStack queries and fans trace
// notifications out to subscribers (`onTrace`). Reconnects with backoff; refetches everything on reconnect.
import { useEffect } from 'react'
import { useQueryClient, type QueryClient } from '@tanstack/react-query'
import { create } from 'zustand'
import { EVENTS_URL, qk } from './client'
import type { ServerEvent } from './types'

type TraceEvent = Extract<ServerEvent, { type: 'trace' }>
type TraceListener = (e: TraceEvent) => void

const traceListeners = new Set<TraceListener>()

/** Subscribe to `trace` events (new trace lines for a running step; check `e.repo`). Returns an unsubscribe function. */
export function onTrace(listener: TraceListener): () => void {
  traceListeners.add(listener)
  return () => traceListeners.delete(listener)
}

/** Connection state for UI hints ("Live" / "Reconnecting…"). */
export const useLiveStatus = create<{ connected: boolean; setConnected: (v: boolean) => void }>((set) => ({
  connected: false,
  setConnected: (connected) => set({ connected }),
}))

/**
 * Invalidations are coalesced over ~120 ms: a busy run emits several events per transition, and
 * each `board`/`run` invalidation is a refetch. Query keys are deduplicated by their JSON form.
 */
const FLUSH_MS = 120
const pending = new Map<string, { queryKey: readonly unknown[]; exact: boolean }>()
let flushTimer: ReturnType<typeof setTimeout> | null = null

function queue(qc: QueryClient, queryKey: readonly unknown[], exact = false) {
  const id = JSON.stringify([queryKey, exact])
  if (!pending.has(id)) pending.set(id, { queryKey, exact })
  if (flushTimer != null) return
  flushTimer = setTimeout(() => {
    flushTimer = null
    const batch = [...pending.values()]
    pending.clear()
    for (const { queryKey: key, exact: ex } of batch) void qc.invalidateQueries({ queryKey: key, exact: ex })
  }, FLUSH_MS)
}

export function applyServerEvent(qc: QueryClient, e: ServerEvent) {
  if (e.type === 'repos') {
    queue(qc, qk.repos)
    return
  }
  if (e.type === 'types') {
    queue(qc, qk.workflowTypes)
    return
  }
  const repo = e.repo
  if (e.type === 'workflows') {
    queue(qc, qk.workflows(repo))
    queue(qc, ['repo', repo, 'workflow']) // every workflow's detail, versions and board
    queue(qc, qk.repos) // tab/overview counts and active workflows
    return
  }
  // overview counts, live runs, switcher dots (step/trace events change none of those)
  if (e.type === 'board' || e.type === 'runtime' || e.type === 'run') queue(qc, qk.repos)
  switch (e.type) {
    case 'board':
      // phase 4: boards are per workflow; `workflow: null` = every board of the repo
      queue(qc, e.workflow ? qk.workflowBoard(repo, e.workflow) : ['repo', repo, 'workflow'])
      queue(qc, qk.workflows(repo)) // tab counts
      queue(qc, qk.board(repo)) // PHASE 3 (removed by the build)
      break
    case 'runtime':
      queue(qc, qk.runtime(repo))
      queue(qc, ['repo', repo, 'workflow'])
      queue(qc, qk.board(repo)) // PHASE 3 (removed by the build)
      break
    case 'run':
      // the record and its activity feed; step details and files change only with their own `step` events
      queue(qc, qk.run(repo, e.ticket, e.seq), true)
      queue(qc, qk.runEvents(repo, e.ticket, e.seq), true)
      queue(qc, qk.runsAll(repo))
      break
    case 'step':
      queue(qc, qk.step(repo, e.ticket, e.seq, e.step)) // prefix: the step detail and its files
      queue(qc, qk.run(repo, e.ticket, e.seq), true)
      break
    case 'trace':
      for (const l of traceListeners) l(e)
      break
  }
}

export function useServerEvents() {
  const qc = useQueryClient()
  const setConnected = useLiveStatus((s) => s.setConnected)
  useEffect(() => {
    if (typeof EventSource === 'undefined') return
    let es: EventSource | null = null
    let retry = 0
    let timer: number | undefined
    let closed = false

    const connect = () => {
      es = new EventSource(EVENTS_URL)
      es.onopen = () => {
        if (retry > 0) void qc.invalidateQueries() // we may have missed events
        retry = 0
        setConnected(true)
      }
      es.onmessage = (msg) => {
        try {
          applyServerEvent(qc, JSON.parse(msg.data) as ServerEvent)
        } catch {
          /* ignore malformed */
        }
      }
      es.onerror = () => {
        setConnected(false)
        es?.close()
        if (closed) return
        retry += 1
        timer = window.setTimeout(connect, Math.min(15_000, 500 * 2 ** Math.min(retry, 5)))
      }
    }
    connect()
    return () => {
      closed = true
      window.clearTimeout(timer)
      es?.close()
      setConnected(false)
    }
  }, [qc, setConnected])
}
