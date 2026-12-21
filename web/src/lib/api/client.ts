// SHARED CONTRACT — thin typed fetch client. Query keys: see `qk` below. Phase 3: repo-scoped calls take `repo` first.
import type {
  DesignAcceptance,
  AddRepoRequest, AddRepoResult, InspectorView, ManagerCatalogEntry, ManagerDaySummary, ManagerEvent, ManagerEventFilter, ManagerProblem, ManagerStatus, AgentDetail, AttentionList, AgentSummary, Board, CheckDetail, CheckSummary,
  ChatStatus, DeployAgentResult, DeployAgentTask, DeployChatMessage, DeployedCommit, DeployJob, DeployManagerView, DeployRelease, DoctorReport, GlobalSettings, ProdActionResult, ProdSetupApplyRequest, ProdSetupApplyResult, ProdSetupChatRequest, ProdSetupChatResponse, ProdStatus, SandboxApplyResult, SandboxDraft, SandboxProofJob, SandboxSetupChatRequest, SandboxSetupChatResponse, SandboxTestResult, SshAccessResult, SshConfigBlock, SshPrereqResult, SshSpec, SandboxView, SmokeCardView, SmokeRunView, TogglesSetupReveal, TogglesSetupView, UpdateState, IssueDetail, MoveIssueRequest, PathCompletion, FolderListing, FolderVerdict, MkdirResult, AddJob, AddJobList, AddJobRequest, AddOptions, GitHubOwners, GitHubRepoList, IgnoreResult, NameFree, ReviewResult, RepoVisibility,
  PathInspection, PhoneShots, RepoList, PublishCreated, PublishSettingsView, ShotsInfo, RepoSettings, RepoSettingsView, RepoSummary, OneMoreRound, RetryRequest, RunDetail, RunEvent, RunSummary,
  MergeRules, MergeRunResult, RiskPreview, RiskRules, ProdVerifyMode, ProdVerifySettings, RuntimeStatus, StepDetail, ContextReport, RunContext, RepoContextStats, TracePage, UpdateRepoRequest,
  SandboxDecisionAction, BulkApplyResult, TriageFilters, UndoBatchResult, Autonomy, AutonomySettings, IssueAutonomy, IssueModel, IssueModelBody, ModelEstimate, ModelFamily, Effort, DecisionHold,
  ClaimIssueRequest, CreateWorkflowRequest, CreateWorkflowTypeRequest, PublishRequest, SetActiveVersionRequest,
  UpdateWorkflowRequest, UpdateWorkflowTypeRequest, WorkflowDetail, WorkflowGraph, WorkflowSummary, WorkflowType,
  SuggestBoardRequest, SuggestBoardResponse, CreatedIssue, CreatedIssues, CreateIssueRequest, CreateIssuesRequest, FlakyTest, TestTime, FollowUp, FollowUpFilters, CreateFollowUpTicketRequest, FixedFollowUp, FollowUpsTicketRequest, LinkFollowUpsRequest, TriageSummary, DraftChatRequest, DraftChatResponse, RunChatRequest, RunChatResponse, ManagerChatResponse,
  WorkflowChatRequest, WorkflowChatResponse, FollowUpsChatRequest, FollowUpsChatResponse,
  GrillFinishRequest, GrillFinishResponse, GrillQuestionsRequest, GrillQuestionsResponse, GrillResearchRequest, GrillResearchResponse,
  UpdateIssueRequest, CloseRequest, TriageList, TriageRequest, TriageResult,
  ActiveSkill, ApproveSkillRequest, Skill, SkillChatType, SkillDetail, SkillRule, SkillRuleEntry, SkillHubSearch, SkillImportPreview, SkillImportRequest, SkillImportResult, SkillSource, SkillUpdatePreview, SkillUpdateStatus, SkillUsageReport, UpdateSkillRequest,
  StudioState, JobTracePage, DesignProfileState, ProfileScreenshot, BriefState, SaveBriefRequest, SaveAnswersRequest, DesignOptionState, DesignVersion, Pin, AddPinRequest, PatchPinRequest, ChatState, ApplyRequest, StudioJob, ShotsState, ReviewState, ReviewInfo, DecisionRequest, BulkDecisionRequest, BulkDecisionResult, FinishGate, ShotOverrideRequest, ScreensState, FinishRequest, FinishResult, RestatedCheck, SplitProposal, WorkflowVersion, AnswerReviewRequest, CoderModelPreset, WebAnswerRequest, CloseReviewRequest, WorkflowTemplateInfo, OptionsPlan, DirectionsProposal, DirectionDraft, BringFrom, ChatElement, DesignSettings, ReviewImport,
  DashboardParams, DashboardResponse, TimeReport,
  DailyItem, DailyItemRequest, DailyList, DailyView,
  BrainApproveRequest, BrainAskChat, BrainImpact, BrainMap, BrainMapPosition, BrainNoteDetail, BrainRecheckQueued, BrainRefusal, BrainRetiredNote, BrainView, EntryHit, EnvCandidate, ExploreRequest, KnowledgePrResult, LogsParams, LogsView, RepoProfileView,
  DailyPreview,
  CleanupTicket, FeaturesView, FeatureToggle, HistoryEntry, MachineIpResult, TestersView, Tester, ToggleState, ToggleView, TogglesView,
  DesignPublishResult, PublishedList,
  AiEstimates, BriefVersion, Idea, IdeaAskRes, IdeaChatState, IdeaCreated, IdeaGrillFinishReq, IdeaGrillFinishRes, IdeaGrillQuestionsRes, IdeaReview, IdeaTriagePreview, IdeaTriageRequest, IdeaTriageResult, GrillDepth, GrillRound, IdeaFile, IdeaLinkKind, IdeaList, IdeaPatch, NewIdea, SketchView,
  NetView, StartNetRequest, ApproveNetRequest, NetLoopState, SurfaceMap,
  SurpriseEstimate, SurpriseRound, SurpriseTaken,
  ScorecardOut, ChallengerNumbers, ChallengerOwn, ChallengeMarker, ChallengeActions, ChallengeUndoResult, FactCheck, Regression, RegressionAnswer, ChallengeBudgetMeter, Challenge, ChallengeBudget, ChallengeDetail, ChallengeLookRequest, ChallengeLookResult, ChallengeRequestAnswered, FactCheckDetail, Ruling, ChallengeDropped, ChallengeLastLook, RunChallenge,
} from './types'

export class HttpError extends Error {
  status: number
  /** parsed JSON body (e.g. ActivationError for a 422 on setActiveVersion) */
  body: unknown
  constructor(status: number, message: string, body?: unknown) {
    super(message)
    this.status = status
    this.body = body
  }
}

async function req<T>(method: string, url: string, body?: unknown): Promise<T> {
  const res = await fetch(url, {
    method,
    headers: body === undefined ? undefined : { 'Content-Type': 'application/json' },
    body: body === undefined ? undefined : JSON.stringify(body),
  })
  if (!res.ok) {
    let msg = res.statusText
    let body: unknown
    try {
      body = await res.json()
      const j = body as { detail?: unknown }
      msg = typeof j.detail === 'string' ? j.detail : JSON.stringify(j.detail)
    } catch { /* ignore */ }
    throw new HttpError(res.status, msg, body)
  }
  return res.status === 204 ? (undefined as T) : ((await res.json()) as T)
}

const enc = encodeURIComponent

/** `/api/repos/<repo>` + path: every phase-1/2 endpoint lives under its repo (docs/multirepo.md §6). */
/** `?a=1&b=x&b=y` from the defined values of `p`; an array repeats its key. */
const query = (p: object): string => {
  const qs = new URLSearchParams()
  for (const [k, v] of Object.entries(p)) {
    if (v === undefined || v === '') continue
    for (const x of Array.isArray(v) ? v : [v]) qs.append(k, String(x))
  }
  const s = qs.toString()
  return s ? `?${s}` : ''
}
const r = (repo: string, path: string) => `/api/repos/${enc(repo)}${path}`

