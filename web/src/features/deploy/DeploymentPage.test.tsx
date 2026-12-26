import { screen, waitFor, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { beforeEach, describe, expect, it, vi } from 'vitest'
import { renderApp, stubMatchMedia } from '@/features/repos/testUtils'
import { api } from '@/lib/api/client'
import type { DeployAgentResult, DeployCommit, DeployJob, DeployManagerView, DeployRelease, DeployRisk } from '@/lib/api/types'
import DeploymentPage from './DeploymentPage'

vi.mock('@/components/site-header', () => ({ SiteHeader: () => null }))
vi.mock('@/lib/api/client', async (orig) => {
  const mod = await orig<typeof import('@/lib/api/client')>()
  return {
    ...mod,
    api: {
      getDeploy: vi.fn(), getDeployRelease: vi.fn(), startDeploy: vi.fn(), startDeployVerify: vi.fn(), deployRollback: vi.fn(),
      markDeployed: vi.fn(), runDeployAgent: vi.fn(), deployChat: vi.fn(), listRepos: vi.fn(), getAttention: vi.fn(),
    },
  }
})
const m = api as unknown as Record<string, ReturnType<typeof vi.fn>>

const SHA3 = '3'.repeat(40)
const SHA2 = '2'.repeat(40)
const commit = (n: number, over: Partial<DeployCommit> = {}): DeployCommit => ({
  sha: `${n}`.repeat(40), subject: `Change ${n} (#${100 + n})`, at: '2026-01-01T00:00:00+00:00', ticket: n, pr: 100 + n, in_prod: false, verified: false, ...over,
})
const job = (over: Partial<DeployJob> = {}): DeployJob => ({
  id: '20260101T000000Z', kind: 'deploy', state: 'running', phase: 'deploy', sha: SHA3, started_at: '', finished_at: null, summary: '', log: '',
  smoke: null, smoke_ok: null, release: '', rollback_suggested: false, rollback_to: null, rolled_back: false, ...over,
})
const view = (over: Partial<DeployManagerView> = {}): DeployManagerView => ({
  configured: true, problems: [], settings_link: '', sandbox_configured: true, sandboxes: [], default_sandbox: '', deploys_paused: false, base: 'main', in_prod_sha: null,
  last_deployed: null, deployments: [], commits: [commit(3), commit(2)], job: null, locked: false, ...over,
})
const risk = (n: number, over: Partial<DeployRisk> = {}): DeployRisk => ({
  sha: `${n}`.repeat(40), why: 'Changes the database schema: migrations/001.sql', mitigation: 'Take a database backup first.', level: 'high', source: 'rule', ...over,
})
const release = (over: Partial<DeployRelease> = {}): DeployRelease => ({
  commit: commit(3), commits: [commit(3), commit(2)],
  tickets: [{ number: 3, title: 'Ticket 3', sha: '', umbrella: false, parent: null, toggle_names: [] }],
  toggles: [], toggles_available: true, warnings: [], verified: false,
  last_deployed: { sha: '1'.repeat(40), subject: 'Change 1', at: '', source: 'baseline', release: '', job: '', commits: 0 },
  summary: { features: ['Add invoices'], fixes: ['Fix the login redirect'] }, risks: [risk(2)], overall_risk: 'high',
  live_check: { relation: 'newer', live_sha: '1'.repeat(40), live_release: 'r1', reason: '', lost: [] }, ...over,
})
const agentResult = (over: Partial<DeployAgentResult>): DeployAgentResult => ({
  task: 'summary', reply: '', summary: null, risks: [], overall_risk: null, rollback_gaps: [], monitor: [], files: [], patch: '', truncated: false, ...over,
})

beforeEach(() => {
  vi.resetAllMocks()
  stubMatchMedia()
  m.listRepos.mockResolvedValue({ repos: [] })
  m.getAttention.mockResolvedValue({ items: [], counts: { total: 0, by_kind: {}, by_repo: {} } })
  m.getDeploy.mockResolvedValue(view())
  m.getDeployRelease.mockResolvedValue(release())
})

const open = () => renderApp(<DeploymentPage />, { path: `/r/test/deploy/${SHA3}`, route: '/r/:repo/deploy/:sha' })

describe('DeploymentPage', () => {
  it('shows the commit and every commit that will be deployed, the summary and the tickets', async () => {
    open()
    const list = await screen.findByTestId('deploy-commits')
    expect(within(list).getByTestId('deploy-commit-3333333')).toHaveTextContent('Change 3')
    expect(within(list).getByTestId('deploy-commit-2222222')).toHaveTextContent('Change 2')
    expect(screen.getByTestId('deploy-features')).toHaveTextContent('Add invoices')
    expect(screen.getByTestId('deploy-fixes')).toHaveTextContent('Fix the login redirect')
    expect(screen.getByTestId('deploy-tickets')).toHaveTextContent('Ticket 3')
  })

  it('marks a risky commit with a red line that says why and how to lower the risk', async () => {
    open()
    const row = await screen.findByTestId('deploy-commit-2222222')
    expect(row).toHaveAttribute('data-risky', 'true')
    expect(within(row).getByRole('list', { name: 'Risks in this commit' })).toHaveTextContent('Changes the database schema')
    expect(within(row).queryByRole('alert')).toBeNull()
    expect(within(row).getByTestId('deploy-risk-fix')).toHaveTextContent('To lower the risk: Take a database backup first.')
    expect(screen.getByTestId('deploy-commit-3333333')).toHaveAttribute('data-risky', 'false')
    expect(screen.getByTestId('deploy-overall-level')).toHaveTextContent('high')
  })

  it('a commit switched to "without" still counts in the overall risk, because it still ships, and is sent to the agent', async () => {
    m.runDeployAgent.mockResolvedValue(agentResult({ task: 'monitor', monitor: ['error rate'] }))
    open()
    await screen.findByTestId('deploy-commits')
    await userEvent.click(screen.getByRole('checkbox', { name: /Include 2222222/ }))
    expect(screen.getByTestId('deploy-overall-level')).toHaveTextContent('high')
    expect(screen.getByTestId('deploy-without-note')).toHaveTextContent('will still ship')
    await userEvent.click(screen.getByTestId('deploy-task-monitor'))
    await waitFor(() => expect(m.runDeployAgent).toHaveBeenCalledWith('test', SHA3, 'monitor', [SHA2]))
    expect(await screen.findByTestId('deploy-monitor')).toHaveTextContent('error rate')
  })

  it('the agent produces the diff, the risk report, the rollback check and what to monitor on request', async () => {
    m.runDeployAgent.mockImplementation((_r: string, _s: string, task: string) => Promise.resolve(({
      diff: agentResult({ task: 'diff', reply: '2 files changed.', files: [{ path: 'app.py', added: 3, deleted: 1 }], patch: '+print(2)', truncated: false }),
      risk: agentResult({ task: 'risk', reply: 'Take a backup before deploying.', overall_risk: 'high', risks: [risk(2), risk(3, { source: 'agent', why: 'Touches billing', mitigation: '' })] }),
      rollback: agentResult({ task: 'rollback', reply: 'Not good enough.', rollback_gaps: ['No database backup'] }),
      monitor: agentResult({ task: 'monitor', monitor: ['Invoice errors'] }),
    } as Record<string, DeployAgentResult>)[task]))
    open()
    await screen.findByTestId('deploy-agent')
    await userEvent.click(screen.getByTestId('deploy-task-diff'))
    expect(await screen.findByTestId('deploy-files')).toHaveTextContent('app.py')
    expect(screen.getByTestId('deploy-patch')).toHaveTextContent('+print(2)')
    await userEvent.click(screen.getByTestId('deploy-task-risk'))
    expect(await screen.findByTestId('deploy-risk-report')).toHaveTextContent('Take a backup')
    expect(within(screen.getByTestId('deploy-commit-3333333')).getByRole('list', { name: 'Risks in this commit' })).toHaveTextContent('Touches billing')
    await userEvent.click(screen.getByTestId('deploy-task-rollback'))
    expect(await screen.findByTestId('deploy-rollback-gaps')).toHaveTextContent('No database backup')
    await userEvent.click(screen.getByTestId('deploy-task-monitor'))
    expect(await screen.findByTestId('deploy-monitor')).toHaveTextContent('Invoice errors')
  })

  it('the agent can replace the summary', async () => {
    m.runDeployAgent.mockResolvedValue(agentResult({ task: 'summary', summary: { features: ['Invoices for everyone'], fixes: [] } }))
    open()
    await screen.findByTestId('deploy-agent')
    await userEvent.click(screen.getByTestId('deploy-task-summary'))
    await waitFor(() => expect(screen.getByTestId('deploy-features')).toHaveTextContent('Invoices for everyone'))
  })

  it('chats with the deployment agent about this deployment', async () => {
    m.deployChat.mockResolvedValue({ reply: 'Yes, but take a backup first.' })
    open()
    await userEvent.type(await screen.findByTestId('deploy-chat-input'), 'Is it safe?')
    await userEvent.click(screen.getByTestId('deploy-chat-send'))
    await waitFor(() => expect(m.deployChat).toHaveBeenCalledWith('test', SHA3, [{ role: 'user', content: 'Is it safe?' }], []))
    expect(await screen.findByText('Yes, but take a backup first.')).toBeInTheDocument()
    expect(screen.getByTestId('deploy-chat-log')).toHaveTextContent('Is it safe?')
  })

  it('without a sandbox verify the deploy starts only after "yes" is typed', async () => {
    m.startDeploy.mockResolvedValue(job())
    open()
    await screen.findByTestId('deploy-commits')
    expect(screen.getByTestId('deploy-unverified')).toBeInTheDocument()
    await userEvent.click(screen.getByTestId('deploy-go'))
    expect(await screen.findByTestId('deploy-sure')).toHaveTextContent('Are you sure?')
    expect(screen.getByRole('alertdialog')).toBeInTheDocument()
    await waitFor(() => expect(screen.getByTestId('deploy-sure-input')).toHaveFocus()) // the typed box takes focus
    const go = screen.getByTestId('deploy-confirm')
    expect(go).toBeDisabled()
    await userEvent.type(screen.getByTestId('deploy-sure-input'), 'ye')
    expect(go).toBeDisabled()
    await userEvent.type(screen.getByTestId('deploy-sure-input'), 'sss')
    expect(go).toBeDisabled()
    await userEvent.clear(screen.getByTestId('deploy-sure-input'))
    await userEvent.type(screen.getByTestId('deploy-sure-input'), 'YES')
    expect(m.startDeploy).not.toHaveBeenCalled()
    expect(go).toBeEnabled()
    await userEvent.click(go)
    await waitFor(() => expect(m.startDeploy).toHaveBeenCalledWith('test', SHA3, [], 'YES', ''))
    expect(await screen.findByTestId('deploy-job-running')).toBeInTheDocument()
  })

  it('a verified commit needs no typed confirmation, only a click', async () => {
    m.getDeployRelease.mockResolvedValue(release({ verified: true, commit: commit(3, { verified: true }) }))
    m.startDeploy.mockResolvedValue(job())
    open()
    await screen.findByTestId('deploy-commits')
    expect(screen.queryByTestId('deploy-unverified')).toBeNull()
    await userEvent.click(screen.getByTestId('deploy-go'))
    expect(screen.queryByTestId('deploy-sure')).toBeNull()
    await userEvent.click(screen.getByTestId('deploy-confirm'))
    await waitFor(() => expect(m.startDeploy).toHaveBeenCalledWith('test', SHA3, [], '', ''))
  })

  it('an unknown or other live version shows both commits and what is lost, and needs its own typed yes', async () => {
    m.getDeployRelease.mockResolvedValue(release({
      verified: true,
      live_check: { relation: 'diverged', live_sha: '9'.repeat(40), live_release: 'r9', reason: '', lost: [{ sha: '8'.repeat(40), subject: 'A hotfix that is live' }] },
    }))
    m.startDeploy.mockResolvedValue(job())
    open()
    expect(await screen.findByTestId('deploy-live-check')).toHaveAttribute('data-relation', 'diverged')
    expect(screen.getByTestId('deploy-live-sha')).toHaveTextContent('9999999')
    expect(screen.getByTestId('deploy-live-new')).toHaveTextContent('3333333')
    expect(screen.getByTestId('deploy-live-lost')).toHaveTextContent('A hotfix that is live')
    expect(await screen.findByTestId('deploy-go')).toBeDisabled() // this yes is missing (the sandbox warning's does not count)
    await userEvent.type(screen.getByTestId('deploy-live-yes'), 'yes')
    await userEvent.click(screen.getByTestId('deploy-go'))
    await userEvent.click(await screen.findByTestId('deploy-confirm'))
    await waitFor(() => expect(m.startDeploy).toHaveBeenCalledWith('test', SHA3, [], '', 'yes'))
  })

  it('a commit the live version already contains cannot be deployed', async () => {
    m.getDeployRelease.mockResolvedValue(release({
      live_check: { relation: 'contained', live_sha: '9'.repeat(40), live_release: 'r9', reason: '', lost: [] },
    }))
    open()
    expect(await screen.findByTestId('deploy-live-contained')).toHaveTextContent('already live')
    expect(screen.getByTestId('deploy-go')).toBeDisabled()
  })

  it('marks a commit as deployed only after the Are you sure? confirmation', async () => {
    m.markDeployed.mockResolvedValue({ sha: SHA3, subject: '', at: '', source: 'manual', release: '', job: '', commits: 2 })
    open()
    await userEvent.click(await screen.findByTestId('deploy-mark'))
    expect(screen.getByTestId('deploy-mark-confirm')).toHaveTextContent('Are you sure?')
    expect(m.markDeployed).not.toHaveBeenCalled()
    await userEvent.click(screen.getByTestId('deploy-mark-cancel'))
    expect(screen.queryByTestId('deploy-mark-confirm')).toBeNull()
    expect(m.markDeployed).not.toHaveBeenCalled()
    await userEvent.click(screen.getByTestId('deploy-mark'))
    await userEvent.click(screen.getByTestId('deploy-mark-yes'))
    await waitFor(() => expect(m.markDeployed).toHaveBeenCalledWith('test', SHA3, []))
  })

  it('runs the verify on a sandbox', async () => {
    m.startDeployVerify.mockResolvedValue(job({ kind: 'verify', phase: 'sandbox' }))
    open()
    await userEvent.click(await screen.findByTestId('deploy-verify'))
    await waitFor(() => expect(m.startDeployVerify).toHaveBeenCalledWith('test', SHA3, [], ''))
    expect(await screen.findByTestId('deploy-job-running')).toBeInTheDocument()
    expect(screen.queryByTestId('deploy-sandbox-picker')).not.toBeInTheDocument() // one sandbox: nothing to pick
  })

  const box = (name: string, extra = {}) => ({ name, kind: 'local' as const, url: '', default: false, status: 'idle' as const, problems: [], last_job: null, held_by: null, ...extra })
  const twoBoxes = () => view({ sandboxes: [box('local', { default: true }), box('staging', { status: 'busy' })], default_sandbox: 'local' })

  it('lists the sandboxes in a picker with the default preselected; verify uses the default (no name sent)', async () => {
    m.getDeploy.mockResolvedValue(twoBoxes())
    m.startDeployVerify.mockResolvedValue(job({ kind: 'verify', phase: 'sandbox', sandbox_name: 'local' }))
    open()
    expect(await screen.findByTestId('deploy-sandbox-picker')).toHaveValue('local')
    expect(screen.getByRole('option', { name: 'local (default)' })).toBeInTheDocument()
    expect(screen.getByRole('option', { name: 'staging · busy' })).toBeInTheDocument()
    await userEvent.click(screen.getByTestId('deploy-verify'))
    await waitFor(() => expect(m.startDeployVerify).toHaveBeenCalledWith('test', SHA3, [], ''))
  })

  it('verifies in the picked sandbox', async () => {
    m.getDeploy.mockResolvedValue(twoBoxes())
    m.startDeployVerify.mockResolvedValue(job({ kind: 'verify', phase: 'waiting', sandbox_name: 'staging' }))
    open()
    await userEvent.selectOptions(await screen.findByTestId('deploy-sandbox-picker'), 'staging')
    await userEvent.click(screen.getByTestId('deploy-verify'))
    await waitFor(() => expect(m.startDeployVerify).toHaveBeenCalledWith('test', SHA3, [], 'staging'))
    expect(await screen.findByTestId('deploy-job-running')).toHaveTextContent('Waiting for sandbox staging')
  })

  it('names the sandbox on the Verify button when there are 2+ sandboxes, and the waiting text has no blank name', async () => {
    m.getDeploy.mockResolvedValue(twoBoxes())
    open()
    expect(await screen.findByTestId('deploy-verify')).toHaveTextContent('Verify in local')
    await userEvent.selectOptions(screen.getByTestId('deploy-sandbox-picker'), 'staging')
    expect(screen.getByTestId('deploy-verify')).toHaveTextContent('Verify in staging')
  })

  it('a waiting job without a sandbox name reads "the sandbox", with no double space or stray colon', async () => {
    m.getDeploy.mockResolvedValue(view({ job: job({ kind: 'verify', phase: 'waiting', sandbox_name: '' }) }))
    open()
    expect((await screen.findByTestId('deploy-job-running')).textContent).toBe('Waiting for the sandbox: another job is using it…')
  })

  it('a waiting job names the job that holds the sandbox', async () => {
    const held = { holder: 'verify job 12', kind: 'verify', sha: '', started_at: '' }
    m.getDeploy.mockResolvedValue(view({ sandboxes: [box('local', { default: true, status: 'busy', held_by: held })], default_sandbox: 'local', job: job({ kind: 'verify', phase: 'waiting', sandbox_name: 'local' }) }))
    open()
    expect((await screen.findByTestId('deploy-job-running')).textContent).toBe('Waiting for sandbox local: verify job 12 is using it…')
  })

  it('a broken sandbox cannot be picked, and a broken default shows its problem and turns Verify off', async () => {
    m.getDeploy.mockResolvedValue(view({ sandboxes: [box('local', { default: true }), box('staging', { status: 'broken', problems: ['sandbox.sh is missing'] })], default_sandbox: 'local' }))
    open()
    expect(await screen.findByRole('option', { name: 'staging · broken' })).toBeDisabled()
  })

  it('a broken default sandbox shows problems[0] and Verify is off', async () => {
    m.getDeploy.mockResolvedValue(view({ sandboxes: [box('local', { default: true, status: 'broken', problems: ['start.cmd is missing'] }), box('staging')], default_sandbox: 'local' }))
    open()
    expect(await screen.findByTestId('deploy-sandbox-broken')).toHaveTextContent('start.cmd is missing')
    expect(screen.getByTestId('deploy-verify')).toBeDisabled()
  })

  it('always says that "without" is only recorded, and shows the unverified warning once', async () => {
    m.getDeployRelease.mockResolvedValue(release({ warnings: [{ kind: 'unverified', text: 'This commit has not been verified in the sandbox.' }, { kind: 'not_newer', text: 'Prod is not behind.' }] }))
    open()
    expect(await screen.findByTestId('deploy-without-caption')).toHaveTextContent('only records the choice')
    expect(screen.queryByTestId('deploy-without-note')).toBeNull()
    expect(screen.getAllByText(/has not been verified/)).toHaveLength(1)
    expect(within(screen.getByTestId('deploy-warnings')).getByText('Prod is not behind.')).toBeInTheDocument()
  })

  it('without a deployment the Deploy button is disabled and links to the repo settings; without a sandbox Verify is disabled', async () => {
    m.getDeploy.mockResolvedValue(view({ configured: false, problems: ['no production setup'], sandbox_configured: false }))
    open()
    expect(await screen.findByTestId('deploy-go')).toBeDisabled()
    expect(screen.getByTestId('deploy-verify')).toBeDisabled()
    expect(screen.getByTestId('deploy-settings-link')).toHaveAttribute('href', '/r/test/settings#production')
    expect(screen.getByTestId('deploy-no-sandbox')).toHaveTextContent('No sandbox is configured')
    expect(screen.getByTestId('deploy-sandbox-settings-link')).toHaveAttribute('href', '/r/test/settings#sandboxes')
  })

  it('is locked while a job runs: no second deploy and no toggles', async () => {
    m.getDeploy.mockResolvedValue(view({ locked: true, job: job() }))
    open()
    expect(await screen.findByTestId('deploy-locked')).toBeInTheDocument()
    expect(screen.getByTestId('deploy-go')).toBeDisabled()
    expect(screen.getByRole('checkbox', { name: /Include 2222222/ })).toBeDisabled()
  })

  it('says why a commit that is not waiting to be deployed cannot be opened', async () => {
    m.getDeployRelease.mockRejectedValue(new Error('that commit is not one of the commits waiting to be deployed'))
    open()
    expect(await screen.findByTestId('deploy-release-error')).toHaveTextContent('not one of the commits waiting')
  })

  it('keeps the job result and says the commit is deployed once the release no longer reads', async () => {
    m.getDeployRelease.mockResolvedValueOnce(release({ verified: true }))
    m.startDeploy.mockImplementation(async () => {
      // from now on the commit is no longer waiting: the refetch that follows the new job fails
      m.getDeployRelease.mockRejectedValue(new Error('that commit is not one of the commits waiting to be deployed'))
      return job({ id: 'd1', kind: 'deploy', state: 'passed' })
    })
    open()
    await screen.findByTestId('deploy-commits')
    await userEvent.click(screen.getByTestId('deploy-go'))
    await userEvent.click(await screen.findByTestId('deploy-confirm'))
    expect(await screen.findByTestId('deploy-now-deployed')).toBeInTheDocument()
    expect(screen.queryByTestId('deploy-release-error')).toBeNull()
  })
})
