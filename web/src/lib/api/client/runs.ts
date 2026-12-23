import type {
  ContextReport,
  DecisionHold,
  PhoneShots,
  RepoContextStats,
  RunChatRequest,
  RunChatResponse,
  RunContext,
  RunDetail,
  RunEvent,
  RunSummary,
  RuntimeStatus,
  SandboxDecisionAction,
  ScorecardOut,
  StepDetail,
  TracePage,
} from '../types'
import { HttpError, enc, r, req } from './http'

export const runsApi = {
  runChat: (repo: string, ticket: string, seq: number, body: RunChatRequest) =>
    req<RunChatResponse>('POST', r(repo, `/runs/${ticket}/${seq}/chat`), body),
  getDecisionsHold: (repo: string, ticket: string, seq: number) =>
    req<DecisionHold>('GET', r(repo, `/runs/${enc(ticket)}/${seq}/decisions-hold`)),
  approveDecisions: (repo: string, ticket: string, seq: number) =>
    req<DecisionHold>('POST', r(repo, `/runs/${enc(ticket)}/${seq}/approve-decisions`)),
  changeDecision: (repo: string, ticket: string, seq: number, id: string, body: { choice: string; note?: string }) =>
    req<RunSummary>('POST', r(repo, `/runs/${enc(ticket)}/${seq}/decisions/${enc(id)}/change`), body),
  /** Roll back now / Toggle off / Retry verify of a verify run: the server refuses without `confirm` */
  verifyAction: (repo: string, ticket: string, seq: number, action: 'rollback' | 'toggle-off' | 'retry-verify') =>
    req<RunSummary>('POST', r(repo, `/runs/${ticket}/${seq}/${action}`), { confirm: true }),
  /** answer the sandbox hold of a verify run; deploying without a passed sandbox needs confirm "yes" */
  sandboxDecision: (repo: string, ticket: string, seq: number, action: SandboxDecisionAction, confirm = '') =>
    req<RunSummary>('POST', r(repo, `/runs/${ticket}/${seq}/sandbox-decision`), { action, confirm }),
  retryRetro: (repo: string, ticket: string, seq: number) =>
    req<RunSummary>('POST', r(repo, `/runs/${enc(ticket)}/${seq}/retro/retry`)),
  cancelVerify: (repo: string, ticket: string, seq: number) =>
    req<RunSummary>('POST', r(repo, `/runs/${ticket}/${seq}/cancel`)),
  listRuns: (repo: string, ticket?: string) =>
    req<RunSummary[]>('GET', r(repo, ticket ? `/runs?ticket=${enc(ticket)}` : '/runs')),
  /** The stored scorecard of a finished run (#1207); `null` = not scored (404: a run from before the Challenger, or the toggle is off). */
  getScorecard: async (repo: string, ticket: string, seq: number): Promise<ScorecardOut | null> => {
    try {
      return await req<ScorecardOut>('GET', r(repo, `/scorecards/${enc(ticket)}/${seq}`))
    } catch (e) {
      if (e instanceof HttpError && e.status === 404) return null
      throw e
    }
  },
  /** #1312 D23: "Make scorecard · free": the server builds the card of a finished run now (code only, no model). */
  makeScorecard: (repo: string, ticket: string, seq: number) => req<ScorecardOut>('POST', r(repo, `/scorecards/${enc(ticket)}/${seq}`)),
  getRun: (repo: string, ticket: string, seq: number) => req<RunDetail>('GET', r(repo, `/runs/${enc(ticket)}/${seq}`)),
  getRunEvents: (repo: string, ticket: string, seq: number) =>
    req<RunEvent[]>('GET', r(repo, `/runs/${enc(ticket)}/${seq}/events`)),
  getStep: (repo: string, ticket: string, seq: number, step: string) =>
    req<StepDetail>('GET', r(repo, `/runs/${enc(ticket)}/${seq}/steps/${enc(step)}`)),
  /** #714: what the step was given; null for a run without `context.json` */
  getStepContext: (repo: string, ticket: string, seq: number, step: string) =>
    req<ContextReport | null>('GET', r(repo, `/runs/${enc(ticket)}/${seq}/steps/${enc(step)}/context`)),
  getRunContext: (repo: string, ticket: string, seq: number) =>
    req<RunContext>('GET', r(repo, `/runs/${enc(ticket)}/${seq}/context`)),
  getRepoContext: (repo: string) => req<RepoContextStats>('GET', r(repo, '/context')),
  /** phase 5: `agent` = a research sub-agent's trace (1-based) */
  getTrace: (repo: string, ticket: string, seq: number, step: string, offset = 0, limit = 500, agent?: number | null) =>
    req<TracePage>('GET', r(repo, `/runs/${enc(ticket)}/${seq}/steps/${enc(step)}/trace?offset=${offset}&limit=${limit}${agent ? `&agent=${agent}` : ''}`)),
  /** the Coder's round `k` (`2-1` = round 1 of the second rebase) on the conflicts of merge stage `n` of this run's PR */
  getMergeResolveTrace: (repo: string, ticket: string, seq: number, n: number, k: number | string, offset = 0, limit = 500) =>
    req<TracePage>('GET', r(repo, `/runs/${enc(ticket)}/${seq}/merge/${n}/resolve/${k}/trace?offset=${offset}&limit=${limit}`)),
  /** the Coder's round `k` fixing the tests after the rebase of merge stage `n` */
  getMergeFixTrace: (repo: string, ticket: string, seq: number, n: number, k: number | string, offset = 0, limit = 500) =>
    req<TracePage>('GET', r(repo, `/runs/${enc(ticket)}/${seq}/merge/${n}/fix/${k}/trace?offset=${offset}&limit=${limit}`)),
  /** raw text: diff.patch, stdout.log, stderr.log, prompt.md, output.md, blobs/<n>.txt; `agent` = a research sub-agent */
  getStepFile: async (repo: string, ticket: string, seq: number, step: string, name: string, agent?: number | null): Promise<string> => {
    const q = agent ? `?agent=${agent}` : ''
    const res = await fetch(r(repo, `/runs/${enc(ticket)}/${seq}/steps/${enc(step)}/files/${name.split('/').map(enc).join('/')}${q}`))
    if (!res.ok) throw new HttpError(res.status, res.statusText)
    return res.text()
  },
  /** the run's before/after phone shots (#750) */
  getPhoneShots: (repo: string, ticket: string, seq: number) => req<PhoneShots>('GET', r(repo, `/runs/${enc(ticket)}/${seq}/phone-audit`)),
  /** URL of one shot: `path` is `before/board/r-repo-360-light.png` as the list gives it */
  phoneShotUrl: (repo: string, ticket: string, seq: number, path: string) =>
    r(repo, `/runs/${enc(ticket)}/${seq}/phone-audit/${path.split('/').map(enc).join('/')}`),
  /** URL of a (binary) step file such as a smoke artifact */
  stepFileUrl: (repo: string, ticket: string, seq: number, step: string, name: string) =>
    r(repo, `/runs/${enc(ticket)}/${seq}/steps/${enc(step)}/files/${name.split('/').map(enc).join('/')}`),
  getRuntime: (repo: string) => req<RuntimeStatus>('GET', r(repo, '/runtime')),
  pauseRuntime: (repo: string) => req<RuntimeStatus>('POST', r(repo, '/runtime/pause')),
  resumeRuntime: (repo: string) => req<RuntimeStatus>('POST', r(repo, '/runtime/resume')),
  /** the Markdown research document of a finished deep-research run (404 when there is none) */
  getResearch: async (repo: string, ticket: string, seq: number): Promise<string> => {
    const res = await fetch(r(repo, `/runs/${enc(ticket)}/${seq}/research`))
    if (!res.ok) throw new HttpError(res.status, res.statusText)
    return res.text()
  },
  /** raw setup.log of a run */
  getSetupLog: async (repo: string, ticket: string, seq: number): Promise<string> => {
    const res = await fetch(r(repo, `/runs/${enc(ticket)}/${seq}/setup.log`))
    if (!res.ok) throw new HttpError(res.status, res.statusText)
    return res.text()
  },
}

