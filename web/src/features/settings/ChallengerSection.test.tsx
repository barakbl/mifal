import { screen, waitFor } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { beforeEach, describe, expect, it, vi } from 'vitest'
import { renderApp, stubMatchMedia } from '@/features/repos/testUtils'
import { api } from '@/lib/api/client'
import type { GlobalSettings } from '@/lib/api/types'
import { challengerFromForm, toChallengerForm, validateChallenger } from './challengerForm'
import GlobalSettingsPage from './GlobalSettingsPage'
import { CATALOG, CHALLENGER_DEFAULTS, MANAGER_DEFAULTS } from './managerFixtures'

vi.mock('sonner', () => ({ toast: Object.assign(vi.fn(), { success: vi.fn(), error: vi.fn() }) }))
vi.mock('@/components/site-header', () => ({ SiteHeader: () => null }))
vi.mock('@/lib/api/client', async (orig) => {
  const mod = await orig<typeof import('@/lib/api/client')>()
  return {
    ...mod,
    api: {
      getManagerCatalog: vi.fn(), listRepos: vi.fn(), getGlobalSettings: vi.fn(), saveGlobalSettings: vi.fn(), getMachineDoctor: vi.fn(), getChatStatus: vi.fn(),
      listRuns: vi.fn(), listWorkflowTypes: vi.fn(), getFeatures: vi.fn(), setFeature: vi.fn(),
    },
  }
})
const m = api as unknown as Record<string, ReturnType<typeof vi.fn>>

const global: GlobalSettings = {
  challenger: CHALLENGER_DEFAULTS,
  poll_interval_s: 30, max_concurrent_total: 5, max_concurrent_checks: 2, default_model: 'claude-sonnet-5-5', default_effort: null, host: '127.0.0.1', port: 8765, learn_from_runs: true, self_update: 'notify', self_update_interval_s: 120, chat: { telegram_enabled: false, notify_question: true, notify_environment: true, notify_run_failed: true, notify_merge_failed: true, notify_needs_review: true, notify_base_red: true, notify_usage_limit: true }, merge_manager: false, manager: MANAGER_DEFAULTS, node_name: '', auto_take_authors: [],
  limits: { agent_timeout_s: 1200, agent_max_turns: 60, check_timeout_s: 600, run_max_cost_usd: 5, run_max_duration_s: 7200, agent_extensions: 2 },
}
const toggle = (state: 'on' | 'off') => ({ toggles: [{ name: 'mifal-1204-challenger', description: '', state, ticket: null, pr: null, created_at: '', changed_at: '', changed_by: '', declared: true, cleanup: false }], new: [] })

beforeEach(() => {
  vi.resetAllMocks()
  stubMatchMedia()
  m.getGlobalSettings.mockResolvedValue(global)
  m.getManagerCatalog.mockResolvedValue(CATALOG)
  m.getMachineDoctor.mockResolvedValue({ ok: true, checks: [] })
  m.listWorkflowTypes.mockResolvedValue([])
  m.listRepos.mockResolvedValue({ repos: [], last_repo: null })
  m.getFeatures.mockResolvedValue(toggle('on'))
})

describe('Challenger section of the settings', () => {
  it('shows the switch on, the cap and the limits', async () => {
    renderApp(<GlobalSettingsPage />, { path: '/settings', route: '/settings' })
    expect(await screen.findByTestId('settings-challenger-cap-input')).toHaveValue('25')
    await waitFor(() => expect(screen.getByTestId('settings-challenger-on')).toBeChecked())
    expect(screen.getByTestId('settings-challenger-look-max-input')).toHaveValue('1')
    expect(screen.getByTestId('settings-challenger-own-input')).toHaveValue('5')
    expect(screen.getByTestId('settings-challenger-cards-input')).toHaveValue('3')
    expect(screen.getByTestId('settings-challenger-fields')).not.toHaveAttribute('data-disabled')
  })

  it('shows it off with the limits dimmed', async () => {
    m.getFeatures.mockResolvedValue(toggle('off'))
    renderApp(<GlobalSettingsPage />, { path: '/settings', route: '/settings' })
    await waitFor(() => expect(screen.getByTestId('settings-challenger-fields')).toHaveAttribute('data-disabled'))
    expect(screen.getByTestId('settings-challenger-on')).not.toBeChecked()
    expect(screen.getByTestId('settings-challenger-switch')).toHaveTextContent('No looks and no fact checks')
  })

  it('turns the feature on through the toggle API', async () => {
    m.getFeatures.mockResolvedValue(toggle('off'))
    m.setFeature.mockResolvedValue({})
    renderApp(<GlobalSettingsPage />, { path: '/settings', route: '/settings' })
    await userEvent.click(await screen.findByTestId('settings-challenger-on'))
    expect(m.setFeature).toHaveBeenCalledWith('mifal-1204-challenger', { state: 'on' })
  })

  it('saves the cap with the settings form', async () => {
    m.saveGlobalSettings.mockImplementation((b: GlobalSettings) => Promise.resolve(b))
    renderApp(<GlobalSettingsPage />, { path: '/settings', route: '/settings' })
    const cap = await screen.findByTestId('settings-challenger-cap-input')
    await userEvent.clear(cap)
    await userEvent.type(cap, '40')
    await userEvent.click(await screen.findByRole('button', { name: /save/i }))
    await waitFor(() => expect(m.saveGlobalSettings).toHaveBeenCalled())
    expect(m.saveGlobalSettings.mock.calls[0][0].challenger).toEqual({ ...CHALLENGER_DEFAULTS, weekly_cap_usd: 40 })
  })

  it('refuses a look maximum above the cap before saving, with the error and next step', async () => {
    renderApp(<GlobalSettingsPage />, { path: '/settings', route: '/settings' })
    const look = await screen.findByTestId('settings-challenger-look-max-input')
    await userEvent.clear(look)
    await userEvent.type(look, '30')
    await userEvent.click(await screen.findByRole('button', { name: /save/i }))
    expect(await screen.findByText(/error: a look may cost more than the weekly cap\. next:/)).toBeInTheDocument()
    expect(m.saveGlobalSettings).not.toHaveBeenCalled()
  })
})

describe('challengerForm', () => {
  it('round-trips the saved values', () => {
    expect(challengerFromForm(toChallengerForm(CHALLENGER_DEFAULTS), CHALLENGER_DEFAULTS)).toEqual(CHALLENGER_DEFAULTS)
  })
  it('refuses amounts and counts that are not numbers or are negative', () => {
    const e = validateChallenger({ ...toChallengerForm(CHALLENGER_DEFAULTS), ch_cap: '-1', ch_own: '1.5', ch_cards: 'x', ch_model: '' })
    expect(Object.keys(e).sort()).toEqual(['ch_cap', 'ch_cards', 'ch_model', 'ch_own'])
    expect(validateChallenger(toChallengerForm(CHALLENGER_DEFAULTS))).toEqual({})
  })
})
