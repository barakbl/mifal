import type {
  DeployAgentResult,
  DeployAgentTask,
  DeployChatMessage,
  DeployJob,
  DeployMergedView,
  MergedAction,
  DeployManagerView,
  DeployRelease,
  DeployedCommit,
  ProdActionResult,
  ProdSetupApplyRequest,
  ProdSetupApplyResult,
  ProdSetupChatRequest,
  ProdSetupChatResponse,
  ProdStatus,
  ProdVerifyMode,
  ProdVerifySettings,
  SmokeCardView,
  SmokeRunView,
  TogglesSetupReveal,
  TogglesSetupView,
} from '../types'
import { enc, r, req } from './http'

export const prodApi = {
  getProdVerify: (repo: string, workflow: string) => req<ProdVerifySettings>('GET', r(repo, `/workflows/${workflow}/prod-verify`)),
  setProdVerify: (repo: string, workflow: string, mode: ProdVerifyMode) =>
    req<ProdVerifySettings>('PUT', r(repo, `/workflows/${workflow}/prod-verify`), { mode }),
  /** Deploy all merged: what the one button would ship (never runs deploy.sh) */
  getDeployMerged: (repo: string) => req<DeployMergedView>('GET', r(repo, '/deploy/merged')),
  /** `expect` is the list the person saw; `confirm` is "yes" when mifal cannot tell what is live */
  deployMerged: (repo: string, expect: string, confirm = '') =>
    req<{ id: string; sha: string; tickets: number[] }>('POST', r(repo, '/deploy/merged'), { expect, confirm }),
  decideDeployMerged: (repo: string, deploy: string, action: MergedAction, fixTicket: number | null) =>
    req<{ deploy: string; action: MergedAction; fix_ticket: number | null }>('POST', r(repo, '/deploy/merged/decision'), { deploy, action, fix_ticket: fixTicket, confirm: true }),
  /** URL of a file of a manual smoke run (smoke.json, an artifact) */
  smokeRunFileUrl: (repo: string, id: string, name: string) =>
    r(repo, `/prod/smoke/runs/${enc(id)}/files/${name.split('/').map(enc).join('/')}`),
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
  startDeploy: (repo: string, sha: string, exclude: string[] = [], confirm = '', confirmLive = '') => req<DeployJob>('POST', r(repo, '/deploy/deploy'), { sha, exclude, confirm, confirm_live: confirmLive }),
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
  prodSetupChat: (repo: string, body: ProdSetupChatRequest) => req<ProdSetupChatResponse>('POST', r(repo, '/prod/setup/chat'), body),
  prodSetupApply: (repo: string, body: ProdSetupApplyRequest) => req<ProdSetupApplyResult>('POST', r(repo, '/prod/setup/apply'), body),
  prodRestore: (repo: string, release: string, confirm: string) => req<ProdActionResult>('POST', r(repo, '/prod/restore'), { release, confirm }),
}

/** Query keys; every repo-scoped key starts with `['repo', repo]` (see `./index.ts`). */
export const prodKeys = {
  prodVerify: (repo: string, id: string) => ['repo', repo, 'workflow', id, 'prod-verify'] as const,
  prod: (repo: string) => ['repo', repo, 'prod'] as const,
  togglesSetup: (repo: string) => ['repo', repo, 'prod', 'toggles-setup'] as const,
  deploy: (repo: string) => ['repo', repo, 'deploy'] as const,
  deployRelease: (repo: string, sha: string) => ['repo', repo, 'deploy', 'release', sha] as const,
  smokeCard: (repo: string) => ['repo', repo, 'prod', 'smoke'] as const,
  smokeRun: (repo: string, id: string) => ['repo', repo, 'prod', 'smoke', 'run', id] as const,
}
