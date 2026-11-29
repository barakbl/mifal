import { screen, waitFor } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { toast } from 'sonner'
import { beforeEach, describe, expect, it, vi } from 'vitest'
import { renderApp, stubMatchMedia } from '@/features/repos/testUtils'
import { api, HttpError } from '@/lib/api/client'
import type { SmokeCardStatus, SmokeRunState } from '@/lib/api/types'
import { SmokeCard } from './SmokeCard'

vi.mock('sonner', () => ({ toast: { success: vi.fn(), error: vi.fn() } }))
vi.mock('@/lib/api/client', async (orig) => {
  const mod = await orig<typeof import('@/lib/api/client')>()
  return {
    ...mod,
    api: {
      getGlobalSettings: vi.fn(), getSmoke: vi.fn(), smokeSetup: vi.fn(), smokeRun: vi.fn(), getSmokeRun: vi.fn(),
      smokeRunFileUrl: (repo: string, id: string, name: string) => `/api/repos/${repo}/prod/smoke/runs/${id}/files/${name}`,
    },
  }
})
const m = api as unknown as Record<string, ReturnType<typeof vi.fn>>

const BASE: SmokeCardStatus = {
  state: 'none', api_checks: 0, flows: 0, ticket_specs: 0, error: null, branch: 'main', prod_url_missing: false,
  setup_ticket: null, setup_ticket_url: null, last_run: null, running_run: null,
}
const SUITE: SmokeCardStatus = {
  ...BASE, state: 'suite', api_checks: 4, flows: 1, ticket_specs: 2,
  last_run: { source: 'verify', at: '2026-01-02T10:00:00Z', ok: false, passed: 4, failed: 1, total: 5, error: null, ticket: '12', seq: 3, step: '02-smoke', run_id: null },
}
const DONE_OK: SmokeRunState = {
  id: 'r1', status: 'done', started_at: null, finished_at: '2026-01-03T10:00:00Z', ok: true, error: null,
  report: { repo: 'widgets', base_url: 'https://prod.example', ticket: null, toggle: null, passes: [], warnings: [], errors: [], summary: { total: 5, passed: 5, failed: 0 } },
}
const DONE_FAIL: SmokeRunState = {
  ...DONE_OK, ok: false,
  report: {
    ...DONE_OK.report!, summary: { total: 2, passed: 1, failed: 1 },
    passes: [{
      name: 'single', toggle: null, toggle_state: null, summary: { total: 2, passed: 1, failed: 1 },
      results: [
        { kind: 'api', name: 'health', status: 'pass', duration_ms: 3, error: null, artifacts: { screenshot: null, trace: null, har: null } },
        { kind: 'flow', name: 'checkout', status: 'fail', duration_ms: 90, error: 'expected visible\nstack', artifacts: { screenshot: 'artifacts/single/x/screenshot.png', trace: null, har: null } },
      ],
    }],
  },
}

function renderIt(onWizard = vi.fn()) {
  renderApp(<SmokeCard repo="widgets" onWizard={onWizard} />)
  return onWizard
}

beforeEach(() => {
  vi.resetAllMocks()
  stubMatchMedia()
  m.getGlobalSettings.mockResolvedValue({ smoke_card: true })
})