export const api = {
  // ---- global (phase 3)
  listRepos: () => req<RepoList>('GET', '/api/repos'),
  getAttention: (repo?: string) => req<AttentionList>('GET', `/api/attention${repo ? `?repo=${encodeURIComponent(repo)}` : ''}`),
  /** Untriaged tickets of every repo (or `repo`) plus the recently triaged ones (docs/triage.md). */
  getTriage: (f: TriageFilters = {}) => {
    const qs = new URLSearchParams()
    if (f.repo) qs.set('repo', f.repo)
    if (f.min_age_days != null) qs.set('min_age_days', String(f.min_age_days))
    if (f.max_age_days != null) qs.set('max_age_days', String(f.max_age_days))
    const s = qs.toString()
    return req<TriageList>('GET', `/api/triage${s ? `?${s}` : ''}`)
  },
  /** Apply the stored suggestion of each ticket as one batch. */
  applyTriage: (repo: string, numbers: number[], autonomy?: Autonomy) =>
    req<BulkApplyResult>('POST', r(repo, '/triage/apply'), autonomy ? { numbers, autonomy } : { numbers }),
  closeTriage: (repo: string, number: number, body: CloseRequest) => req<TriageResult>('POST', r(repo, `/triage/${number}/close`), body),
  undoTriage: (repo: string, number: number) => req<TriageResult>('POST', r(repo, `/triage/${number}/undo`)),
  undoTriageBatch: (repo: string, batch: string) => req<UndoBatchResult>('POST', r(repo, '/triage/undo-batch'), { batch }),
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
  /** Where the time of the last merged tickets went (docs/dashboard.md); `repo` repeats. */
  getTimeReport: (p: { repo?: string[]; last?: number } = {}) => {
    const qs = new URLSearchParams()
    for (const x of p.repo ?? []) qs.append('repo', x)
    if (p.last) qs.set('last', String(p.last))
    const s = qs.toString()
    return req<TimeReport>('GET', `/api/time-report${s ? `?${s}` : ''}`)
  },
  getRepo: (repo: string) => req<RepoSummary>('GET', r(repo, '')),
  addRepo: (body: AddRepoRequest) => req<AddRepoResult>('POST', '/api/repos', body),
  updateRepo: (repo: string, body: UpdateRepoRequest) => req<RepoSummary>('PATCH', r(repo, ''), body),
  removeRepo: (repo: string) => req<void>('DELETE', r(repo, '')),
  setLastRepo: (id: string) => req<void>('PUT', '/api/last-repo', { id }),
  completePath: (prefix: string) => req<PathCompletion>('GET', `/api/fs/complete?prefix=${enc(prefix)}`),
  browseFolder: (path: string, showHidden: boolean) =>
    req<FolderListing>('GET', `/api/fs/browse?path=${enc(path)}&show_hidden=${showHidden}`),
  folderVerdict: (path: string) => req<FolderVerdict>('GET', `/api/fs/verdict?path=${enc(path)}`),
  makeFolder: (parent: string, name: string) => req<MkdirResult>('POST', '/api/fs/mkdir', { parent, name }),
  inspectPath: (path: string) => req<PathInspection>('GET', `/api/fs/inspect?path=${enc(path)}`),
  addOptions: () => req<AddOptions>('GET', '/api/add/options'),
  ghOwners: () => req<GitHubOwners>('GET', '/api/github/owners'),
  ghNameFree: (owner: string, name: string) => req<NameFree>('GET', `/api/github/name-free?owner=${enc(owner)}&name=${enc(name)}`),
  ghSearchRepos: (q: string) => req<GitHubRepoList>('GET', `/api/github/repos?q=${enc(q)}`),
  reviewFolder: (folder: string, visibility: RepoVisibility) => req<ReviewResult>('POST', '/api/add/review', { folder, visibility }),
  addToGitignore: (folder: string, paths: string[]) => req<IgnoreResult>('POST', '/api/add/review/ignore', { folder, paths }),
  startAddJob: (body: AddJobRequest) => req<AddJob>('POST', '/api/add/jobs', body),
  /** the job of a folder, or null when it has none */
  getAddJobFor: async (folder: string) => (await req<AddJobList>('GET', `/api/add/jobs?folder=${enc(folder)}`)).jobs[0] ?? null,
  retryAddJob: (id: string) => req<AddJob>('POST', `/api/add/jobs/${enc(id)}/retry`),
  getGlobalSettings: () => req<GlobalSettings>('GET', '/api/settings'),
  getChatStatus: () => req<ChatStatus>('GET', '/api/chat/status'),
  reloadChat: () => req<ChatStatus>('POST', '/api/chat/reload'),
  saveGlobalSettings: (body: GlobalSettings) => req<GlobalSettings>('PUT', '/api/settings', body),
  /** machine checks only (git, gh, gh auth, sdk, claude auth) */
  getUpdate: () => req<UpdateState>('GET', '/api/update'),
  applyUpdate: (force: boolean, restart = false) => req<UpdateState>('POST', '/api/update/apply', { force, restart }),
  getMachineDoctor: () => req<DoctorReport>('GET', '/api/doctor'),
  // ---- global: workflow types (phase 4)
  // ---- skills library
  listSkills: () => req<Skill[]>('GET', '/api/skills'),
  getSkill: (id: string) => req<SkillDetail>('GET', `/api/skills/${enc(id)}`),
  previewSkillImport: (body: SkillSource) => req<SkillImportPreview>('POST', '/api/skills/import/preview', body),
  searchHubSkills: (q: string) => req<SkillHubSearch>('GET', `/api/skills/hub/search?q=${encodeURIComponent(q)}`),
  importSkills: (body: SkillImportRequest) => req<SkillImportResult>('POST', '/api/skills/import', body),
  updateSkill: (id: string, body: UpdateSkillRequest) => req<Skill>('PATCH', `/api/skills/${enc(id)}`, body),
  deleteSkill: (id: string) => req<void>('DELETE', `/api/skills/${enc(id)}`),
  listSkillRules: () => req<SkillRuleEntry[]>('GET', '/api/skills/rules'),
  putSkillRules: (id: string, rules: SkillRule[]) => req<SkillRuleEntry[]>('PUT', `/api/skills/${enc(id)}/rules`, { rules }),
  activeSkills: (repo: string, chat: SkillChatType) => req<ActiveSkill[]>('GET', `/api/skills/active?repo=${enc(repo)}&chat=${enc(chat)}`),
  approveSkill: (id: string, body: ApproveSkillRequest) => req<Skill>('POST', `/api/skills/${enc(id)}/approve`, body),
  /** the person's button: compare skills (all, or `ids`) with their sources; stores nothing */
  checkSkillUpdates: (ids?: string[]) => req<SkillUpdateStatus[]>('POST', '/api/skills/updates/check', { ids: ids ?? null }),
  previewSkillUpdate: (id: string) => req<SkillUpdatePreview>('POST', `/api/skills/${enc(id)}/update/preview`),
  applySkillUpdate: (id: string, pin: string) => req<Skill>('POST', `/api/skills/${enc(id)}/update`, { pin }),
  rollbackSkill: (id: string, version: number) => req<Skill>('POST', `/api/skills/${enc(id)}/rollback`, { version }),
  skillUsage: (days: number) => req<SkillUsageReport>('GET', `/api/skills/usage?days=${days}`),
  listWorkflowTypes: () => req<WorkflowType[]>('GET', '/api/workflow-types'),
  /** phase 5: templates of one type (or all), from seeds/templates/<type>/*.yaml */
  listWorkflowTemplates: (type?: string) =>
    req<WorkflowTemplateInfo[]>('GET', type ? `/api/workflow-templates?type=${enc(type)}` : '/api/workflow-templates'),
  createWorkflowType: (body: CreateWorkflowTypeRequest) => req<WorkflowType>('POST', '/api/workflow-types', body),
  updateWorkflowType: (id: string, body: UpdateWorkflowTypeRequest) =>
    req<WorkflowType>('PATCH', `/api/workflow-types/${enc(id)}`, body),
  /** 409 {reason: 'type_in_use', used_by: TypeUsage[]} */
  deleteWorkflowType: (id: string) => req<void>('DELETE', `/api/workflow-types/${enc(id)}`),

  // ---- per repo: triage of new tickets (docs/triage.md). 409 = already triaged, 422 = refused, 502 = GitHub failed
  getRepoTriage: (repo: string) => req<TriageList>('GET', r(repo, '/triage')),
  triageTicket: (repo: string, number: number, body: TriageRequest) => req<TriageResult>('POST', r(repo, `/triage/${number}`), body),

  // ---- per repo: the daily stand-up (history, one daily, summary retry, the action item decisions)
  listDailies: (repo: string, limit: number, offset: number) => req<DailyList>('GET', r(repo, `/dailies?limit=${limit}&offset=${offset}`)),
  retryDailySummary: (repo: string, id: number) => req<DailyView>('POST', r(repo, `/dailies/${id}/summary`)),
  decideDailyItem: (repo: string, id: number, itemId: string, body: DailyItemRequest) =>
    req<DailyItem>('POST', r(repo, `/dailies/${id}/items/${enc(itemId)}`), body),

  // ---- per repo: workflows (phase 4, docs/workflows.md §6)
  listWorkflows: (repo: string) => req<WorkflowSummary[]>('GET', r(repo, '/workflows')),
  getWorkflow: (repo: string, id: string) => req<WorkflowDetail>('GET', r(repo, `/workflows/${enc(id)}`)),
  createWorkflow: (repo: string, body: CreateWorkflowRequest) => req<WorkflowDetail>('POST', r(repo, '/workflows'), body),
  updateWorkflow: (repo: string, id: string, body: UpdateWorkflowRequest) =>
    req<WorkflowDetail>('PATCH', r(repo, `/workflows/${enc(id)}`), body),
  /** 409 reason workflow_active | workflow_claimed */
  deleteWorkflow: (repo: string, id: string) => req<void>('DELETE', r(repo, `/workflows/${enc(id)}`)),
  getWorkflowVersion: (repo: string, id: string, n: number) =>
    req<WorkflowVersion>('GET', r(repo, `/workflows/${enc(id)}/versions/${n}`)),
  /** 422 ActivationError when `activate` and the graph is invalid (nothing written) */
  publishWorkflow: (repo: string, id: string, body: PublishRequest) =>
    req<WorkflowDetail>('POST', r(repo, `/workflows/${enc(id)}/versions`), body),
  restoreWorkflowVersion: (repo: string, id: string, n: number) =>
    req<WorkflowDetail>('POST', r(repo, `/workflows/${enc(id)}/versions/${n}/restore`)),
  /** version null = deactivate (drain); 422 ActivationError */
  setActiveVersion: (repo: string, id: string, body: SetActiveVersionRequest) =>
    req<WorkflowDetail>('PUT', r(repo, `/workflows/${enc(id)}/active`), body),
  saveWorkflowDraft: (repo: string, id: string, graph: WorkflowGraph) =>
    req<{ draft_updated_at: string }>('PUT', r(repo, `/workflows/${enc(id)}/draft`), graph),
  discardWorkflowDraft: (repo: string, id: string) => req<void>('DELETE', r(repo, `/workflows/${enc(id)}/draft`)),
  /** 409 workflow_inactive */
  getWorkflowBoard: (repo: string, id: string) => req<Board>('GET', r(repo, `/workflows/${enc(id)}/board`)),
  claimIssue: (repo: string, n: number, body: ClaimIssueRequest) => req<void>('POST', r(repo, `/issues/${n}/claim`), body),

  // ---- per repo: agents, checks (phase 1)
  listAgents: (repo: string) => req<AgentSummary[]>('GET', r(repo, '/agents')),
  getAgent: (repo: string, file: string) => req<AgentDetail>('GET', r(repo, `/agents/${enc(file)}`)),
  listChecks: (repo: string) => req<CheckSummary[]>('GET', r(repo, '/checks')),
  getCheck: (repo: string, id: number) => req<CheckDetail>('GET', r(repo, `/checks/${id}`)),

  // ---- per repo: runtime (phase 2, docs/phase2.md §10)
  sync: (repo: string) => req<RuntimeStatus>('POST', r(repo, '/sync')),
  getIssue: (repo: string, n: number) => req<IssueDetail>('GET', r(repo, `/issues/${n}`)),
  listFlakyTests: (repo: string) => req<FlakyTest[]>('GET', r(repo, '/flaky-tests')),
  getTestTime: (repo: string) => req<TestTime>('GET', r(repo, '/test-time')),
  listFollowUps: (repo: string, filters: FollowUpFilters = {}, links = false) => {
    const q = new URLSearchParams()
    if (links) q.set('links', '1')
    for (const [k, v] of Object.entries(filters)) if (v) q.set(k, v)
    return req<FollowUp[]>('GET', r(repo, `/follow-ups${q.size ? `?${q}` : ''}`))
  },
  listTriagedFollowUps: (repo: string) => req<FollowUp[]>('GET', r(repo, '/follow-ups?status=triaged')),
  followUpTriageSummary: (repo: string) => req<TriageSummary>('GET', r(repo, '/follow-ups/triage-summary')),
  reopenFollowUp: (repo: string, id: number) => req<FollowUp>('POST', r(repo, `/follow-ups/${id}/reopen`)),
  closeFollowUp: (repo: string, id: number) => req<FollowUp>('POST', r(repo, `/follow-ups/${id}/close`)),
  ticketFromFollowUp: (repo: string, id: number, body?: CreateFollowUpTicketRequest) =>
    req<CreatedIssue>('POST', r(repo, `/follow-ups/${id}/ticket`), body),
  closeFollowUps: (repo: string, ids: number[]) => req<FollowUp[]>('POST', r(repo, '/follow-ups/close'), { ids }),
  ticketFromFollowUps: (repo: string, body: FollowUpsTicketRequest) => req<CreatedIssue>('POST', r(repo, '/follow-ups/ticket'), body),
  checkFixedFollowUps: (repo: string, ids: number[]) => req<FixedFollowUp[]>('POST', r(repo, '/follow-ups/check-fixed'), { ids }),
  listIdeas: (repo: string) => req<IdeaList>('GET', r(repo, '/ideas?include_closed=true')),
  createIdea: (repo: string, body: NewIdea) => req<IdeaCreated>('POST', r(repo, '/ideas'), body),
  addIdeaNote: (repo: string, id: number, text: string) => req<Idea>('POST', r(repo, `/ideas/${id}/notes`), { text }),
  patchIdea: (repo: string, id: number, body: IdeaPatch) => req<Idea>('PATCH', r(repo, `/ideas/${id}`), body),
  deleteIdea: (repo: string, id: number) => req<void>('DELETE', r(repo, `/ideas/${id}`)),
  getIdea: (repo: string, id: number) => req<Idea>('GET', r(repo, `/ideas/${id}`)),
  ideaBriefVersions: (repo: string, id: number) => req<{ versions: BriefVersion[] }>('GET', r(repo, `/ideas/${id}/brief/versions`)),
  saveIdeaBrief: (repo: string, id: number, text: string) => req<Idea>('PUT', r(repo, `/ideas/${id}/brief`), { text, by: 'you' }),
  restoreIdeaBrief: (repo: string, id: number, version: number) => req<Idea>('POST', r(repo, `/ideas/${id}/brief/restore/${version}`)),
  closeIdea: (repo: string, id: number, reason: string) => req<Idea>('POST', r(repo, `/ideas/${id}/close`), { reason }),
  reopenIdea: (repo: string, id: number) => req<Idea>('POST', r(repo, `/ideas/${id}/reopen`)),
  addIdeaLink: (repo: string, id: number, kind: IdeaLinkKind, target: string) => req<Idea>('POST', r(repo, `/ideas/${id}/links`), { kind, target }),
  deleteIdeaLink: (repo: string, id: number, linkId: number) => req<void>('DELETE', r(repo, `/ideas/${id}/links/${linkId}`)),
  /** The raw bytes are the body; an over-the-limit file answers 413 with the reason in the error message. */
  uploadIdeaFile: async (repo: string, id: number, file: File): Promise<IdeaFile> => {
    const res = await fetch(r(repo, `/ideas/${id}/files?name=${enc(file.name)}`), { method: 'POST', headers: { 'Content-Type': file.type || 'application/octet-stream' }, body: file })
    if (!res.ok) {
      let msg = res.statusText
      try { const j = (await res.json()) as { detail?: unknown }; msg = typeof j.detail === 'string' ? j.detail : JSON.stringify(j.detail) } catch { /* ignore */ }
      throw new HttpError(res.status, msg)
    }
    return (await res.json()) as IdeaFile
  },
  deleteIdeaFile: (repo: string, id: number, fileId: number) => req<void>('DELETE', r(repo, `/ideas/${id}/files/${fileId}`)),
  ideaAiEstimates: (repo: string) => req<AiEstimates>('GET', r(repo, '/ideas/ai/estimates')),
  ideaGrillQuestions: (repo: string, id: number, depth: GrillDepth, rounds: GrillRound[]) => req<IdeaGrillQuestionsRes>('POST', r(repo, `/ideas/${id}/grill/questions`), { depth, rounds }),
  ideaGrillFinish: (repo: string, id: number, body: IdeaGrillFinishReq) => req<IdeaGrillFinishRes>('POST', r(repo, `/ideas/${id}/grill/finish`), body),
  ideaLastReview: (repo: string, id: number) => req<IdeaReview | null>('GET', r(repo, `/ideas/${id}/review`)),
  ideaRunReview: (repo: string, id: number) => req<IdeaReview>('POST', r(repo, `/ideas/${id}/review`)),
  ideaApplyReview: (repo: string, id: number, finding_ids: string[]) => req<IdeaReview>('POST', r(repo, `/ideas/${id}/review/apply`), { finding_ids }),
  ideaChat: (repo: string, id: number) => req<IdeaChatState>('GET', r(repo, `/ideas/${id}/chat`)),
  sendIdeaChat: (repo: string, id: number, text: string) => req<IdeaChatState>('POST', r(repo, `/ideas/${id}/chat`), { text }),
  decideIdeaProposal: (repo: string, id: number, messageId: number, verdict: 'accept' | 'reject') => req<IdeaChatState>('POST', r(repo, `/ideas/${id}/chat/proposals/${messageId}/${verdict}`)),
  askIdeas: (repo: string, question: string) => req<IdeaAskRes>('POST', r(repo, '/ideas/ask'), { question }),
  previewIdeaTriage: (repo: string, id: number, split: boolean) => req<IdeaTriagePreview>('POST', r(repo, `/ideas/${id}/triage/preview${split ? '?split=true' : ''}`)),
  surpriseEstimate: (repo: string) => req<SurpriseEstimate>('GET', r(repo, '/surprise/estimate')),
  surpriseSuggest: (repo: string, body: { focus: string; more: boolean }) => req<SurpriseRound>('POST', r(repo, '/surprise/suggest'), body),
  surpriseTake: (repo: string, card: string, body: { run: boolean; idea_id?: number }) => req<SurpriseTaken>('POST', r(repo, `/surprise/cards/${enc(card)}/take`), body),
  surpriseReject: (repo: string, card: string, reason: string) => req<{ idea: Idea }>('POST', r(repo, `/surprise/cards/${enc(card)}/reject`), { reason }),
  triageIdea: (repo: string, id: number, body: IdeaTriageRequest) => req<IdeaTriageResult>('POST', r(repo, `/ideas/${id}/triage`), body),
  ideaFileUrl: (repo: string, id: number, fileId: number) => r(repo, `/ideas/${id}/files/${fileId}`),
  ideaSketchUrl: (repo: string, id: number) => r(repo, `/ideas/${id}/sketch.png`),
  getIdeaSketch: (repo: string, id: number) => req<SketchView>('GET', r(repo, `/ideas/${id}/sketch`)),
  saveIdeaSketch: (repo: string, id: number, scene: unknown[], png_b64: string | null) => req<SketchView>('PUT', r(repo, `/ideas/${id}/sketch`), { scene, png_b64 }),
  stopIdeaDrawing: (repo: string, id: number) => req<SketchView>('POST', r(repo, `/ideas/${id}/sketch/ops`), { ops: [], drawing: false }),
  followUpsChat: (repo: string, body: FollowUpsChatRequest) => req<FollowUpsChatResponse>('POST', r(repo, '/follow-ups/chat'), body),
  linkFollowUps: (repo: string, body: LinkFollowUpsRequest) => req<FollowUp[]>('POST', r(repo, '/follow-ups/link'), body),
  createIssue: (repo: string, body: CreateIssueRequest) => req<CreatedIssue>('POST', r(repo, '/issues'), body),
  suggestBoard: (repo: string, body: SuggestBoardRequest) => req<SuggestBoardResponse>('POST', r(repo, '/issues/suggest-board'), body),
  createIssues: (repo: string, body: CreateIssuesRequest) => req<CreatedIssues>('POST', r(repo, '/issues/batch'), body),
  updateIssue: (repo: string, n: number, body: UpdateIssueRequest) =>
    req<CreatedIssue>('PATCH', r(repo, `/issues/${n}`), body),
  draftChat: (repo: string, body: DraftChatRequest) => req<DraftChatResponse>('POST', r(repo, '/issues/draft/chat'), body),
  grillQuestions: (repo: string, body: GrillQuestionsRequest) => req<GrillQuestionsResponse>('POST', r(repo, '/grill/questions'), body),
  grillResearch: (repo: string, body: GrillResearchRequest) => req<GrillResearchResponse>('POST', r(repo, '/grill/research'), body),
  grillFinish: (repo: string, body: GrillFinishRequest) => req<GrillFinishResponse>('POST', r(repo, '/grill/finish'), body),
  workflowChat: (repo: string, id: string, body: WorkflowChatRequest) =>
    req<WorkflowChatResponse>('POST', r(repo, `/workflows/${enc(id)}/chat`), body),
  runChat: (repo: string, ticket: string, seq: number, body: RunChatRequest) =>
    req<RunChatResponse>('POST', r(repo, `/runs/${ticket}/${seq}/chat`), body),
  moveIssue: (repo: string, n: number, body: MoveIssueRequest) => req<Board>('POST', r(repo, `/issues/${n}/move`), body),
  getRiskRules: (repo: string) => req<RiskRules>('GET', r(repo, '/risk-rules')),
  putRiskRules: (repo: string, body: RiskRules) => req<RiskRules>('PUT', r(repo, '/risk-rules'), body),
  previewRiskRules: (repo: string, rules: RiskRules, refresh = false) =>
    req<RiskPreview>('POST', r(repo, '/risk-rules/preview'), { rules, refresh }),
  getMergeRules: (repo: string, workflow: string) => req<MergeRules>('GET', r(repo, `/workflows/${workflow}/merge-rules`)),
  getMergeCheckNames: (repo: string, workflow: string) =>
    req<{ names: string[] }>('GET', r(repo, `/workflows/${workflow}/merge-rules/check-names`)),
  putMergeRules: (repo: string, workflow: string, body: MergeRules) =>
    req<MergeRules>('PUT', r(repo, `/workflows/${workflow}/merge-rules`), body),
  /** #622: the board's default autonomy level */
  getAutonomy: (repo: string, workflow: string) => req<AutonomySettings>('GET', r(repo, `/workflows/${workflow}/autonomy`)),
  setAutonomy: (repo: string, workflow: string, level: Autonomy) =>
    req<AutonomySettings>('PUT', r(repo, `/workflows/${workflow}/autonomy`), { level }),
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
  getDecisionsHold: (repo: string, ticket: string, seq: number) =>
    req<DecisionHold>('GET', r(repo, `/runs/${enc(ticket)}/${seq}/decisions-hold`)),
  approveDecisions: (repo: string, ticket: string, seq: number) =>
    req<DecisionHold>('POST', r(repo, `/runs/${enc(ticket)}/${seq}/approve-decisions`)),
  changeDecision: (repo: string, ticket: string, seq: number, id: string, body: { choice: string; note?: string }) =>
    req<RunSummary>('POST', r(repo, `/runs/${enc(ticket)}/${seq}/decisions/${enc(id)}/change`), body),
  getProdVerify: (repo: string, workflow: string) => req<ProdVerifySettings>('GET', r(repo, `/workflows/${workflow}/prod-verify`)),
  setProdVerify: (repo: string, workflow: string, mode: ProdVerifyMode) =>
    req<ProdVerifySettings>('PUT', r(repo, `/workflows/${workflow}/prod-verify`), { mode }),
  approveDeploy: (repo: string, ticket: string, seq: number) =>
    req<RunSummary>('POST', r(repo, `/runs/${ticket}/${seq}/approve-deploy`)),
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
  runMerge: (repo: string, workflow: string, number?: number) =>
    req<MergeRunResult>('POST', r(repo, `/workflows/${workflow}/merge`), { number: number ?? null }),
  overrideBaseHealth: (repo: string, workflow: string, sha: string) =>
    req<Board>('POST', r(repo, `/workflows/${workflow}/base-health/override`), { sha }),
  rerunBaseHealth: (repo: string, workflow: string) =>
    req<Board>('POST', r(repo, `/workflows/${workflow}/base-health/rerun`)),
  /** the board manager (docs/manager.md): run the suggestion `option` of a problem, or dismiss it */
  applyManagerOption: (repo: string, key: string, option: number) =>
    req<{ ok: boolean; message: string }>('POST', r(repo, `/manager/problems/${key}/apply`), { option }),
  /** Discuss (#416): the run chat with the item's analysis, options and events; `act` applies an action it proposed;
   * `promote` makes the offered action automatic for this repo */
  managerChat: (repo: string, key: string, body: RunChatRequest) =>
    req<ManagerChatResponse>('POST', r(repo, `/manager/problems/${key}/chat`), body),
  managerAct: (repo: string, key: string, a: { action: string; params: Record<string, unknown>; label: string }) =>
    req<{ ok: boolean; message: string }>('POST', r(repo, `/manager/problems/${key}/act`), a),
  promoteManagerAction: (repo: string, key: string) =>
    req<{ ok: boolean; message: string }>('POST', r(repo, `/manager/problems/${key}/promote`)),
  dismissManagerProblem: (repo: string, key: string) =>
    req<{ ok: boolean; message: string }>('POST', r(repo, `/manager/problems/${key}/dismiss`)),
  /** The owner's decision on an orphaned stub (#651): a follow-up ticket, wait on another ticket, or drop it */
  resolveStub: (repo: string, id: number, body: { action: 'ticket' | 'repoint' | 'drop'; ticket?: number; note?: string }) =>
    req<{ ok: boolean; message: string }>('POST', r(repo, `/stubs/${id}/resolve`), body),
  /** Pause and Undo (#412): is the manager on and paused, its log, take back one of its actions */
  getManagerCatalog: () => req<ManagerCatalogEntry[]>('GET', '/api/manager/catalog'),
  getManagerStatus: (repo: string) => req<ManagerStatus>('GET', r(repo, '/manager/status')),
  setManagerPaused: (repo: string, paused: boolean) => req<ManagerStatus>('PUT', r(repo, '/manager/pause'), { paused }),
  listManagerEvents: (repo: string, limit = 50) => req<ManagerEvent[]>('GET', r(repo, `/manager/events?limit=${limit}`)),
  listManagerProblems: (repo: string) => req<ManagerProblem[]>('GET', r(repo, '/manager/problems')),
  /** the activity log page (#414): filtered and paged events, and the per-day summary */
  queryManagerEvents: (repo: string, f: ManagerEventFilter = {}) => {
    const q = new URLSearchParams()
    for (const [k, v] of Object.entries(f)) if (v !== undefined && v !== false) q.set(k, String(v))
    return req<ManagerEvent[]>('GET', r(repo, `/manager/events?${q}`))
  },
  getManagerSummary: (repo: string, days = 14) => req<ManagerDaySummary[]>('GET', r(repo, `/manager/summary?days=${days}`)),
  getInspector: (repo: string, number: number) => req<InspectorView>('GET', r(repo, `/umbrella/${number}/inspector`)),
  sendInspectorNote: (repo: string, number: number, id: string) =>
    req<{ ok: boolean; message: string }>('POST', r(repo, `/umbrella/${number}/inspector/notes/${id}/send`)),
  retryIntegration: (repo: string, number: number) =>
    req<{ ok: boolean; message: string }>('POST', r(repo, `/umbrella/${number}/integration/retry`)),
  undoManagerEvent: (repo: string, id: number) => req<{ ok: boolean; message: string }>('POST', r(repo, `/manager/events/${id}/undo`)),
  setReviewed: (repo: string, n: number, reviewed: boolean) =>
    req<Board>('POST', r(repo, `/issues/${n}/reviewed`), { reviewed }),
  markReady: (repo: string, n: number) => req<Board>('POST', r(repo, `/issues/${n}/mark-ready`)),
  stackRetryBlocker: (repo: string, n: number) => req<RunSummary>('POST', r(repo, `/issues/${n}/stack/retry-blocker`)),
  /** lift the umbrella inspector's pause on a run (#829) */
  holdResume: (repo: string, n: number) => req<RunSummary>('POST', r(repo, `/issues/${n}/hold/resume`)),
  stackUnstack: (repo: string, n: number) => req<RunSummary>('POST', r(repo, `/issues/${n}/stack/unstack`)),
  stackCancel: (repo: string, n: number) => req<RunSummary[]>('POST', r(repo, `/issues/${n}/stack/cancel-stack`)),
  cancelIssue: (repo: string, n: number) => req<RunSummary>('POST', r(repo, `/issues/${n}/cancel`)),
  /** close a failed task: the optional reason goes to the log history, the task is deleted */
  closeFailed: (repo: string, n: number, reason: string) =>
    req<void>('POST', r(repo, `/issues/${n}/close-failed`), { reason }),
  /** the design acceptance of a design umbrella: its state, flows, findings and screenshot files */
  getDesignAcceptance: (repo: string, n: number) => req<DesignAcceptance>('GET', r(repo, `/issues/${n}/design-acceptance`)),
  /** "Accept as is": the owner takes the umbrella without the acceptance passing (the reason is required) */
  acceptDesign: (repo: string, n: number, reason: string) => req<void>('POST', r(repo, `/issues/${n}/design-acceptance/accept`), { reason }),
  /** "Send back to Coder": a feedback run on the same branch and PR, carrying the owner's note (409 with a reason) */
  sendBack: (repo: string, n: number, note: string) => req<RunSummary>('POST', r(repo, `/issues/${n}/send-back`), { note }),
  /** whether a failed `retries_exhausted` run can go one more round (an open PR), and the findings left as the note */
  oneMoreRound: (repo: string, n: number) => req<OneMoreRound>('GET', r(repo, `/issues/${n}/one-more-round`)),
  rerunReviews: (repo: string, n: number) => req<RunSummary>('POST', r(repo, `/issues/${n}/rerun-reviews`)),
  retryIssue: (repo: string, n: number, body: RetryRequest) =>
    req<RunSummary>('POST', r(repo, `/issues/${n}/retry`), body),
  /** phase 5: answer the User review the issue's run waits at (409 not_waiting) */
  answerReview: (repo: string, n: number, body: AnswerReviewRequest) =>
    req<RunSummary>('POST', r(repo, `/issues/${n}/review/answer`), body),
  /** #1066: the model and effort a send-back to the Coder is preset with (409 not_waiting without a "not done" review) */
  getCoderModelPreset: (repo: string, n: number) => req<CoderModelPreset>('GET', r(repo, `/issues/${n}/review/coder-model`)),
  /** #713: answer the open web access requests of the issue's run (Allow for this run / Always allow / Deny) */
  answerWebAccess: (repo: string, n: number, body: WebAnswerRequest) =>
    req<{ ticket: string; seq: number; status: string }>('POST', r(repo, `/issues/${n}/web-access`), body),
  /** phase 5: "Close: nothing to do" — ends the waiting run without a PR and closes the GitHub issue */
  closeReview: (repo: string, n: number, body: CloseReviewRequest) =>
    req<RunSummary>('POST', r(repo, `/issues/${n}/review/close`), body),
  /** Feature design: the studio's stage, budget, jobs and demo options (404 not_a_design_run) */
  /** Safety net (docs/safety-net.md): start (409 net_running with the running issue), read, retry the survey, approve. */
  listNets: (repo: string) => req<NetView[]>('GET', r(repo, '/net')),
  startNet: (repo: string, body: StartNetRequest) => req<NetView>('POST', r(repo, '/net'), body),
  getNet: (repo: string, issue: number) => req<NetView>('GET', r(repo, `/net/${issue}`)),
  retryNetSurvey: (repo: string, issue: number) => req<NetView>('POST', r(repo, `/net/${issue}/survey/retry`)),
  closeNet: (repo: string, issue: number) => req<NetView>('POST', r(repo, `/net/${issue}/close`)),
  approveNet: (repo: string, issue: number, body: ApproveNetRequest) => req<NetView>('POST', r(repo, `/net/${issue}/approve`), body),
  getNetLoop: (repo: string, issue: number) => req<NetLoopState>('GET', r(repo, `/net/${issue}/loop`)),
  getNetSurface: (repo: string, issue: number) => req<SurfaceMap>('GET', r(repo, `/net/${issue}/surface`)),
  addNetCheck: (repo: string, issue: number) => req<NetLoopState>('POST', r(repo, `/net/${issue}/loop/add-check`)),
  fileNetBugTicket: (repo: string, issue: number, id: string) =>
    req<NetLoopState>('POST', r(repo, `/net/${issue}/loop/bugs/${encodeURIComponent(id)}/ticket`)),
  decideNetDeadCode: (repo: string, issue: number, id: string, action: 'confirm' | 'reject') =>
    req<NetLoopState>('POST', r(repo, `/net/${issue}/loop/dead-code/${encodeURIComponent(id)}/${action}`)),
  getDesign: (repo: string, n: number) => req<StudioState>('GET', r(repo, `/issues/${n}/design`)),
  /** The repo's design profile: made once, shown in repo settings (docs/design-studio.md) */
  getDesignProfile: (repo: string) => req<DesignProfileState>('GET', r(repo, '/design/profile')),
  refreshDesignProfile: (repo: string) => req<DesignProfileState>('POST', r(repo, '/design/profile/refresh')),
  /** The image goes as the raw request body (no multipart): 415 not an image, 413 over 5 MB, 409 eight already */
  uploadProfileScreenshot: async (repo: string, file: File): Promise<ProfileScreenshot> => {
    const res = await fetch(r(repo, `/design/profile/screenshots?name=${enc(file.name)}`), {
      method: 'POST', headers: { 'Content-Type': file.type }, body: file,
    })
    if (!res.ok) {
      let msg = res.statusText
      let body: unknown
      try {
        body = await res.json()
        const j = body as { detail?: unknown }
        msg = typeof j.detail === 'string' ? j.detail : JSON.stringify(j.detail)
      } catch { /* ignore */ }
      throw new HttpError(res.status, msg, body)
    }
    return (await res.json()) as ProfileScreenshot
  },
  deleteProfileScreenshot: (repo: string, id: string) => req<void>('DELETE', r(repo, `/design/profile/screenshots/${enc(id)}`)),
  profileScreenshotUrl: (repo: string, id: string) => r(repo, `/design/profile/screenshots/${enc(id)}`),
  /** the last `tail` steps of a studio job and the totals (#663) */
  getJobTrace: (repo: string, n: number, jobId: string, tail = 30) =>
    req<JobTracePage>('GET', r(repo, `/issues/${n}/design/jobs/${enc(jobId)}/trace?tail=${tail}`)),
  getBrief: (repo: string, n: number) => req<BriefState>('GET', r(repo, `/issues/${n}/design/brief`)),
  saveBrief: (repo: string, n: number, body: SaveBriefRequest) => req<BriefState>('PUT', r(repo, `/issues/${n}/design/brief`), body),
  /** answer open questions of the brief (or "Coder decides"): they land under `## Answers` */
  saveAnswers: (repo: string, n: number, body: SaveAnswersRequest) => req<BriefState>('PUT', r(repo, `/issues/${n}/design/answers`), body),
  approveBrief: (repo: string, n: number, body: SaveBriefRequest) =>
    req<BriefState>('POST', r(repo, `/issues/${n}/design/brief/approve`), body),
  /** raise the run budget (it only goes up; 409 otherwise) */
  raiseDesignBudget: (repo: string, n: number, budget_usd: number) =>
    req<StudioState>('POST', r(repo, `/issues/${n}/design/budget`), { budget_usd }),
  /** the published demo versions of the design (docs/design-studio.md, "Published demos") */
  getPublished: (repo: string, n: number) => req<PublishedList>('GET', r(repo, `/issues/${n}/design/published`)),
  /** publish a version to the site (201, started); `zip` is `downloadDemoZip` */
  publishDemo: (repo: string, n: number, option: string, version: string) =>
    req<DesignPublishResult>('POST', r(repo, `/issues/${n}/design/publish`), { option, version, mode: 'site' }),
  unpublishDemo: (repo: string, n: number, option: string, version: string) =>
    req<{ ids: string[] }>('DELETE', r(repo, `/issues/${n}/design/published/${enc(option)}/${enc(version)}`)),
  /** the ZIP of a version: the file and the name the server gave it */
  downloadDemoZip: async (repo: string, n: number, option: string, version: string): Promise<{ blob: Blob; name: string }> => {
    const res = await fetch(r(repo, `/issues/${n}/design/publish`), {
      method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ option, version, mode: 'zip' }),
    })
    if (!res.ok) {
      let msg = res.statusText
      try { const j = (await res.json()) as { detail?: unknown }; msg = typeof j.detail === 'string' ? j.detail : JSON.stringify(j.detail) } catch { /* ignore */ }
      throw new HttpError(res.status, msg)
    }
    const name = /filename="([^"]+)"/.exec(res.headers.get('content-disposition') ?? '')?.[1] ?? `demo-${option}-v${version}.zip`
    return { blob: await res.blob(), name }
  },
  /** a demo option: its versions, the running build / apply job, brief edits waiting to be applied */
  getDesignOption: (repo: string, n: number, option: string) =>
    req<DesignOptionState>('GET', r(repo, `/issues/${n}/design/options/${enc(option)}`)),
  /** build the option from the approved brief (202: a background job; poll the option) */
  buildDesignOption: (repo: string, n: number, option: string) =>
    req<StudioJob>('POST', r(repo, `/issues/${n}/design/options/${enc(option)}/build`)),
  /** open pins + chat messages (+ a brief edit) become one change request: the next version */
  applyDesignChanges: (repo: string, n: number, option: string, body: ApplyRequest) =>
    req<StudioJob>('POST', r(repo, `/issues/${n}/design/options/${enc(option)}/apply`), body),
  restoreDesignVersion: (repo: string, n: number, option: string, version: string) =>
    req<DesignVersion>('POST', r(repo, `/issues/${n}/design/options/${enc(option)}/restore`), { version }),
  listPins: (repo: string, n: number, option: string, version: string) =>
    req<Pin[]>('GET', r(repo, `/issues/${n}/design/options/${enc(option)}/versions/${enc(version)}/pins`)),
  addPin: (repo: string, n: number, option: string, version: string, body: AddPinRequest) =>
    req<Pin>('POST', r(repo, `/issues/${n}/design/options/${enc(option)}/versions/${enc(version)}/pins`), body),
  patchPin: (repo: string, n: number, option: string, version: string, id: string, body: PatchPinRequest) =>
    req<Pin>('PATCH', r(repo, `/issues/${n}/design/options/${enc(option)}/versions/${enc(version)}/pins/${enc(id)}`), body),
  getDesignChat: (repo: string, n: number, option: string, version: string) =>
    req<ChatState>('GET', r(repo, `/issues/${n}/design/options/${enc(option)}/versions/${enc(version)}/chat`)),
  sendDesignChat: (repo: string, n: number, option: string, version: string, text: string, bring_from?: BringFrom, element?: ChatElement) =>
    req<ChatState>('POST', r(repo, `/issues/${n}/design/options/${enc(option)}/versions/${enc(version)}/chat`), {
      text, ...(bring_from ? { bring_from } : {}), ...(element ? { element } : {}),
    }),
  /** a tester's review file (schema 1): checked, saved, and turned into proposed changes by the feedback agent (422 names the broken rule) */
  importDesignReview: (repo: string, n: number, file: unknown) =>
    req<ReviewImport>('POST', r(repo, `/issues/${n}/design/reviews/import`), file),
  listReviewImports: (repo: string, n: number) => req<ReviewImport[]>('GET', r(repo, `/issues/${n}/design/reviews/imports`)),
  /** the person's reply: the agent rewrites that one proposed change */
  refineReviewChange: (repo: string, n: number, importId: string, pin: string, text: string) =>
    req<Pin>('POST', r(repo, `/issues/${n}/design/reviews/imports/${enc(importId)}/changes/${enc(pin)}/refine`), { text }),
  getDesignShots: (repo: string, n: number, option: string, version: string) =>
    req<ShotsState>('GET', r(repo, `/issues/${n}/design/options/${enc(option)}/versions/${enc(version)}/screenshots`)),
  takeDesignShots: (repo: string, n: number, option: string, version: string) =>
    req<ShotsState>('POST', r(repo, `/issues/${n}/design/options/${enc(option)}/versions/${enc(version)}/screenshots`)),
  putDesignSettings: (repo: string, n: number, body: Partial<DesignSettings>) =>
    req<DesignSettings>('PUT', r(repo, `/issues/${n}/design/settings`), body),
  getDesignReview: (repo: string, n: number, option: string, version: string) =>
    req<ReviewState>('GET', r(repo, `/issues/${n}/design/options/${enc(option)}/versions/${enc(version)}/review`)),
  startDesignReview: (repo: string, n: number, option: string, version: string) =>
    req<ReviewInfo>('POST', r(repo, `/issues/${n}/design/options/${enc(option)}/versions/${enc(version)}/review`)),
  decideFinding: (repo: string, n: number, option: string, version: string, id: string, body: DecisionRequest) =>
    req<Pin>('POST', r(repo, `/issues/${n}/design/options/${enc(option)}/versions/${enc(version)}/pins/${enc(id)}/decision`), body),
  decideFindings: (repo: string, n: number, option: string, version: string, body: BulkDecisionRequest) =>
    req<BulkDecisionResult>('POST', r(repo, `/issues/${n}/design/options/${enc(option)}/versions/${enc(version)}/review/decisions`), body),
  setShotOverride: (repo: string, n: number, option: string, body: ShotOverrideRequest) =>
    req<FinishGate>('PUT', r(repo, `/issues/${n}/design/options/${enc(option)}/shot-overrides`), body),
  clearShotOverride: (repo: string, n: number, option: string, body: ShotOverrideRequest) =>
    req<FinishGate>('POST', r(repo, `/issues/${n}/design/options/${enc(option)}/shot-overrides/clear`), body),
  getScreens: (repo: string, n: number, option: string) =>
    req<ScreensState>('GET', r(repo, `/issues/${n}/design/options/${enc(option)}/screens`)),
  /** `leaveOut`: approve anyway: the screen's open changes are rejected ("approved as is") */
  approveScreen: (repo: string, n: number, option: string, screen: string, leaveOut = false) =>
    req<ScreensState>('POST', r(repo, `/issues/${n}/design/options/${enc(option)}/screens/approve`), leaveOut ? { screen, leave_out_open: true } : { screen }),
  reopenScreen: (repo: string, n: number, option: string, screen: string) =>
    req<ScreensState>('POST', r(repo, `/issues/${n}/design/options/${enc(option)}/screens/reopen`), { screen }),
  getFinishGate: (repo: string, n: number, option: string) =>
    req<FinishGate>('GET', r(repo, `/issues/${n}/design/options/${enc(option)}/finish-gate`)),
  /** Several options: the plan, directions proposed by a job, parallel builds, pick, and a fresh round */
  getOptionsPlan: (repo: string, n: number) => req<OptionsPlan>('GET', r(repo, `/issues/${n}/design/options`)),
  proposeDirections: (repo: string, n: number, count: number) =>
    req<DirectionsProposal>('POST', r(repo, `/issues/${n}/design/directions`), { count }),
  startOptions: (repo: string, n: number, options: DirectionDraft[]) =>
    req<StudioJob[]>('POST', r(repo, `/issues/${n}/design/options`), { options }),
  rebuildOptions: (repo: string, n: number, options: DirectionDraft[]) =>
    req<StudioJob[]>('POST', r(repo, `/issues/${n}/design/options/rebuild`), { options }),
  pickOption: (repo: string, n: number, option: string) =>
    req<OptionsPlan>('POST', r(repo, `/issues/${n}/design/options/${enc(option)}/pick`)),
  /** the tickets mifal proposes from the brief and the demo (an agent job; a failed one is the one-ticket fallback) */
  proposeDesignSplit: (repo: string, n: number, option: string) =>
    req<SplitProposal>('POST', r(repo, `/issues/${n}/design/split/propose?option=${enc(option)}`)),
  /** #1150: the proposal `propose` saved for this option (the latest version), without running the agent; 404 when there is none */
  getDesignSplit: (repo: string, n: number, option: string) =>
    req<SplitProposal>('GET', r(repo, `/issues/${n}/design/split?option=${enc(option)}`)),
  /** #1155: the criteria of these tickets that restate a finding the design review decided */
  checkDesignRestated: (repo: string, n: number, body: FinishRequest) =>
    req<RestatedCheck>('POST', r(repo, `/issues/${n}/design/split/restated`), body),
  /** #940: add the Spec review step to a workflow as a new (active) version; `changed` is false when it is there */
  addSpecReview: (repo: string, workflow: string) =>
    req<{ version: number; changed: boolean }>('POST', r(repo, `/design/workflows/${enc(workflow)}/spec-review`)),
  /** docs PR + tickets (blocked by the design issue) + brain notes; a part that fails is in `errors`, send it again */
  finishDesign: (repo: string, n: number, body: FinishRequest) =>
    req<FinishResult>('POST', r(repo, `/issues/${n}/design/finish`), body),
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
  /** The challenges raised about runs (newest first); the panel picks the ones whose run is this one. */
  getRunChallenges: (repo: string) => req<RunChallenge[]>('GET', r(repo, '/challenges?target=run')),
  getChallengeBudget: (repo: string) => req<ChallengeBudgetMeter>('GET', r(repo, '/challenges/budget')),
  /** #1215: the guessed cause of bug `n`, the candidates and the answers so far. */
  getRegression: (repo: string, n: number) => req<Regression>('GET', r(repo, `/challenges/regressions/${n}`)),
  regressionConfirm: (repo: string, n: number) => req<RegressionAnswer>('POST', r(repo, `/challenges/regressions/${n}/confirm`)),
  regressionChange: (repo: string, n: number, ticket: number) => req<RegressionAnswer>('POST', r(repo, `/challenges/regressions/${n}/change`), { ticket }),
  regressionNone: (repo: string, n: number) => req<RegressionAnswer>('POST', r(repo, `/challenges/regressions/${n}/not-regression`)),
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
  /** URL of a file of a manual smoke run (smoke.json, an artifact) */
  smokeRunFileUrl: (repo: string, id: string, name: string) =>
    r(repo, `/prod/smoke/runs/${enc(id)}/files/${name.split('/').map(enc).join('/')}`),
  getRuntime: (repo: string) => req<RuntimeStatus>('GET', r(repo, '/runtime')),
  pauseRuntime: (repo: string) => req<RuntimeStatus>('POST', r(repo, '/runtime/pause')),
  resumeRuntime: (repo: string) => req<RuntimeStatus>('POST', r(repo, '/runtime/resume')),
  getRepoSettings: (repo: string) => req<RepoSettingsView>('GET', r(repo, '/settings')),
  saveRepoSettings: (repo: string, body: RepoSettings) => req<RepoSettingsView>('PUT', r(repo, '/settings'), body),
  /** the publish workflow's settings and effective mode (docs/publish.md) */
  getPublishSettings: (repo: string) => req<PublishSettingsView>('GET', r(repo, '/publish/settings')),
  /** a chat message published as `reports/<date>-<slug>/` (the publish workflow starts) */
  publishReport: (repo: string, title: string, markdown: string) =>
    req<PublishCreated>('POST', r(repo, '/publish/report'), { title, markdown, publish: true }),
  /** the same message as one HTML file */
  downloadReport: async (repo: string, title: string, markdown: string): Promise<{ blob: Blob; filename: string }> => {
    const res = await fetch(r(repo, '/publish/report'), {
      method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ title, markdown, publish: false }),
    })
    if (!res.ok) {
      let msg = res.statusText
      try {
        const j = (await res.json()) as { detail?: unknown }
        msg = typeof j.detail === 'string' ? j.detail : JSON.stringify(j.detail)
      } catch { /* ignore */ }
      throw new HttpError(res.status, msg)
    }
    const name = /filename="([^"]+)"/.exec(res.headers.get('Content-Disposition') ?? '')?.[1] ?? 'report.html'
    return { blob: await res.blob(), filename: name }
  },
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
  /** machine + repo checks */
  getDoctor: (repo: string) => req<DoctorReport>('GET', r(repo, '/doctor')),
  /** production verify (docs/prod.md): setup state, live release, release log */
  getProd: (repo: string) => req<ProdStatus>('GET', r(repo, '/prod')),
  /** the Feature toggles card: state, the button, "Check again" and the one-click token copy (docs/toggles.md) */
  getTogglesSetup: (repo: string) => req<TogglesSetupView>('GET', r(repo, '/prod/toggles-setup')),
  startTogglesSetup: (repo: string) => req<TogglesSetupView>('POST', r(repo, '/prod/toggles-setup')),
  checkTogglesSetup: (repo: string) => req<TogglesSetupView>('POST', r(repo, '/prod/toggles-setup/check')),
  revealTogglesToken: (repo: string, which: 'admin' | 'smoke') =>
    req<TogglesSetupReveal>('POST', r(repo, '/prod/toggles-setup/reveal'), { which }),
  /** the Smoke tests card: status from the default branch, the setup ticket, run now (docs/smoke.md) */
  /** the Deploy manager: latest commits, what a commit ships, verify / deploy jobs, the suggested rollback */
  getDeploy: (repo: string, refresh = false) => req<DeployManagerView>('GET', r(repo, `/deploy${refresh ? '?refresh=1' : ''}`)),
  getDeployRelease: (repo: string, sha: string) => req<DeployRelease>('GET', r(repo, `/deploy/release/${enc(sha)}`)),
  /** `sandbox` is the sandbox to verify in ("" = the default one) */
  startDeployVerify: (repo: string, sha: string, exclude: string[] = [], sandbox = '') => req<DeployJob>('POST', r(repo, '/deploy/verify'), { sha, exclude, sandbox }),
  /** `confirm` is "yes" typed by the person: the server needs it for a commit that was not verified in a sandbox */
  startDeploy: (repo: string, sha: string, exclude: string[] = [], confirm = '') => req<DeployJob>('POST', r(repo, '/deploy/deploy'), { sha, exclude, confirm }),
  /** record a commit as deployed without deploying it (the page asks "Are you sure?" first) */
  markDeployed: (repo: string, sha: string, exclude: string[] = []) => req<DeployedCommit>('POST', r(repo, '/deploy/mark'), { sha, exclude, confirm: 'yes' }),
  /** the deployment-agent: one read-only analysis task of a pending deployment */
  runDeployAgent: (repo: string, sha: string, task: DeployAgentTask, exclude: string[] = []) => req<DeployAgentResult>('POST', r(repo, '/deploy/agent'), { sha, task, exclude }),
  deployChat: (repo: string, sha: string, messages: DeployChatMessage[], exclude: string[] = []) => req<{ reply: string }>('POST', r(repo, '/deploy/chat'), { sha, messages, exclude }),
  getDeployJob: (repo: string, id: string) => req<DeployJob>('GET', r(repo, `/deploy/jobs/${enc(id)}`)),
  deployRollback: (repo: string, job: string, confirm: string) => req<DeployJob>('POST', r(repo, '/deploy/rollback'), { job, confirm }),
  getSmokeCard: (repo: string) => req<SmokeCardView>('GET', r(repo, '/prod/smoke')),
  startSmokeSetup: (repo: string) => req<SmokeCardView>('POST', r(repo, '/prod/smoke/setup')),
  runSmokeNow: (repo: string) => req<SmokeRunView>('POST', r(repo, '/prod/smoke/run')),
  getSmokeRun: (repo: string, id: string) => req<SmokeRunView>('GET', r(repo, `/prod/smoke/runs/${encodeURIComponent(id)}`)),
  prodDryRun: (repo: string, sha: string) => req<ProdActionResult>('POST', r(repo, '/prod/dry-run'), { sha }),
  getSandboxes: (repo: string) => req<SandboxView[]>('GET', r(repo, '/sandboxes')),
  testSandbox: (repo: string, name: string) => req<SandboxTestResult>('POST', r(repo, `/sandboxes/${enc(name)}/test`)),
  deleteSandbox: (repo: string, name: string) => req<{ deleted: string }>('DELETE', r(repo, `/sandboxes/${enc(name)}`)),
  setDefaultSandbox: (repo: string, name: string) => req<SandboxView[]>('PUT', r(repo, '/sandboxes/default'), { name }),
  sandboxSetupChat: (repo: string, body: SandboxSetupChatRequest) => req<SandboxSetupChatResponse>('POST', r(repo, '/sandboxes/setup/chat'), body),
  sandboxSetupProof: (repo: string, draft: SandboxDraft) => req<SandboxProofJob>('POST', r(repo, '/sandboxes/setup/proof'), { draft }),
  getSandboxSetupProof: (repo: string, id: string) => req<SandboxProofJob>('GET', r(repo, `/sandboxes/setup/proof/${enc(id)}`)),
  sandboxSetupApply: (repo: string, draft: SandboxDraft, overwrite: boolean) => req<SandboxApplyResult>('POST', r(repo, '/sandboxes/setup/apply'), { draft, overwrite }),
  sandboxSshAccess: (repo: string, spec: SshSpec) => req<SshAccessResult>('POST', r(repo, '/sandboxes/ssh/access'), spec),
  sandboxSshPrerequisites: (repo: string, spec: SshSpec) => req<SshPrereqResult>('POST', r(repo, '/sandboxes/ssh/prerequisites'), spec),
  sandboxSshConfigBlock: (repo: string, spec: SshSpec) => req<SshConfigBlock>('POST', r(repo, '/sandboxes/ssh/config-block'), spec),
  sandboxSshConfigBlockWrite: (repo: string, spec: SshSpec, confirm: boolean) =>
    req<SshConfigBlock>('POST', r(repo, '/sandboxes/ssh/config-block/write'), { ...spec, confirm }),
  prodSetupChat: (repo: string, body: ProdSetupChatRequest) => req<ProdSetupChatResponse>('POST', r(repo, '/prod/setup/chat'), body),
  prodSetupApply: (repo: string, body: ProdSetupApplyRequest) => req<ProdSetupApplyResult>('POST', r(repo, '/prod/setup/apply'), body),
  prodRestore: (repo: string, release: string, confirm: string) => req<ProdActionResult>('POST', r(repo, '/prod/restore'), { release, confirm }),
  /** phase 6: mode verify = re-check the profile only (no workflow, no agents) */
  explore: (repo: string, body?: ExploreRequest) => req<RunSummary>('POST', r(repo, '/explore'), body ?? { mode: 'full' }),
  /** cancel the queued/running explore run (404 when there is none) */
  cancelExplore: (repo: string) => req<RunSummary>('POST', r(repo, '/explore/cancel')),

  // ---- per repo: phase 6 (docs/repo-knowledge.md)
  getProfile: (repo: string) => req<RepoProfileView>('GET', r(repo, '/profile')),
  acceptCheckUpdate: (repo: string, id: string) =>
    req<RepoProfileView>('POST', r(repo, `/checks/updates/accept?id=${encodeURIComponent(id)}`)),
  dismissCheckUpdate: (repo: string, id: string) =>
    req<RepoProfileView>('POST', r(repo, `/checks/updates/dismiss?id=${encodeURIComponent(id)}`)),
  dismissCoverageNotice: (repo: string) => req<RepoProfileView>('POST', r(repo, '/checks/coverage/dismiss')),
  /** names only; values never leave the server */
  listEnvCandidates: (repo: string) => req<EnvCandidate[]>('GET', r(repo, '/env')),
  getLogs: (repo: string, p: LogsParams = {}) => {
    const qs = new URLSearchParams()
    if (p.level) qs.set('level', p.level)
    if (p.q) qs.set('q', p.q)
    if (p.limit) qs.set('limit', String(p.limit))
    if (p.id) qs.set('id', p.id)
    const s = qs.toString()
    return req<LogsView>('GET', r(repo, `/logs${s ? `?${s}` : ''}`))
  },
  // ---- per repo: the daily stand-up (docs/daily.md)
  dailyPreview: (repo: string) => req<DailyPreview>('GET', r(repo, '/dailies/preview')),
  startDaily: (repo: string, user: { user_id: string; name: string }) => req<DailyView>('POST', r(repo, '/dailies'), user),
  getDaily: (repo: string, id: number) => req<DailyView>('GET', r(repo, `/dailies/${id}`)),
  joinDaily: (repo: string, id: number, user: { user_id: string; name: string }) => req<unknown>('POST', r(repo, `/dailies/${id}/join`), user),
  leaveDaily: (repo: string, id: number, user: { user_id: string; name: string }) => req<unknown>('POST', r(repo, `/dailies/${id}/leave`), user),
  endDaily: (repo: string, id: number, user: { user_id: string; name: string }) => req<unknown>('POST', r(repo, `/dailies/${id}/end`), user),
  postDailyMessage: (repo: string, id: number, user: { user_id: string; name: string }, text: string) =>
    req<unknown>('POST', r(repo, `/dailies/${id}/messages`), { ...user, text }),
  // ---- feature toggles across services (docs/toggles.md); tokens stay on the server
  /** the Challenger (docs/challenger.md): 404 `feature_off` while the toggle is off */
  getChallenges: (repo: string, f: { target?: string; state?: string } = {}) => {
    const q = new URLSearchParams(Object.entries(f).filter((e): e is [string, string] => Boolean(e[1])))
    return req<Challenge[]>('GET', r(repo, `/challenges${q.size ? `?${q}` : ''}`))
  },
  /** #1203: the five numbers per repo and for all (404 `feature_off` while the toggle is off); `repo` repeats */
  getChallengerNumbers: (p: { from?: string; to?: string; repo?: string[]; tz?: string; bucket?: 'day' | 'week' } = {}) =>
    req<ChallengerNumbers>('GET', `/api/dashboard/challenger${query(p)}`),
  getChallengerOwn: (p: { repo?: string[]; days?: number } = {}) => req<ChallengerOwn>('GET', `/api/dashboard/challenger/own${query(p)}`),
  getChallengeMarkers: (repo: string, days = 90) => req<ChallengeMarker[]>('GET', r(repo, `/challenges/markers?days=${days}`)),
  /** the own actions of the last `days` days (retired notes of the Knowledge page) */
  getChallengeActions: (repo: string, days = 30) => req<ChallengeActions>('GET', r(repo, `/challenges/actions?days=${days}`)),
  /** take an own action back: 409 when it was undone already or the note changed since (the reason is in the error) */
  undoChallengeAction: (repo: string, id: number) => req<ChallengeUndoResult>('POST', r(repo, `/challenges/actions/${id}/undo`)),
  dismissChallenge: (repo: string, id: number, reason: string) => req<Challenge>('POST', r(repo, `/challenges/${id}/dismiss`), { reason }),
  getFactChecks: (repo: string) => req<FactCheck[]>('GET', r(repo, '/fact-checks')),
  getChallengeBudgetFull: (repo: string) => req<ChallengeBudget>('GET', r(repo, '/challenges/budget')),
  /** Take an applied change back (#1217/#1219): reverses an own action first; 404 nothing applied, 409 undone already or the note changed since */
  undoChallenge: (repo: string, id: number) => req<Challenge>('POST', r(repo, `/challenges/${id}/undo`)),
  getChallengeLastLook: (repo: string) => req<ChallengeLastLook | null>('GET', r(repo, '/challenges/last-look')),
  getChallenge: (repo: string, id: number) => req<ChallengeDetail>('GET', r(repo, `/challenges/${id}`)),
  acceptChallenge: (repo: string, id: number) => req<Challenge>('POST', r(repo, `/challenges/${id}/accept`)),
  linkChallengeTicket: (repo: string, id: number, ticket: number) => req<Challenge>('POST', r(repo, `/challenges/${id}/ticket`), { ticket }),
  /** Allow or deny one request of a look (#1264). 409 answered already; 429 the second look hit the weekly cap. */
  answerChallengeRequest: (repo: string, id: number, requestId: number, answer: 'allow' | 'deny') =>
    req<ChallengeRequestAnswered>('POST', r(repo, `/challenges/${id}/requests/${requestId}/answer`), { answer }),
  /** Run the second look again after one that was refused or failed (#1264). */
  retryChallengeSecondLook: (repo: string, id: number) => req<ChallengeLookResult>('POST', r(repo, `/challenges/${id}/second-look`)),
  challengeLook: (repo: string, body: ChallengeLookRequest) => req<ChallengeLookResult>('POST', r(repo, '/challenges/look'), body),
  getRulings: (repo: string, all = false) => req<Ruling[]>('GET', r(repo, `/challenges/rulings${all ? '?all=true' : ''}`)),
  revokeRuling: (repo: string, id: number) => req<Ruling>('POST', r(repo, `/challenges/rulings/${id}/revoke`)),
  getFactCheck: (repo: string, id: number) => req<FactCheckDetail>('GET', r(repo, `/fact-checks/${id}`)),
  runFactCheck: (repo: string, id: number) => req<FactCheckDetail>('POST', r(repo, `/fact-checks/${id}/run`)),
  approveFactCheck: (repo: string, id: number) => req<FactCheckDetail>('POST', r(repo, `/fact-checks/${id}/approve`)),
  denyFactCheck: (repo: string, id: number) => req<FactCheckDetail>('POST', r(repo, `/fact-checks/${id}/deny`)),
  getChallengeDropped: (repo: string) => req<ChallengeDropped>('GET', r(repo, '/challenges/dropped')),
  getToggles: () => req<TogglesView>('GET', '/api/toggles'),
  setToggle: (repo: string, name: string, body: { state?: ToggleState; description?: string }) =>
    req<ToggleView>('PUT', `/api/toggles/${enc(repo)}/${enc(name)}`, body),
  getToggleHistory: (repo: string, name: string) => req<HistoryEntry[]>('GET', `/api/toggles/${enc(repo)}/${enc(name)}/history`),
  // mifal's own toggles (docs/toggles.md): the same model, backed by the home database
  getFeatures: () => req<FeaturesView>('GET', '/api/features'),
  setFeature: (name: string, body: { state?: ToggleState; description?: string }) =>
    req<FeatureToggle>('PUT', `/api/features/${enc(name)}`, body),
  getFeatureHistory: (name: string) => req<HistoryEntry[]>('GET', `/api/features/${enc(name)}/history`),
  createFeatureCleanup: (name: string) => req<CleanupTicket>('POST', `/api/features/${enc(name)}/cleanup-ticket`),
  deleteFeature: (name: string) => req<void>('DELETE', `/api/features/${enc(name)}`),
  markFeaturesSeen: () => req<FeaturesView>('POST', '/api/features/seen'),
  getTesters: (repo: string) => req<TestersView>('GET', `/api/toggles/${enc(repo)}/testers`),
  refreshMachineIp: (repo: string) => req<MachineIpResult>('POST', `/api/toggles/${enc(repo)}/testers/machine`),
  putTesters: (repo: string, testers: Tester[]) => req<TestersView>('PUT', `/api/toggles/${enc(repo)}/testers`, { testers }),
  createCleanupTicket: (repo: string, name: string) =>
    req<CleanupTicket>('POST', `/api/toggles/${enc(repo)}/${enc(name)}/cleanup-ticket`),
  getEntry: (repo: string, ref: string) => req<EntryHit>('GET', r(repo, `/entries/${encodeURIComponent(ref)}`)),
  getBrain: (repo: string) => req<BrainView>('GET', r(repo, '/brain')),
  getBrainMap: (repo: string, scope: 'repo' | 'whole' = 'repo') =>
    req<BrainMap>('GET', r(repo, scope === 'whole' ? '/brain/map?scope=whole' : '/brain/map')),
  getBrainImpact: (repo: string) => req<BrainImpact>('GET', r(repo, '/brain/impact')),
  setNoteFiller: (repo: string, id: string, on: boolean) =>
    req<{ filler_off_since: string | null }>('POST', r(repo, `/brain/notes/${id}/filler`), { on }),
  getBrainNote: (repo: string, id: string) => req<BrainNoteDetail>('GET', r(repo, `/brain/notes/${id}`)),
  getBrainAsk: (repo: string, id: string) => req<BrainAskChat>('GET', r(repo, `/brain/notes/${id}/ask`)),
  askBrainNote: (repo: string, id: string, question: string) => req<BrainAskChat>('POST', r(repo, `/brain/notes/${id}/ask`), { question }),
  proposeBrainFix: (repo: string, id: string, index: number) => req<BrainAskChat>('POST', r(repo, `/brain/notes/${id}/ask/propose`), { index }),
  recheckBrainNote: (repo: string, id: string) => req<BrainRecheckQueued>('POST', r(repo, `/brain/notes/${id}/recheck`)),
  putBrainMapPositions: (repo: string, positions: Record<string, BrainMapPosition | null>) =>
    req<Record<string, BrainMapPosition>>('PUT', r(repo, '/brain/map/positions'), { positions }),
  approveBrain: (repo: string, body: BrainApproveRequest) => req<BrainView>('POST', r(repo, '/brain/approve'), body),
  rejectBrain: (repo: string) => req<BrainView>('POST', r(repo, '/brain/reject'), { accepted: [], reasons: {} }),
  removeAutoMerged: (repo: string, id: string, refusal: BrainRefusal) =>
    req<BrainView>('POST', r(repo, '/brain/auto-merged/remove'), { id, refusal }),
  getRetiredNotes: (repo: string) => req<BrainRetiredNote[]>('GET', r(repo, '/brain/retired')),
  /** answers with the notes that are still retired; 404 when the note is not retired, 409 when its old path is taken */
  restoreNote: (repo: string, id: string) => req<BrainRetiredNote[]>('POST', r(repo, '/brain/restore'), { id }),
  keepCandidate: (repo: string, id: string) => req<BrainView>('POST', r(repo, `/brain/candidates/${id}/keep`)),
  dropCandidate: (repo: string, id: string) => req<BrainView>('POST', r(repo, `/brain/candidates/${id}/drop`)),
  updateBrain: (repo: string) => req<{ started: boolean; reason?: string | null }>('POST', r(repo, '/brain/update')),
  /** 409 nothing_approved (no team notes CLAUDE.md lacks); 502 git/GitHub failure */
  openClaudeMdPr: (repo: string) => req<KnowledgePrResult>('POST', r(repo, '/knowledge/claude-md/pr')),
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

