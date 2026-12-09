import { screen, waitFor, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { beforeEach, describe, expect, it, vi } from 'vitest'
import { renderApp, stubMatchMedia } from '@/features/repos/testUtils'
import { api } from '@/lib/api/client'
import type { DeployCommit, DeployJob, DeployManagerView, DeployRelease } from '@/lib/api/types'
import DeployPage from './DeployPage'

vi.mock('@/components/site-header', () => ({ SiteHeader: () => null }))
vi.mock('@/lib/api/client', async (orig) => {
  const mod = await orig<typeof import('@/lib/api/client')>()
  return {
    ...mod,
    api: { getDeploy: vi.fn(), getDeployRelease: vi.fn(), startDeploy: vi.fn(), startDeployVerify: vi.fn(), deployRollback: vi.fn(), listRepos: vi.fn(), getAttention: vi.fn() },
  }
})
const m = api as unknown as Record<string, ReturnType<typeof vi.fn>>

const commit = (n: number, over: Partial<DeployCommit> = {}): DeployCommit => ({
  sha: `${n}`.repeat(40), subject: `Change ${n} (#${100 + n})`, at: '2026-01-01T00:00:00+00:00', ticket: n, pr: 100 + n, in_prod: false, verified: false, ...over,
})
const job = (over: Partial<DeployJob> = {}): DeployJob => ({
  id: '20260101T000000Z', kind: 'deploy', state: 'running', phase: 'deploy', sha: '3'.repeat(40), started_at: '', finished_at: null, summary: '', log: '',
  smoke: null, smoke_ok: null, release: '', rollback_suggested: false, rollback_to: null, rolled_back: false, ...over,
})
const view = (over: Partial<DeployManagerView> = {}): DeployManagerView => ({
  configured: true, problems: [], settings_link: '', sandbox_configured: true, deploys_paused: false, base: 'main', in_prod_sha: '1'.repeat(40),
  commits: [commit(3), commit(2), commit(1, { in_prod: true })], job: null, locked: false, ...over,
})
const release = (n: number, over: Partial<DeployRelease> = {}): DeployRelease => ({
  commit: commit(n), commits: [commit(n)], tickets: [{ number: n, title: `Ticket ${n}`, sha: '', umbrella: false, parent: 9, toggle_names: [] }],
  toggles: [{ name: 'new_thing', state: 'on', ticket: n, in_release: true }, { name: 'other', state: 'off', ticket: null, in_release: false }],
  toggles_available: true, warnings: [{ kind: 'unverified', text: 'This commit has not been verified in the sandbox.' }], verified: false, ...over,
})

beforeEach(() => {
  vi.resetAllMocks()
  stubMatchMedia()
  m.listRepos.mockResolvedValue({ repos: [] })
  m.getAttention.mockResolvedValue({ items: [], counts: { total: 0, by_kind: {}, by_repo: {} } })
  m.getDeployRelease.mockImplementation((_r: string, sha: string) => Promise.resolve(release(Number(sha[0]))))
})

const open = () => renderApp(<DeployPage />, { path: '/r/test/deploy', route: '/r/:repo/deploy' })

describe('DeployPage', () => {
  it('lists the commits, marks the ones in prod and shows the release of the newest one not in prod', async () => {
    m.getDeploy.mockResolvedValue(view())
    open()
    expect(await screen.findByTestId('deploy-commit-3333333')).toBeInTheDocument()
    expect(within(screen.getByTestId('deploy-commit-1111111')).getByTestId('deploy-in-prod')).toBeInTheDocument()
    expect(within(screen.getByTestId('deploy-commit-3333333')).queryByTestId('deploy-in-prod')).toBeNull()
    expect(await screen.findByTestId('deploy-tickets')).toHaveTextContent('Ticket 3')
    expect(screen.getByTestId('deploy-toggle-new_thing')).toHaveTextContent('On')
    expect(screen.getByTestId('deploy-toggle-other')).toHaveTextContent('Off')
    expect(screen.getByTestId('deploy-warnings')).toHaveTextContent('not been verified')
  })

  it('selecting another commit loads its release', async () => {
    m.getDeploy.mockResolvedValue(view())
    open()
    await userEvent.click(await screen.findByRole('radio', { name: /Change 2/ }))
    await waitFor(() => expect(m.getDeployRelease).toHaveBeenCalledWith('test', '2'.repeat(40)))
    expect(await screen.findByTestId('deploy-tickets')).toHaveTextContent('Ticket 2')
  })

  it('shows the warnings of a partial umbrella and a note when toggle state is unavailable', async () => {
    m.getDeploy.mockResolvedValue(view())
    m.getDeployRelease.mockResolvedValue(release(3, {
      toggles: [], toggles_available: false,
      warnings: [{ kind: 'partial_umbrella', text: 'Only part of umbrella #9 is included (1 of 2 sub-tickets).' }],
    }))
    open()
    expect(await screen.findByTestId('deploy-warnings')).toHaveTextContent('Only part of umbrella #9')
    expect(screen.getByTestId('deploy-toggles-unavailable')).toBeInTheDocument()
  })

  it('deploys the selected commit after a confirm click, without a verify', async () => {
    m.getDeploy.mockResolvedValue(view())
    m.startDeploy.mockResolvedValue(job())
    open()
    await screen.findByTestId('deploy-tickets')
    expect(screen.getByTestId('deploy-unverified')).toBeInTheDocument()
    await userEvent.click(screen.getByTestId('deploy-go'))
    expect(m.startDeploy).not.toHaveBeenCalled()
    await userEvent.click(screen.getByTestId('deploy-confirm'))
    await waitFor(() => expect(m.startDeploy).toHaveBeenCalledWith('test', '3'.repeat(40)))
    expect(await screen.findByTestId('deploy-job-running')).toBeInTheDocument()
  })

  it('without a deployment the Deploy button is disabled and links to the repo settings', async () => {
    m.getDeploy.mockResolvedValue(view({ configured: false, problems: ['no production setup'] }))
    open()
    expect(await screen.findByTestId('deploy-go')).toBeDisabled()
    expect(screen.getByTestId('deploy-settings-link')).toHaveAttribute('href', '/r/test/settings#production')
  })

  it('without a sandbox command Verify is disabled', async () => {
    m.getDeploy.mockResolvedValue(view({ sandbox_configured: false }))
    open()
    expect(await screen.findByTestId('deploy-verify')).toBeDisabled()
    expect(screen.getByTestId('deploy-no-sandbox')).toBeInTheDocument()
  })

  it('is locked to the running deploy: no second deploy, no other pick', async () => {
    m.getDeploy.mockResolvedValue(view({ locked: true, job: job({ sha: '2'.repeat(40) }) }))
    open()
    expect(await screen.findByTestId('deploy-locked')).toBeInTheDocument()
    expect(screen.getByTestId('deploy-go')).toBeDisabled()
    expect(screen.getByTestId('deploy-verify')).toBeDisabled()
    expect(screen.getByRole('radio', { name: /Change 2/ })).toBeChecked()
    expect(screen.getByRole('radio', { name: /Change 3/ })).toBeDisabled()
  })

  it('shows the failure log of a deploy that failed midway', async () => {
    m.getDeploy.mockResolvedValue(view({ job: job({ state: 'failed', summary: 'The deploy failed: migration error', log: 'boom: migration 42 failed' }) }))
    open()
    expect(await screen.findByTestId('deploy-job-summary')).toHaveTextContent('migration error')
    expect(screen.getByTestId('deploy-log')).toHaveTextContent('boom: migration 42 failed')
    expect(screen.getByTestId('deploy-log')).toHaveAttribute('open')
  })

  it('suggests a rollback after failed smoke tests and rolls back only after the release is typed', async () => {
    m.getDeploy.mockResolvedValue(view({
      job: job({ state: 'failed', release: 'r3', summary: 'Deployed, but the smoke tests failed', smoke_ok: false,
        smoke: { summary: { total: 3, passed: 1, failed: 2 }, errors: [] }, rollback_suggested: true, rollback_to: 'r2' }),
    }))
    m.deployRollback.mockResolvedValue(job({ state: 'failed', rolled_back: true, rollback_suggested: true, rollback_to: 'r2' }))
    open()
    expect(await screen.findByTestId('deploy-smoke')).toHaveTextContent('1/3 passed, 2 failed')
    expect(screen.getByTestId('deploy-rollback')).toHaveTextContent('Nothing was rolled back')
    const go = screen.getByTestId('deploy-rollback-go')
    expect(go).toBeDisabled()
    await userEvent.type(screen.getByLabelText(/to confirm the rollback/), 'r2')
    await userEvent.click(go)
    await waitFor(() => expect(m.deployRollback).toHaveBeenCalledWith('test', '20260101T000000Z', 'r2'))
  })
})
