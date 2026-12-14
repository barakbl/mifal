import { describe, expect, it } from 'vitest'
import { endedLine, formatDuration, groupByMonth, statusBadge, windowLabel } from './format'

describe('daily format', () => {
  it('names the status of a daily', () => {
    expect(statusBadge({ status: 'done', ended_by: 'scrum_master' }).label).toBe('Done')
    expect(statusBadge({ status: 'done', ended_by: 'user' }).label).toBe('Ended early')
    expect(statusBadge({ status: 'summary_failed', ended_by: 'scrum_master' })).toEqual({ label: 'No summary', tone: 'bad' })
    expect(statusBadge({ status: 'interrupted', ended_by: 'interrupted' }).label).toBe('Interrupted')
    expect(statusBadge({ status: 'summarizing', ended_by: null }).label).toBe('Summarizing')
  })

  it('formats durations', () => {
    expect(formatDuration(null)).toBe('—')
    expect(formatDuration(20)).toBe('under a min')
    expect(formatDuration(14 * 60)).toBe('14 min')
    expect(formatDuration(65 * 60)).toBe('1 h 5 min')
    expect(formatDuration(120 * 60)).toBe('2 h')
  })

  it('says who ended the daily', () => {
    expect(endedLine({ ended_by: 'scrum_master', duration_s: 840 })).toBe('Daily ended by the scrum master · 14 min')
    expect(endedLine({ ended_by: null, duration_s: null })).toBe('Daily ended')
  })

  it('groups the rows by month, keeping their order', () => {
    const rows = [
      { started_at: '2026-12-10T09:30:00', n: 3 }, { started_at: '2026-12-01T09:30:00', n: 2 }, { started_at: '2026-11-28T09:30:00', n: 1 },
    ]
    const groups = groupByMonth(rows)
    expect(groups.map((g) => [g.month, g.rows.map((r) => r.n)])).toEqual([['December 2026', [3, 2]], ['November 2026', [1]]])
  })

  it('puts the date in the window label when the window began over a day ago', () => {
    const now = new Date('2026-12-11T12:00:00').getTime()
    expect(windowLabel('2026-12-11T09:12:00', false, now)).toMatch(/^Since \w{3} \d\d:\d\d$/)
    expect(windowLabel('2026-12-05T09:12:00', false, now)).toMatch(/^Since \w{3} 5 Dec · 09:12$/)
    expect(windowLabel('2026-12-05T09:12:00', true, now)).toBe('Last 7 days')
  })
})
