import { screen, waitFor, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { beforeEach, describe, expect, it, vi } from 'vitest'
import { makeList, makeRepo, renderApp, stubMatchMedia } from '@/features/repos/testUtils'
import { api, HttpError } from '@/lib/api/client'
import type { DoctorReport, GlobalSettings } from '@/lib/api/types'
import GlobalSettingsPage from './GlobalSettingsPage'

vi.mock('sonner', () => ({ toast: { success: vi.fn(), error: vi.fn() } }))
vi.mock('@/components/site-header', () => ({ SiteHeader: () => null }))
vi.mock('@/lib/api/client', async (orig) => {
  const mod = await orig<typeof import('@/lib/api/client')>()
  return {
    ...mod,
    api: {
      listRepos: vi.fn(), getGlobalSettings: vi.fn(), saveGlobalSettings: vi.fn(), getMachineDoctor: vi.fn(),
      updateRepo: vi.fn(), removeRepo: vi.fn(), pauseRuntime: vi.fn(), cancelIssue: vi.fn(), cancelExplore: vi.fn(),
      listRuns: vi.fn(),
    },
  }
})
const m = api as unknown as Record<string, ReturnType<typeof vi.fn>>

const global: GlobalSettings = {
  poll_interval_s: 30, max_concurrent_total: 5, default_model: 'claude-sonnet-5-5', host: '127.0.0.1', port: 8765,
  limits: { agent_timeout_s: 1200, agent_max_turns: 60, check_timeout_s: 600, run_max_cost_usd: 5, run_max_duration_s: 7200 },
}
const doctor: DoctorReport = { ok: true, checks: [{ id: 'git', label: 'Git', status: 'ok', detail: 'git 2.45', fix: null }] }

beforeEach(() => {
  vi.resetAllMocks()
  stubMatchMedia()
  m.getGlobalSettings.mockResolvedValue(global)
  m.getMachineDoctor.mockResolvedValue(doctor)
  m.listRepos.mockResolvedValue(makeList([
    makeRepo({ id: 'a', name: 'Alpha', position: 0 }),
    makeRepo({ id: 'b', name: 'Beta', position: 1, github: null }),
  ]))
})

describe('GlobalSettingsPage', () => {
  it('lists repos, defaults in UI units and machine health', async () => {
    renderApp(<GlobalSettingsPage />, { path: '/settings', route: '/settings' })
    expect(await screen.findAllByTestId('repo-row')).toHaveLength(2)
    expect(await screen.findByLabelText('Poll interval')).toHaveValue('30')
    expect(screen.getByLabelText('Agent step timeout')).toHaveValue('20')
    expect(screen.getByLabelText('Max concurrent runs (all repos)')).toHaveValue('5')
    expect(screen.getByTestId('settings-port')).toHaveValue('8765')
    expect(await screen.findByTestId('doctor-row')).toHaveTextContent('Git')
    expect(screen.queryByTestId('settings-save-bar')).toBeNull()
  })

  it('reorders with the move buttons (to the neighbour position)', async () => {
    m.updateRepo.mockResolvedValue(makeRepo())
    renderApp(<GlobalSettingsPage />, { path: '/settings', route: '/settings' })
    await screen.findAllByTestId('repo-row')
    expect(screen.getByRole('button', { name: 'Move Alpha up' })).toBeDisabled()
    await userEvent.click(screen.getByRole('button', { name: 'Move Beta up' }))
    await waitFor(() => expect(m.updateRepo).toHaveBeenCalledWith('b', { position: 0 }))
  })

  it('renames a repo', async () => {
    m.updateRepo.mockResolvedValue(makeRepo())
    renderApp(<GlobalSettingsPage />, { path: '/settings', route: '/settings' })
    await screen.findAllByTestId('repo-row')
    await userEvent.click(screen.getByRole('button', { name: 'Rename Alpha' }))
    const name = await screen.findByTestId('rename-name')
    await userEvent.clear(name)
    await userEvent.type(name, 'Alpha 2')
    await userEvent.click(screen.getByTestId('rename-submit'))
    await waitFor(() => expect(m.updateRepo).toHaveBeenCalledWith('a', { name: 'Alpha 2' }))
  })

  it('reorders by list index even when stored positions have gaps', async () => {
    m.listRepos.mockResolvedValue(makeList([
      makeRepo({ id: 'a', name: 'Alpha', position: 0 }),
      makeRepo({ id: 'b', name: 'Beta', position: 4 }),
      makeRepo({ id: 'c', name: 'Gamma', position: 9 }),
    ]))
    m.updateRepo.mockResolvedValue(makeRepo())
    renderApp(<GlobalSettingsPage />, { path: '/settings', route: '/settings' })
    await screen.findAllByTestId('repo-row')
    await userEvent.click(screen.getByRole('button', { name: 'Move Alpha down' }))
    await waitFor(() => expect(m.updateRepo).toHaveBeenCalledWith('a', { position: 1 }))
  })

  it('removes a repo; with active runs it offers to pause and cancel first', async () => {
    const run = (ticket: string, status: string) => ({
      ticket, seq: 1, kind: ticket === 'explore' ? 'explore' : 'issue', status, factory_name: null, issue: null, created_at: '',
      started_at: null, finished_at: null, duration_ms: null, cost_usd: 0, error: null, pr: null, current: [],
    })
    m.listRepos.mockResolvedValue(makeList([makeRepo({ id: 'a', name: 'Alpha', live: [run('7', 'running') as never] })]))
    // every live run, not just the summary's newest five, and the explore run (it has no issue number)
    m.listRuns.mockResolvedValue([run('7', 'running'), run('8', 'queued'), run('explore', 'running'), run('9', 'succeeded')])
    m.removeRepo.mockRejectedValueOnce(new HttpError(409, 'runs active', { detail: 'runs active', reason: 'runs_active' })).mockResolvedValueOnce(undefined)
    m.pauseRuntime.mockResolvedValue({})
    m.cancelIssue.mockResolvedValue({})
    m.cancelExplore.mockResolvedValue({})
    renderApp(<GlobalSettingsPage />, { path: '/settings', route: '/settings' })
    await userEvent.click(await screen.findByRole('button', { name: 'Remove Alpha' }))
    const dialog = await screen.findByTestId('remove-repo-dialog')
    expect(dialog).toHaveTextContent('files')
    await userEvent.click(within(dialog).getByTestId('remove-confirm'))
    await userEvent.click(await screen.findByTestId('remove-cancel-runs'))
    await waitFor(() => expect(m.removeRepo).toHaveBeenCalledTimes(2))
    expect(m.pauseRuntime).toHaveBeenCalledWith('a')
    expect(m.cancelIssue).toHaveBeenCalledWith('a', 7)
    expect(m.cancelIssue).toHaveBeenCalledWith('a', 8)
    expect(m.cancelIssue).toHaveBeenCalledTimes(2)
    expect(m.cancelExplore).toHaveBeenCalledWith('a')
  })

  it('notes when MIFAL_POLL_INTERVAL_S overrides the poll interval', async () => {
    const runtime = {
      state: 'running', external_owner: null, active_factory: null, repo: null, running: 0, queued: 0, max_concurrent: 3,
      last_sync_at: null, sync_error: null, needs_setup: [], poll_interval_override_s: 2,
    }
    m.listRepos.mockResolvedValue(makeList([makeRepo({ id: 'a', name: 'Alpha', runtime: runtime as never })]))
    renderApp(<GlobalSettingsPage />, { path: '/settings', route: '/settings' })
    expect(await screen.findByTestId('poll-override-note')).toHaveTextContent('every 2s')
  })

  it('saves defaults with converted units and untouched fields kept exact', async () => {
    m.saveGlobalSettings.mockImplementation(async (b: GlobalSettings) => b)
    renderApp(<GlobalSettingsPage />, { path: '/settings', route: '/settings' })
    const timeout = await screen.findByLabelText('Agent step timeout')
    await userEvent.clear(timeout)
    await userEvent.type(timeout, '30')
    const total = screen.getByLabelText('Max concurrent runs (all repos)')
    await userEvent.clear(total)
    await userEvent.type(total, '8')
    await userEvent.click(screen.getByTestId('settings-save'))
    await waitFor(() => expect(m.saveGlobalSettings).toHaveBeenCalled())
    const body = m.saveGlobalSettings.mock.calls[0][0] as GlobalSettings
    expect(body.limits.agent_timeout_s).toBe(1800)
    expect(body.limits.run_max_duration_s).toBe(7200)
    expect(body.max_concurrent_total).toBe(8)
    await waitFor(() => expect(screen.queryByTestId('settings-save-bar')).toBeNull())
  })

  it('blocks saving invalid values', async () => {
    renderApp(<GlobalSettingsPage />, { path: '/settings', route: '/settings' })
    const total = await screen.findByLabelText('Max concurrent runs (all repos)')
    await userEvent.clear(total)
    await userEvent.type(total, '99')
    expect(await screen.findByText(/Between 1 and 50/)).toBeInTheDocument()
    await userEvent.click(screen.getByTestId('settings-save'))
    expect(m.saveGlobalSettings).not.toHaveBeenCalled()
  })
})
