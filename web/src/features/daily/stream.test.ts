import { describe, expect, it } from 'vitest'
import type { DailyView } from '@/lib/api/types'
import { cursorOf, dailyReducer, EMPTY_STATE, mergeEntries, type DailyLive } from './stream'
import { entry } from './testData'

describe('dailyReducer', () => {
  it('orders by id and drops duplicates (a replay after a reconnect changes nothing)', () => {
    let live: DailyLive = { entries: [entry(1), entry(2)], state: EMPTY_STATE }
    live = dailyReducer(live, { type: 'frame', frame: { type: 'entry', entry: entry(4) } })
    live = dailyReducer(live, { type: 'frame', frame: { type: 'entry', entry: entry(3) } })
    const again = dailyReducer(live, { type: 'frame', frame: { type: 'entry', entry: entry(3) } })
    expect(live.entries.map((e) => e.id)).toEqual([1, 2, 3, 4])
    expect(again.entries).toBe(live.entries)
  })

  it('a state frame replaces the state; a missing speaking is cleared', () => {
    let live: DailyLive = { entries: [], state: { ...EMPTY_STATE, present: 2, speaking: 'Coder' } }
    live = dailyReducer(live, { type: 'frame', frame: { type: 'state', status: 'running', waiting_for: ['Reviewer'] } })
    expect(live.state).toEqual({ status: 'running', speaking: null, waiting_for: ['Reviewer'], present: 2 })
  })

  it('load merges the fetched entries with what the stream already delivered', () => {
    const live = { entries: [entry(3)], state: EMPTY_STATE }
    const view = { entries: [entry(1), entry(2), entry(3)], state: { ...EMPTY_STATE, status: 'running' } } as DailyView
    const next = dailyReducer(live, { type: 'load', view })
    expect(next.entries.map((e) => e.id)).toEqual([1, 2, 3])
    expect(next.state.status).toBe('running')
  })

  it('the cursor is the highest id, 0 when empty', () => {
    expect(cursorOf([])).toBe(0)
    expect(cursorOf(mergeEntries([entry(5)], [entry(2)]))).toBe(5)
  })
})
