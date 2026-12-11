import type { DailyItem, DailySummary, DailyView } from '@/lib/api/types'

export const summaryRow = (id: number, over: Partial<DailySummary> = {}): DailySummary => ({
  id, started_at: '2026-12-10T09:30:00', ended_at: '2026-12-10T09:44:00', duration_s: 840, status: 'done', ended_by: 'scrum_master',
  started_by: 'u1', participants: 5, items: 2, since: null, until: null, window_capped: false, ...over,
})

export const item = (id: string, over: Partial<DailyItem> = {}): DailyItem => ({
  id, title: `Item ${id}`, body: 'Do the thing', why: 'It is blocked', status: 'proposed', ticket: null, board: null, url: null, ...over,
})

export const view = (id: number, over: Partial<DailyView> = {}): DailyView => ({
  ...summaryRow(id), summary: 'Five agents reported.\nOne blocker cleared.', error: null, cost_usd: 0.4, participant_list: [],
  entries: [
    { id: 1, at: '2026-12-10T09:30:00', kind: 'scrum_master', speaker: 'Scrum master', agent: null, ticket: null, in_progress: false, text: 'Good morning', data: {} },
    { id: 2, at: '2026-12-10T09:31:00', kind: 'agent_report', speaker: 'Coder', agent: 'coder', ticket: 651, in_progress: true, text: 'Orphan-stub detection done', data: {} },
  ],
  item_list: [item('a'), item('b')], users: [], recap: null, state: { status: 'done', speaking: null, waiting_for: [], present: 0 }, ...over,
})
