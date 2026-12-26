import { useCallback, useEffect, useRef, useState } from 'react'
import { useQueryClient } from '@tanstack/react-query'
import { toast } from 'sonner'
import { api, qk } from '@/lib/api/client'
import type { AttentionItem } from '@/lib/api/types'

/** Actions that run in place (the others are links). */
export const ONE_CLICK = ['mark_reviewed', 'retry_merge', 'retry_run', 'verify_repo'] as const

export function isOneClick(item: AttentionItem): boolean {
  return (ONE_CLICK as readonly string[]).includes(item.action)
}

export type RowState = { status: 'pending'; op?: ManagerOp } | { status: 'done'; message: string } | { status: 'error'; message: string }

/** What a `manager` row's buttons ask for: one of its options, or Dismiss. */
export type ManagerOp = { option: number } | { dismiss: true } | { stub: 'ticket' | 'repoint' | 'drop'; ticket?: number; note?: string }

const RESULT_MS = 4000

async function perform(item: AttentionItem, op?: ManagerOp): Promise<string> {
  if (item.kind === 'stub') {
    const id = Number((item.problem_key ?? '').replace('stub:', ''))
    if (!op || !('stub' in op) || !Number.isInteger(id)) throw new Error('This stub has nothing to decide.')
    const res = await api.resolveStub(item.repo, id, { action: op.stub, ticket: op.ticket, note: op.note })
    return res.message || 'Done'
  }
  if (item.kind === 'manager' || item.kind === 'brain_recurring') {
    if (!item.problem_key || !op || 'stub' in op) throw new Error('This suggestion has nothing to apply.')
    if ('dismiss' in op) {
      const res = await api.dismissManagerProblem(item.repo, item.problem_key)
      // the manager's suggestion goes, but the plain item for the same cause stays in the list: say so
      return res.message ? `${res.message} The item itself stays in the list.` : 'Dismissed the suggestion. The item itself stays in the list.'
    }
    const res = await api.applyManagerOption(item.repo, item.problem_key, op.option)
    return res.message || 'Done'
  }
  if (item.action === 'verify_repo') {
    await api.explore(item.repo, { mode: 'verify' }) // #1488: a part with no tests or checks: look at the repo again
    return 'Verifying the repo'
  }
  const n = item.issue_number
  if (n == null) throw new Error('This item has no ticket.')
  switch (item.action) {
    case 'mark_reviewed':
      await api.setReviewed(item.repo, n, true)
      return 'Marked as reviewed'
    case 'retry_merge': {
      if (!item.workflow) throw new Error('This item has no board to run the merge on.')
      const res = await api.runMerge(item.repo, item.workflow, n)
      const o = res.outcomes.find((x) => x.number === n)
      if (!o) throw new Error('It has no finished run with an open PR.')
      if (o.outcome === 'merging') return 'Merging again'
      if (o.outcome === 'merged') return 'Merged'
      throw new Error(o.detail || `The merge did not start (${o.outcome}).`)
    }
    case 'retry_run':
      await api.retryIssue(item.repo, n, { mode: 'resume' })
      return 'Run restarted from the failed step'
    default:
      throw new Error('This action is a link.')
  }
}

/**
 * Runs a row's one-click action and keeps its result per item id. A success leaves the row visible for a moment, then the
 * list is refetched; an error stays on the row.
 */
export function useAttentionAction() {
  const qc = useQueryClient()
  const [states, setStates] = useState<Record<string, RowState>>({})
  const inFlight = useRef(new Set<string>())
  const set = (id: string, s: RowState | null) =>
    setStates((cur) => {
      const next = { ...cur }
      if (s) next[id] = s
      else delete next[id]
      return next
    })

  /** How long a result stays on its row; the attention list is refetched after it, so the result line (and an open
   * Discuss chat) is not dropped the moment the server stops listing the item. */
  const timers = useRef(new Set<number>())
  const showResult = useCallback((id: string, message: string) => {
    set(id, { status: 'done', message })
    void qc.invalidateQueries({ queryKey: qk.repos })
    const t = window.setTimeout(() => {
      timers.current.delete(t)
      setStates((cur) => (cur[id]?.status === 'done' ? Object.fromEntries(Object.entries(cur).filter(([k]) => k !== id)) : cur))
      void qc.invalidateQueries({ queryKey: qk.attention })
    }, RESULT_MS)
    timers.current.add(t)
  }, [qc])
  // leaving the page must not leave the list stale: refetch what the pending timers would have
  useEffect(() => {
    const pending = timers.current
    return () => {
      if (pending.size === 0) return
      for (const t of pending) window.clearTimeout(t)
      pending.clear()
      void qc.invalidateQueries({ queryKey: qk.attention })
    }
  }, [qc])

  /** A result that did not come from `run` (an action applied from the Discuss chat): show it like an option click. */
  const markDone = useCallback((item: AttentionItem, message: string) => showResult(item.id, message), [showResult])

  /** Open Discuss chats, by problem key: a refetch that changes the row's id must not close them. */
  const [discussing, setDiscussing] = useState<Record<string, boolean>>({})
  const setDiscuss = useCallback((problemKey: string, open: boolean) => setDiscussing((cur) => ({ ...cur, [problemKey]: open })), [])

  const run = useCallback(
    async (item: AttentionItem, op?: ManagerOp) => {
      if (inFlight.current.has(item.id)) return // a double click must not send two requests
      inFlight.current.add(item.id)
      set(item.id, { status: 'pending', op })
      try {
        const message = await perform(item, op)
        showResult(item.id, message)
      } catch (e) {
        const message = e instanceof Error && e.message ? e.message : 'The server refused.'
        set(item.id, { status: 'error', message })
        toast.error(`#${item.issue_number ?? ''}: ${message}`.replace('#: ', ''))
      } finally {
        inFlight.current.delete(item.id)
      }
    },
    [showResult],
  )
  return { states, run, markDone, discussing, setDiscuss }
}
