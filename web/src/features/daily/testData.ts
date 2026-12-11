import type { DailyEntry, DailyParticipant, DailyRecap, DailyView } from '@/lib/api/types'

export const entry = (id: number, over: Partial<DailyEntry> = {}): DailyEntry => ({
  id, at: '2026-12-11T09:00:00Z', kind: 'scrum_master', speaker: 'Scrum master', agent: null, ticket: null, in_progress: false, text: `m${id}`, data: {}, ...over,
})

export const participant = (key: string, node: string, ticket: number | null, over: Partial<DailyParticipant> = {}): DailyParticipant => ({
  key, agent_file: `agent-${node.toLowerCase()}.md`, agent_name: node, node_name: node, role: node.toLowerCase(), ticket, title: `Work of ${node}`,
  run_seq: 1, run_status: 'running', in_progress: true, ...over,
})

export const view = (over: Partial<DailyView> = {}): DailyView => ({
  id: 7, started_at: '2026-12-11T09:00:00Z', ended_at: null, duration_s: null, status: 'running', ended_by: null, started_by: 'Dana', participants: 2, items: 0, since: null, until: null, window_capped: false, recap: null,
  summary: '', error: null, cost_usd: 0, participant_list: [participant('a', 'Coder', 12), participant('b', 'Reviewer', 13)], entries: [], item_list: [], users: [],
  state: { status: 'running', speaking: null, waiting_for: [], present: 1 }, ...over,
})

export const recap = (over: Partial<DailyRecap> = {}): DailyRecap => ({
  since: '2026-12-09T09:12:00Z', until: '2026-12-11T09:00:00Z', capped: false,
  merged: [{ number: 21, title: 'Dark mode', url: 'https://gh/21', detail: 'merged', origin: null, at: '2026-12-10T10:00:00Z', run_seq: 2, pr: 1021, total_ms: 5_400_000, cost_usd: 1.5, longest_phase: 'Coding', longest_phase_ms: 3_000_000 }],
  failed: [{ ticket: 22, title: 'Login fix', url: null, run_seq: 1, status: 'failed', step: '04-coder', reason: 'step_failed: tests', at: '2026-12-10T11:00:00Z' }],
  closed: [{ number: 23, title: 'Old design', url: 'https://gh/23', detail: 'closed without a merge', origin: null, at: null, run_seq: null }],
  new: [{ number: 24, title: 'Fresh', url: 'https://gh/24', detail: 'new', origin: 'daily action item', at: null, run_seq: null }],
  items: [{ id: 'i1', title: 'Retry login', status: 'proposed', ticket: null, ticket_state: null, url: null }],
  counts: { merged: 1, failed: 1, closed: 1, new: 1, open_items: 1 }, ...over,
})
