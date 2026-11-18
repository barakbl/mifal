// SHARED CONTRACT — live updates over Server-Sent Events (docs/phase2.md §10).
// `useServerEvents()` is mounted once (RootLayout). It invalidates TanStack queries and fans trace
// notifications out to subscribers (`onTrace`). Reconnects with backoff; refetches everything on reconnect.
import { useEffect } from 'react'
import { useQueryClient, type QueryClient } from '@tanstack/react-query'
import { create } from 'zustand'
import { EVENTS_URL, qk } from './client'
import type { ServerEvent } from './types'

type TraceEvent = Extract<ServerEvent, { type: 'trace' }>
type TraceListener = (e: TraceEvent) => void

const traceListeners = new Set<TraceListener>()

/** Subscribe to `trace` events (new trace lines for a running step). Returns an unsubscribe function. */
export function onTrace(listener: TraceListener): () => void {
  traceListeners.add(listener)
  return () => traceListeners.delete(listener)
}

/** Connection state for UI hints ("Live" / "Reconnecting…"). */
export const useLiveStatus = create<{ connected: boolean; setConnected: (v: boolean) => void }>((set) => ({
  connected: false,
  setConnected: (connected) => set({ connected }),
}))

export function applyServerEvent(qc: QueryClient, e: ServerEvent) {
  switch (e.type) {
    case 'board':
      void qc.invalidateQueries({ queryKey: qk.board })
      break
    case 'runtime':
      void qc.invalidateQueries({ queryKey: qk.runtime })
      void qc.invalidateQueries({ queryKey: qk.board })
      break
    case 'run':
      void qc.invalidateQueries({ queryKey: qk.run(e.ticket, e.seq) })
      void qc.invalidateQueries({ queryKey: ['runs'] })
      break
    case 'step':
      void qc.invalidateQueries({ queryKey: qk.step(e.ticket, e.seq, e.step) })
      void qc.invalidateQueries({ queryKey: qk.run(e.ticket, e.seq), exact: true })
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
