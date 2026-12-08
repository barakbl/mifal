import type { RecentTriage, TriageList, TriageTicket } from '@/lib/api/types'

export const NOW = Date.parse('2026-12-08T10:30:00Z')

export function makeTicket(over: Partial<TriageTicket> = {}): TriageTicket {
  return {
    repo: 'widgets', number: 11, title: 'Refund webhook retries forever', url: 'https://github.com/acme/widgets/issues/11', author: 'kestrel',
    labels: [], arrived_at: '2026-12-08T10:16:00Z',
    suggestion: { board: 'checkout', reason: 'Touches refund webhooks', confidence: 0.91, runner_ups: [] },
    ...over,
  }
}

export function makeRecent(over: Partial<RecentTriage> = {}): RecentTriage {
  return {
    repo: 'widgets', number: 21, title: 'Biometric prompt shows twice', board: 'mobile', priority: 'normal', labels: ['bug'],
    triaged_at: '2026-12-08T10:20:00Z', batch: null, undo_available: true, seconds_left: 420, undo_blocked: null, via: null, ...over,
  }
}

export function makeTriage(items: TriageTicket[] = [], recent: RecentTriage[] = [], count = items.length): TriageList {
  return { untriaged_count: count, items, recent }
}
