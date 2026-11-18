import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { render, screen, waitFor, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { createMemoryRouter, RouterProvider } from 'react-router'
import { beforeEach, describe, expect, it, vi } from 'vitest'
import { TooltipProvider } from '@/components/ui/tooltip'
import { api } from '@/lib/api/client'
import type { DoctorReport, RuntimeSettings } from '@/lib/api/types'
import SettingsPage from './SettingsPage'

vi.mock('@/components/site-header', () => ({ SiteHeader: () => null }))
vi.mock('@/lib/api/client', async (orig) => {
  const mod = await orig<typeof import('@/lib/api/client')>()
  return { ...mod, api: { getSettings: vi.fn(), saveSettings: vi.fn(), getDoctor: vi.fn(), getRuntime: vi.fn() } }
})
type Fn = ReturnType<typeof vi.fn>
const mocked = api as unknown as Record<'getSettings' | 'saveSettings' | 'getDoctor' | 'getRuntime', Fn>

const settings: RuntimeSettings = {
  repo: null, base_branch: null, poll_interval_s: 30, max_concurrent: 3, default_model: 'claude-sonnet-5-5',
  limits: { agent_timeout_s: 1200, agent_max_turns: 60, check_timeout_s: 600, run_max_cost_usd: 5, run_max_duration_s: 7200 },
}
const doctor: DoctorReport = {
  ok: false,
  checks: [
    { id: 'git', label: 'Git', status: 'ok', detail: 'git 2.45', fix: null },
    { id: 'gh_auth', label: 'GitHub login', status: 'error', detail: 'Not logged in', fix: 'gh auth login' },
    { id: 'factory', label: 'Active factory', status: 'warn', detail: 'None selected', fix: null },
  ],
}

function renderPage() {
  const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } })
  const router = createMemoryRouter(
    [{ path: '/settings', element: <SettingsPage /> }, { path: '/other', element: <div>other-stub</div> }],
    { initialEntries: ['/settings'] },
  )
  render(
    <QueryClientProvider client={qc}>
      <TooltipProvider><RouterProvider router={router} /></TooltipProvider>
    </QueryClientProvider>,
  )
  return router
}

beforeEach(() => {
  vi.resetAllMocks()
  mocked.getSettings.mockResolvedValue(settings)
  mocked.getDoctor.mockResolvedValue(doctor)
  mocked.getRuntime.mockResolvedValue({ repo: 'acme/web' })
})

describe('SettingsPage', () => {
  it('loads values in UI units and the detected repo', async () => {
    renderPage()
    expect(await screen.findByLabelText('Poll interval')).toHaveValue('30')
    expect(screen.getByLabelText('Agent step timeout')).toHaveValue('20')
    expect(screen.getByLabelText('Run max duration')).toHaveValue('2')
    expect(await screen.findByTestId('detected-repo')).toHaveTextContent('acme/web')
    expect(screen.queryByTestId('settings-save-bar')).toBeNull()
  })

  it('saves converted values, then clears the dirty state', async () => {
    mocked.saveSettings.mockImplementation(async (b: RuntimeSettings) => b)
    renderPage()
    const timeout = await screen.findByLabelText('Agent step timeout')
    await userEvent.clear(timeout)
    await userEvent.type(timeout, '30')
    await userEvent.click(screen.getByRole('button', { name: 'Increase max concurrent runs' }))
    await userEvent.click(screen.getByTestId('settings-save'))
    await waitFor(() => expect(mocked.saveSettings).toHaveBeenCalledTimes(1))
    const sent = mocked.saveSettings.mock.calls[0][0] as RuntimeSettings
    expect(sent.max_concurrent).toBe(4)
    expect(sent.limits.agent_timeout_s).toBe(1800)
    expect(sent.limits.run_max_duration_s).toBe(7200)
    expect(sent.repo).toBeNull()
    await waitFor(() => expect(screen.queryByTestId('settings-save-bar')).toBeNull())
  })

  it('validates inline and blocks saving', async () => {
    renderPage()
    const poll = await screen.findByLabelText('Poll interval')
    await userEvent.clear(poll)
    await userEvent.type(poll, '2')
    expect(poll).toHaveAttribute('aria-invalid', 'true')
    expect(await screen.findByRole('alert')).toHaveTextContent(/between 5 and 3600/)
    await userEvent.click(screen.getByTestId('settings-save'))
    expect(mocked.saveSettings).not.toHaveBeenCalled()
    await userEvent.click(screen.getByTestId('settings-discard'))
    expect(screen.getByLabelText('Poll interval')).toHaveValue('30')
    expect(screen.queryByTestId('settings-save-bar')).toBeNull()
  })

  it('rejects a malformed repo override', async () => {
    renderPage()
    const repo = await screen.findByTestId('settings-repo')
    await userEvent.type(repo, 'not a repo')
    expect(repo).toHaveAttribute('aria-invalid', 'true')
    expect(await screen.findByRole('alert')).toHaveTextContent(/owner\/name/)
  })

  it('warns before leaving with unsaved changes', async () => {
    const router = renderPage()
    await userEvent.type(await screen.findByLabelText('Base branch'), 'develop')
    void router.navigate('/other')
    const dialog = await screen.findByTestId('settings-leave-dialog')
    await userEvent.click(within(dialog).getByTestId('settings-leave-stay'))
    expect(router.state.location.pathname).toBe('/settings')
    void router.navigate('/other')
    await userEvent.click(await screen.findByTestId('settings-leave-confirm'))
    expect(await screen.findByText('other-stub')).toBeInTheDocument()
  })

  it('shows health rows, the summary chip and a copyable fix', async () => {
    renderPage()
    expect(await screen.findByTestId('doctor-summary')).toHaveTextContent('2 issues')
    const rows = screen.getAllByTestId('doctor-row')
    expect(rows.map((r) => r.getAttribute('data-status'))).toEqual(['ok', 'error', 'warn'])
    expect(within(rows[1]).getByTestId('doctor-fix')).toHaveTextContent('gh auth login')
    expect(within(rows[0]).queryByTestId('doctor-fix')).toBeNull()
    mocked.getDoctor.mockResolvedValue({ ok: true, checks: [doctor.checks[0]] })
    await userEvent.click(screen.getByTestId('doctor-recheck'))
    await waitFor(() => expect(screen.getByTestId('doctor-summary')).toHaveTextContent('All good'))
  })

  it('shows an error state with retry', async () => {
    mocked.getSettings.mockRejectedValueOnce(new Error('boom'))
    renderPage()
    expect(await screen.findByTestId('settings-error')).toHaveTextContent('boom')
    await userEvent.click(screen.getByRole('button', { name: /retry/i }))
    expect(await screen.findByLabelText('Poll interval')).toBeInTheDocument()
  })
})
