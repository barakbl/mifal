import { screen, waitFor } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { beforeEach, describe, expect, it, vi } from 'vitest'
import { renderApp, stubMatchMedia } from '@/features/repos/testUtils'
import { api } from '@/lib/api/client'
import type { TogglesSetupView } from '@/lib/api/types'
import { TogglesSetupCard } from './TogglesSetupCard'

vi.mock('sonner', () => ({ toast: { success: vi.fn(), error: vi.fn() } }))
vi.mock('@/lib/api/client', async (orig) => {
  const mod = await orig<typeof import('@/lib/api/client')>()
  return { ...mod, api: { getTogglesSetup: vi.fn(), startTogglesSetup: vi.fn(), checkTogglesSetup: vi.fn(), revealTogglesToken: vi.fn() } }
})
const m = api as unknown as Record<string, ReturnType<typeof vi.fn>>

const TICKET = { number: 41, url: 'https://github.com/acme/widgets/issues/41', state: 'open' as const, run_status: 'running' as const, run_current: ['Coder'], pr: null }
const BASE: TogglesSetupView = {
  state: 'not_set_up', stack: 'other', ticket: null, reason: '', hint: '', toggle_count: null,
  admin_env: 'MIFAL_TOGGLES_WIDGETS_ADMIN_TOKEN', smoke_env: 'MIFAL_TOGGLES_WIDGETS_SMOKE_TOKEN',
  prod_env_names: ['MIFAL_ADMIN_TOKEN', 'MIFAL_SMOKE_TOKEN', 'MIFAL_TRUSTED_PROXIES'], checked_at: null,
}
const view = (v: Partial<TogglesSetupView>): TogglesSetupView => ({ ...BASE, ...v })

function renderIt() {
  return renderApp(<TogglesSetupCard repo="widgets" />)
}

beforeEach(() => {
  vi.resetAllMocks()
  stubMatchMedia()
})