describe('SmokeCard', () => {
  it('is hidden while the toggle is off', async () => {
    m.getGlobalSettings.mockResolvedValue({ smoke_card: false })
    renderIt()
    await waitFor(() => expect(m.getGlobalSettings).toHaveBeenCalled())
    expect(m.getSmoke).not.toHaveBeenCalled()
    expect(screen.queryByTestId('smoke-card')).toBeNull()
  })

  it('shows a loading state and then an error with a retry', async () => {
    m.getSmoke.mockRejectedValueOnce(new Error('boom')).mockResolvedValue(BASE)
    renderIt()
    expect(await screen.findByTestId('smoke-error')).toHaveTextContent('boom')
    await userEvent.click(screen.getByRole('button', { name: 'Try again' }))
    expect(await screen.findByTestId('smoke-none')).toBeInTheDocument()
  })

  it('None: explains the default check and offers Create smoke tests', async () => {
    m.getSmoke.mockResolvedValue(BASE)
    renderIt()
    expect(await screen.findByTestId('smoke-none')).toHaveTextContent('only checks that GET / answers')
    expect(screen.getByTestId('smoke-setup')).toHaveTextContent('Create smoke tests')
    expect(screen.queryByTestId('smoke-last-run')).toBeNull()
  })

  it('Suite: counts, the last verify run with a link to its Smoke tab, and Add more', async () => {
    m.getSmoke.mockResolvedValue(SUITE)
    renderIt()
    expect(await screen.findByTestId('smoke-counts')).toHaveTextContent('4 API checks')
    expect(screen.getByTestId('smoke-counts')).toHaveTextContent('1 flow')
    expect(screen.getByTestId('smoke-counts')).toHaveTextContent('2 ticket specs')
    const last = screen.getByTestId('smoke-last-run')
    expect(last).toHaveTextContent('4/5 passed')
    expect(last).toHaveTextContent('1 failed')
    expect(screen.getByTestId('smoke-last-run-link')).toHaveAttribute('href', expect.stringContaining('/runs/12/3'))
    expect(screen.getByTestId('smoke-setup')).toHaveTextContent('Add more')
  })

  it('Invalid: shows the loader error', async () => {
    m.getSmoke.mockResolvedValue({ ...BASE, state: 'invalid', error: 'smoke/api.yaml: bad yaml' })
    renderIt()
    expect(await screen.findByTestId('smoke-invalid')).toHaveTextContent('smoke/api.yaml: bad yaml')
    expect(screen.getByTestId('smoke-setup')).toBeEnabled()
  })

  it('hints at the setup wizard when prod.yaml has no URL, and disables Run', async () => {
    m.getSmoke.mockResolvedValue({ ...BASE, prod_url_missing: true })
    const onWizard = renderIt()
    await userEvent.click(await screen.findByTestId('smoke-wizard-link'))
    expect(onWizard).toHaveBeenCalled()
    expect(screen.getByTestId('smoke-run')).toBeDisabled()
  })

  it('Create smoke tests opens the ticket and says so', async () => {
    m.getSmoke.mockResolvedValue(BASE)
    m.smokeSetup.mockResolvedValue({ number: 9, url: 'https://github.com/a/b/issues/9', created: true })
    renderIt()
    await userEvent.click(await screen.findByTestId('smoke-setup'))
    await waitFor(() => expect(toast.success).toHaveBeenCalledWith('Opened ticket #9', expect.anything()))
  })

  it('a second click reports the ticket that is already open', async () => {
    m.getSmoke.mockResolvedValue({ ...BASE, setup_ticket: 9, setup_ticket_url: 'https://github.com/a/b/issues/9' })
    m.smokeSetup.mockResolvedValue({ number: 9, url: 'https://github.com/a/b/issues/9', created: false })
    renderIt()
    expect(await screen.findByTestId('smoke-ticket-open')).toHaveTextContent('#9')
    await userEvent.click(screen.getByTestId('smoke-setup'))
    await waitFor(() => expect(toast.success).toHaveBeenCalledWith('A smoke-setup ticket is already open (#9)', expect.anything()))
  })

  it('Run smoke now shows progress, then the passing result with the report link', async () => {
    m.getSmoke.mockResolvedValue(SUITE)
    m.smokeRun.mockResolvedValue({ id: 'r1' })
    m.getSmokeRun
      .mockResolvedValueOnce({ id: 'r1', status: 'running', started_at: null, finished_at: null, ok: false, error: null, report: null })
      .mockResolvedValue(DONE_OK)
    renderIt()
    await userEvent.click(await screen.findByTestId('smoke-run'))
    expect(await screen.findByTestId('smoke-run-progress')).toHaveTextContent('Running')
    expect(screen.getByTestId('smoke-run')).toBeDisabled()
    const result = await screen.findByTestId('smoke-run-result', undefined, { timeout: 5000 })
    expect(result).toHaveTextContent('5/5 passed')
    expect(result.querySelector('a')).toHaveAttribute('href', '/api/repos/widgets/prod/smoke/runs/r1/files/smoke.json')
    await waitFor(() => expect(m.getSmoke.mock.calls.length).toBeGreaterThan(1)) // status reloaded
  })

  it('a failing run lists the failed check with its artifact', async () => {
    m.getSmoke.mockResolvedValue(SUITE)
    m.smokeRun.mockResolvedValue({ id: 'r1' })
    m.getSmokeRun.mockResolvedValue(DONE_FAIL)
    renderIt()
    await userEvent.click(await screen.findByTestId('smoke-run'))
    const fail = await screen.findByTestId('smoke-run-failure')
    expect(fail).toHaveTextContent('checkout')
    expect(fail).toHaveTextContent('expected visible')
    expect(fail).not.toHaveTextContent('stack')
    expect(screen.getByRole('link', { name: 'Screenshot' })).toHaveAttribute('href', expect.stringContaining('artifacts/single/x/screenshot.png'))
    expect(screen.getByTestId('smoke-run-result')).toHaveAttribute('data-ok', 'false')
  })

  it('resumes a run that is already in progress', async () => {
    m.getSmoke.mockResolvedValue({ ...SUITE, running_run: 'r7' })
    m.getSmokeRun.mockResolvedValue({ id: 'r7', status: 'running', started_at: null, finished_at: null, ok: false, error: null, report: null })
    renderIt()
    expect(await screen.findByTestId('smoke-run-progress')).toBeInTheDocument()
    expect(m.getSmokeRun).toHaveBeenCalledWith('widgets', 'r7')
  })

  it('a refused run (409) shows a toast', async () => {
    m.getSmoke.mockResolvedValue(SUITE)
    m.smokeRun.mockRejectedValue(new HttpError(409, 'a production action is running for this repo'))
    renderIt()
    await userEvent.click(await screen.findByTestId('smoke-run'))
    await waitFor(() => expect(toast.error).toHaveBeenCalledWith('Smoke cannot run now', { description: 'a production action is running for this repo' }))
  })

  it('uses stacked, tall touch targets on mobile', async () => {
    m.getSmoke.mockResolvedValue(SUITE)
    renderIt()
    await screen.findByTestId('smoke-card')
    for (const id of ['smoke-setup', 'smoke-run']) expect(screen.getByTestId(id).className).toContain('max-md:h-11')
    expect(screen.getByTestId('smoke-setup').parentElement?.className).toContain('flex-col')
  })
})
