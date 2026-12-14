import type { NetState } from '@/lib/api/types'

export const NET_STATE: Record<NetState, { label: string; tone: string }> = {
  surveying: { label: 'Surveying', tone: 'bg-status-active/10 text-status-active-text' },
  ready: { label: 'Needs your approval', tone: 'bg-status-warn/10 text-status-warn-text' },
  approved: { label: 'Running', tone: 'bg-status-ok/10 text-status-ok-text' },
  failed: { label: 'Survey failed', tone: 'bg-status-fail/10 text-status-fail-text' },
  closed: { label: 'Closed', tone: 'bg-muted text-muted-foreground' },
}