/** The daily's event stream, resuming after entry `after` (0 = from the start). */
export const dailyEventsUrl = (repo: string, id: number, after: number, userId: string) =>
  r(repo, `/dailies/${id}/events?after=${after}&user_id=${encodeURIComponent(userId)}`)

/** SSE endpoint for every repo (see lib/api/events.ts) */
export const EVENTS_URL = '/api/events'

/**
 * Query keys. Every repo-scoped key starts with `['repo', repo]` so one repo's data can be invalidated (or
 * dropped) as a prefix. Global keys never start with 'repo'.
 */
export const designUrl = (repo: string, n: number, option: string, version: string, file = 'index.html') =>
  r(repo, `/issues/${n}/design/demo/${enc(option)}/${enc(version)}/${file.split('/').map(enc).join('/')}`)

/** One screenshot of a version (PNG). `file` is the name from the shots list. */
export const shotUrl = (repo: string, n: number, option: string, version: string, viewport: string, theme: string, file: string) =>
  r(repo, `/issues/${n}/design/options/${enc(option)}/versions/${enc(version)}/screenshots/${enc(viewport)}/${enc(theme)}/${enc(file)}`)

/** One screenshot of the last design acceptance round of an umbrella (`file` is a path from its `files` list). */
export const acceptanceShotUrl = (repo: string, n: number, file: string) =>
  r(repo, `/issues/${n}/design-acceptance/screenshots/${file.split('/').map(enc).join('/')}`)

