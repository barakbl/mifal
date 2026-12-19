import { afterEach, describe, expect, it, vi } from 'vitest'
import { QueryClient, QueryObserver } from '@tanstack/react-query'
import { applyServerEvent, onTriageNew } from './events'
import { qk } from './client'
import { runKey, stepKey, useStepProgressStore } from './stepProgress'

describe('applyServerEvent', () => {
  afterEach(() => vi.useRealTimers())

  it('a progress event only updates the in-memory store: no query is invalidated', async () => {
    vi.useFakeTimers()
    const qc = new QueryClient()
    const spy = vi.spyOn(qc, 'invalidateQueries').mockResolvedValue()
    const progress = { state: 'running' as const, ahead: null, phase: 'server tests', total: 10, done: 4, failed: 1, current: null, failures: ['t::a'], updated_at: null, has_counts: true, running_since: null, last_move_at: null }
    applyServerEvent(qc, { type: 'progress', repo: 'a', ticket: '7', seq: 1, step: '02-run-tests', progress })
    await vi.advanceTimersByTimeAsync(500)
    expect(spy).not.toHaveBeenCalled()
    expect(useStepProgressStore.getState().byKey[stepKey('a', '7', 1, '02-run-tests')]).toEqual(progress)
    expect(useStepProgressStore.getState().byKey[runKey('a', '7', 1)]).toEqual(progress)
  })

  it('coalesces bursts into one invalidation per query key', async () => {
    vi.useFakeTimers()
    const qc = new QueryClient()
    const spy = vi.spyOn(qc, 'invalidateQueries').mockResolvedValue()
    for (let i = 0; i < 20; i++) applyServerEvent(qc, { type: 'board', repo: 'a', workflow: null })
    applyServerEvent(qc, { type: 'runtime', repo: 'a' })
    expect(spy).not.toHaveBeenCalled()
    await vi.advanceTimersByTimeAsync(200)
    const keys = spy.mock.calls.map((c) => JSON.stringify(c[0]?.queryKey))
    expect(keys.filter((k) => k === JSON.stringify(['repo', 'a', 'workflow']))).toHaveLength(1)
    expect(keys).toContain(JSON.stringify(qk.runtime('a')))
  })

  it('an attention event refreshes the attention list', async () => {
    vi.useFakeTimers()
    const qc = new QueryClient()
    const spy = vi.spyOn(qc, 'invalidateQueries').mockResolvedValue()
    applyServerEvent(qc, { type: 'attention' })
    await vi.advanceTimersByTimeAsync(200)
    expect(spy.mock.calls.map((c) => c[0]?.queryKey)).toEqual([qk.attention])
  })

  it('a triage event refreshes every triage list (any filter), and triage_new also tells the listeners', async () => {
    vi.useFakeTimers()
    const qc = new QueryClient()
    const spy = vi.spyOn(qc, 'invalidateQueries').mockResolvedValue()
    const heard = vi.fn()
    const off = onTriageNew(heard)
    applyServerEvent(qc, { type: 'triage', repo: 'a' })
    applyServerEvent(qc, { type: 'triage_new', repo: 'a', number: 5, title: 'Hello' })
    await vi.advanceTimersByTimeAsync(200)
    expect(spy.mock.calls.map((c) => c[0]?.queryKey)).toEqual([['triage'], qk.triage('a')])
    expect(heard).toHaveBeenCalledTimes(1)
    expect(heard).toHaveBeenCalledWith({ type: 'triage_new', repo: 'a', number: 5, title: 'Hello' })
    off()
    applyServerEvent(qc, { type: 'triage_new', repo: 'a', number: 6, title: 'Again' })
    await vi.advanceTimersByTimeAsync(200)
    expect(heard).toHaveBeenCalledTimes(1)
  })

  it('a light runtime event only refreshes the runtime query', async () => {
    vi.useFakeTimers()
    const qc = new QueryClient()
    const spy = vi.spyOn(qc, 'invalidateQueries').mockResolvedValue()
    applyServerEvent(qc, { type: 'runtime', repo: 'a', light: true })
    await vi.advanceTimersByTimeAsync(200)
    expect(spy.mock.calls.map((c) => c[0]?.queryKey)).toEqual([qk.runtime('a')])
  })

  it('a runtime event that is not light still refreshes the runtime and boards, not the repo list', async () => {
    vi.useFakeTimers()
    const qc = new QueryClient()
    const spy = vi.spyOn(qc, 'invalidateQueries').mockResolvedValue()
    applyServerEvent(qc, { type: 'runtime', repo: 'a' })
    await vi.advanceTimersByTimeAsync(200)
    const keys = spy.mock.calls.map((c) => JSON.stringify(c[0]?.queryKey))
    expect(keys).toContain(JSON.stringify(qk.runtime('a')))
    expect(keys).not.toContain(JSON.stringify(qk.repos))
  })

  it('board, run and runtime events leave the repo list alone; a repos event refreshes it', async () => {
    vi.useFakeTimers()
    const qc = new QueryClient()
    const spy = vi.spyOn(qc, 'invalidateQueries').mockResolvedValue()
    applyServerEvent(qc, { type: 'board', repo: 'a', workflow: null })
    applyServerEvent(qc, { type: 'run', repo: 'a', ticket: '7', seq: 1 })
    applyServerEvent(qc, { type: 'runtime', repo: 'a' })
    await vi.advanceTimersByTimeAsync(200)
    expect(spy.mock.calls.map((c) => JSON.stringify(c[0]?.queryKey))).not.toContain(JSON.stringify(qk.repos))
    spy.mockClear()
    applyServerEvent(qc, { type: 'repos' })
    await vi.advanceTimersByTimeAsync(200)
    expect(spy.mock.calls.map((c) => JSON.stringify(c[0]?.queryKey))).toContain(JSON.stringify(qk.repos))
  })

  it('a run event refreshes the record and its activity, not every step file', async () => {
    vi.useFakeTimers()
    const qc = new QueryClient()
    const spy = vi.spyOn(qc, 'invalidateQueries').mockResolvedValue()
    applyServerEvent(qc, { type: 'run', repo: 'a', ticket: '7', seq: 1 })
    await vi.advanceTimersByTimeAsync(200)
    const calls = spy.mock.calls.map((c) => c[0])
    expect(calls).toContainEqual({ queryKey: qk.run('a', '7', 1), exact: true })
    expect(calls).toContainEqual({ queryKey: qk.runEvents('a', '7', 1), exact: true })
    expect(calls.some((c) => c?.queryKey?.[5] === 'step')).toBe(false)
  })

  it('a run event also refreshes the dashboard, coalesced', async () => {
    vi.useFakeTimers()
    const qc = new QueryClient()
    const spy = vi.spyOn(qc, 'invalidateQueries').mockResolvedValue()
    for (let i = 0; i < 5; i++) applyServerEvent(qc, { type: 'run', repo: 'a', ticket: '7', seq: i })
    applyServerEvent(qc, { type: 'run', repo: 'b', ticket: '9', seq: 1 })
    await vi.advanceTimersByTimeAsync(200)
    const keys = spy.mock.calls.map((c) => JSON.stringify(c[0]?.queryKey))
    expect(keys.filter((k) => k === JSON.stringify(['dashboard']))).toHaveLength(1)
  })

  it('invalidates only the event\'s repo', async () => {
    vi.useFakeTimers()
    const qc = new QueryClient()
    const spy = vi.spyOn(qc, 'invalidateQueries').mockResolvedValue()
    applyServerEvent(qc, { type: 'board', repo: 'b', workflow: null })
    await vi.advanceTimersByTimeAsync(200)
    const keys = spy.mock.calls.map((c) => JSON.stringify(c[0]?.queryKey))
    expect(keys).toContain(JSON.stringify(['repo', 'b', 'workflow']))
    expect(keys.some((k) => k.includes('"a"'))).toBe(false)
  })

  it('a board event for every workflow refreshes the boards, not the open editor\'s detail or versions', async () => {
    vi.useFakeTimers()
    const qc = new QueryClient()
    const keys = [qk.workflowBoard('a', 'w1'), qk.workflowBoard('a', 'w2'), qk.workflow('a', 'w1'), qk.workflowVersion('a', 'w1', 3)]
    for (const k of keys) qc.setQueryData(k, 1)
    applyServerEvent(qc, { type: 'board', repo: 'a', workflow: null })
    await vi.advanceTimersByTimeAsync(200)
    const stale = keys.map((k) => qc.getQueryState(k)?.isInvalidated)
    expect(stale).toEqual([true, true, false, false])
  })

  it('a board event skips the detail of a finished run with no PR, merge stage or stack', async () => {
    vi.useFakeTimers()
    const qc = new QueryClient()
    const detail = (record: object, extra: object = {}) => ({ record, merge_stages: [], ...extra })
    qc.setQueryData(qk.run('a', '1', 1), detail({ status: 'succeeded', pr: null }))
    qc.setQueryData(qk.run('a', '2', 1), detail({ status: 'running', pr: null }))
    qc.setQueryData(qk.run('a', '3', 1), detail({ status: 'succeeded', pr: { number: 9 } }))
    qc.setQueryData(qk.run('a', '4', 1), detail({ status: 'failed', pr: null }, { merge_stages: [{}] }))
    qc.setQueryData(qk.run('a', '5', 1), detail({ status: 'cancelled', pr: null }, { stack: { on: null, above: [] } }))
    applyServerEvent(qc, { type: 'board', repo: 'a', workflow: null })
    await vi.advanceTimersByTimeAsync(200)
    const stale = ['1', '2', '3', '4', '5'].map((t) => qc.getQueryState(qk.run('a', t, 1))?.isInvalidated)
    expect(stale).toEqual([false, true, true, true, true])
  })

  it('a board event for one workflow refreshes that board only', async () => {
    vi.useFakeTimers()
    const qc = new QueryClient()
    for (const k of [qk.workflowBoard('a', 'w1'), qk.workflowBoard('a', 'w2')]) qc.setQueryData(k, 1)
    applyServerEvent(qc, { type: 'board', repo: 'a', workflow: 'w2' })
    await vi.advanceTimersByTimeAsync(200)
    expect(qc.getQueryState(qk.workflowBoard('a', 'w1'))?.isInvalidated).toBe(false)
    expect(qc.getQueryState(qk.workflowBoard('a', 'w2'))?.isInvalidated).toBe(true)
  })

  it('never cancels a refetch in flight, and refetches again once it is done', async () => {
    vi.useFakeTimers()
    const qc = new QueryClient()
    let calls = 0
    let aborted = 0
    const resolvers: Array<(v: number) => void> = []
    const obs = new QueryObserver(qc, {
      queryKey: qk.repos,
      queryFn: ({ signal }) => {
        calls += 1
        signal.addEventListener('abort', () => { aborted += 1 })
        return new Promise<number>((r) => resolvers.push(r))
      },
    })
    const unsub = obs.subscribe(() => {})
    await vi.advanceTimersByTimeAsync(0)
    resolvers[0](0) // the page has data
    await vi.advanceTimersByTimeAsync(0)
    applyServerEvent(qc, { type: 'repos' })
    await vi.advanceTimersByTimeAsync(130)
    expect(calls).toBe(2) // a (slow) refetch is in flight
    for (let i = 0; i < 10; i++) { // a busy server: events keep arriving while it is still running
      applyServerEvent(qc, { type: 'repos' })
      await vi.advanceTimersByTimeAsync(130)
    }
    expect(aborted).toBe(0)
    expect(calls).toBe(2)
    resolvers[1](1)
    await vi.advanceTimersByTimeAsync(300)
    expect(qc.getQueryData(qk.repos)).toBe(1)
    expect(calls).toBe(3) // the change it may have missed is fetched right after
    unsub()
  })

  it('a repos event refreshes the repo list only', async () => {
    vi.useFakeTimers()
    const qc = new QueryClient()
    const spy = vi.spyOn(qc, 'invalidateQueries').mockResolvedValue()
    applyServerEvent(qc, { type: 'repos' })
    await vi.advanceTimersByTimeAsync(200)
    expect(spy.mock.calls.map((c) => c[0]?.queryKey)).toEqual([qk.repos])
  })

  it('knowledge refreshes the inbox and the nav badge; profile refreshes the profile and the env suggestions', async () => {
    vi.useFakeTimers()
    const qc = new QueryClient()
    const spy = vi.spyOn(qc, 'invalidateQueries').mockResolvedValue()
    applyServerEvent(qc, { type: 'knowledge', repo: 'a' })
    await vi.advanceTimersByTimeAsync(200)
    expect(spy.mock.calls.map((c) => c[0]?.queryKey)).toEqual([qk.knowledge('a'), qk.repos])
    spy.mockClear()
    applyServerEvent(qc, { type: 'brain', repo: 'a' })
    await vi.advanceTimersByTimeAsync(200)
    expect(spy.mock.calls.map((c) => c[0]?.queryKey)).toEqual([qk.brain('a'), qk.repos])
    spy.mockClear()
    applyServerEvent(qc, { type: 'profile', repo: 'a' })
    await vi.advanceTimersByTimeAsync(200)
    expect(spy.mock.calls.map((c) => c[0]?.queryKey)).toEqual([qk.profile('a'), qk.envCandidates('a'), ['repo', 'a', 'workflow']])
  })

  it('an update event refreshes the self-update state only', async () => {
    vi.useFakeTimers()
    const qc = new QueryClient()
    const spy = vi.spyOn(qc, 'invalidateQueries').mockResolvedValue()
    applyServerEvent(qc, { type: 'update' })
    await vi.advanceTimersByTimeAsync(200)
    expect(spy.mock.calls.map((c) => c[0]?.queryKey)).toEqual([qk.update])
  })
})
