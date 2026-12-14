import { screen, waitFor } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { beforeEach, describe, expect, it, vi } from 'vitest'
import { renderApp, stubMatchMedia } from '@/features/repos/testUtils'
import { api } from '@/lib/api/client'
import type { SmokeCardView, SmokeRunView } from '@/lib/api/types'
import { SmokeCard } from './SmokeCard'

vi.mock('sonner', () => ({ toast: { success: vi.fn(), error: vi.fn() } }))
vi.mock('@/lib/api/client', async (orig) => {
  const mod = await orig<typeof import('@/lib/api/client')>()
  return {
    ...mod,
    api: {
      getSmokeCard: vi.fn(), startSmokeSetup: vi.fn(), runSmokeNow: vi.fn(), getSmokeRun: vi.fn(),
      smokeRunFileUrl: (repo: string, id: string, name: string) => `/api/repos/${repo}/prod/smoke/runs/${id}/files/${name}`,
    },
  }
})
const m = api as unknown as Record<string, ReturnType<typeof vi.fn>>

const BASE: SmokeCardView = {
  state: 'none', ref: 'origin/main', checks: 0, flows: 0, tickets: 0, error: '', prod_url_set: true, prod_configured: true,
  setup_ticket: null, running: null, last_run: null, blocked_reason: null,
}
const view = (v: Partial<SmokeCardView>): SmokeCardView => ({ ...BASE, ...v })
const TICKET = { number: 52, url: 'https://github.com/acme/widgets/issues/52', state: 'open' as const, run_status: 'running' as const, run_current: ['Coder'], pr: null }
const REPORT = (failed: number): NonNullable<SmokeRunView['report']> => ({
  repo: 'widgets', ticket: null, toggle: null, base_url: 'https://prod.example', warnings: [], errors: [],
  summary: { total: 3, passed: 3 - failed, failed, skipped: 0 },
  passes: [{
    name: 'single', toggle: null, toggle_state: null,
    summary: { total: 3, passed: 3 - failed, failed },
    results: failed
      ? [{ kind: 'api', name: 'GET /api/health', status: 'fail', duration_ms: 12, error: 'expected 200, got 500', artifacts: { screenshot: 'artifacts/single/x/screenshot.png', trace: null, har: null } }]
      : [{ kind: 'api', name: 'GET /api/health', status: 'pass', duration_ms: 12, error: null, artifacts: { screenshot: null, trace: null, har: null } }],
  }],
})
const run = (r: Partial<SmokeRunView>): SmokeRunView => ({ id: '20260101T000000Z', state: 'running', started_at: '2026-01-01T00:00:00Z', finished_at: null, error: '', report: null, ...r })

function renderIt() {
  return renderApp(<SmokeCard repo="widgets" onWizard={onWizard} />)
}
const onWizard = vi.fn()

beforeEach(() => {
  vi.resetAllMocks()
  stubMatchMedia()
})

