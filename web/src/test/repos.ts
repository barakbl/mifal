import type { RepoList, RepoSummary } from '@/lib/api/types'

export const TEST_REPO = 'test'

export function makeRepo(over: Partial<RepoSummary> = {}): RepoSummary {
  return {
    id: 'test',
    name: 'Test repo',
    path: '/home/dev/test',
    github: 'acme/widgets',
    position: 0,
    added_at: '2026-11-19T10:00:00Z',
    state: 'ok',
    state_detail: null,
    runtime: null,
    counts: { backlog: 0, ready: 0, running: 0, failed: 0, in_review: 0, review: 0, done: 0 },
    live: [],
    workflows: [],
    ...over,
  }
}

/** Two registered repos; `test` is the one the page tests render under (`/r/test`). */
export const REPOS: RepoList = {
  repos: [makeRepo(), makeRepo({ id: 'other', name: 'Other repo', path: '/home/dev/other', github: 'acme/other', position: 1 })],
  last_repo: 'test',
  running_total: 0,
  max_concurrent_total: 5,
}
