// SHARED CONTRACT — live updates over Server-Sent Events (docs/phase2.md §10).
// `useServerEvents()` is mounted once (RootLayout). Phase 3: one stream for every repo; events carry `repo`. It invalidates TanStack queries and fans trace
// notifications out to subscribers (`onTrace`). Reconnects with backoff; refetches everything on reconnect.
import { useEffect } from 'react'
import { useQueryClient, type Query, type QueryClient } from '@tanstack/react-query'
import { create } from 'zustand'
import { EVENTS_URL, qk } from './client'
import { putStepProgress } from './stepProgress'
import type { RunDetail, ServerEvent } from './types'

type TraceEvent = Extract<ServerEvent, { type: 'trace' }>
type TraceListener = (e: TraceEvent) => void

const traceListeners = new Set<TraceListener>()

type TriageNewEvent = Extract<ServerEvent, { type: 'triage_new' }>
type TriageNewListener = (e: TriageNewEvent) => void
const triageNewListeners = new Set<TriageNewListener>()

/** Subscribe to `triage_new` events (a new issue arrived to triage). Returns an unsubscribe function. */
export function onTriageNew(listener: TriageNewListener): () => void {
  triageNewListeners.add(listener)
  return () => triageNewListeners.delete(listener)
}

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
type Pending = { queryKey: readonly unknown[]; exact: boolean; predicate?: (q: Query) => boolean }
const pending = new Map<string, Pending>()
let flushTimer: ReturnType<typeof setTimeout> | null = null

function queue(qc: QueryClient, queryKey: readonly unknown[], exact = false, tag = '') {
  const id = JSON.stringify([queryKey, exact, tag])
  if (!pending.has(id)) {
    const predicate =
      tag === 'boards' ? isBoardQuery : tag === 'run-details' ? isRunDetailQuery : tag === 'board-run-details' ? isBoardAffectedRunDetail : undefined
    pending.set(id, { queryKey, exact, ...(predicate ? { predicate } : {}) })
  }
  schedule(qc)
}

function schedule(qc: QueryClient) {
  if (flushTimer != null) return
  flushTimer = setTimeout(() => {
    flushTimer = null
    const batch = [...pending.entries()]
    pending.clear()
    for (const [id, entry] of batch) {
      const filters = { queryKey: entry.queryKey, exact: entry.exact, ...(entry.predicate ? { predicate: entry.predicate } : {}) }
      // Never cancel a refetch in flight: on a busy server events arrive faster than e.g. GET /api/repos answers, and
      // cancelling it on every event meant it never finished (stale "Synced 2m ago", and mutations that await a
      // refetch hung for a minute). A query still fetching is invalidated again on a later flush instead.
      const busy = qc.isFetching(filters) > 0
      void qc.invalidateQueries(filters, { cancelRefetch: false })
      if (busy && !pending.has(id)) pending.set(id, entry)
    }
    if (pending.size) schedule(qc)
  }, FLUSH_MS)
}

/** `qk.workflowBoard(repo, id)` = ['repo', repo, 'workflow', id, 'board'] */
const isBoardQuery = (q: Query) => q.queryKey[4] === 'board'
/** `qk.run(repo, ticket, seq)` only: the run detail (its stack strip shows the neighbours), not steps or events */
const isRunDetailQuery = (q: Query) => q.queryKey[2] === 'run' && q.queryKey.length === 5

/** What a `board` event can change in a run detail: a run that is still going, or one with a PR, a merge stage or
 * neighbours in a stack. A finished run with none of those (an old one the page keeps open) is not refetched on every board
 * event. A detail that was never loaded has nothing cached and refetches. */
const isBoardAffectedRunDetail = (q: Query) => {
  if (!isRunDetailQuery(q)) return false
  const d = q.state.data as Partial<RunDetail> | undefined
  if (!d?.record) return true
  const done = d.record.status === 'succeeded' || d.record.status === 'failed' || d.record.status === 'cancelled'
  return !done || d.record.pr != null || (d.merge_stages?.length ?? 0) > 0 || d.stack != null
}