describe('SmokeCard', () => {
  it('none: says verify only checks GET / and shows the create button', async () => {
    m.getSmokeCard.mockResolvedValue(view({}))
    renderIt()
    expect(await screen.findByTestId('smoke-none')).toHaveTextContent('only checks that GET / answers')
    expect(screen.getByTestId('smoke-state')).toHaveTextContent('No suite')
    expect(screen.getByTestId('smoke-create')).toHaveTextContent('Create smoke tests')
    expect(screen.getByTestId('smoke-last-none')).toBeInTheDocument()
  })

  it('suite: counts, the last run with a link to its Smoke tab, and "Add more"', async () => {
    m.getSmokeCard.mockResolvedValue(view({
      state: 'suite', checks: 5, flows: 2, tickets: 1,
      last_run: { id: '9/2', source: 'verify', at: new Date().toISOString(), ok: false, passed: 6, failed: 2, total: 8, ticket: '9', seq: 2, step: '05-smoke' },
    }))
    renderIt()
    expect(await screen.findByTestId('smoke-counts')).toHaveTextContent('5 API checks, 2 flows, 1 ticket spec')
    expect(screen.getByTestId('smoke-last-counts')).toHaveTextContent('6/8 passed, 2 failed')
    expect(screen.getByTestId('smoke-last-link')).toHaveAttribute('href', expect.stringContaining('/runs/9/2'))
    expect(screen.getByTestId('smoke-create')).toHaveTextContent('Add more')
    expect(screen.getByTestId('smoke-state')).toHaveTextContent('Suite')
  })

  it('invalid: shows the loader error', async () => {
    m.getSmokeCard.mockResolvedValue(view({ state: 'invalid', error: 'smoke/api.yaml: 1 validation error for SmokeCheck path' }))
    renderIt()
    expect(await screen.findByTestId('smoke-invalid')).toHaveTextContent('smoke/api.yaml: 1 validation error')
    expect(screen.getByTestId('smoke-state')).toHaveTextContent('Invalid')
  })

  it('hints at the setup wizard when prod.yaml has no url, and disables Run smoke now', async () => {
    m.getSmokeCard.mockResolvedValue(view({ prod_url_set: false }))
    renderIt()
    expect(await screen.findByTestId('smoke-no-url')).toHaveTextContent('has none yet')
    expect(screen.getByTestId('smoke-run')).toBeDisabled()
    await userEvent.click(screen.getByTestId('smoke-wizard'))
    expect(onWizard).toHaveBeenCalled()
  })

  it('Create smoke tests opens one ticket, then the button waits for it', async () => {
    m.getSmokeCard.mockResolvedValue(view({}))
    m.startSmokeSetup.mockResolvedValue(view({ setup_ticket: TICKET }))
    renderIt()
    await userEvent.click(await screen.findByTestId('smoke-create'))
    expect(m.startSmokeSetup).toHaveBeenCalledTimes(1)
    expect(await screen.findByTestId('smoke-ticket')).toHaveTextContent('#52')
    expect(screen.getByTestId('smoke-create')).toBeDisabled()
    expect(screen.getByTestId('smoke-ticket').querySelector('a')).toHaveAttribute('href', TICKET.url)
  })

  it('an open ticket from the server disables the button on load', async () => {
    m.getSmokeCard.mockResolvedValue(view({ setup_ticket: TICKET }))
    renderIt()
    expect(await screen.findByTestId('smoke-ticket')).toBeInTheDocument()
    expect(screen.getByTestId('smoke-create')).toBeDisabled()
  })

  it('run now: progress, then the result with the report link', async () => {
    m.getSmokeCard.mockResolvedValue(view({ state: 'suite', checks: 3 }))
    m.runSmokeNow.mockResolvedValue(run({}))
    m.getSmokeRun.mockResolvedValueOnce(run({})).mockResolvedValue(run({ state: 'done', finished_at: '2026-01-01T00:00:09Z', report: REPORT(0) }))
    renderIt()
    await userEvent.click(await screen.findByTestId('smoke-run'))
    expect(await screen.findByTestId('smoke-progress')).toHaveAttribute('role', 'status')
    expect(screen.getByTestId('smoke-run')).toBeDisabled()
    const result = await screen.findByTestId('smoke-result', undefined, { timeout: 5000 })
    expect(result).toHaveTextContent('3/3 passed')
    expect(screen.getByTestId('smoke-report-link')).toHaveAttribute('href', '/api/repos/widgets/prod/smoke/runs/20260101T000000Z/files/smoke.json')
    await waitFor(() => expect(screen.getByTestId('smoke-run')).toBeEnabled())
  })

  it('run now: a failing run lists the failed check with its screenshot', async () => {
    m.getSmokeCard.mockResolvedValue(view({ state: 'suite', checks: 3 }))
    m.runSmokeNow.mockResolvedValue(run({ state: 'done', report: REPORT(1) }))
    m.getSmokeRun.mockResolvedValue(run({ state: 'done', report: REPORT(1) }))
    renderIt()
    await userEvent.click(await screen.findByTestId('smoke-run'))
    const failed = await screen.findByTestId('smoke-failed')
    expect(failed).toHaveTextContent('GET /api/health')
    expect(failed).toHaveTextContent('expected 200, got 500')
    expect(screen.getByRole('link', { name: 'Screenshot' })).toHaveAttribute('href', expect.stringContaining('screenshot.png'))
    expect(screen.getByTestId('smoke-result')).toHaveTextContent('2/3 passed, 1 failed')
  })

  it('run now: a refused run toasts the server message and nothing runs', async () => {
    const { toast } = await import('sonner')
    m.getSmokeCard.mockResolvedValue(view({}))
    m.runSmokeNow.mockRejectedValue(new Error('prod is deploying: wait for it to finish'))
    renderIt()
    await userEvent.click(await screen.findByTestId('smoke-run'))
    await waitFor(() => expect(toast.error).toHaveBeenCalledWith('Could not start the run', { description: 'prod is deploying: wait for it to finish' }))
    expect(screen.queryByTestId('smoke-progress')).toBeNull()
  })

  it('picks up a run already in flight when the card loads', async () => {
    m.getSmokeCard.mockResolvedValue(view({ running: { id: '20260101T000000Z', started_at: '2026-01-01T00:00:00Z' } }))
    m.getSmokeRun.mockResolvedValue(run({}))
    renderIt()
    expect(await screen.findByTestId('smoke-progress')).toBeInTheDocument()
    expect(screen.getByTestId('smoke-run')).toBeDisabled()
  })

  it('an interrupted run says so', async () => {
    m.getSmokeCard.mockResolvedValue(view({ running: { id: '20260101T000000Z', started_at: 'x' } }))
    m.getSmokeRun.mockResolvedValue(run({ state: 'interrupted' }))
    renderIt()
    expect(await screen.findByTestId('smoke-result-error')).toHaveTextContent('interrupted')
  })

  it('mobile: stacked full-width buttons with 44px touch targets', async () => {
    m.getSmokeCard.mockResolvedValue(view({}))
    renderIt()
    for (const id of ['smoke-create', 'smoke-run']) {
      const cls = (await screen.findByTestId(id)).className
      expect(cls).toContain('max-md:h-11')
      expect(cls).toContain('max-md:w-full')
    }
    expect(screen.getByTestId('smoke-create').parentElement?.className).toContain('flex-col')
  })

  it('shows a load error', async () => {
    m.getSmokeCard.mockRejectedValue(new Error('boom'))
    renderIt()
    expect(await screen.findByTestId('smoke-error')).toHaveTextContent('boom')
  })

  it.each([
    ['deploying', 'Prod is deploying'],
    ['verify_open', 'A verify run is open'],
  ] as const)('says why Run smoke now is blocked: %s', async (blocked_reason, text) => {
    m.getSmokeCard.mockResolvedValue(view({ state: 'suite', checks: 3, blocked_reason }))
    renderIt()
    expect(await screen.findByTestId('smoke-run-reason')).toHaveTextContent(text)
    expect(screen.getByTestId('smoke-run')).toBeDisabled()
  })

  it('run now: the result shows when it finished and can be dismissed', async () => {
    m.getSmokeCard.mockResolvedValue(view({ state: 'suite', checks: 3 }))
    m.runSmokeNow.mockResolvedValue(run({}))
    m.getSmokeRun.mockResolvedValue(run({ state: 'done', finished_at: '2026-01-01T00:00:09Z', report: REPORT(0) }))
    renderIt()
    await userEvent.click(await screen.findByTestId('smoke-run'))
    await screen.findByTestId('smoke-result', undefined, { timeout: 5000 })
    expect(screen.getByTestId('smoke-run-finished')).toHaveTextContent('Finished')
    await userEvent.click(screen.getByTestId('smoke-run-dismiss'))
    expect(screen.queryByTestId('smoke-result')).toBeNull()
    expect(screen.queryByTestId('smoke-run-dismiss')).toBeNull()
  })
})
