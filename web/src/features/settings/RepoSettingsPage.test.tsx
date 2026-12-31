import { screen, waitFor, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { useRelocateRepoDialog } from '@/features/repos/RelocateRepoDialog'
import { makeList, makeRepo, RUNTIME, renderApp, stubMatchMedia } from '@/features/repos/testUtils'
import { api } from '@/lib/api/client'
import type { EnvCandidate, GlobalSettings, RepoSettings, RepoSettingsView } from '@/lib/api/types'
import { TYPES, wf } from '@/features/workflows/testData'
import { CATALOG, CHALLENGER_DEFAULTS, MANAGER_DEFAULTS, NO_MANAGER_OVERRIDES } from './managerFixtures'
import RepoSettingsPage from './RepoSettingsPage'

vi.mock('sonner', () => ({ toast: { success: vi.fn(), error: vi.fn() } }))
vi.mock('@/components/site-header', () => ({ SiteHeader: () => null }))
vi.mock('@/lib/api/client', async (orig) => {
  const mod = await orig<typeof import('@/lib/api/client')>()
  return {
    ...mod,
    api: {
      getManagerCatalog: vi.fn(), listRepos: vi.fn(), getRepoSettings: vi.fn(), saveRepoSettings: vi.fn(), getGlobalSettings: vi.fn(), getDoctor: vi.fn(),
      getRuntime: vi.fn(), listWorkflows: vi.fn(), listWorkflowTypes: vi.fn(), pauseRuntime: vi.fn(), resumeRuntime: vi.fn(),
      explore: vi.fn(), removeRepo: vi.fn(), listEnvCandidates: vi.fn(), getProd: vi.fn(), getSandboxes: vi.fn(), getDesignProfile: vi.fn(), getPublishSettings: vi.fn(),
    },
  }
})
const m = api as unknown as Record<string, ReturnType<typeof vi.fn>>

const global: GlobalSettings = {
  challenger: CHALLENGER_DEFAULTS,
  poll_interval_s: 30, max_concurrent_total: 5, max_concurrent_checks: 2, default_model: 'claude-sonnet-5-5', default_effort: null, host: '127.0.0.1', port: 8765, learn_from_runs: true, self_update: 'notify', self_update_interval_s: 120, chat: { telegram_enabled: false, notify_question: true, notify_environment: true, notify_run_failed: true, notify_merge_failed: true, notify_needs_review: true, notify_base_red: true, notify_usage_limit: true }, merge_manager: false, manager: MANAGER_DEFAULTS, node_name: '', auto_take_authors: ['owner@example.com'],
  limits: { agent_timeout_s: 1200, agent_max_turns: 60, check_timeout_s: 600, run_max_cost_usd: 5, run_max_duration_s: 7200, agent_extensions: 2 },
}
const none = { agent_timeout_s: null, agent_max_turns: null, check_timeout_s: null, run_max_cost_usd: null, run_max_duration_s: null, agent_extensions: null }
const overrides: RepoSettings = { manager: NO_MANAGER_OVERRIDES, repo: null, base_branch: null, max_concurrent: null, default_model: null, default_effort: null, limits: { ...none, agent_max_turns: 100 }, default_workflow: null, env_allow: [], learn_from_runs: null }
const view = (o: RepoSettings): RepoSettingsView => ({
  overrides: o,
  manager: MANAGER_DEFAULTS,
  merge_tests_default: 'ci',
  merge_tests_reason: 'this repo has CI',
  tests_in_default: 'ci',
  tests_in_reason: 'this repo has CI',
  effective: { repo: null, base_branch: null, poll_interval_s: 30, max_concurrent: o.max_concurrent ?? 3, default_model: o.default_model ?? global.default_model, default_effort: o.default_effort ?? global.default_effort, limits: { ...global.limits, ...(o.limits.agent_max_turns ? { agent_max_turns: o.limits.agent_max_turns } : {}) } },
})

function renderPage() {
  return renderApp(<RepoSettingsPage />, { path: '/r/widgets/settings', route: '/r/:repo/settings' })
}

beforeEach(() => {
  vi.resetAllMocks()
  stubMatchMedia()
  useRelocateRepoDialog.setState({ repoId: null })
  m.listRepos.mockResolvedValue(makeList([makeRepo()]))
  m.getRepoSettings.mockResolvedValue(view(overrides))
  m.getGlobalSettings.mockResolvedValue(global)
  m.getManagerCatalog.mockResolvedValue(CATALOG)
  m.getDoctor.mockResolvedValue({ ok: true, checks: [{ id: 'repo', label: 'Repo', status: 'ok', detail: 'fine', fix: null }] })
  m.getRuntime.mockResolvedValue(RUNTIME)
  m.listWorkflows.mockResolvedValue([wf('default', 1, { name: 'Development' }), wf('triage', 2, { name: 'Triage' }), wf('off', null)])
  m.listWorkflowTypes.mockResolvedValue(TYPES)
  m.listEnvCandidates.mockResolvedValue([])
  m.getProd.mockResolvedValue({ prod: 'none', problems: [], url: null, setup_steps: [], current: null, history: [] })
  m.getSandboxes.mockResolvedValue([])
  m.getPublishSettings.mockResolvedValue({ settings: { mode: 'site', dir: 'public', base_url: null }, effective_mode: 'download', reason: 'The folder public/ does not exist on main.' })
  m.getDesignProfile.mockResolvedValue({ exists: false, status: 'missing', made_at: null, stale: false, changed_files: [], note: '', summary: '', css_bytes: 0, screenshots: [], running: false, error: null, recognisable: true, cost_usd: 0 })
})

// jsdom has no scrollIntoView: define a stub, and put the prototype back as it was after each test.
const proto = Element.prototype as unknown as { scrollIntoView?: unknown }
const originalScroll = Object.getOwnPropertyDescriptor(Element.prototype, 'scrollIntoView')
function stubScrollIntoView() {
  const fn = vi.fn()
  Object.defineProperty(Element.prototype, 'scrollIntoView', { value: fn, configurable: true, writable: true })
  return fn
}

describe('RepoSettingsPage', () => {
  afterEach(() => {
    vi.restoreAllMocks()
    if (originalScroll) Object.defineProperty(Element.prototype, 'scrollIntoView', originalScroll)
    else delete proto.scrollIntoView
  })

  it('has a Design section with the design profile and a nav entry', async () => {
    renderPage()
    expect(await screen.findByTestId('design-profile-missing')).toBeInTheDocument()
    expect(within(screen.getByRole('navigation', { name: 'Settings sections' })).getByRole('button', { name: 'Design' })).toBeInTheDocument()
  })

  it('has a Sandboxes section before Production, in the nav and on the page', async () => {
    renderPage()
    expect(await screen.findByTestId('sandboxes-empty')).toBeInTheDocument()
    const labels = within(screen.getByRole('navigation', { name: 'Settings sections' })).getAllByRole('button').map((b) => b.textContent)
    expect(labels.indexOf('Sandboxes')).toBeGreaterThan(-1)
    expect(labels.indexOf('Sandboxes')).toBe(labels.indexOf('Production') - 1)
    const sandboxes = document.getElementById('sandboxes')!
    expect(sandboxes.compareDocumentPosition(document.getElementById('production')!) & Node.DOCUMENT_POSITION_FOLLOWING).toBeTruthy()
  })

  it('has a Security section with the wall row, in the nav before Brain, in the order of the cards', async () => {
    renderPage()
    expect(await screen.findByTestId('row-agent-wall')).toBeInTheDocument()
    const labels = within(screen.getByRole('navigation', { name: 'Settings sections' })).getAllByRole('button').map((b) => b.textContent)
    expect(labels.indexOf('Security')).toBeGreaterThan(-1)
    expect(labels.indexOf('Security')).toBe(labels.indexOf('Brain') - 1)
    const security = document.getElementById('security')!
    expect(security.compareDocumentPosition(document.getElementById('brain')!) & Node.DOCUMENT_POSITION_FOLLOWING).toBeTruthy()
  })

  it('scrolls to the section named by the URL hash once the form is up', async () => {
    const scroll = stubScrollIntoView()
    renderApp(<RepoSettingsPage />, { path: '/r/widgets/settings#sandboxes', route: '/r/:repo/settings' })
    expect(await screen.findByTestId('sandboxes-empty')).toBeInTheDocument()
    await waitFor(() => expect(scroll).toHaveBeenCalledTimes(1))
    expect(scroll.mock.contexts[0]).toBe(document.getElementById('sandboxes'))
    expect(scroll.mock.calls[0][0]).toMatchObject({ behavior: 'auto' })
  })

  it('does not scroll when the URL has no hash', async () => {
    const scroll = stubScrollIntoView()
    renderPage()
    expect(await screen.findByTestId('sandboxes-empty')).toBeInTheDocument()
    expect(scroll).not.toHaveBeenCalled()
  })

  it('has a Skills row that links to the skills page for this repo', async () => {
    renderPage()
    const row = await screen.findByTestId('row-skills')
    expect(within(row).getByRole('link', { name: /Manage skills/ })).toHaveAttribute('href', '/skills?repo=widgets')
  })

  it('has an "Ask me to approve" row for the brain that saves the picked choice', async () => {
    m.saveRepoSettings.mockImplementation(async (_r: string, b: RepoSettings) => view(b))
    renderPage()
    const row = await screen.findByTestId('row-brain-approval')
    expect(row).toHaveTextContent('Ask me to approve')
    expect(within(row).getByTestId('settings-brain-approval')).toHaveTextContent('Default (everything)')
    await userEvent.click(within(row).getByTestId('settings-brain-approval'))
    await userEvent.click(await screen.findByRole('option', { name: 'Decisions, conventions and architecture' }))
    await userEvent.click(screen.getByTestId('settings-save'))
    await waitFor(() => expect(m.saveRepoSettings).toHaveBeenCalled())
    expect((m.saveRepoSettings.mock.calls[0] as [string, RepoSettings])[1].brain_approval).toBe('decisions')
  })

  it('offers "Only when the judge is not sure" and saves it as auto', async () => {
    m.saveRepoSettings.mockImplementation(async (_r: string, b: RepoSettings) => view(b))
    renderPage()
    const row = await screen.findByTestId('row-brain-approval')
    await userEvent.click(within(row).getByTestId('settings-brain-approval'))
    await userEvent.click(await screen.findByRole('option', { name: 'Only when the judge is not sure' }))
    await userEvent.click(screen.getByTestId('settings-save'))
    await waitFor(() => expect(m.saveRepoSettings).toHaveBeenCalled())
    expect((m.saveRepoSettings.mock.calls[0] as [string, RepoSettings])[1].brain_approval).toBe('auto')
  })

  it('shows the repo header, inherited values as placeholders and Overridden badges', async () => {
    renderPage()
    expect(await screen.findByTestId('repo-id')).toHaveTextContent('widgets')
    expect(screen.getByTestId('repo-github')).toHaveTextContent('acme/widgets')
    const turns = await screen.findByLabelText('Agent max turns')
    expect(turns).toHaveValue('100')
    expect(within(screen.getByTestId('row-agent-turns')).getByTestId('override-badge')).toHaveTextContent('Overridden')
    const timeout = screen.getByLabelText('Agent step timeout')
    expect(timeout).toHaveValue('')
    expect(timeout).toHaveAttribute('placeholder', '20')
    expect(within(screen.getByTestId('row-agent-timeout')).getByTestId('override-badge')).toHaveTextContent('Inherited')
    expect(await screen.findByTestId('detected-repo')).toHaveTextContent('acme/widgets')
    expect(await screen.findByTestId('doctor-row')).toBeInTheDocument()
  })

  it('saves only changed overrides, null for inherited ones, and resets to inherit', async () => {
    m.saveRepoSettings.mockImplementation(async (_r: string, b: RepoSettings) => view(b))
    renderPage()
    const timeout = await screen.findByLabelText('Agent step timeout')
    await userEvent.type(timeout, '45')
    await userEvent.click(within(screen.getByTestId('row-agent-turns')).getByTestId('override-reset'))
    expect(screen.getByLabelText('Agent max turns')).toHaveValue('')
    await userEvent.click(screen.getByTestId('settings-save'))
    await waitFor(() => expect(m.saveRepoSettings).toHaveBeenCalled())
    const [repo, body] = m.saveRepoSettings.mock.calls[0] as [string, RepoSettings]
    expect(repo).toBe('widgets')
    expect(body).toEqual({
      repo: null, base_branch: null, max_concurrent: null, default_model: null, default_effort: null, tip_effort: null, tip_model: null, planner_boost: null,
      limits: { ...none, agent_timeout_s: 2700 }, default_workflow: null, env_allow: [], learn_from_runs: null, stack_umbrellas: null, reuse_agent_tests: null, answer_first: null, follow_up_cleanup: null, follow_up_cleanup_day: null,
      labels_locked: null, local_tests: null, agent_wall: null, merge_tests: null, tests_in: null, brain_approval: null, worktree_keep_days: null, idle_poll_interval_s: null, phone_audit_max_routes: null, phone_audit_timeout_s: null,
      publish: { mode: 'site', dir: 'public', base_url: null }, manager: NO_MANAGER_OVERRIDES, web_access: { domains: [], roles: ['planner', 'coder'], ask: true, hold_minutes: 10, builtin: true, added: [] },
    })
  })


  it('shows the publish settings with the effective mode and saves a changed folder', async () => {
    m.saveRepoSettings.mockImplementation(async (_r: string, b: RepoSettings) => view(b))
    renderPage()
    expect(await screen.findByTestId('publish-effective')).toHaveTextContent('download only. The folder public/ does not exist on main.')
    const dir = screen.getByTestId('settings-publish-dir')
    expect(dir).toHaveValue('public')
    await userEvent.clear(dir)
    await userEvent.type(dir, '../x')
    expect(await screen.findByText(/A folder in the repo/)).toBeInTheDocument()
    await userEvent.clear(dir)
    await userEvent.type(dir, 'docs/site')
    await userEvent.type(screen.getByTestId('settings-publish-base-url'), 'https://acme.github.io/site/')
    await userEvent.click(screen.getByTestId('settings-save'))
    await waitFor(() => expect(m.saveRepoSettings).toHaveBeenCalled())
    expect((m.saveRepoSettings.mock.calls[0][1] as RepoSettings).publish).toEqual({ mode: 'site', dir: 'docs/site', base_url: 'https://acme.github.io/site/' })
  })

  it('shows Default effort as inherited from the global value and can override it', async () => {
    m.getGlobalSettings.mockResolvedValue({ ...global, default_effort: 'medium' })
    m.saveRepoSettings.mockImplementation(async (_r: string, b: RepoSettings) => view(b))
    renderPage()
    const trigger = await screen.findByTestId('settings-effort')
    await waitFor(() => expect(trigger).toHaveTextContent('Inherit (global: medium)'))
    expect(within(screen.getByTestId('row-effort')).getByTestId('override-badge')).toHaveTextContent('Inherited')
    await userEvent.click(trigger)
    await userEvent.click(await screen.findByRole('option', { name: 'max' }))
    expect(within(screen.getByTestId('row-effort')).getByTestId('override-badge')).toHaveTextContent('Overridden')
    await userEvent.click(screen.getByTestId('settings-save'))
    await waitFor(() => expect(m.saveRepoSettings).toHaveBeenCalled())
    expect((m.saveRepoSettings.mock.calls[0][1] as RepoSettings).default_effort).toBe('max')
  })

  it('the effort tip setting inherits the global value and can be overridden per repo (#1308)', async () => {
    m.getGlobalSettings.mockResolvedValue({ ...global, tip_effort: 'on' })
    m.saveRepoSettings.mockImplementation(async (_r: string, b: RepoSettings) => view(b))
    renderPage()
    const trigger = await screen.findByTestId('settings-tip-effort')
    await waitFor(() => expect(trigger).toHaveTextContent('Inherit (global: on)'))
    await userEvent.click(trigger)
    await userEvent.click(await screen.findByRole('option', { name: 'Compare' }))
    expect(within(screen.getByTestId('row-tip-effort')).getByTestId('override-badge')).toHaveTextContent('Overridden')
    await userEvent.click(screen.getByTestId('settings-save'))
    await waitFor(() => expect(m.saveRepoSettings).toHaveBeenCalled())
    expect((m.saveRepoSettings.mock.calls[0][1] as RepoSettings).tip_effort).toBe('compare')
  })

  it('the model tip inherits the global value and one comparison at a time (#1350)', async () => {
    m.getGlobalSettings.mockResolvedValue({ ...global, tip_effort: 'compare', tip_model: 'on' })
    m.saveRepoSettings.mockImplementation(async (_r: string, b: RepoSettings) => view(b))
    renderPage()
    const trigger = await screen.findByTestId('settings-tip-model')
    await waitFor(() => expect(trigger).toHaveTextContent('Inherit (global: on)'))
    // the effort tip in force is Compare (inherited): the model tip can't be Compare, and the page says why
    expect(screen.getByTestId('row-tip-model-conflict')).toHaveTextContent('Only one comparison at a time')
    expect(screen.queryByTestId('row-tip-effort-conflict')).toBeNull()
    await userEvent.click(trigger)
    expect(await screen.findByRole('option', { name: 'Compare' })).toHaveAttribute('aria-disabled', 'true')
    await userEvent.click(screen.getByRole('option', { name: 'Off' }))
    expect(within(screen.getByTestId('row-tip-model')).getByTestId('override-badge')).toHaveTextContent('Overridden')
    await userEvent.click(screen.getByTestId('settings-save'))
    await waitFor(() => expect(m.saveRepoSettings).toHaveBeenCalled())
    expect((m.saveRepoSettings.mock.calls[0][1] as RepoSettings).tip_model).toBe('off')
  })

  it('the stronger Planner inherits the global value and can be Compare beside a Coder comparison (#1382)', async () => {
    m.getGlobalSettings.mockResolvedValue({ ...global, tip_effort: 'compare', planner_boost: 'on' })
    m.saveRepoSettings.mockImplementation(async (_r: string, b: RepoSettings) => view(b))
    renderPage()
    const trigger = await screen.findByTestId('settings-planner-boost')
    await waitFor(() => expect(trigger).toHaveTextContent('Inherit (global: on)'))
    expect(screen.queryByTestId('row-planner-boost-conflict')).toBeNull()
    await userEvent.click(trigger)
    expect(await screen.findByRole('option', { name: 'Compare' })).not.toHaveAttribute('aria-disabled', 'true')
    await userEvent.click(screen.getByRole('option', { name: 'Compare' }))
    expect(within(screen.getByTestId('row-planner-boost')).getByTestId('override-badge')).toHaveTextContent('Overridden')
    await userEvent.click(screen.getByTestId('settings-save'))
    await waitFor(() => expect(m.saveRepoSettings).toHaveBeenCalled())
    expect((m.saveRepoSettings.mock.calls[0][1] as RepoSettings).planner_boost).toBe('compare')
  })

  it('shows the computed Merge default with its reason and can override it and go back', async () => {
    m.saveRepoSettings.mockImplementation(async (_r: string, b: RepoSettings) => view(b))
    renderPage()
    const trigger = await screen.findByTestId('settings-merge-tests')
    expect(trigger).toHaveTextContent('Default (in GitHub CI only)')
    const row = screen.getByTestId('row-merge-tests')
    expect(within(row).getByTestId('merge-tests-effective')).toHaveTextContent('In GitHub CI only (default: this repo has CI)')
    await userEvent.click(trigger)
    await userEvent.click(await screen.findByRole('option', { name: 'On this Mac (targeted)' }))
    expect(within(row).getByTestId('merge-tests-effective')).toHaveTextContent('On this Mac, targeted tests (set for this repo)')
    await userEvent.click(screen.getByTestId('settings-save'))
    await waitFor(() => expect(m.saveRepoSettings).toHaveBeenCalled())
    expect((m.saveRepoSettings.mock.calls[0][1] as RepoSettings).merge_tests).toBe('local')
    await userEvent.click(within(row).getByTestId('override-reset'))
    expect(within(row).getByTestId('merge-tests-effective')).toHaveTextContent('In GitHub CI only (default: this repo has CI)')
  })

  it('shows the Merge tests row following Tests run in when the repo has no CI of its own', async () => {
    m.getRepoSettings.mockResolvedValue({ ...view(overrides), merge_tests_default: 'local', merge_tests_reason: 'this repo has no CI', tests_in_default: 'ci' })
    renderPage()
    const row = await screen.findByTestId('row-merge-tests')
    expect(within(row).getByTestId('merge-tests-effective')).toHaveTextContent('In GitHub CI only (follows Tests run in)')
  })

  it('shows the Tests run in default with its reason and saves an override', async () => {
    m.saveRepoSettings.mockImplementation(async (_r: string, b: RepoSettings) => view(b))
    renderPage()
    const trigger = await screen.findByTestId('settings-tests-in')
    expect(trigger).toHaveTextContent('Default (GitHub CI only)')
    const row = screen.getByTestId('row-tests-in')
    expect(within(row).getByTestId('tests-in-effective')).toHaveTextContent('GitHub CI only (default: this repo has CI)')
    await userEvent.click(trigger)
    await userEvent.click(await screen.findByRole('option', { name: 'On this Mac' }))
    expect(within(row).getByTestId('tests-in-effective')).toHaveTextContent('On this Mac (set for this repo)')
    await userEvent.click(screen.getByTestId('settings-save'))
    await waitFor(() => expect(m.saveRepoSettings).toHaveBeenCalled())
    expect((m.saveRepoSettings.mock.calls[0][1] as RepoSettings).tests_in).toBe('local')
  })

  it('warns when GitHub CI only is chosen but no CI was detected', async () => {
    m.getRepoSettings.mockResolvedValue({ ...view(overrides), tests_in_default: 'local', tests_in_reason: 'this repo has no CI' })
    renderPage()
    const trigger = await screen.findByTestId('settings-tests-in')
    const row = screen.getByTestId('row-tests-in')
    expect(within(row).queryByTestId('tests-in-no-ci-warning')).not.toBeInTheDocument() // the default is local: no warning
    await userEvent.click(trigger)
    await userEvent.click(await screen.findByRole('option', { name: 'GitHub CI only' }))
    expect(within(row).getByTestId('tests-in-no-ci-warning')).toHaveTextContent('No CI was detected, so no tests run before merge.')
  })

  it('does not warn about GitHub CI only when CI was detected', async () => {
    renderPage()
    const row = await screen.findByTestId('row-tests-in')
    expect(within(row).queryByTestId('tests-in-no-ci-warning')).not.toBeInTheDocument()
  })

  it('has a Local tests row: picks Near the change, shows Overridden, saves it and resets to null', async () => {
    m.saveRepoSettings.mockImplementation(async (_r: string, b: RepoSettings) => view(b))
    renderPage()
    const row = await screen.findByTestId('row-local-tests')
    expect(within(row).getByTestId('settings-local-tests')).toHaveTextContent('Default (everything)')
    expect(within(row).getByTestId('override-badge')).toHaveTextContent('Inherited')
    await userEvent.click(within(row).getByTestId('settings-local-tests'))
    await userEvent.click(await screen.findByRole('option', { name: 'Near the change' }))
    expect(within(row).getByTestId('override-badge')).toHaveTextContent('Overridden')
    await userEvent.click(screen.getByTestId('settings-save'))
    await waitFor(() => expect(m.saveRepoSettings).toHaveBeenCalledTimes(1))
    expect((m.saveRepoSettings.mock.calls[0][1] as RepoSettings).local_tests).toBe('near_change')
    await userEvent.click(within(row).getByTestId('override-reset'))
    expect(within(row).getByTestId('override-badge')).toHaveTextContent('Inherited')
    await userEvent.click(screen.getByTestId('settings-save'))
    await waitFor(() => expect(m.saveRepoSettings).toHaveBeenCalledTimes(2))
    expect((m.saveRepoSettings.mock.calls[1][1] as RepoSettings).local_tests).toBeNull()
  })

  it('tells why the weekday is disabled while the cleanup ticket is Off', async () => {
    renderPage()
    const row = await screen.findByTestId('row-follow-up-cleanup')
    await userEvent.click(within(row).getByTestId('settings-follow-up-cleanup'))
    await userEvent.click(await screen.findByRole('option', { name: 'Off' }))
    expect(within(row).getByTestId('follow-up-cleanup-day-note')).toHaveTextContent('ignored while the cleanup ticket is Off')
    expect(within(row).getByTestId('settings-follow-up-cleanup-day')).toHaveAttribute('aria-describedby')
  })

  it('ties the effective line to the Tests after a rebase select', async () => {
    renderPage()
    const row = await screen.findByTestId('row-merge-tests')
    const effective = within(row).getByTestId('merge-tests-effective')
    expect(within(row).getByTestId('settings-merge-tests').getAttribute('aria-describedby')).toContain(effective.id)
  })

  it('connects GitHub for a repo without a remote', async () => {
    m.listRepos.mockResolvedValue(makeList([makeRepo({ github: null })]))
    m.saveRepoSettings.mockImplementation(async (_r: string, b: RepoSettings) => view(b))
    renderPage()
    expect(await screen.findByTestId('connect-github')).toBeInTheDocument()
    await userEvent.type(await screen.findByTestId('settings-repo'), 'acme/site')
    await userEvent.type(screen.getByTestId('settings-base-branch'), 'develop')
    await userEvent.click(screen.getByTestId('settings-save'))
    await waitFor(() => expect(m.saveRepoSettings).toHaveBeenCalled())
    expect(m.saveRepoSettings.mock.calls[0][1]).toMatchObject({ repo: 'acme/site', base_branch: 'develop' })
  })

  it('rejects a bad owner/name', async () => {
    renderPage()
    await userEvent.type(await screen.findByTestId('settings-repo'), 'nope')
    expect(await screen.findByText(/owner\/name/, { selector: '[role=alert]' })).toBeInTheDocument()
    await userEvent.click(screen.getByTestId('settings-save'))
    expect(m.saveRepoSettings).not.toHaveBeenCalled()
  })

  it('pauses the engine and runs the explorer', async () => {
    m.pauseRuntime.mockResolvedValue({ ...RUNTIME, state: 'paused' })
    m.explore.mockResolvedValue({ ticket: 'explore', seq: 4 })
    const { router } = renderPage()
    await userEvent.click(await screen.findByTestId('settings-pause'))
    await waitFor(() => expect(m.pauseRuntime).toHaveBeenCalledWith('widgets'))
    await waitFor(() => expect(screen.getByTestId('settings-pause').textContent).toBe('Resume engine'))
    await userEvent.click(screen.getByTestId('settings-explore'))
    await waitFor(() => expect(m.explore).toHaveBeenCalledWith('widgets'))
    await waitFor(() => expect(router.state.location.pathname).toBe('/r/widgets/runs/explore/4'))
  })

  it('has a danger zone: relocate, and remove (files kept)', async () => {
    m.removeRepo.mockResolvedValue(undefined)
    const { router } = renderPage()
    await userEvent.click(await screen.findByTestId('settings-relocate'))
    expect(useRelocateRepoDialog.getState().repoId).toBe('widgets')
    await userEvent.click(screen.getByTestId('settings-remove'))
    const dialog = await screen.findByTestId('remove-repo-dialog')
    expect(dialog).toHaveTextContent('files')
    await userEvent.click(within(dialog).getByTestId('remove-confirm'))
    await waitFor(() => expect(m.removeRepo).toHaveBeenCalledWith('widgets'))
    await waitFor(() => expect(router.state.location.pathname).toBe('/'))
  })

  it('shows only relocate/remove for a missing repo', async () => {
    m.listRepos.mockResolvedValue(makeList([makeRepo({ state: 'missing', runtime: null })]))
    renderPage()
    expect(await screen.findByTestId('repo-missing')).toBeInTheDocument()
    expect(m.getRepoSettings).not.toHaveBeenCalled()
  })
})

describe('Default workflow', () => {
  it('offers active workflows plus auto, and saves the choice', async () => {
    m.saveRepoSettings.mockImplementation(async (_r: string, b: RepoSettings) => view(b))
    renderPage()
    const trigger = await screen.findByTestId('settings-default-workflow')
    expect(trigger).toHaveTextContent('First active dev workflow (auto)')
    await userEvent.click(trigger)
    expect(screen.queryByRole('option', { name: /off/ })).not.toBeInTheDocument() // inactive
    await userEvent.click(await screen.findByRole('option', { name: /Triage/ }))
    await userEvent.click(screen.getByTestId('settings-save'))
    await waitFor(() => expect(m.saveRepoSettings).toHaveBeenCalled())
    expect((m.saveRepoSettings.mock.calls[0] as [string, RepoSettings])[1].default_workflow).toBe('triage')
  })
})

const cand = (name: string, over: Partial<EnvCandidate> = {}): EnvCandidate => ({
  name, in_dotenv: false, in_environ: false, allowed: false, suggested: false, purpose: '', secret: false, ...over,
})

describe('Environment for agents and checks', () => {
  it('lists candidates with badges and a warning, toggles them and saves env_allow', async () => {
    m.listEnvCandidates.mockResolvedValue([
      cand('DATABASE_URL', { in_dotenv: true, suggested: true, purpose: 'Postgres for tests', secret: true }),
      cand('OPENAI_API_KEY', { in_environ: true }),
      cand('DEBUG', { in_dotenv: true, in_environ: true, allowed: true }),
    ])
    m.getRepoSettings.mockResolvedValue(view({ ...overrides, env_allow: ['DEBUG'] }))
    m.saveRepoSettings.mockImplementation(async (_r: string, b: RepoSettings) => view(b))
    renderPage()
    expect(await screen.findByTestId('env-warning')).toHaveTextContent('redacted from logs')
    const db = await screen.findByTestId('env-row-DATABASE_URL')
    expect(db).toHaveTextContent('In .env')
    expect(db).toHaveTextContent('Suggested')
    expect(db).toHaveTextContent('Postgres for tests')
    expect(screen.getByTestId('env-row-OPENAI_API_KEY')).toHaveTextContent('In environment')
    expect(screen.getByTestId('env-toggle-DEBUG')).toBeChecked()
    expect(screen.getByTestId('env-toggle-DATABASE_URL')).not.toBeChecked()
    await userEvent.click(screen.getByTestId('env-toggle-DATABASE_URL'))
    await userEvent.click(screen.getByTestId('env-toggle-DEBUG'))
    await userEvent.click(screen.getByTestId('settings-save'))
    await waitFor(() => expect(m.saveRepoSettings).toHaveBeenCalled())
    expect((m.saveRepoSettings.mock.calls[0][1] as RepoSettings).env_allow).toEqual(['DATABASE_URL'])
  })

  it('keeps an allowed name the server no longer lists, and shows an empty state', async () => {
    m.getRepoSettings.mockResolvedValue(view({ ...overrides, env_allow: ['OLD_KEY'] }))
    renderPage()
    expect(await screen.findByTestId('env-toggle-OLD_KEY')).toBeChecked()
  })

  it('empty list and load error', async () => {
    renderPage()
    expect(await screen.findByTestId('env-empty')).toBeInTheDocument()
  })

  it('shows an error with retry when the list fails', async () => {
    m.listEnvCandidates.mockRejectedValueOnce(new Error('boom')).mockResolvedValue([cand('A')])
    renderPage()
    expect(await screen.findByTestId('env-error')).toHaveTextContent('boom')
    await userEvent.click(within(screen.getByTestId('env-error')).getByRole('button', { name: /Retry/ }))
    expect(await screen.findByTestId('env-row-A')).toBeInTheDocument()
  })
})

describe('Learn from runs (repo)', () => {
  it('inherits the global value, can be overridden to off and reset', async () => {
    m.saveRepoSettings.mockImplementation(async (_r: string, b: RepoSettings) => view(b))
    renderPage()
    const trigger = await screen.findByTestId('settings-learn')
    await waitFor(() => expect(trigger).toHaveTextContent('Inherit (on)'))
    expect(within(screen.getByTestId('row-learn')).getByTestId('override-badge')).toHaveTextContent('Inherited')
    await userEvent.click(trigger)
    await userEvent.click(await screen.findByRole('option', { name: 'Off' }))
    expect(within(screen.getByTestId('row-learn')).getByTestId('override-badge')).toHaveTextContent('Overridden')
    await userEvent.click(screen.getByTestId('settings-save'))
    await waitFor(() => expect(m.saveRepoSettings).toHaveBeenCalled())
    expect((m.saveRepoSettings.mock.calls[0][1] as RepoSettings).learn_from_runs).toBe(false)
  })
})

describe('Weekly follow-up cleanup (repo)', () => {
  it('is on by default, has a weekday and both are saved', async () => {
    m.saveRepoSettings.mockImplementation(async (_r: string, b: RepoSettings) => view(b))
    renderPage()
    const sw = await screen.findByTestId('settings-follow-up-cleanup')
    expect(sw).toHaveTextContent('Default (on)')
    expect(screen.getByTestId('settings-follow-up-cleanup-day')).toHaveTextContent('Default (Monday)')
    await userEvent.click(screen.getByTestId('settings-follow-up-cleanup-day'))
    await userEvent.click(await screen.findByRole('option', { name: 'Friday' }))
    await userEvent.click(sw)
    await userEvent.click(await screen.findByRole('option', { name: 'Off' }))
    await userEvent.click(screen.getByTestId('settings-save'))
    await waitFor(() => expect(m.saveRepoSettings).toHaveBeenCalled())
    const saved = m.saveRepoSettings.mock.calls[0][1] as RepoSettings
    expect(saved.follow_up_cleanup).toBe(false)
    expect(saved.follow_up_cleanup_day).toBe('fri')
  })
})

describe('Reuse the Coder\'s tests (repo)', () => {
  it('shows the default, can be turned off, shows Overridden, saves false and resets to inherit', async () => {
    m.saveRepoSettings.mockImplementation(async (_r: string, b: RepoSettings) => view(b))
    renderPage()
    const row = await screen.findByTestId('row-reuse-agent-tests')
    expect(row).toHaveTextContent(/already ran cleanly/)
    const trigger = screen.getByTestId('settings-reuse-agent-tests')
    expect(trigger).toHaveTextContent('Default (on)')
    expect(within(row).getByTestId('override-badge')).toHaveTextContent('Inherited')
    await userEvent.click(trigger)
    await userEvent.click(await screen.findByRole('option', { name: 'Off' }))
    expect(within(row).getByTestId('override-badge')).toHaveTextContent('Overridden')
    await userEvent.click(screen.getByTestId('settings-save'))
    await waitFor(() => expect(m.saveRepoSettings).toHaveBeenCalled())
    expect((m.saveRepoSettings.mock.calls[0][1] as RepoSettings).reuse_agent_tests).toBe(false)
    await userEvent.click(within(row).getByTestId('override-reset'))
    expect(screen.getByTestId('settings-reuse-agent-tests')).toHaveTextContent('Default (on)')
  })
})

describe('Stack umbrellas (repo)', () => {
  it('has a one-line description and is the anchor of the concurrency row', async () => {
    renderPage()
    const row = await screen.findByTestId('row-stack-umbrellas')
    expect(row).toHaveTextContent(/each starts on top of the one it depends on/)
    expect(row).toHaveTextContent(/mifal:no-stack/)
    expect(document.getElementById('row-max-concurrent')).toBe(screen.getByTestId('row-max-concurrent'))
  })

  it('defaults to on, can be set to off and is saved', async () => {
    m.saveRepoSettings.mockImplementation(async (_r: string, b: RepoSettings) => view(b))
    renderPage()
    const trigger = await screen.findByTestId('settings-stack-umbrellas')
    expect(trigger).toHaveTextContent('Default (on)')
    await userEvent.click(trigger)
    await userEvent.click(await screen.findByRole('option', { name: 'Off' }))
    await userEvent.click(screen.getByTestId('settings-save'))
    await waitFor(() => expect(m.saveRepoSettings).toHaveBeenCalled())
    expect((m.saveRepoSettings.mock.calls[0][1] as RepoSettings).stack_umbrellas).toBe(false)
  })

  it('has an "Only mifal changes labels" switch, off by default, that is saved', async () => {
    m.saveRepoSettings.mockImplementation(async (_r: string, b: RepoSettings) => view(b))
    renderPage()
    const sw = await screen.findByTestId('settings-labels-locked')
    expect(sw).toHaveAttribute('aria-checked', 'false')
    await userEvent.click(sw)
    await userEvent.click(screen.getByTestId('settings-save'))
    await waitFor(() => expect(m.saveRepoSettings).toHaveBeenCalled())
    expect((m.saveRepoSettings.mock.calls[0][1] as RepoSettings).labels_locked).toBe(true)
  })

  it('has a "Keep idle worktrees" days field that shows the default and is saved', async () => {
    m.saveRepoSettings.mockImplementation(async (_r: string, b: RepoSettings) => view(b))
    renderPage()
    const field = await screen.findByLabelText('Keep idle worktrees')
    expect(field).toHaveValue('')
    expect(field).toHaveAttribute('placeholder', '3')
    await userEvent.type(field, '7')
    await userEvent.click(screen.getByTestId('settings-save'))
    await waitFor(() => expect(m.saveRepoSettings).toHaveBeenCalled())
    expect((m.saveRepoSettings.mock.calls[0][1] as RepoSettings).worktree_keep_days).toBe(7)
  })

  it('has phone shot limits that show the defaults, validate and are saved', async () => {
    m.saveRepoSettings.mockImplementation(async (_r: string, b: RepoSettings) => view(b))
    renderPage()
    const routes = await screen.findByLabelText('Phone shots: routes per run')
    const limit = screen.getByLabelText('Phone shots: time limit')
    expect(routes).toHaveAttribute('placeholder', '6')
    expect(limit).toHaveAttribute('placeholder', '240')
    await userEvent.type(routes, '0')
    await userEvent.type(limit, '10')
    expect(await screen.findByText(/Between 30 and 3,?600 seconds/)).toBeInTheDocument()
    await userEvent.type(limit, '0')
    await userEvent.click(screen.getByTestId('settings-save'))
    await waitFor(() => expect(m.saveRepoSettings).toHaveBeenCalled())
    const saved = m.saveRepoSettings.mock.calls[0][1] as RepoSettings
    expect([saved.phone_audit_max_routes, saved.phone_audit_timeout_s]).toEqual([0, 100])
  })

  it('has an "Idle poll interval" field that shows the default, validates and is saved', async () => {
    m.saveRepoSettings.mockImplementation(async (_r: string, b: RepoSettings) => view(b))
    renderPage()
    const field = await screen.findByLabelText('Idle poll interval')
    expect(field).toHaveValue('')
    expect(field).toHaveAttribute('placeholder', '180')
    await userEvent.type(field, '4')
    await userEvent.click(screen.getByTestId('settings-save'))
    expect(m.saveRepoSettings).not.toHaveBeenCalled()
    await userEvent.clear(field)
    await userEvent.type(field, '300')
    await userEvent.click(screen.getByTestId('settings-save'))
    await waitFor(() => expect(m.saveRepoSettings).toHaveBeenCalled())
    expect((m.saveRepoSettings.mock.calls[0][1] as RepoSettings).idle_poll_interval_s).toBe(300)
  })
})
