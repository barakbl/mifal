import type { DailyEntry, DailyParticipant, DailyView } from '@/lib/api/types'

export const entry = (id: number, over: Partial<DailyEntry> = {}): DailyEntry => ({
  id, at: '2026-12-11T09:00:00Z', kind: 'scrum_master', speaker: 'Scrum master', agent: null, ticket: null, in_progress: false, text: `m${id}`, data: {}, ...over,
})

export const participant = (key: string, node: string, ticket: number | null, over: Partial<DailyParticipant> = {}): DailyParticipant => ({
  key, agent_file: `agent-${node.toLowerCase()}.md`, agent_name: node, node_name: node, role: node.toLowerCase(), ticket, title: `Work of ${node}`,
  run_seq: 1, run_status: 'running', in_progress: true, ...over,
})

export const view = (over: Partial<DailyView> = {}): DailyView => ({
  id: 7, started_at: '2026-12-11T09:00:00Z', ended_at: null, duration_s: null, status: 'running', ended_by: null, started_by: 'Dana', participants: 2, items: 0,
  summary: '', error: null, cost_usd: 0, participant_list: [participant('a', 'Coder', 12), participant('b', 'Reviewer', 13)], entries: [], item_list: [], users: [],
  state: { status: 'running', speaking: null, waiting_for: [], present: 1 }, ...over,
})
