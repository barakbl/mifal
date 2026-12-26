import type {
  StackRebasePreview,
  StackRebaseResult,
  AnswerReviewRequest,
  PickRound,
  Autonomy,
  Board,
  ClaimIssueRequest,
  CloseReviewRequest,
  StepTimeAnswer,
  CoderModelPreset,
  CreateIssueRequest,
  CreateIssuesRequest,
  CreatedIssue,
  CreatedIssues,
  DraftChatRequest,
  DraftChatResponse,
  Effort,
  GrillFinishRequest,
  GrillFinishResponse,
  GrillQuestionsRequest,
  GrillQuestionsResponse,
  GrillResearchRequest,
  GrillResearchResponse,
  IssueAutonomy,
  IssueDetail,
  IssueModel,
  IssueModelBody,
  ModelEstimate,
  ModelFamily,
  MoveIssueRequest,
  OneMoreRound,
  PublishCreated,
  RetryRequest,
  RunSummary,
  ShotsInfo,
  SuggestBoardRequest,
  SuggestBoardResponse,
  UpdateIssueRequest,
  WebAnswerRequest,
} from '../types'
import { withAuthorConfirm } from './author'
import { HttpError, enc, r, req } from './http'

export const ticketsApi = {
  /** 409 workflow_inactive */
  getWorkflowBoard: (repo: string, id: string) => req<Board>('GET', r(repo, `/workflows/${enc(id)}/board`)),
  claimIssue: (repo: string, n: number, body: ClaimIssueRequest) => req<void>('POST', r(repo, `/issues/${n}/claim`), body),

  getIssue: (repo: string, n: number) => req<IssueDetail>('GET', r(repo, `/issues/${n}`)),
  createIssue: (repo: string, body: CreateIssueRequest) => req<CreatedIssue>('POST', r(repo, '/issues'), body),
  suggestBoard: (repo: string, body: SuggestBoardRequest) => req<SuggestBoardResponse>('POST', r(repo, '/issues/suggest-board'), body),
  createIssues: (repo: string, body: CreateIssuesRequest) => req<CreatedIssues>('POST', r(repo, '/issues/batch'), body),
  updateIssue: (repo: string, n: number, body: UpdateIssueRequest) =>
    req<CreatedIssue>('PATCH', r(repo, `/issues/${n}`), body),
  draftChat: (repo: string, body: DraftChatRequest) => req<DraftChatResponse>('POST', r(repo, '/issues/draft/chat'), body),
  grillQuestions: (repo: string, body: GrillQuestionsRequest) => req<GrillQuestionsResponse>('POST', r(repo, '/grill/questions'), body),
  grillResearch: (repo: string, body: GrillResearchRequest) => req<GrillResearchResponse>('POST', r(repo, '/grill/research'), body),
  grillFinish: (repo: string, body: GrillFinishRequest) => req<GrillFinishResponse>('POST', r(repo, '/grill/finish'), body),
  moveIssue: (repo: string, n: number, body: MoveIssueRequest) => {
    const send = (b: MoveIssueRequest) => req<Board>('POST', r(repo, `/issues/${n}/move`), b)
    return body.to === 'ready' ? withAuthorConfirm(body, send) : send(body) // another author's ticket asks once
  },
  /** a ticket's own level (null = the board default) and the level that applies */
  getIssueAutonomy: (repo: string, n: number) => req<IssueAutonomy>('GET', r(repo, `/issues/${n}/autonomy`)),
  setIssueAutonomy: (repo: string, n: number, level: Autonomy | null) =>
    req<IssueAutonomy>('PUT', r(repo, `/issues/${n}/autonomy`), { level }),
  /** #832: a ticket's Coder model and effort override, what Default resolves to, and the price estimate of a change */
  getIssueModel: (repo: string, n: number) => req<IssueModel>('GET', r(repo, `/issues/${n}/model`)),
  setIssueModel: (repo: string, n: number, body: IssueModelBody) => req<IssueModel>('PUT', r(repo, `/issues/${n}/model`), body),
  getModelEstimate: (repo: string, n: number, model: ModelFamily | null, effort: Effort | null) => {
    const q = new URLSearchParams()
    if (model) q.set('model', model)
    if (effort) q.set('effort', effort)
    return req<ModelEstimate>('GET', r(repo, `/issues/${n}/model/estimate${q.size ? `?${q}` : ''}`))
  },
  setReviewed: (repo: string, n: number, reviewed: boolean) =>
    req<Board>('POST', r(repo, `/issues/${n}/reviewed`), { reviewed }),
  markReady: (repo: string, n: number) => req<Board>('POST', r(repo, `/issues/${n}/mark-ready`)),
  stackRetryBlocker: (repo: string, n: number) => req<RunSummary>('POST', r(repo, `/issues/${n}/stack/retry-blocker`)),
  /** lift the umbrella inspector's pause on a run (#829) */
  holdResume: (repo: string, n: number) => req<RunSummary>('POST', r(repo, `/issues/${n}/hold/resume`)),
  stackUnstack: (repo: string, n: number) => req<RunSummary>('POST', r(repo, `/issues/${n}/stack/unstack`)),
  stackRebasePreview: (repo: string, n: number) => req<StackRebasePreview>('GET', r(repo, `/issues/${n}/stack/rebase`)),
  stackRebase: (repo: string, n: number) => req<StackRebaseResult>('POST', r(repo, `/issues/${n}/stack/rebase`)),
  stackCancel: (repo: string, n: number) => req<RunSummary[]>('POST', r(repo, `/issues/${n}/stack/cancel-stack`)),
  cancelIssue: (repo: string, n: number) => req<RunSummary>('POST', r(repo, `/issues/${n}/cancel`)),
  /** close a failed task: the optional reason goes to the log history, the task is deleted */
  closeFailed: (repo: string, n: number, reason: string) =>
    req<void>('POST', r(repo, `/issues/${n}/close-failed`), { reason }),
  /** "Send back to Coder": a feedback run on the same branch and PR, carrying the owner's note (409 with a reason) */
  sendBack: (repo: string, n: number, note: string) => req<RunSummary>('POST', r(repo, `/issues/${n}/send-back`), { note }),
  /** whether a failed `retries_exhausted` run can go one more round (an open PR), and the findings left as the note */
  oneMoreRound: (repo: string, n: number) => req<OneMoreRound>('GET', r(repo, `/issues/${n}/one-more-round`)),
  rerunReviews: (repo: string, n: number) => req<RunSummary>('POST', r(repo, `/issues/${n}/rerun-reviews`)),
  retryIssue: (repo: string, n: number, body: RetryRequest) => {
    const send = (b: RetryRequest) => req<RunSummary>('POST', r(repo, `/issues/${n}/retry`), b)
    return body.mode === 'scratch' ? withAuthorConfirm(body, send) : send(body) // another author's ticket asks once
  },
  /** phase 5: answer the User review the issue's run waits at (409 not_waiting) */
  answerReview: (repo: string, n: number, body: AnswerReviewRequest) =>
    req<RunSummary>('POST', r(repo, `/issues/${n}/review/answer`), body),
  /** #1473: the answer round of the waiting question, as the page may see it (409 no_round / not_waiting) */
  getPicks: (repo: string, n: number) => req<PickRound>('GET', r(repo, `/issues/${n}/review/picks`)),
  /** #1473: a step of the round: first picks, final picks, "not sure, show me", "this wasn't in the question" */
  postPicks: (repo: string, n: number, step: 'first' | 'final' | 'reveal' | 'not-in-question', body: Record<string, unknown>) =>
    req<PickRound>('POST', r(repo, `/issues/${n}/review/picks/${step}`), body),
  /** #1066: the model and effort a send-back to the Coder is preset with (409 not_waiting without a "not done" review) */
  getCoderModelPreset: (repo: string, n: number) => req<CoderModelPreset>('GET', r(repo, `/issues/${n}/review/coder-model`)),
  /** #713: answer the open web access requests of the issue's run (Allow for this run / Always allow / Deny) */
  answerWebAccess: (repo: string, n: number, body: WebAnswerRequest) =>
    req<{ ticket: string; seq: number; status: string }>('POST', r(repo, `/issues/${n}/web-access`), body),
  /** #1405: a person gives a long agent step more time, or stops it (409 when no step asks; 403 for a mifal agent) */
  answerStepTime: (repo: string, n: number, body: StepTimeAnswer) =>
    req<RunSummary>('POST', r(repo, `/issues/${n}/step-time`), body),
  /** phase 5: "Close: nothing to do" — ends the waiting run without a PR and closes the GitHub issue */
  closeReview: (repo: string, n: number, body: CloseReviewRequest) =>
    req<RunSummary>('POST', r(repo, `/issues/${n}/review/close`), body),
  /** a ticket's built shots (docs/publish.md, "Built-shot pages"): is there a page to publish */
  getShots: (repo: string, n: number) => req<ShotsInfo>('GET', r(repo, `/issues/${n}/shots`)),
  publishShots: (repo: string, n: number) => req<PublishCreated>('POST', r(repo, `/issues/${n}/shots/publish`)),
  /** the same files as a ZIP: the bytes and the file name */
  shotsZip: async (repo: string, n: number): Promise<{ blob: Blob; name: string }> => {
    const res = await fetch(r(repo, `/issues/${n}/shots/zip`), { method: 'POST' })
    if (!res.ok) {
      let msg = res.statusText
      try {
        const j = (await res.json()) as { detail?: unknown }
        msg = typeof j.detail === 'string' ? j.detail : JSON.stringify(j.detail)
      } catch { /* keep the status text */ }
      throw new HttpError(res.status, msg)
    }
    return { blob: await res.blob(), name: `shots-${n}.zip` }
  },
}

/** Query keys; every repo-scoped key starts with `['repo', repo]` (see `./index.ts`). */
export const ticketsKeys = {
  issueAutonomy: (repo: string, n: number) => ['repo', repo, 'issue', n, 'autonomy'] as const,
  coderPreset: (repo: string, n: number) => ['repo', repo, 'issue', n, 'coder-preset'] as const,
  issueModel: (repo: string, n: number) => ['repo', repo, 'issue', n, 'model'] as const,
  workflowBoard: (repo: string, id: string) => ['repo', repo, 'workflow', id, 'board'] as const,
  oneMoreRound: (repo: string, n: number) => ['repo', repo, 'one-more-round', n] as const,
  ticketShots: (repo: string, n: number) => ['repo', repo, 'ticket-shots', n] as const,
  issue: (repo: string, n: number) => ['repo', repo, 'issue', n] as const,
}