/** Query keys; every repo-scoped key starts with `['repo', repo]` (see `./index.ts`). */
export const runsKeys = {
  decisionsHold: (repo: string, ticket: string, seq: number) => ['repo', repo, 'run', ticket, seq, 'decisions-hold'] as const,
  runtime: (repo: string) => ['repo', repo, 'runtime'] as const,
  /** prefix of every runs list of a repo */
  runsAll: (repo: string) => ['repo', repo, 'runs'] as const,
  runs: (repo: string, ticket?: string) => ['repo', repo, 'runs', ticket ?? '*'] as const,
  run: (repo: string, ticket: string, seq: number) => ['repo', repo, 'run', ticket, seq] as const,
  scorecard: (repo: string, ticket: string, seq: number) => ['repo', repo, 'scorecard', ticket, seq] as const,
  runEvents: (repo: string, ticket: string, seq: number) => ['repo', repo, 'run', ticket, seq, 'events'] as const,
  step: (repo: string, ticket: string, seq: number, step: string) =>
    ['repo', repo, 'run', ticket, seq, 'step', step] as const,
  stepContext: (repo: string, ticket: string, seq: number, step: string) =>
    ['repo', repo, 'run', ticket, seq, 'step', step, 'context'] as const,
  runContext: (repo: string, ticket: string, seq: number) => ['repo', repo, 'run', ticket, seq, 'context'] as const,
  repoContext: (repo: string) => ['repo', repo, 'context'] as const,
  phoneShots: (repo: string, ticket: string, seq: number) => ['repo', repo, 'run', ticket, seq, 'phone-audit'] as const,
  stepFile: (repo: string, ticket: string, seq: number, step: string, name: string, agent?: number | null) =>
    ['repo', repo, 'run', ticket, seq, 'step', step, 'file', name, agent ?? 0] as const,
  research: (repo: string, ticket: string, seq: number) => ['repo', repo, 'run', ticket, seq, 'research'] as const,
  setupLog: (repo: string, ticket: string, seq: number) => ['repo', repo, 'run', ticket, seq, 'setup-log'] as const,
}