export const qk = {
  surpriseEstimate: (repo: string) => ['repo', repo, 'surprise', 'estimate'] as const,
  designAcceptance: (repo: string, n: number) => ['repo', repo, 'design-acceptance', n] as const,
  nets: (repo: string) => ['repo', repo, 'nets'] as const,
  net: (repo: string, issue: number) => ['repo', repo, 'net', issue] as const,
  netLoop: (repo: string, issue: number) => ['repo', repo, 'net', issue, 'loop'] as const,
  netSurface: (repo: string, issue: number) => ['repo', repo, 'net', issue, 'surface'] as const,
  dailies: (repo: string) => ['repo', repo, 'dailies'] as const,
  dailyPreview: (repo: string) => ['repo', repo, 'daily', 'preview'] as const,
  daily: (repo: string, id: number) => ['repo', repo, 'daily', id] as const,
  shots: (repo: string, n: number, option: string, version: string) => ['repo', repo, 'design', n, 'option', option, version, 'shots'] as const,
  review: (repo: string, n: number, option: string, version: string) => ['repo', repo, 'design', n, 'option', option, version, 'review'] as const,
  screens: (repo: string, n: number, option: string) => ['repo', repo, 'design', n, 'option', option, 'screens'] as const,
  finishGate: (repo: string, n: number, option: string) => ['repo', repo, 'design', n, 'option', option, 'finish-gate'] as const,
  designProfile: (repo: string) => ['repo', repo, 'design-profile'] as const,
  design: (repo: string, n: number) => ['repo', repo, 'design', n] as const,
  brief: (repo: string, n: number) => ['repo', repo, 'design', n, 'brief'] as const,
  optionsPlan: (repo: string, n: number) => ['repo', repo, 'design', n, 'plan'] as const,
  designJobTrace: (repo: string, n: number, jobId: string) => ['repo', repo, 'design', n, 'job', jobId, 'trace'] as const,
  designOption: (repo: string, n: number, option: string) => ['repo', repo, 'design', n, 'option', option] as const,
  pins: (repo: string, n: number, option: string, version: string) => ['repo', repo, 'design', n, 'option', option, version, 'pins'] as const,
  chat: (repo: string, n: number, option: string, version: string) => ['repo', repo, 'design', n, 'option', option, version, 'chat'] as const,
  // global
  repos: ['repos'] as const,
  attention: ['attention'] as const,
  /** `['triage']` is the prefix of every filter variant */
  triageList: (f: TriageFilters = {}) => ['triage', f] as const,
  dashboard: (p: DashboardParams = {}) => ['dashboard', p] as const,
  timeReport: (repo: string | null, last: number) => ['time-report', repo, last] as const,
  globalSettings: ['global-settings'] as const,
  machineDoctor: ['machine-doctor'] as const,
  chatStatus: ['chat-status'] as const,
  update: ['update'] as const,
  fsComplete: (prefix: string) => ['fs', 'complete', prefix] as const,
  fsInspect: (path: string) => ['fs', 'inspect', path] as const,
  fsBrowse: (path: string, hidden: boolean) => ['fs', 'browse', path, hidden] as const,
  fsVerdict: (path: string) => ['fs', 'verdict', path] as const,
  ghOwners: ['gh', 'owners'] as const,
  addOptions: ['add', 'options'] as const,
  ghNameFree: (owner: string, name: string) => ['gh', 'name', owner, name] as const,
  ghRepos: (q: string) => ['gh', 'repos', q] as const,
  addReview: (path: string, visibility: string) => ['add', 'review', path, visibility] as const,
  /** the job of a folder; the `add_job` bus event invalidates every one */
  addJob: (path: string) => ['add-job', path] as const,
  workflowTypes: ['workflow-types'] as const,
  skills: ['skills'] as const,
  skill: (id: string) => ['skills', id] as const,
  skillRules: ['skill-rules'] as const,
  skillUpdates: ['skill-updates'] as const,
  skillUpdatePreview: (id: string) => ['skill-update-preview', id] as const,
  skillUsage: (days: number) => ['skill-usage', days] as const,
  skillsActive: (repo: string, chat: string) => ['skills-active', repo, chat] as const,
  /** phase 5 */
  workflowTemplates: (type?: string) => ['workflow-templates', type ?? '*'] as const,
  // per repo
  repo: (repo: string) => ['repo', repo] as const,
  // phase 4: workflows
  workflows: (repo: string) => ['repo', repo, 'workflows'] as const,
  triage: (repo: string) => ['repo', repo, 'triage'] as const,
  /** prefix of everything about one workflow (detail, versions, board) */
  workflow: (repo: string, id: string) => ['repo', repo, 'workflow', id] as const,
  workflowVersion: (repo: string, id: string, n: number) => ['repo', repo, 'workflow', id, 'version', n] as const,
  autonomy: (repo: string, id: string) => ['repo', repo, 'workflow', id, 'autonomy'] as const,
  issueAutonomy: (repo: string, n: number) => ['repo', repo, 'issue', n, 'autonomy'] as const,
  coderPreset: (repo: string, n: number) => ['repo', repo, 'issue', n, 'coder-preset'] as const,
  issueModel: (repo: string, n: number) => ['repo', repo, 'issue', n, 'model'] as const,
  decisionsHold: (repo: string, ticket: string, seq: number) => ['repo', repo, 'run', ticket, seq, 'decisions-hold'] as const,
  prodVerify: (repo: string, id: string) => ['repo', repo, 'workflow', id, 'prod-verify'] as const,
  mergeCheckNames: (repo: string, id: string) => ['repo', repo, 'workflow', id, 'merge-rules', 'check-names'] as const,
  mergeRules: (repo: string, id: string) => ['repo', repo, 'workflow', id, 'merge-rules'] as const,
  challengerNumbers: (p: object) => ['dashboard', 'challenger', p] as const,
  challengerOwn: (p: object) => ['dashboard', 'challenger', 'own', p] as const,
  challengeMarkers: (repo: string) => ['repo', repo, 'challenges', 'markers'] as const,
  challengeActions: (repo: string) => ['repo', repo, 'challenges', 'actions'] as const,
  factChecks: (repo: string) => ['repo', repo, 'fact-checks'] as const,
  challenges: (repo: string, f: object = {}) => ['repo', repo, 'challenges', f] as const,
  challengeBudgetFull: (repo: string) => ['repo', repo, 'challenges', 'budget'] as const,
  challengeLastLook: (repo: string) => ['repo', repo, 'challenges', 'last-look'] as const,
  challenge: (repo: string, id: number) => ['repo', repo, 'challenges', 'one', id] as const,
  rulings: (repo: string, all: boolean) => ['repo', repo, 'challenges', 'rulings', all] as const,
  factCheck: (repo: string, id: number) => ['repo', repo, 'fact-checks', id] as const,
  challengeDropped: (repo: string) => ['repo', repo, 'challenges', 'dropped'] as const,
  managerCatalog: ['manager', 'catalog'] as const,
  managerStatus: (repo: string) => ['repo', repo, 'manager', 'status'] as const,
  managerEvents: (repo: string) => ['repo', repo, 'manager', 'events'] as const,
  managerProblems: (repo: string) => ['repo', repo, 'manager', 'problems'] as const,
  managerLog: (repo: string, f: object) => ['repo', repo, 'manager', 'log', f] as const,
  managerSummary: (repo: string, days = 14) => ['repo', repo, 'manager', 'summary', days] as const,
  workflowBoard: (repo: string, id: string) => ['repo', repo, 'workflow', id, 'board'] as const,
  agents: (repo: string) => ['repo', repo, 'agents'] as const,
  agent: (repo: string, file: string) => ['repo', repo, 'agent', file] as const,
  checks: (repo: string) => ['repo', repo, 'checks'] as const,
  check: (repo: string, id: number) => ['repo', repo, 'check', id] as const,
  runtime: (repo: string) => ['repo', repo, 'runtime'] as const,
  settings: (repo: string) => ['repo', repo, 'settings'] as const,
  doctor: (repo: string) => ['repo', repo, 'doctor'] as const,
  designPublished: (repo: string, n: number) => ['repo', repo, 'design', n, 'published'] as const,
  publishSettings: (repo: string) => ['repo', repo, 'publish-settings'] as const,
  oneMoreRound: (repo: string, n: number) => ['repo', repo, 'one-more-round', n] as const,
  ticketShots: (repo: string, n: number) => ['repo', repo, 'ticket-shots', n] as const,
  prod: (repo: string) => ['repo', repo, 'prod'] as const,
  sandboxes: (repo: string) => ['repo', repo, 'sandboxes'] as const,
  sandboxProof: (repo: string, id: string) => ['repo', repo, 'sandboxes', 'proof', id] as const,
  riskRules: (repo: string) => ['repo', repo, 'risk-rules'] as const,
  togglesSetup: (repo: string) => ['repo', repo, 'prod', 'toggles-setup'] as const,
  deploy: (repo: string) => ['repo', repo, 'deploy'] as const,
  deployRelease: (repo: string, sha: string) => ['repo', repo, 'deploy', 'release', sha] as const,
  smokeCard: (repo: string) => ['repo', repo, 'prod', 'smoke'] as const,
  smokeRun: (repo: string, id: string) => ['repo', repo, 'prod', 'smoke', 'run', id] as const,
  issue: (repo: string, n: number) => ['repo', repo, 'issue', n] as const,
  /** prefix of every runs list of a repo */
  runsAll: (repo: string) => ['repo', repo, 'runs'] as const,
  runs: (repo: string, ticket?: string) => ['repo', repo, 'runs', ticket ?? '*'] as const,
  run: (repo: string, ticket: string, seq: number) => ['repo', repo, 'run', ticket, seq] as const,
  scorecard: (repo: string, ticket: string, seq: number) => ['repo', repo, 'scorecard', ticket, seq] as const,
  runChallenges: (repo: string) => ['repo', repo, 'challenges', 'run'] as const,
  challengeBudget: (repo: string) => ['repo', repo, 'challenges', 'budget'] as const,
  regression: (repo: string, n: number) => ['repo', repo, 'regression', n] as const,
  inspector: (repo: string, ticket: string, seq: number) => ['repo', repo, 'run', ticket, seq, 'inspector'] as const,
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
  // phase 6
  profile: (repo: string) => ['repo', repo, 'profile'] as const,
  envCandidates: (repo: string) => ['repo', repo, 'env'] as const,
  brain: (repo: string) => ['repo', repo, 'brain'] as const,
  brainMap: (repo: string, scope: 'repo' | 'whole' = 'repo') => (scope === 'whole' ? ['repo', repo, 'brain', 'map', 'whole'] : ['repo', repo, 'brain', 'map']) as readonly string[],
  brainImpact: (repo: string) => ['repo', repo, 'brain', 'impact'] as const,
  brainAsk: (repo: string, id: string) => ['repo', repo, 'brain', 'ask', id] as const,
  brainNote: (repo: string, id: string) => ['repo', repo, 'brain', 'note', id] as const,
  brainRetired: (repo: string) => ['repo', repo, 'brain', 'retired'] as const,
  toggles: () => ['toggles'] as const,
  features: () => ['features'] as const,
  featureHistory: (name: string) => ['features', name, 'history'] as const,
  toggleHistory: (repo: string, name: string) => ['toggles', repo, name, 'history'] as const,
  flakyTests: (repo: string) => ['repo', repo, 'flaky-tests'] as const,
  testTime: (repo: string) => ['repo', repo, 'test-time'] as const,
  followUps: (repo: string) => ['repo', repo, 'follow-ups'] as const,
  ideas: (repo: string) => ['repo', repo, 'ideas'] as const,
  idea: (repo: string, id: number) => ['repo', repo, 'ideas', id] as const,
  followUpTriage: (repo: string) => ['repo', repo, 'follow-ups', 'triage'] as const,
  logs: (repo: string, p: object = {}) => ['repo', repo, 'logs', p] as const,
  knowledge: (repo: string) => ['repo', repo, 'knowledge'] as const,
  research: (repo: string, ticket: string, seq: number) => ['repo', repo, 'run', ticket, seq, 'research'] as const,
  setupLog: (repo: string, ticket: string, seq: number) => ['repo', repo, 'run', ticket, seq, 'setup-log'] as const,
}
