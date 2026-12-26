import type {
  AttentionList,
  BrainStats,
  BrainStatsParams,
  DashboardParams,
  DashboardResponse,
  FlakyTest,
  LogsParams,
  LogsView,
  QuestionNumbers,
  TestTime,
  TimeReport,
} from '../types'
import { r, req } from './http'

export const dashboardApi = {
  getAttention: (repo?: string) => req<AttentionList>('GET', `/api/attention${repo ? `?repo=${encodeURIComponent(repo)}` : ''}`),
  /** Every repo's runs in one payload (docs/dashboard.md); `repo` and `workflow` repeat. */
  getDashboard: (p: DashboardParams = {}) => {
    const qs = new URLSearchParams()
    for (const [k, v] of Object.entries(p)) {
      if (v === undefined || v === '') continue
      for (const x of Array.isArray(v) ? v : [v]) qs.append(k, String(x))
    }
    const s = qs.toString()
    return req<DashboardResponse>('GET', `/api/dashboard${s ? `?${s}` : ''}`)
  },
  /** What entered and left the brain, what was refused, whether the judge is right (#1357); `list` returns the rows of one number. */
  getDashboardBrain: (p: BrainStatsParams = {}) => {
    const qs = new URLSearchParams()
    for (const [k, v] of Object.entries(p)) {
      if (v === undefined || v === '') continue
      for (const x of Array.isArray(v) ? v : [v]) qs.append(k, String(x))
    }
    const s = qs.toString()
    return req<BrainStats>('GET', `/api/dashboard/brain${s ? `?${s}` : ''}`)
  },
  /** #1473: "Are the recommendations good?" and "Are the questions clear?" */
  getDashboardQuestions: (p: { from?: string; to?: string; repo?: string[]; tz?: string } = {}) => {
    const qs = new URLSearchParams()
    for (const [k, v] of Object.entries(p)) {
      if (v === undefined || v === '') continue
      for (const x of Array.isArray(v) ? v : [v]) qs.append(k, String(x))
    }
    const s = qs.toString()
    return req<QuestionNumbers>('GET', `/api/dashboard/questions${s ? `?${s}` : ''}`)
  },
  /** Where the time of the last merged tickets went (docs/dashboard.md); `repo` repeats. */
  getTimeReport: (p: { repo?: string[]; last?: number } = {}) => {
    const qs = new URLSearchParams()
    for (const x of p.repo ?? []) qs.append('repo', x)
    if (p.last) qs.set('last', String(p.last))
    const s = qs.toString()
    return req<TimeReport>('GET', `/api/time-report${s ? `?${s}` : ''}`)
  },
  listFlakyTests: (repo: string) => req<FlakyTest[]>('GET', r(repo, '/flaky-tests')),
  getTestTime: (repo: string) => req<TestTime>('GET', r(repo, '/test-time')),
  getLogs: (repo: string, p: LogsParams = {}) => {
    const qs = new URLSearchParams()
    if (p.level) qs.set('level', p.level)
    if (p.q) qs.set('q', p.q)
    if (p.limit) qs.set('limit', String(p.limit))
    if (p.id) qs.set('id', p.id)
    const s = qs.toString()
    return req<LogsView>('GET', r(repo, `/logs${s ? `?${s}` : ''}`))
  },
}

/** Query keys; every repo-scoped key starts with `['repo', repo]` (see `./index.ts`). */
export const dashboardKeys = {
  attention: ['attention'] as const,
  dashboard: (p: DashboardParams = {}) => ['dashboard', p] as const,
  dashboardBrain: (p: object = {}) => ['dashboard', 'brain', p] as const,
  dashboardQuestions: (p: object = {}) => ['dashboard', 'questions', p] as const,
  timeReport: (repo: string | null, last: number) => ['time-report', repo, last] as const,
  flakyTests: (repo: string) => ['repo', repo, 'flaky-tests'] as const,
  testTime: (repo: string) => ['repo', repo, 'test-time'] as const,
  logs: (repo: string, p: object = {}) => ['repo', repo, 'logs', p] as const,
}
