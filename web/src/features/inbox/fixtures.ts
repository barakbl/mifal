import type { AttentionItem, AttentionList } from '@/lib/api/types'

export function makeItem(over: Partial<AttentionItem> = {}): AttentionItem {
  return {
    id: 'i1', kind: 'needs_review', repo: 'widgets', repo_name: 'Widgets', workflow: 'default', issue_number: 12, title: 'Paginate the table',
    run_seq: 1, since: '2026-12-01T09:00:00Z', summary: 'The PR is ready for your review.', action: 'mark_reviewed', link: '/r/widgets', ...over,
  }
}

export function makeAttention(items: AttentionItem[]): AttentionList {
  const by_kind: AttentionList['counts']['by_kind'] = {}
  const by_repo: Record<string, number> = {}
  for (const i of items) {
    by_kind[i.kind] = (by_kind[i.kind] ?? 0) + 1
    by_repo[i.repo] = (by_repo[i.repo] ?? 0) + 1
  }
  return { items, counts: { total: items.length, by_kind, by_repo } }
}

/** One item of every kind with its action, for the row tests. */
export function itemsOfEveryKind(): AttentionItem[] {
  return [
    makeItem({ id: 'q', since: '2026-12-01T07:00:00Z', kind: 'question', action: 'answer', title: 'Ask', link: '/r/widgets/runs/T-1/1', issue_number: 1 }),
    makeItem({ id: 'e', kind: 'environment', action: 'fix_environment', title: 'Env', link: '/r/widgets/runs/T-2/1', issue_number: 2 }),
    makeItem({ id: 'm', kind: 'merge_failed', action: 'retry_merge', title: 'Merge', link: '/r/widgets/w/default', issue_number: 3 }),
    makeItem({ id: 'f', kind: 'run_failed', action: 'retry_run', title: 'Failed', link: '/r/widgets/runs/T-4/1', issue_number: 4 }),
    makeItem({ id: 'r', kind: 'needs_review', action: 'mark_reviewed', title: 'Review', link: '/r/widgets/w/default', issue_number: 5 }),
    makeItem({ id: 'b', kind: 'brain', action: 'approve_brain', title: 'Brain', link: '/r/widgets/knowledge', issue_number: null, since: null }),
    makeItem({ id: 'p', kind: 'prod', action: 'fix_deploy', title: 'Prod', link: '/r/widgets/settings', issue_number: null }),
    makeItem({ id: 's', kind: 'setup', action: 'fix_setup', title: 'Setup', link: '/r/widgets/settings', issue_number: null, since: null }),
  ]
}
