import { useCallback, useEffect, useRef, useState } from 'react'
import { keepPreviousData, useQuery } from '@tanstack/react-query'
import { api, qk } from '@/lib/api/client'
import { onTrace } from '@/lib/api/events'
import type { RunDetail, StepDetail, TraceEntry } from '@/lib/api/types'
import { mergeEntries } from './lib/trace'

export function useRun(ticket: string, seq: number, enabled = true) {
  return useQuery<RunDetail>({
    enabled,
    queryKey: qk.run(ticket, seq),
    queryFn: () => api.getRun(ticket, seq),
    // keep the previous data while refetching the same run (SSE can invalidate several times a second)
    placeholderData: (prev, prevQuery) => {
      const k = prevQuery?.queryKey
      return k && k[1] === ticket && k[2] === seq ? prev : undefined
    },
  })
}

export function useRunList(ticket: string) {
  return useQuery({ queryKey: qk.runs(ticket), queryFn: () => api.listRuns(ticket), placeholderData: keepPreviousData })
}

export function useStepDetail(ticket: string, seq: number, id: string, enabled = true) {
  return useQuery<StepDetail>({
    queryKey: qk.step(ticket, seq, id),
    queryFn: () => api.getStep(ticket, seq, id),
    enabled,
    placeholderData: keepPreviousData,
  })
}

export function useStepFile(ticket: string, seq: number, id: string, name: string, enabled = true) {
  return useQuery<string>({
    queryKey: qk.stepFile(ticket, seq, id, name),
    queryFn: () => api.getStepFile(ticket, seq, id, name),
    enabled,
    staleTime: 60_000,
  })
}

const PAGE = 500
const MAX_PAGES = 40

export interface TraceState {
  entries: TraceEntry[]
  loading: boolean
  error: string | null
  reload: () => void
}

/** Loads a step's trace in pages and appends live lines (SSE `trace` events + the step's line count). */
export function useTrace(ticket: string, seq: number, step: string, live: boolean, lineHint: number): TraceState {
  const [entries, setEntries] = useState<TraceEntry[]>([])
  const [loading, setLoading] = useState(true)
  const [error, setError] = useState<string | null>(null)
  const offset = useRef(0)
  const busy = useRef(false)
  const again = useRef(false)
  const alive = useRef(true)
  const pullRef = useRef<() => Promise<void>>(async () => {})

  const pull = useCallback(async () => {
    if (busy.current) { again.current = true; return }
    busy.current = true
    try {
      for (let i = 0; i < MAX_PAGES; i++) {
        const page = await api.getTrace(ticket, seq, step, offset.current, PAGE)
        if (!alive.current) return
        if (page.entries.length) setEntries((cur) => mergeEntries(cur, page.entries))
        const moved = page.next_offset > offset.current
        offset.current = Math.max(offset.current, page.next_offset)
        setError(null)
        if (!moved || page.entries.length < PAGE) break
      }
    } catch (e) {
      if (alive.current) setError(e instanceof Error ? e.message : 'Could not load the trace')
    } finally {
      busy.current = false
      if (alive.current) setLoading(false)
      if (again.current && alive.current) { again.current = false; void pullRef.current() }
    }
  }, [ticket, seq, step])
  useEffect(() => { pullRef.current = pull }, [pull])

  useEffect(() => {
    alive.current = true
    offset.current = 0
    setEntries([])
    setLoading(true)
    void pull()
    return () => { alive.current = false }
  }, [pull])

  useEffect(() => {
    if (!live) return
    return onTrace((e) => {
      if (e.ticket === ticket && e.seq === seq && e.step === step && e.offset > offset.current) void pull()
    })
  }, [live, ticket, seq, step, pull])

  // the step record reports how many lines exist: catch up if we missed events
  useEffect(() => {
    if (lineHint > offset.current && !busy.current) void pull()
  }, [lineHint, pull])

  const reload = useCallback(() => { offset.current = 0; setEntries([]); setLoading(true); void pull() }, [pull])
  return { entries, loading, error, reload }
}
