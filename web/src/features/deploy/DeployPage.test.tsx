import { screen, waitFor, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { beforeEach, describe, expect, it, vi } from 'vitest'
import { renderApp, stubMatchMedia } from '@/features/repos/testUtils'
import { api } from '@/lib/api/client'
import type { DeployCommit, DeployJob, DeployManagerView, DeployedCommit } from '@/lib/api/types'
import DeployPage from './DeployPage'

vi.mock('@/components/site-header', () => ({ SiteHeader: () => null }))
vi.mock('@/lib/api/client', async (orig) => {
  const mod = await orig<typeof import('@/lib/api/client')>()
  return { ...mod, api: { getDeploy: vi.fn(), deployRollback: vi.fn(), listRepos: vi.fn(), getAttention: vi.fn() } }
})
const m = api as unknown as Record<string, ReturnType<typeof vi.fn>>

const commit = (n: number, over: Partial<DeployCommit> = {}): DeployCommit => ({
  sha: `${n}`.repeat(40), subject: `Change ${n} (#${100 + n})`, at: '2026-01-01T00:00:00+00:00', ticket: n, pr: 100 + n, in_prod: false, verified: false, ...over,
})
const deployed = (n: number, over: Partial<DeployedCommit> = {}): DeployedCommit => ({
  sha: `${n}`.repeat(40), subject: `Change ${n} (#${100 + n})`, at: '2026-01-01T00:00:00+00:00', source: 'deploy', release: 'r1', job: '', commits: 1, ...over,
})
const job = (over: Partial<DeployJob> = {}): DeployJob => ({
  id: '20260101T000000Z', kind: 'deploy', state: 'running', phase: 'deploy', sha: '3'.repeat(40), started_at: '', finished_at: null, summary: '', log: '',
  smoke: null, smoke_ok: null, release: '', rollback_suggested: false, rollback_to: null, rolled_back: false, ...over,
})
const view = (over: Partial<DeployManagerView> = {}): DeployManagerView => ({
  configured: true, problems: [], settings_link: '', sandbox_configured: true, sandboxes: [], default_sandbox: '', deploys_paused: false, base: 'main', in_prod_sha: '1'.repeat(40),
  last_deployed: deployed(1), deployments: [deployed(1)], commits: [commit(3), commit(2)], job: null, locked: false, ...over,
})

beforeEach(() => {
  vi.resetAllMocks()
  stubMatchMedia()
  m.listRepos.mockResolvedValue({ repos: [] })
  m.getAttention.mockResolvedValue({ items: [], counts: { total: 0, by_kind: {}, by_repo: {} } })
})

const open = () => renderApp(<DeployPage />, { path: '/r/test/deploy', route: '/r/:repo/deploy' })

describe('DeployPage', () => {
  it('shows the last deployed commit as history and lists only the commits after it', async () => {
    m.getDeploy.mockResolvedValue(view())
    open()
    const last = await screen.findByTestId('deploy-last')
    expect(last).toHaveTextContent('Change 1')
    expect(within(last).queryByRole('radio')).toBeNull() // history: not selectable
    expect(screen.getAllByRole('radio').map((r) => r.getAttribute('aria-label'))).toEqual([expect.stringContaining('Change 3'), expect.stringContaining('Change 2')])
    expect(screen.queryByTestId('deploy-commit-1111111')).toBeNull()
  })

  it('labels a commit that was marked as deployed by hand', async () => {
    m.getDeploy.mockResolvedValue(view({ last_deployed: deployed(1, { source: 'manual' }) }))
    open()
    expect(await screen.findByTestId('deploy-manual')).toHaveTextContent('Marked as deployed')
  })

  it('marks the starting point and picks the newest commit by default; Review links to its deployment page', async () => {
    m.getDeploy.mockResolvedValue(view({ last_deployed: deployed(1, { source: 'baseline' }) }))
    open()
    expect(await screen.findByTestId('deploy-baseline')).toBeInTheDocument()
    expect(screen.getByRole('radio', { name: /Change 3/ })).toBeChecked()
    expect(screen.getByTestId('deploy-continue')).toHaveAttribute('href', `/r/test/deploy/${'3'.repeat(40)}`)
    await userEvent.click(screen.getByRole('radio', { name: /Change 2/ }))
    expect(screen.getByTestId('deploy-continue')).toHaveAttribute('href', `/r/test/deploy/${'2'.repeat(40)}`)
  })

  it('says so when nothing is waiting to be deployed', async () => {
    m.getDeploy.mockResolvedValue(view({ commits: [] }))
    open()
    expect(await screen.findByTestId('deploy-empty')).toBeInTheDocument()
    expect(screen.queryByTestId('deploy-continue')).toBeNull()
  })

  it('names the job that holds the sandbox while a verify waits, and keeps the old text without a name', async () => {
    const waiting = job({ kind: 'verify', phase: 'waiting', sandbox_name: 'local' })
    const box = { name: 'local', kind: 'local' as const, url: '', default: true, status: 'busy' as const, problems: [], last_job: null }
    m.getDeploy.mockResolvedValue(view({ locked: true, job: waiting, sandboxes: [{ ...box, held_by: { holder: 'verify job 12', kind: 'verify', sha: '', started_at: '' } }] }))
    const { unmount } = open()
    expect((await screen.findByTestId('deploy-job-running')).textContent).toBe('Waiting for sandbox local: verify job 12 is using it…')
    unmount()
    m.getDeploy.mockResolvedValue(view({ locked: true, job: waiting, sandboxes: [{ ...box, held_by: null }] }))
    open()
    expect((await screen.findByTestId('deploy-job-running')).textContent).toBe('Waiting for sandbox local: another job is using it…')
  })

  it('is locked to the running deploy: no other pick', async () => {
    m.getDeploy.mockResolvedValue(view({ locked: true, job: job({ sha: '2'.repeat(40) }) }))
    open()
    expect(await screen.findByTestId('deploy-locked')).toBeInTheDocument()
    expect(screen.getByRole('radio', { name: /Change 2/ })).toBeChecked()
    expect(screen.getByRole('radio', { name: /Change 3/ })).toBeDisabled()
    expect(screen.getByTestId('deploy-job-running')).toBeInTheDocument()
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

  it('shows a failed rollback in the panel, keeps the typed release, and uses the shared input', async () => {
    m.getDeploy.mockResolvedValue(view({
      job: job({ state: 'failed', release: 'r3', summary: 'Deployed, but the smoke tests failed', rollback_suggested: true, rollback_to: 'r2' }),
    }))
    m.deployRollback.mockRejectedValue(new Error('prod did not answer'))
    open()
    const input = await screen.findByLabelText(/to confirm the rollback/)
    expect(input).toHaveAttribute('data-slot', 'input')
    await userEvent.type(input, 'r2')
    await userEvent.click(screen.getByTestId('deploy-rollback-go'))
    expect(await screen.findByTestId('deploy-rollback-error')).toHaveTextContent('prod did not answer')
    expect(within(screen.getByTestId('deploy-rollback')).getByTestId('deploy-rollback-error')).toBeInTheDocument()
    expect(input).toHaveValue('r2')
  })
})