describe('TogglesSetupCard', () => {
  it('not set up: one line on what toggles give and the button, no Check again', async () => {
    m.getTogglesSetup.mockResolvedValue(view({}))
    renderIt()
    expect(await screen.findByTestId('toggles-start')).toHaveTextContent('Add feature toggle support')
    expect(screen.getByText(/Off, switch to Testers/)).toBeInTheDocument()
    expect(screen.queryByTestId('toggles-check')).toBeNull()
    expect(screen.queryByTestId('toggles-prod-step')).toBeNull()
    expect(screen.getByTestId('toggles-start').className).toContain('max-md:h-11')
  })

  it('the button starts the setup once and moves the card to the ticket', async () => {
    m.getTogglesSetup.mockResolvedValue(view({}))
    let resolve: (v: TogglesSetupView) => void = () => {}
    m.startTogglesSetup.mockReturnValue(new Promise<TogglesSetupView>((r) => { resolve = r }))
    renderIt()
    const btn = await screen.findByTestId('toggles-start')
    await userEvent.click(btn)
    await userEvent.click(btn) // a second click while the first is running
    expect(m.startTogglesSetup).toHaveBeenCalledTimes(1)
    expect(btn).toBeDisabled()
    resolve(view({ state: 'ticket_open', ticket: TICKET }))
    await waitFor(() => expect(screen.getByTestId('toggles-state')).toHaveTextContent('Setup ticket open'))
    expect(screen.getByTestId('toggles-ticket-link')).toHaveAttribute('href', TICKET.url)
    expect(screen.queryByTestId('toggles-start')).toBeNull()
    expect(screen.getByTestId('toggles-prod-step')).toHaveTextContent('MIFAL_TRUSTED_PROXIES')
  })

  it('ticket open shows the run state and a link', async () => {
    m.getTogglesSetup.mockResolvedValue(view({ state: 'ticket_open', ticket: TICKET }))
    renderIt()
    expect(await screen.findByTestId('toggles-ticket-link')).toHaveTextContent('#41')
    expect(screen.getByText('Coder')).toBeInTheDocument()
    expect(screen.getByTestId('toggles-check')).toBeEnabled()
  })

  it('merged, waiting for deploy', async () => {
    m.getTogglesSetup.mockResolvedValue(view({ state: 'waiting_deploy', ticket: { ...TICKET, state: 'closed', run_status: 'succeeded' } }))
    renderIt()
    expect(await screen.findByTestId('toggles-state')).toHaveTextContent('Merged, waiting for deploy')
    expect(screen.getByText(/waits for the deploy/)).toBeInTheDocument()
  })

  it('deployed, cannot connect: the reason and what to do', async () => {
    m.getTogglesSetup.mockResolvedValue(view({
      state: 'cannot_connect', ticket: { ...TICKET, state: 'closed' }, reason: '401: the admin token is not set in prod',
      hint: 'Set MIFAL_ADMIN_TOKEN in the environment, then redeploy.',
    }))
    renderIt()
    expect(await screen.findByTestId('toggles-reason')).toHaveTextContent('401: the admin token is not set in prod')
    expect(screen.getByTestId('toggles-reason')).toHaveTextContent('then redeploy')
    expect(screen.getByTestId('toggles-reason').className).toContain('break-words')
  })

  it('connected: the toggle count and a link to the Toggles page, no token step', async () => {
    m.getTogglesSetup.mockResolvedValue(view({ state: 'connected', toggle_count: 3 }))
    renderIt()
    expect(await screen.findByTestId('toggles-count')).toHaveTextContent('3 toggles')
    expect(screen.getByTestId('toggles-link')).toHaveAttribute('href', '/toggles')
    expect(screen.queryByTestId('toggles-prod-step')).toBeNull()
  })

  it('Check again runs a fresh check and shows the result', async () => {
    m.getTogglesSetup.mockResolvedValue(view({ state: 'cannot_connect', reason: 'unreachable: nothing listens', hint: 'Check the URL.' }))
    m.checkTogglesSetup.mockResolvedValue(view({ state: 'connected', toggle_count: 1 }))
    renderIt()
    await userEvent.click(await screen.findByTestId('toggles-check'))
    expect(m.checkTogglesSetup).toHaveBeenCalledWith('widgets')
    expect(await screen.findByTestId('toggles-count')).toHaveTextContent('1 toggle')
  })

  it('copy buttons fetch the token on click, put it on the clipboard and never render it', async () => {
    const writeText = vi.fn().mockResolvedValue(undefined)
    Object.defineProperty(navigator, 'clipboard', { value: { writeText }, configurable: true })
    m.getTogglesSetup.mockResolvedValue(view({ state: 'ticket_open', ticket: TICKET }))
    m.revealTogglesToken.mockResolvedValue({ name: 'MIFAL_TOGGLES_WIDGETS_ADMIN_TOKEN', value: 'secret-token-value-123' })
    renderIt()
    await screen.findByTestId('toggles-prod-step')
    expect(m.revealTogglesToken).not.toHaveBeenCalled() // nothing is fetched until the click
    await userEvent.click(screen.getByTestId('toggles-copy-admin'))
    await waitFor(() => expect(writeText).toHaveBeenCalledWith('secret-token-value-123'))
    expect(m.revealTogglesToken).toHaveBeenCalledWith('widgets', 'admin')
    expect(document.body.textContent).not.toContain('secret-token-value-123')
    expect(screen.getByTestId('toggles-prod-step')).toHaveTextContent('MIFAL_SMOKE_TOKEN')
    expect(screen.getByTestId('toggles-copy-smoke').className).toContain('max-md:h-11')
  })

  it('Check again says it checked, also when nothing changed', async () => {
    const same = view({ state: 'cannot_connect', reason: 'unreachable', checked_at: '2026-12-13T10:00:00Z' })
    m.getTogglesSetup.mockResolvedValue(same)
    m.checkTogglesSetup.mockResolvedValue({ ...same, checked_at: '2026-12-13T10:05:00Z' })
    renderIt()
    await userEvent.click(await screen.findByTestId('toggles-check'))
    await waitFor(() => expect(screen.getByTestId('toggles-checked')).toHaveTextContent(/Checked .*, no change/))
    expect(screen.getByTestId('toggles-checked').className).not.toContain('sr-only')
    expect(screen.getByTestId('toggles-checked')).toHaveAttribute('role', 'status')
  })

  it('when the browser refuses the clipboard, the value is shown once in a field until Done', async () => {
    const writeText = vi.fn().mockRejectedValue(new Error('NotAllowedError'))
    Object.defineProperty(navigator, 'clipboard', { value: { writeText }, configurable: true })
    m.getTogglesSetup.mockResolvedValue(view({ state: 'ticket_open', ticket: TICKET }))
    m.revealTogglesToken.mockResolvedValue({ name: 'MIFAL_TOGGLES_WIDGETS_ADMIN_TOKEN', value: 'secret-token-value-123' })
    renderIt()
    await screen.findByTestId('toggles-prod-step')
    expect(screen.queryByTestId('toggles-fallback-admin')).toBeNull()
    await userEvent.click(screen.getByTestId('toggles-copy-admin'))
    expect(await screen.findByTestId('toggles-fallback-admin')).toHaveValue('secret-token-value-123')
    await userEvent.click(screen.getByTestId('toggles-fallback-done-admin'))
    expect(screen.queryByTestId('toggles-fallback-admin')).toBeNull()
    expect(document.body.textContent).not.toContain('secret-token-value-123')
  })

  it('shows an error when the state cannot be loaded', async () => {
    m.getTogglesSetup.mockRejectedValue(new Error('boom'))
    renderIt()
    expect(await screen.findByTestId('toggles-error')).toHaveTextContent('boom')
  })
})
