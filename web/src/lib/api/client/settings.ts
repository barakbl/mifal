import type {
  ChatStatus,
  DoctorReport,
  EnvCandidate,
  ExploreRequest,
  GlobalSettings,
  OwnerState,
  PublishCreated,
  PublishSettingsView,
  RepoProfileView,
  RepoSettings,
  RepoSettingsView,
  RiskPreview,
  RiskRules,
  RunSummary,
  UpdateState,
} from '../types'
import { HttpError, ownerFetch, r, req } from './http'

export const settingsApi = {
  getGlobalSettings: () => req<GlobalSettings>('GET', '/api/settings'),
  getChatStatus: () => req<ChatStatus>('GET', '/api/chat/status'),
  reloadChat: () => req<ChatStatus>('POST', '/api/chat/reload'),
  saveGlobalSettings: (body: GlobalSettings) => req<GlobalSettings>('PUT', '/api/settings', body),
  /** machine checks only (git, gh, gh auth, sdk, claude auth) */
  getOwner: () => req<OwnerState>('GET', '/api/owner'),
  /** Turn a one-time code (`mifal open`) into this browser's owner session (a cookie) */
  connectOwner: (code: string) => req<OwnerState>('POST', '/api/owner/connect', { code }),
  getUpdate: () => req<UpdateState>('GET', '/api/update'),
  applyUpdate: (force: boolean, restart = false) => req<UpdateState>('POST', '/api/update/apply', { force, restart }),
  getMachineDoctor: () => req<DoctorReport>('GET', '/api/doctor'),
  getRiskRules: (repo: string) => req<RiskRules>('GET', r(repo, '/risk-rules')),
  putRiskRules: (repo: string, body: RiskRules) => req<RiskRules>('PUT', r(repo, '/risk-rules'), body),
  previewRiskRules: (repo: string, rules: RiskRules, refresh = false) =>
    req<RiskPreview>('POST', r(repo, '/risk-rules/preview'), { rules, refresh }),
  getRepoSettings: (repo: string) => req<RepoSettingsView>('GET', r(repo, '/settings')),
  saveRepoSettings: (repo: string, body: RepoSettings) => req<RepoSettingsView>('PUT', r(repo, '/settings'), body),
  /** the publish workflow's settings and effective mode (docs/publish.md) */
  getPublishSettings: (repo: string) => req<PublishSettingsView>('GET', r(repo, '/publish/settings')),
  /** a chat message published as `reports/<date>-<slug>/` (the publish workflow starts) */
  publishReport: (repo: string, title: string, markdown: string) =>
    req<PublishCreated>('POST', r(repo, '/publish/report'), { title, markdown, publish: true }),
  /** the same message as one HTML file */
  downloadReport: async (repo: string, title: string, markdown: string): Promise<{ blob: Blob; filename: string }> => {
    const res = await ownerFetch(r(repo, '/publish/report'), {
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
  /** machine + repo checks */
  getDoctor: (repo: string) => req<DoctorReport>('GET', r(repo, '/doctor')),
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
}

/** Query keys; every repo-scoped key starts with `['repo', repo]` (see `./index.ts`). */
export const settingsKeys = {
  globalSettings: ['global-settings'] as const,
  machineDoctor: ['machine-doctor'] as const,
  chatStatus: ['chat-status'] as const,
  update: ['update'] as const,
  owner: ['owner'] as const,
  settings: (repo: string) => ['repo', repo, 'settings'] as const,
  doctor: (repo: string) => ['repo', repo, 'doctor'] as const,
  publishSettings: (repo: string) => ['repo', repo, 'publish-settings'] as const,
  riskRules: (repo: string) => ['repo', repo, 'risk-rules'] as const,
  // phase 6
  profile: (repo: string) => ['repo', repo, 'profile'] as const,
  envCandidates: (repo: string) => ['repo', repo, 'env'] as const,
}
