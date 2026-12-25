import { screen, waitFor, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { beforeEach, describe, expect, it, vi } from 'vitest'
import { makeList, makeRepo, renderApp, stubMatchMedia } from '@/features/repos/testUtils'
import { api, HttpError } from '@/lib/api/client'
import type { DoctorReport, GlobalSettings } from '@/lib/api/types'
import { TYPES } from '@/features/workflows/testData'
import GlobalSettingsPage from './GlobalSettingsPage'
import { CATALOG, CHALLENGER_DEFAULTS, MANAGER_DEFAULTS } from './managerFixtures'

vi.mock('sonner', () => ({ toast: { success: vi.fn(), error: vi.fn() } }))
vi.mock('@/components/site-header', () => ({ SiteHeader: () => null }))
vi.mock('@/lib/api/client', async (orig) => {
  const mod = await orig<typeof import('@/lib/api/client')>()
  return {
    ...mod,
    api: {
      getManagerCatalog: vi.fn(), listRepos: vi.fn(), getGlobalSettings: vi.fn(), saveGlobalSettings: vi.fn(), getMachineDoctor: vi.fn(), getChatStatus: vi.fn(), reloadChat: vi.fn(), getUpdate: vi.fn(), applyUpdate: vi.fn(),
      updateRepo: vi.fn(), removeRepo: vi.fn(), pauseRuntime: vi.fn(), cancelIssue: vi.fn(), cancelExplore: vi.fn(),
      listRuns: vi.fn(), listWorkflowTypes: vi.fn(), createWorkflowType: vi.fn(), updateWorkflowType: vi.fn(), deleteWorkflowType: vi.fn(),
    },
  }
})
const m = api as unknown as Record<string, ReturnType<typeof vi.fn>>

const global: GlobalSettings = {
  challenger: CHALLENGER_DEFAULTS,
  poll_interval_s: 30, max_concurrent_total: 5, max_concurrent_checks: 2, default_model: 'claude-sonnet-5-5', default_effort: null, host: '127.0.0.1', port: 8765, learn_from_runs: true, self_update: 'notify', self_update_interval_s: 120, chat: { telegram_enabled: false, notify_question: true, notify_environment: true, notify_run_failed: true, notify_merge_failed: true, notify_needs_review: true, notify_base_red: true, notify_usage_limit: true }, merge_manager: false, manager: MANAGER_DEFAULTS, node_name: '', auto_take_authors: ['owner@example.com'],
  limits: { agent_timeout_s: 1200, agent_max_turns: 60, check_timeout_s: 600, run_max_cost_usd: 5, run_max_duration_s: 7200, agent_extensions: 2 },
}
const doctor: DoctorReport = { ok: true, checks: [{ id: 'git', label: 'Git', status: 'ok', detail: 'git 2.45', fix: null }] }

beforeEach(() => {
  vi.resetAllMocks()
  stubMatchMedia()
  m.getGlobalSettings.mockResolvedValue(global)
  m.getManagerCatalog.mockResolvedValue(CATALOG)
  m.getMachineDoctor.mockResolvedValue(doctor)
  m.listWorkflowTypes.mockResolvedValue(TYPES)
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
      ticket, seq: 1, kind: ticket === 'explore' ? 'explore' : 'issue', status, workflow_id: null, workflow_version: null, issue: null, created_at: '',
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
      state: 'running', external_owner: null, active_workflows: [], repo: null, running: 0, queued: 0, max_concurrent: 3,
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

  it('has a Default effort select (Model default + efforts) and saves the choice', async () => {
    m.saveGlobalSettings.mockImplementation(async (b: GlobalSettings) => b)
    renderApp(<GlobalSettingsPage />, { path: '/settings', route: '/settings' })
    const trigger = await screen.findByTestId('settings-effort')
    expect(trigger).toHaveTextContent('Model default')
    expect(screen.getByTestId('row-effort')).toHaveTextContent('Research nodes default to high.')
    await userEvent.click(trigger)
    expect((await screen.findAllByRole('option')).map((o) => o.textContent)).toEqual(['Model default', 'low', 'medium', 'high', 'xhigh', 'max'])
    await userEvent.click(screen.getByRole('option', { name: 'high' }))
    await userEvent.click(screen.getByTestId('settings-save'))
    await waitFor(() => expect(m.saveGlobalSettings).toHaveBeenCalled())
    expect((m.saveGlobalSettings.mock.calls[0][0] as GlobalSettings).default_effort).toBe('high')
  })

  it('has a "Use the Planner\'s effort tip" select (Off, On, Compare) and saves the choice (#1308)', async () => {
    m.saveGlobalSettings.mockImplementation(async (b: GlobalSettings) => b)
    renderApp(<GlobalSettingsPage />, { path: '/settings', route: '/settings' })
    const trigger = await screen.findByTestId('settings-tip-effort')
    expect(trigger).toHaveTextContent('Off')
    await userEvent.click(trigger)
    expect((await screen.findAllByRole('option')).map((o) => o.textContent)).toEqual(['Off', 'On', 'Compare'])
    await userEvent.click(screen.getByRole('option', { name: 'Compare' }))
    await userEvent.click(screen.getByTestId('settings-save'))
    await waitFor(() => expect(m.saveGlobalSettings).toHaveBeenCalled())
    expect((m.saveGlobalSettings.mock.calls[0][0] as GlobalSettings).tip_effort).toBe('compare')
  })

  it('has a "Use the Planner\'s model tip" select (Off, On, Compare) and saves the choice (#1350)', async () => {
    m.saveGlobalSettings.mockImplementation(async (b: GlobalSettings) => b)
    renderApp(<GlobalSettingsPage />, { path: '/settings', route: '/settings' })
    const trigger = await screen.findByTestId('settings-tip-model')
    expect(trigger).toHaveTextContent('Off')
    expect(screen.queryByTestId('row-tip-model-conflict')).toBeNull()
    await userEvent.click(trigger)
    expect((await screen.findAllByRole('option')).map((o) => o.textContent)).toEqual(['Off', 'On', 'Compare'])
    await userEvent.click(screen.getByRole('option', { name: 'Compare' }))
    await userEvent.click(screen.getByTestId('settings-save'))
    await waitFor(() => expect(m.saveGlobalSettings).toHaveBeenCalled())
    expect((m.saveGlobalSettings.mock.calls[0][0] as GlobalSettings).tip_model).toBe('compare')
  })

  it('has a "Stronger Planner" select (Off, On, Compare) that says what it costs and saves the choice (#1382)', async () => {
    m.saveGlobalSettings.mockImplementation(async (b: GlobalSettings) => b)
    renderApp(<GlobalSettingsPage />, { path: '/settings', route: '/settings' })
    const trigger = await screen.findByTestId('settings-planner-boost')
    expect(trigger).toHaveTextContent('Off')
    const row = screen.getByTestId('row-planner-boost')
    expect(row).toHaveTextContent('about twice as much per plan')
    expect(row).toHaveTextContent('same usage limit')
    expect(row).toHaveTextContent('Compare can run beside a Coder comparison')
    await userEvent.click(trigger)
    expect((await screen.findAllByRole('option')).map((o) => o.textContent)).toEqual(['Off', 'On', 'Compare'])
    await userEvent.click(screen.getByRole('option', { name: 'Compare' }))
    await userEvent.click(screen.getByTestId('settings-save'))
    await waitFor(() => expect(m.saveGlobalSettings).toHaveBeenCalled())
    expect((m.saveGlobalSettings.mock.calls[0][0] as GlobalSettings).planner_boost).toBe('compare')
  })

  it('lets the Stronger Planner and the effort tip both be Compare, but not the two tips (#1382)', async () => {
    m.saveGlobalSettings.mockImplementation(async (b: GlobalSettings) => b)
    renderApp(<GlobalSettingsPage />, { path: '/settings', route: '/settings' })
    await userEvent.click(await screen.findByTestId('settings-tip-effort'))
    await userEvent.click(await screen.findByRole('option', { name: 'Compare' }))
    await userEvent.click(screen.getByTestId('settings-planner-boost'))
    expect(await screen.findByRole('option', { name: 'Compare' })).not.toHaveAttribute('aria-disabled', 'true')
    await userEvent.click(screen.getByRole('option', { name: 'Compare' }))
    expect(screen.queryByTestId('row-planner-boost-conflict')).toBeNull()
    expect(screen.getByTestId('row-tip-model-conflict')).toBeInTheDocument()  // the two tips still exclude each other
  })

  it('refuses two comparisons at once: Compare is disabled in the other row, with the reason (#1350)', async () => {
    m.saveGlobalSettings.mockImplementation(async (b: GlobalSettings) => b)
    renderApp(<GlobalSettingsPage />, { path: '/settings', route: '/settings' })
    await userEvent.click(await screen.findByTestId('settings-tip-effort'))
    await userEvent.click(await screen.findByRole('option', { name: 'Compare' }))
    expect(screen.getByTestId('row-tip-model-conflict')).toHaveTextContent("Only one comparison at a time")
    await userEvent.click(screen.getByTestId('settings-tip-model'))
    expect(await screen.findByRole('option', { name: 'Compare' })).toHaveAttribute('aria-disabled', 'true')
    expect(screen.getByRole('option', { name: 'On' })).not.toHaveAttribute('aria-disabled', 'true')
  })

  it('has a Learn from runs switch (on by default) and saves it off', async () => {
    m.saveGlobalSettings.mockImplementation(async (b: GlobalSettings) => b)
    renderApp(<GlobalSettingsPage />, { path: '/settings', route: '/settings' })
    const sw = await screen.findByRole('switch', { name: 'Learn from runs' })
    expect(sw).toBeChecked()
    await userEvent.click(sw)
    expect(sw).not.toBeChecked()
    await userEvent.click(screen.getByTestId('settings-save'))
    await waitFor(() => expect(m.saveGlobalSettings).toHaveBeenCalled())
    expect((m.saveGlobalSettings.mock.calls[0][0] as GlobalSettings).learn_from_runs).toBe(false)
  })

  it('no longer lists mifal\'s own toggles (they are on the Toggles page)', async () => {
    renderApp(<GlobalSettingsPage />, { path: '/settings', route: '/settings' })
    await screen.findByRole('switch', { name: 'Merge manager' })
    for (const name of ['Umbrellas', 'Skills in chats', 'Skills in Telegram', 'Skill updates', 'Brain evidence', 'Grouped Follow-ups', 'Follow-ups chat']) {
      expect(screen.queryByRole('switch', { name })).toBeNull()
    }
    for (const id of ['row-umbrellas', 'row-skill-buttons', 'row-telegram-skills', 'row-skill-updates', 'row-brain-evidence', 'row-followups-grouped', 'row-followups-chat']) {
      expect(screen.queryByTestId(id)).toBeNull()
    }
  })

  it('has a Merge manager switch (off by default) and saves it on', async () => {
    m.saveGlobalSettings.mockImplementation(async (b: GlobalSettings) => b)
    renderApp(<GlobalSettingsPage />, { path: '/settings', route: '/settings' })
    const sw = await screen.findByRole('switch', { name: 'Merge manager' })
    expect(sw).not.toBeChecked()
    await userEvent.click(sw)
    expect(sw).toBeChecked()
    await userEvent.click(screen.getByTestId('settings-save'))
    await waitFor(() => expect(m.saveGlobalSettings).toHaveBeenCalled())
    expect((m.saveGlobalSettings.mock.calls[0][0] as GlobalSettings).merge_manager).toBe(true)
  })

  it('has a Pause all deploys switch (off by default) and saves it on', async () => {
    m.saveGlobalSettings.mockImplementation(async (b: GlobalSettings) => b)
    renderApp(<GlobalSettingsPage />, { path: '/settings', route: '/settings' })
    const sw = await screen.findByRole('switch', { name: 'Pause all deploys' })
    expect(sw).not.toBeChecked()
    await userEvent.click(sw)
    expect(sw).toBeChecked()
    expect(screen.getByText('Paused')).toBeInTheDocument()
    await userEvent.click(screen.getByTestId('settings-save'))
    await waitFor(() => expect(m.saveGlobalSettings).toHaveBeenCalled())
    expect((m.saveGlobalSettings.mock.calls[0][0] as GlobalSettings).pause_deploys).toBe(true)
  })

  it("keeps the Lab's hours on a save (the page has no field for them; the server keeps the whole body) (#1386)", async () => {
    m.getGlobalSettings.mockResolvedValue({ ...global, lab: { hours: '23:00-07:00' } })
    m.saveGlobalSettings.mockImplementation(async (b: GlobalSettings) => b)
    renderApp(<GlobalSettingsPage />, { path: '/settings', route: '/settings' })
    const sw = await screen.findByRole('switch', { name: 'Pause all deploys' })
    await userEvent.click(sw)
    await userEvent.click(screen.getByTestId('settings-save'))
    await waitFor(() => expect(m.saveGlobalSettings).toHaveBeenCalled())
    expect((m.saveGlobalSettings.mock.calls[0][0] as GlobalSettings).lab).toEqual({ hours: '23:00-07:00', pdf_dir: '' })
  })

  it('saves the Lab PDF folder, trimmed, and keeps the hours (#1456)', async () => {
    m.getGlobalSettings.mockResolvedValue({ ...global, lab: { hours: '23:00-07:00', pdf_dir: 'docs/old' } })
    m.saveGlobalSettings.mockImplementation(async (b: GlobalSettings) => b)
    renderApp(<GlobalSettingsPage />, { path: '/settings', route: '/settings' })
    const field = await screen.findByTestId('settings-lab-pdf-dir')
    expect(field).toHaveValue('docs/old')
    expect(screen.getByText(/files outside \.mifal can be committed/)).toBeInTheDocument()
    await userEvent.clear(field)
    await userEvent.type(field, '  docs/experiments ')
    await userEvent.click(screen.getByTestId('settings-save'))
    await waitFor(() => expect(m.saveGlobalSettings).toHaveBeenCalled())
    expect((m.saveGlobalSettings.mock.calls[0][0] as GlobalSettings).lab).toEqual({ hours: '23:00-07:00', pdf_dir: 'docs/experiments' })
  })

  it('saves the node name and the auto-take authors, and refuses a bad node name', async () => {
    m.saveGlobalSettings.mockImplementation(async (b: GlobalSettings) => b)
    renderApp(<GlobalSettingsPage />, { path: '/settings', route: '/settings' })
    const name = await screen.findByTestId('settings-node-name')
    expect(screen.getByTestId('settings-auto-take')).toHaveValue('owner@example.com')
    await userEvent.type(name, 'Bad Name')
    await userEvent.click(screen.getByTestId('settings-save'))
    expect(m.saveGlobalSettings).not.toHaveBeenCalled()
    await userEvent.clear(name)
    await userEvent.type(name, 'owner-laptop')
    await userEvent.clear(screen.getByTestId('settings-auto-take'))
    await userEvent.type(screen.getByTestId('settings-auto-take'), 'a@b.com, carol')
    await userEvent.click(screen.getByTestId('settings-save'))
    await waitFor(() => expect(m.saveGlobalSettings).toHaveBeenCalled())
    const saved = m.saveGlobalSettings.mock.calls[0][0] as GlobalSettings
    expect(saved.node_name).toBe('owner-laptop')
    expect(saved.auto_take_authors).toEqual(['a@b.com', 'carol'])
  })

  it('has a Chat section: Telegram status hints and a toggle that saves chat.telegram_enabled', async () => {
    m.getChatStatus.mockResolvedValue({
      services: [{ name: 'telegram', enabled: false, state: 'disabled', token_configured: true, allowed_count: 2, error: null }],
      env_file: '/home/me/.mifal/.env', token_env: 'MIFAL_TELEGRAM_BOT_TOKEN', allowed_env: 'MIFAL_TELEGRAM_ALLOWED_IDS',
    })
    m.saveGlobalSettings.mockImplementation(async (b: GlobalSettings) => b)
    renderApp(<GlobalSettingsPage />, { path: '/settings', route: '/settings' })
    const sw = await screen.findByRole('switch', { name: 'Telegram bot' })
    expect(sw).not.toBeChecked()
    expect(await screen.findByTestId('chat-state')).toHaveTextContent('Off')
    expect(screen.getByTestId('chat-token-hint')).toHaveTextContent('set')
    expect(screen.getByTestId('chat-allowed-hint')).toHaveTextContent('2 allowed')
    expect(screen.getByTestId('chat-hints')).toHaveTextContent('/home/me/.mifal/.env')
    await userEvent.click(sw)
    await userEvent.click(screen.getByTestId('settings-save'))
    await waitFor(() => expect(m.saveGlobalSettings).toHaveBeenCalled())
    expect((m.saveGlobalSettings.mock.calls[0][0] as GlobalSettings).chat).toEqual({ telegram_enabled: true, notify_question: true, notify_environment: true, notify_run_failed: true, notify_merge_failed: true, notify_needs_review: true, notify_base_red: true, notify_usage_limit: true })
  })

  it('groups the pushed kinds under one heading, dims them while Telegram is off, and has no duplicate aria-label', async () => {
    m.saveGlobalSettings.mockImplementation(async (b: GlobalSettings) => b)
    renderApp(<GlobalSettingsPage />, { path: '/settings', route: '/settings' })
    const group = await screen.findByRole('group', { name: /Message me when/ })
    expect(group.className).toContain('opacity-60') // telegram is off in the fixture
    expect(within(group).getByRole('switch', { name: 'Message me: failed runs' })).not.toHaveAttribute('aria-label')
    expect(within(group).getAllByRole('switch')).toHaveLength(7)
  })

  it('edits the baseline timeout in minutes and saves it', async () => {
    m.saveGlobalSettings.mockImplementation(async (b: GlobalSettings) => b)
    renderApp(<GlobalSettingsPage />, { path: '/settings', route: '/settings' })
    const field = await screen.findByLabelText('Baseline timeout')
    expect(field).toHaveValue('20')
    await userEvent.clear(field)
    await userEvent.type(field, '35')
    await userEvent.click(screen.getByTestId('settings-save'))
    await waitFor(() => expect(m.saveGlobalSettings).toHaveBeenCalled())
    expect((m.saveGlobalSettings.mock.calls[0][0] as GlobalSettings).baseline_timeout_min).toBe(35)
  })

  it('has one switch per pushed kind, all on, and saves the one turned off', async () => {
    m.getChatStatus.mockResolvedValue({
      services: [{ name: 'telegram', enabled: true, state: 'running', token_configured: true, allowed_count: 1, error: null }],
      env_file: '~/.mifal/.env', token_env: 'MIFAL_TELEGRAM_BOT_TOKEN', allowed_env: 'MIFAL_TELEGRAM_ALLOWED_IDS',
    })
    m.saveGlobalSettings.mockImplementation(async (b: GlobalSettings) => b)
    renderApp(<GlobalSettingsPage />, { path: '/settings', route: '/settings' })
    for (const name of ['questions', 'environment problems', 'failed runs', 'failed merges', 'prs that need review']) {
      expect(await screen.findByRole('switch', { name: `Message me: ${name}` })).toBeChecked()
    }
    await userEvent.click(screen.getByRole('switch', { name: 'Message me: failed runs' }))
    await userEvent.click(screen.getByTestId('settings-save'))
    await waitFor(() => expect(m.saveGlobalSettings).toHaveBeenCalled())
    const chat = (m.saveGlobalSettings.mock.calls[0][0] as GlobalSettings).chat
    expect(chat.notify_run_failed).toBe(false)
    expect(chat.notify_question && chat.notify_environment && chat.notify_merge_failed && chat.notify_needs_review).toBe(true)
  })

  it('shows a missing token and an empty allow-list in the Chat section', async () => {
    m.getChatStatus.mockResolvedValue({
      services: [{ name: 'telegram', enabled: true, state: 'missing_token', token_configured: false, allowed_count: 0, error: null }],
      env_file: '~/.mifal/.env', token_env: 'MIFAL_TELEGRAM_BOT_TOKEN', allowed_env: 'MIFAL_TELEGRAM_ALLOWED_IDS',
    })
    renderApp(<GlobalSettingsPage />, { path: '/settings', route: '/settings' })
    expect(await screen.findByTestId('chat-state')).toHaveTextContent('Token missing')
    expect(screen.getByTestId('chat-token-hint')).toHaveTextContent('not set')
    expect(screen.getByTestId('chat-allowed-hint')).toHaveTextContent('nobody can use the bot')
  })

  it('shows a rate-limit error and lets you reload the env and test the bot', async () => {
    const env = { env_file: '~/.mifal/.env', token_env: 'MIFAL_TELEGRAM_BOT_TOKEN', allowed_env: 'MIFAL_TELEGRAM_ALLOWED_IDS' }
    m.getChatStatus.mockResolvedValue({
      services: [{ name: 'telegram', enabled: true, state: 'error', token_configured: true, allowed_count: 1, retry_after_s: 30,
        error: 'getUpdates: HTTP 429: Too Many Requests, retry after 32s', last_ok_at: null, bot_username: null }],
      ...env,
    })
    m.reloadChat.mockResolvedValue({
      services: [{ name: 'telegram', enabled: true, state: 'running', token_configured: true, allowed_count: 1, error: null, bot_username: '@my_bot' }],
      ...env,
    })
    renderApp(<GlobalSettingsPage />, { path: '/settings', route: '/settings' })
    expect(await screen.findByTestId('chat-state')).toHaveTextContent('Error')
    expect(screen.getByTestId('chat-error')).toHaveTextContent('HTTP 429')
    expect(screen.getByTestId('chat-error')).toHaveTextContent('retrying in about 30s')
    await userEvent.click(screen.getByTestId('chat-reload'))
    await waitFor(() => expect(m.reloadChat).toHaveBeenCalled())
    expect(await screen.findByTestId('chat-bot-username')).toHaveTextContent('@my_bot')
    expect(screen.getByTestId('chat-state')).toHaveTextContent('Connected')
    expect(screen.queryByTestId('settings-save-bar')).toBeNull()
  })

  it('has a Self-update mode select (Notify by default) and saves the choice', async () => {
    m.saveGlobalSettings.mockImplementation(async (b: GlobalSettings) => b)
    renderApp(<GlobalSettingsPage />, { path: '/settings', route: '/settings' })
    const trigger = await screen.findByTestId('settings-self-update')
    expect(trigger).toHaveTextContent('Notify')
    await userEvent.click(trigger)
    expect((await screen.findAllByRole('option')).map((o) => o.textContent)).toEqual(['Off', 'Notify', 'Automatic'])
    await userEvent.click(screen.getByRole('option', { name: 'Automatic' }))
    await userEvent.click(screen.getByTestId('settings-save'))
    await waitFor(() => expect(m.saveGlobalSettings).toHaveBeenCalled())
    const saved = m.saveGlobalSettings.mock.calls[0][0] as GlobalSettings
    expect(saved.self_update).toBe('auto')
    expect(saved.self_update_interval_s).toBe(120)
  })

  it('renders the Update & restart now control, enabled when self-update is available', async () => {
    m.getUpdate.mockResolvedValue({ status: 'up_to_date', mode: 'notify', boot_id: 'b1', commits: [] })
    renderApp(<GlobalSettingsPage />, { path: '/settings', route: '/settings' })
    const btn = await screen.findByTestId('restart-now')
    await waitFor(() => expect(btn).toBeEnabled())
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

describe('Workflow types section', () => {
  const render = () => renderApp(<GlobalSettingsPage />, { path: '/settings', route: '/settings' })

  it('lists types with the Built-in badge; built-ins cannot be deleted', async () => {
    render()
    expect(await screen.findByTestId('type-row-dev')).toHaveTextContent('Development')
    expect(within(screen.getByTestId('type-row-dev')).getByTestId('builtin-badge')).toBeInTheDocument()
    expect(screen.queryByTestId('type-delete-dev')).not.toBeInTheDocument()
    expect(screen.getByTestId('type-delete-bugs')).toBeInTheDocument()
  })

  it('shows each type\u2019s template count', async () => {
    render()
    expect(await screen.findByTestId('type-templates-dev')).toHaveTextContent('1 template')
    expect(screen.getByTestId('type-templates-bugs')).toHaveTextContent('0 templates')
  })

  it('adds a type with an icon and a color', async () => {
    m.createWorkflowType.mockResolvedValue({ ...TYPES[2], id: 'qa' })
    render()
    await userEvent.click(await screen.findByTestId('add-type'))
    await userEvent.type(await screen.findByTestId('type-form-name'), 'QA')
    await userEvent.click(screen.getByTestId('type-icon-rocket'))
    await userEvent.click(screen.getByTestId('type-color-teal'))
    await userEvent.click(screen.getByTestId('type-save'))
    await waitFor(() => expect(m.createWorkflowType).toHaveBeenCalledWith({ name: 'QA', icon: 'rocket', color: 'teal' }))
  })

  it('edits a built-in type', async () => {
    m.updateWorkflowType.mockResolvedValue(TYPES[0])
    render()
    await userEvent.click(await screen.findByTestId('type-edit-dev'))
    const name = await screen.findByTestId('type-form-name')
    expect(name).toHaveValue('Development')
    await userEvent.click(screen.getByTestId('type-color-violet'))
    await userEvent.click(screen.getByTestId('type-save'))
    await waitFor(() => expect(m.updateWorkflowType).toHaveBeenCalledWith('dev', { name: 'Development', icon: 'code', color: 'violet' }))
  })

  it('a 409 on delete names the repo and workflow that use the type', async () => {
    m.deleteWorkflowType.mockRejectedValue(new HttpError(409, 'in use', { detail: 'in use', reason: 'type_in_use', used_by: [{ repo: 'api', workflow: 'triage' }] }))
    render()
    await userEvent.click(await screen.findByTestId('type-delete-bugs'))
    await userEvent.click(await screen.findByTestId('type-delete-confirm'))
    expect(await screen.findByTestId('type-in-use')).toHaveTextContent('api/triage')
  })
})
