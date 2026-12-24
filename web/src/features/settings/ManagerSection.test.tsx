import { screen, waitFor, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { beforeEach, describe, expect, it, vi } from 'vitest'
import { renderApp, stubMatchMedia } from '@/features/repos/testUtils'
import { api } from '@/lib/api/client'
import type { GlobalSettings, ManagerDefaults } from '@/lib/api/types'
import { useState } from 'react'
import { fromGlobalForm, fromRepoForm, toGlobalForm, toRepoForm, validateGlobal, type FormValues } from './forms'
import { CATALOG, CHALLENGER_DEFAULTS, MANAGER_DEFAULTS, NO_MANAGER_OVERRIDES } from './managerFixtures'
import { ManagerSection } from './ManagerSection'
import type { ManagerScope } from './managerForm'

vi.mock('@/lib/api/client', async (orig) => {
  const mod = await orig<typeof import('@/lib/api/client')>()
  return { ...mod, api: { getManagerCatalog: vi.fn() } }
})
const m = api as unknown as Record<string, ReturnType<typeof vi.fn>>

const GLOBAL_BASE = {
  poll_interval_s: 30, max_concurrent_total: 5, max_concurrent_checks: 2, default_model: 'claude-sonnet-5-5', default_effort: null, host: '127.0.0.1', port: 8765,
  learn_from_runs: true, self_update: 'notify', self_update_interval_s: 120, chat: {}, merge_manager: false, node_name: '', auto_take_authors: [],
  limits: { agent_timeout_s: 1200, agent_max_turns: 60, check_timeout_s: 600, run_max_cost_usd: 5, run_max_duration_s: 7200, agent_extensions: 2 },
} as never

let latest: FormValues = {}

/** The section with the form state of a settings page. */
function Harness({ scope, initial, inherited, errors = {} }: { scope: ManagerScope; initial: FormValues; inherited?: ManagerDefaults; errors?: Record<string, string> }) {
  const [values, setValues] = useState<FormValues>(initial)
  latest = values
  return <ManagerSection scope={scope} values={values} set={(k, v) => setValues((f) => ({ ...f, [k]: v }))} errors={errors} inherited={inherited} />
}

const globalForm = (manager: Partial<ManagerDefaults> = {}) => toGlobalForm({ ...(GLOBAL_BASE as object), manager: { ...MANAGER_DEFAULTS, ...manager } } as never)
const repoForm = () => toRepoForm({ manager: NO_MANAGER_OVERRIDES, limits: {}, env_allow: [] } as never)

async function pick(testId: string, option: string) {
  await userEvent.click(screen.getByTestId(testId))
  await userEvent.click(await screen.findByRole('option', { name: option }))
}

beforeEach(() => {
  vi.resetAllMocks()
  stubMatchMedia()
  m.getManagerCatalog.mockResolvedValue(CATALOG)
})

describe('ManagerSection', () => {
  it('keeps the Challenger settings when the form is saved', () => {
    const g = { ...(GLOBAL_BASE as object), manager: MANAGER_DEFAULTS, challenger: { ...CHALLENGER_DEFAULTS, weekly_cap_usd: 40 } } as never as GlobalSettings
    expect(fromGlobalForm(toGlobalForm(g), g).challenger).toEqual(g.challenger)
  })

  it('groups the actions, with a description and an undo note on each row', async () => {
    renderApp(<Harness scope="global" initial={globalForm()} />)
    const rows = await screen.findByTestId('mgr-actions')
    await within(rows).findByTestId('mgr-group-Run')
    for (const g of ['Run', 'CI & merge', 'Board', 'Follow-up', 'Questions']) expect(within(rows).getByTestId(`mgr-group-${g}`)).toBeInTheDocument()
    const row = screen.getByTestId('mgr-action-resume')
    expect(row).toHaveTextContent('Does resume.')
    expect(screen.getByTestId('mgr-undo-resume')).toHaveTextContent('Undo of resume.')
    expect(within(screen.getByTestId('mgr-group-Run')).getAllByRole('listitem')).toHaveLength(2)
  })

  it('warns on a risky action set to auto, and on no other', async () => {
    renderApp(<Harness scope="global" initial={globalForm()} />)
    await screen.findByTestId('mgr-action-close_issue')
    expect(screen.queryByTestId('mgr-warning-close_issue')).toBeNull()
    await pick('mgr-level-close_issue', 'Auto')
    expect(await screen.findByTestId('mgr-warning-close_issue')).toHaveTextContent('without asking')
    await pick('mgr-level-answer', 'Auto') // not risky
    expect(screen.queryByTestId('mgr-warning-answer')).toBeNull()
    await pick('mgr-level-close_issue', 'Suggest')
    expect(screen.queryByTestId('mgr-warning-close_issue')).toBeNull()
  })

  it('warns for each risky action that is auto already (cancel_run, change_setting)', async () => {
    renderApp(<Harness scope="global" initial={globalForm({ levels: { cancel_run: 'auto', change_setting: 'auto', resume: 'auto' } })} />)
    expect(await screen.findByTestId('mgr-warning-cancel_run')).toBeInTheDocument()
    expect(screen.getByTestId('mgr-warning-change_setting')).toBeInTheDocument()
    expect(screen.queryByTestId('mgr-warning-resume')).toBeNull()
  })

  it('warns in a repo when the action is auto by the global setting it inherits', async () => {
    const inherited = { ...MANAGER_DEFAULTS, levels: { cancel_run: 'auto' as const } }
    renderApp(<Harness scope="repo" initial={repoForm()} inherited={inherited} />)
    expect(await screen.findByTestId('mgr-warning-cancel_run')).toBeInTheDocument()
    await pick('mgr-level-cancel_run', 'Off')
    expect(screen.queryByTestId('mgr-warning-cancel_run')).toBeNull()
  })

  it('a repo shows "inherited from global" for an empty field and not for an overridden one', async () => {
    const inherited = { ...MANAGER_DEFAULTS, enabled: true, daily_cap_usd: 8 }
    renderApp(<Harness scope="repo" initial={repoForm()} inherited={inherited} />)
    expect(await screen.findByTestId('mgr-inherited-daily_cap_usd')).toHaveTextContent('Inherited from global (8 USD)')
    expect(screen.getByTestId('mgr-inherited-enabled')).toHaveTextContent('Inherited from global (on)')
    expect(screen.getByTestId('mgr-inherited-model')).toHaveTextContent('claude-sonnet-5-5')
    expect(screen.getByTestId('settings-mgr-daily_cap_usd')).toHaveAttribute('placeholder', '8')
    await userEvent.type(screen.getByTestId('settings-mgr-daily_cap_usd'), '2')
    expect(screen.queryByTestId('mgr-inherited-daily_cap_usd')).toBeNull()
    expect(screen.getByTestId('mgr-level-resume')).toHaveTextContent('Inherit (Auto)')
  })

  it('has a switch globally and an inherit / on / off choice per repo', async () => {
    const { unmount } = renderApp(<Harness scope="global" initial={globalForm()} />)
    const sw = await screen.findByRole('switch', { name: 'Board manager' })
    expect(sw).not.toBeChecked()
    await userEvent.click(sw)
    expect(latest.mgr_enabled).toBe('on')
    unmount()
    renderApp(<Harness scope="repo" initial={repoForm()} inherited={MANAGER_DEFAULTS} />)
    await pick('settings-mgr-enabled', 'On')
    expect(latest.mgr_enabled).toBe('on')
  })

  it('puts the chosen levels, model and cap in the global payload', async () => {
    renderApp(<Harness scope="global" initial={globalForm()} />)
    await screen.findByTestId('mgr-action-resume')
    await pick('mgr-level-resume', 'Off')
    await userEvent.clear(screen.getByTestId('settings-mgr-daily_cap_usd'))
    await userEvent.type(screen.getByTestId('settings-mgr-daily_cap_usd'), '12.5')
    await pick('settings-mgr-escalation_model-select', 'Custom model id…')
    await userEvent.clear(screen.getByTestId('settings-mgr-escalation_model'))
    await userEvent.type(screen.getByTestId('settings-mgr-escalation_model'), 'claude-fable-5-2')
    const body = fromGlobalForm(latest, { ...(GLOBAL_BASE as object), manager: MANAGER_DEFAULTS } as never)
    expect(body.manager).toEqual({ ...MANAGER_DEFAULTS, levels: { resume: 'off' }, daily_cap_usd: 12.5, escalation_model: 'claude-fable-5-2' })
  })

  it('lists the review model and effort, and puts them in the global payload', async () => {
    renderApp(<Harness scope="global" initial={globalForm()} />)
    expect(await screen.findByTestId('settings-mgr-review_model-select')).toBeInTheDocument()
    expect(latest.mgr_review_model).toBe('claude-opus-5-5')
    await pick('settings-mgr-review_effort', 'Low')
    const body = fromGlobalForm(latest, { ...(GLOBAL_BASE as object), manager: MANAGER_DEFAULTS } as never)
    expect(body.manager).toEqual({ ...MANAGER_DEFAULTS, review_effort: 'low' })
  })

  it('puts only what a repo overrides in its payload', async () => {
    renderApp(<Harness scope="repo" initial={repoForm()} inherited={MANAGER_DEFAULTS} />)
    await screen.findByTestId('mgr-action-resume')
    await pick('mgr-level-close_issue', 'Auto')
    await pick('settings-mgr-paused', 'On')
    const body = fromRepoForm(latest, { limits: {}, env_allow: [] } as never)
    expect(body.manager).toEqual({ ...NO_MANAGER_OVERRIDES, paused: true, levels: { close_issue: 'auto' } })
    await pick('mgr-level-close_issue', 'Inherit (Suggest)')
    expect(fromRepoForm(latest, { limits: {}, env_allow: [] } as never).manager?.levels).toEqual({})
  })

  it('has a Daily digest switch that is off by default and saved globally, keeping the other keys', async () => {
    renderApp(<Harness scope="global" initial={globalForm()} />)
    await screen.findByTestId('mgr-action-resume')
    expect(screen.getByTestId('row-mgr-digest')).toHaveTextContent(/08:00 UTC/)
    const sw = screen.getByTestId('settings-mgr-digest')
    expect(sw).toHaveAttribute('aria-checked', 'false')
    await userEvent.click(sw)
    const body = fromGlobalForm(latest, { ...(GLOBAL_BASE as object), manager: MANAGER_DEFAULTS } as never)
    expect(body.manager).toEqual({ ...MANAGER_DEFAULTS, digest: true })
  })

  it('shows the inherited digest value for a repo and saves an override', async () => {
    renderApp(<Harness scope="repo" initial={repoForm()} inherited={{ ...MANAGER_DEFAULTS, digest: true }} />)
    await screen.findByTestId('mgr-action-resume')
    expect(screen.getByTestId('mgr-inherited-digest')).toHaveTextContent('Inherited from global (on)')
    await pick('settings-mgr-digest', 'Off')
    expect(fromRepoForm(latest, { limits: {}, env_allow: [] } as never).manager?.digest).toBe(false)
    await pick('settings-mgr-digest', 'Inherit (on)')
    expect(fromRepoForm(latest, { limits: {}, env_allow: [] } as never).manager?.digest).toBeNull()
  })

  it('refuses a negative cap and a bad model before the save', async () => {
    renderApp(<Harness scope="global" initial={globalForm()} />)
    await screen.findByTestId('mgr-action-resume')
    await userEvent.clear(screen.getByTestId('settings-mgr-daily_cap_usd'))
    await userEvent.type(screen.getByTestId('settings-mgr-daily_cap_usd'), '-1')
    await pick('settings-mgr-model-select', 'Custom model id…')
    await userEvent.clear(screen.getByTestId('settings-mgr-model'))
    await userEvent.type(screen.getByTestId('settings-mgr-model'), 'no spaces!')
    const errors = validateGlobal(latest)
    expect(errors.mgr_daily_cap_usd).toMatch(/Between 0 and/)
    expect(errors.mgr_model).toMatch(/Use letters/)
  })

  it('renders at a phone and a desktop width: 44 px controls on mobile, a stacked row that becomes two columns', async () => {
    for (const width of [390, 1280]) {
      window.innerWidth = width
      const { unmount } = renderApp(<Harness scope="global" initial={globalForm()} />)
      await waitFor(() => expect(screen.getByTestId('mgr-action-resume')).toBeInTheDocument())
      const row = screen.getByTestId('mgr-action-resume')
      expect(row.className).toContain('md:grid-cols-')
      expect(screen.getByTestId('mgr-level-resume').className).toContain('h-11')
      expect(screen.getByTestId('mgr-level-resume').className).toContain('md:h-9')
      expect(screen.getByTestId('settings-mgr-model-select').className).toContain('h-11')
      unmount()
    }
  })

  it('picks a known model from the list; a typed id needs the custom entry', async () => {
    renderApp(<Harness scope="repo" initial={repoForm()} inherited={MANAGER_DEFAULTS} />)
    await screen.findByTestId('mgr-action-resume')
    expect(screen.queryByTestId('settings-mgr-model')).not.toBeInTheDocument()
    await pick('settings-mgr-model-select', 'Claude Opus 5.5')
    expect(latest.mgr_model).toBe('claude-opus-5-5')
    expect(screen.queryByTestId('settings-mgr-model')).not.toBeInTheDocument()
    await pick('settings-mgr-model-select', 'Custom model id…')
    expect(screen.getByTestId('settings-mgr-model')).toBeInTheDocument()
    await pick('settings-mgr-model-select', `Inherit (${MANAGER_DEFAULTS.model})`)
    expect(latest.mgr_model).toBe('')
  })

  it('opens Advanced by itself when a hidden field has an error, and counts them', async () => {
    const { unmount } = renderApp(<Harness scope="global" initial={globalForm()} />)
    await screen.findByTestId('mgr-action-resume')
    expect(screen.getByTestId('mgr-advanced')).not.toHaveAttribute('open')
    expect(screen.queryByTestId('mgr-advanced-errors')).not.toBeInTheDocument()
    unmount()
    renderApp(<Harness scope="global" initial={globalForm()} errors={{ mgr_stuck_factor: 'Between 1 and 20' }} />)
    await screen.findByTestId('mgr-action-resume')
    expect(screen.getByTestId('mgr-advanced')).toHaveAttribute('open')
    expect(screen.getByTestId('mgr-advanced-errors')).toHaveTextContent('1 error')
  })
})
