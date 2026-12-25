import type {
  AddPinRequest,
  ApplyRequest,
  Assumption,
  AssumptionAnswer,
  BriefState,
  BringFrom,
  BulkDecisionRequest,
  BulkDecisionResult,
  ChatElement,
  ChatState,
  DecisionRequest,
  DesignAcceptance,
  DesignOptionState,
  DesignProfileState,
  DesignPublishResult,
  DesignSettings,
  DesignVersion,
  DirectionDraft,
  DirectionsProposal,
  FinishGate,
  FinishRequest,
  FinishResult,
  JobTracePage,
  OptionsPlan,
  PatchPinRequest,
  Pin,
  ProfileScreenshot,
  PublishedList,
  RestatedCheck,
  SplitCheck,
  ReviewImport,
  ReviewInfo,
  ReviewState,
  SaveAnswersRequest,
  SaveBriefRequest,
  ScreensState,
  ApproveScreenExtra,
  ShotOverrideRequest,
  ShotsState,
  SplitProposal,
  StudioJob,
  StudioState,
} from '../types'
import { HttpError, enc, ownerFetch, r, req } from './http'

export const designApi = {
  /** the design acceptance of a design umbrella: its state, flows, findings and screenshot files */
  getDesignAcceptance: (repo: string, n: number) => req<DesignAcceptance>('GET', r(repo, `/issues/${n}/design-acceptance`)),
  /** "Accept as is": the owner takes the umbrella without the acceptance passing (the reason is required) */
  acceptDesign: (repo: string, n: number, reason: string) => req<void>('POST', r(repo, `/issues/${n}/design-acceptance/accept`), { reason }),
  getDesign: (repo: string, n: number) => req<StudioState>('GET', r(repo, `/issues/${n}/design`)),
  /** The repo's design profile: made once, shown in repo settings (docs/design-studio.md) */
  getDesignProfile: (repo: string) => req<DesignProfileState>('GET', r(repo, '/design/profile')),
  refreshDesignProfile: (repo: string) => req<DesignProfileState>('POST', r(repo, '/design/profile/refresh')),
  /** The image goes as the raw request body (no multipart): 415 not an image, 413 over 5 MB, 409 eight already */
  uploadProfileScreenshot: async (repo: string, file: File): Promise<ProfileScreenshot> => {
    const res = await ownerFetch(r(repo, `/design/profile/screenshots?name=${enc(file.name)}`), {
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
    const res = await ownerFetch(r(repo, `/issues/${n}/design/publish`), {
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
  /** #1414: confirm an assumption of the designer, correct it (an approved change) or take a confirmation back */
  answerAssumption: (repo: string, n: number, option: string, id: string, body: AssumptionAnswer) =>
    req<Assumption>('POST', r(repo, `/issues/${n}/design/options/${enc(option)}/assumptions/${enc(id)}/answer`), body),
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
  /** `extra.drop` / `extra.carry`: the ids of every open change of the screen the owner saw in the list (else the server refuses) */
  approveScreen: (repo: string, n: number, option: string, screen: string, extra: ApproveScreenExtra = {}) =>
    req<ScreensState>('POST', r(repo, `/issues/${n}/design/options/${enc(option)}/screens/approve`), { screen, ...extra }),
  undoDrop: (repo: string, n: number, option: string, batch: string) =>
    req<ScreensState>('POST', r(repo, `/issues/${n}/design/options/${enc(option)}/screens/undo-drop`), { batch }),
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
  /** #1416: what Finish would refuse for these tickets (read only) */
  checkDesignSplit: (repo: string, n: number, body: FinishRequest) =>
    req<SplitCheck>('POST', r(repo, `/issues/${n}/design/split/check`), body),
  /** #940: add the Spec review step to a workflow as a new (active) version; `changed` is false when it is there */
  addSpecReview: (repo: string, workflow: string) =>
    req<{ version: number; changed: boolean }>('POST', r(repo, `/design/workflows/${enc(workflow)}/spec-review`)),
  /** docs PR + tickets (blocked by the design issue) + brain notes; a part that fails is in `errors`, send it again */
  finishDesign: (repo: string, n: number, body: FinishRequest) =>
    req<FinishResult>('POST', r(repo, `/issues/${n}/design/finish`), body),
}

/** One file of a design version's demo. */
export const designUrl = (repo: string, n: number, option: string, version: string, file = 'index.html') =>
  r(repo, `/issues/${n}/design/demo/${enc(option)}/${enc(version)}/${file.split('/').map(enc).join('/')}`)

/** One screenshot of a version (PNG). `file` is the name from the shots list. */
export const shotUrl = (repo: string, n: number, option: string, version: string, viewport: string, theme: string, file: string) =>
  r(repo, `/issues/${n}/design/options/${enc(option)}/versions/${enc(version)}/screenshots/${enc(viewport)}/${enc(theme)}/${enc(file)}`)

/** One screenshot of the last design acceptance round of an umbrella (`file` is a path from its `files` list). */
export const acceptanceShotUrl = (repo: string, n: number, file: string) =>
  r(repo, `/issues/${n}/design-acceptance/screenshots/${file.split('/').map(enc).join('/')}`)

/** Query keys; every repo-scoped key starts with `['repo', repo]` (see `./index.ts`). */
export const designKeys = {
  designAcceptance: (repo: string, n: number) => ['repo', repo, 'design-acceptance', n] as const,
  shots: (repo: string, n: number, option: string, version: string) => ['repo', repo, 'design', n, 'option', option, version, 'shots'] as const,
  review: (repo: string, n: number, option: string, version: string) => ['repo', repo, 'design', n, 'option', option, version, 'review'] as const,
  screens: (repo: string, n: number, option: string) => ['repo', repo, 'design', n, 'option', option, 'screens'] as const,
  finishGate: (repo: string, n: number, option: string) => ['repo', repo, 'design', n, 'option', option, 'finish-gate'] as const,
  designProfile: (repo: string) => ['repo', repo, 'design-profile'] as const,
  design: (repo: string, n: number) => ['repo', repo, 'design', n] as const,
  brief: (repo: string, n: number) => ['repo', repo, 'design', n, 'brief'] as const,
  /** under the brief: a decision or a carried finding changes the brief and so asks for the check again */
  designSplitCheck: (repo: string, n: number, request: string) => ['repo', repo, 'design', n, 'brief', 'split-check', request] as const,
  optionsPlan: (repo: string, n: number) => ['repo', repo, 'design', n, 'plan'] as const,
  designJobTrace: (repo: string, n: number, jobId: string) => ['repo', repo, 'design', n, 'job', jobId, 'trace'] as const,
  designOption: (repo: string, n: number, option: string) => ['repo', repo, 'design', n, 'option', option] as const,
  pins: (repo: string, n: number, option: string, version: string) => ['repo', repo, 'design', n, 'option', option, version, 'pins'] as const,
  chat: (repo: string, n: number, option: string, version: string) => ['repo', repo, 'design', n, 'option', option, version, 'chat'] as const,
  designPublished: (repo: string, n: number) => ['repo', repo, 'design', n, 'published'] as const,
}
