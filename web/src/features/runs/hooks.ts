import { useCallback, useEffect, useRef, useState } from 'react'
import { keepPreviousData, useMutation, useQuery } from '@tanstack/react-query'
import { api, qk } from '@/lib/api/client'
import { onTrace } from '@/lib/api/events'
import type { ChatSkillRef, PhoneShots, RunChatMessage, RunDetail, StepDetail, TraceEntry } from '@/lib/api/types'
import { useRepoId } from '@/lib/repo'
import { mergeEntries } from './lib/trace'

/** A failed run that used up its review rounds: whether it can go one more round (an open PR) and the findings left. */
export function useOneMoreRound(number: number | null | undefined, enabled: boolean) {
  const repo = useRepoId()
  return useQuery({
    queryKey: qk.oneMoreRound(repo, number ?? 0),
    queryFn: () => api.oneMoreRound(repo, number!),
    enabled: enabled && number != null,
    staleTime: 30_000,
    retry: false,
  })
}

export function useRun(ticket: string, seq: number, enabled = true) {
  const repo = useRepoId()
  return useQuery<RunDetail>({
    enabled,
    queryKey: qk.run(repo, ticket, seq),
    queryFn: () => api.getRun(repo, ticket, seq),
    // keep the previous data while refetching the same run (SSE can invalidate several times a second)
    placeholderData: (prev, prevQuery) => {
      const k = prevQuery?.queryKey
      return k && k[1] === repo && k[3] === ticket && k[4] === seq ? prev : undefined
    },
  })
}

/** The board of the run's workflow: the merge state, `merge_enabled` and the Prod verify of the task's card. Shared by the
 * header and the flow strip (one request). Merge stage events refresh it (a `board` event). */
export function useRunBoard(workflowId: string | null | undefined, kind: string | undefined, enabled = true) {
  const repo = useRepoId()
  const wf = workflowId
  return useQuery({
    queryKey: qk.workflowBoard(repo, wf ?? ''),
    queryFn: () => api.getWorkflowBoard(repo, wf!),
    enabled: enabled && !!wf && kind === 'issue',
  })
}

export function useRunList(ticket: string) {
  const repo = useRepoId()
  return useQuery({ queryKey: qk.runs(repo, ticket), queryFn: () => api.listRuns(repo, ticket), placeholderData: keepPreviousData })
}

export function useStepDetail(ticket: string, seq: number, id: string, enabled = true) {
  const repo = useRepoId()
  return useQuery<StepDetail>({
    queryKey: qk.step(repo, ticket, seq, id),
    queryFn: () => api.getStep(repo, ticket, seq, id),
    enabled,
    placeholderData: keepPreviousData,
  })
}

export function usePhoneShots(ticket: string, seq: number, enabled = true) {
  const repo = useRepoId()
  return useQuery<PhoneShots>({
    queryKey: qk.phoneShots(repo, ticket, seq),
    queryFn: () => api.getPhoneShots(repo, ticket, seq),
    enabled,
    staleTime: 30_000,
  })
}

export function useStepFile(ticket: string, seq: number, id: string, name: string, enabled = true, agent: number | null = null) {
  const repo = useRepoId()
  return useQuery<string>({
    queryKey: qk.stepFile(repo, ticket, seq, id, name, agent),
    queryFn: () => api.getStepFile(repo, ticket, seq, id, name, agent),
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

/**
 * Loads a step's trace in pages and appends live lines (SSE `trace` events + the step's line count).
 * `agent` = a research sub-agent (1-based): its own trace file, its own events.
 */
export function useTrace(ticket: string, seq: number, step: string, live: boolean, lineHint: number, agent: number | null = null): TraceState {
  const repo = useRepoId()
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
        const page = await api.getTrace(repo, ticket, seq, step, offset.current, PAGE, agent)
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
  }, [repo, ticket, seq, step, agent])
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
      if (e.repo === repo && e.ticket === ticket && e.seq === seq && e.step === step && (e.agent ?? null) === agent && e.offset > offset.current) void pull()
    })
  }, [live, repo, ticket, seq, step, agent, pull])

  // the step record reports how many lines exist: catch up if we missed events
  useEffect(() => {
    if (lineHint > offset.current && !busy.current) void pull()
  }, [lineHint, pull])

  const reload = useCallback(() => { offset.current = 0; setEntries([]); setLoading(true); void pull() }, [pull])
  return { entries, loading, error, reload }
}

/** One turn of the run chat: sends the conversation, the orchestrator answers (and may propose actions). */
export function useRunChat(ticket: string, seq: number) {
  const repo = useRepoId()
  return useMutation({ mutationFn: (v: { messages: RunChatMessage[]; skill?: ChatSkillRef }) =>
      api.runChat(repo, ticket, seq, { messages: v.messages, ...(v.skill ? { skill: v.skill } : {}) }),
  })
}

/** #714: what the step was given (null for a run without `context.json`). */
/** `status` is in the key so the query reloads when the step finishes (it was null while running). */
export function useStepContext(ticket: string, seq: number, id: string, enabled = true, status?: string) {
  const repo = useRepoId()
  return useQuery({
    queryKey: [...qk.stepContext(repo, ticket, seq, id), status ?? null],
    queryFn: () => api.getStepContext(repo, ticket, seq, id),
    enabled,
    staleTime: 60_000,
  })
}

/** #714: the run page's summary of context per step. */
export function useRunContext(ticket: string, seq: number, enabled = true) {
  const repo = useRepoId()
  return useQuery({
    queryKey: qk.runContext(repo, ticket, seq),
    queryFn: () => api.getRunContext(repo, ticket, seq),
    enabled,
    staleTime: 30_000,
  })
}

/** The stored scorecard of a finished run (#1207); `null` data = not scored. Off while the Challenger toggle is off. */
export function useScorecard(ticket: string, seq: number, enabled: boolean) {
  const repo = useRepoId()
  return useQuery({
    enabled,
    queryKey: qk.scorecard(repo, ticket, seq),
    queryFn: () => api.getScorecard(repo, ticket, seq),
    staleTime: 60_000,
    retry: false,
  })
}

/** The challenges raised about runs, for the "after a look" line. */
export function useRunChallenges(enabled: boolean) {
  const repo = useRepoId()
  return useQuery({ enabled, queryKey: qk.runChallenges(repo), queryFn: () => api.getRunChallenges(repo), staleTime: 30_000, retry: false })
}