/** Every workflow board of the repo, but not the workflow details / immutable versions under the same prefix (an open
 * editor would refetch on every run transition). */
function queueBoards(qc: QueryClient, repo: string) {
  queue(qc, ['repo', repo, 'workflow'], false, 'boards')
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
  if (e.type === 'features') {
    queue(qc, qk.features())
    return
  }
  if (e.type === 'attention') {
    queue(qc, qk.attention) // the inbox, its nav count and the home section refetch `GET /api/attention`
    return
  }
  if (e.type === 'triage' || e.type === 'triage_new') {
    queue(qc, ['triage']) // the triage list, its nav count and the board entry (every filter variant)
    queue(qc, qk.triage(e.repo)) // the ticket detail screen of that repo
    if (e.type === 'triage_new') for (const l of triageNewListeners) l(e)
    return
  }
  if (e.type === 'add_job') {
    qc.setQueryData(qk.addJob(e.job.folder), e.job) // the step list is in the event: no refetch
    if (e.job.status === 'done') queue(qc, qk.repos)
    return
  }
  if (e.type === 'update') {
    queue(qc, qk.update)
    return
  }
  if (e.type === 'progress') {
    putStepProgress(e.repo, e.ticket, e.seq, e.step, e.progress) // in memory only: no query is refetched
    return
  }
  const repo = e.repo
  if (e.type === 'workflows') {
    queue(qc, qk.workflows(repo))
    queue(qc, ['repo', repo, 'workflow']) // every workflow's detail, versions and board
    queue(qc, qk.repos) // tab/overview counts and active workflows
    return
  }
  // the sync heartbeat: only "last synced" moved, so only the runtime status needs a refetch
  if (e.type === 'runtime' && e.light) {
    queue(qc, qk.runtime(repo))
    return
  }
  // overview counts, live runs, switcher dots (step/trace events change none of those)
  if (e.type === 'board' || e.type === 'runtime' || e.type === 'run') queue(qc, qk.repos)
  switch (e.type) {
    case 'board':
      // phase 4: boards are per workflow; `workflow: null` = every board of the repo
      if (e.workflow) queue(qc, qk.workflowBoard(repo, e.workflow))
      else queueBoards(qc, repo)
      queue(qc, qk.workflows(repo)) // tab counts
      queue(qc, ['repo', repo, 'run'], false, 'board-run-details') // a merge stage moved: the run page's merge stage and story
      queue(qc, ['repo', repo, 'issue']) // an open umbrella preview lists its sub-tickets and their states
      break
    case 'runtime':
      queue(qc, qk.runtime(repo))
      queueBoards(qc, repo) // boards carry the runtime status
      break
    case 'run':
      // the record and its activity feed; step details and files change only with their own `step` events
      queue(qc, qk.run(repo, e.ticket, e.seq), true)
      queue(qc, qk.runEvents(repo, e.ticket, e.seq), true)
      queue(qc, qk.runsAll(repo))
      queue(qc, ['repo', repo, 'run'], false, 'run-details') // the stack strip of the runs next to this one
      queue(qc, ['repo', repo, 'issue']) // a sub-ticket's state changed: the umbrella preview
      queue(qc, ['dashboard']) // the dashboard's lanes, KPIs and live counts
      break
    case 'step':
      queue(qc, qk.step(repo, e.ticket, e.seq, e.step)) // prefix: the step detail and its files
      queue(qc, qk.run(repo, e.ticket, e.seq), true)
      break
    case 'knowledge':
      queue(qc, qk.knowledge(repo))
      queue(qc, qk.repos) // the nav badge
      break
    case 'daily':
      queue(qc, qk.dailyPreview(repo)) // Start flips to Join and back
      break
    case 'brain':
      queue(qc, qk.brain(repo))
      queue(qc, qk.repos) // the nav badge counts pending notes
      break
    case 'profile':
      queue(qc, qk.profile(repo))
      queue(qc, qk.envCandidates(repo)) // the explorer's env names are the settings' suggestions
      queueBoards(qc, repo) // the boards' runtime status says whether a profile exists (the Verify banner)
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
