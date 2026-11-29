import { screen, waitFor } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { beforeEach, describe, expect, it, vi } from 'vitest'
import { renderApp, stubMatchMedia } from '@/features/repos/testUtils'
import { api } from '@/lib/api/client'
import type { ProdStatus } from '@/lib/api/types'
import { ProductionSection } from './ProductionSection'

vi.mock('sonner', () => ({ toast: { success: vi.fn(), error: vi.fn() } }))
vi.mock('@/lib/api/client', async (orig) => {
  const mod = await orig<typeof import('@/lib/api/client')>()
  return { ...mod, api: { getProd: vi.fn(), prodDryRun: vi.fn(), prodRestore: vi.fn(), prodSetupChat: vi.fn(), prodSetupApply: vi.fn(), getGlobalSettings: vi.fn() } }
})
const m = api as unknown as Record<string, ReturnType<typeof vi.fn>>

const NONE: ProdStatus = {
  prod: 'none', problems: ['.mifal/prod/ does not exist'], url: null, current: null, history: [],
  setup_steps: ['mkdir -p .mifal/prod', 'cp a/deploy.sh.example .mifal/prod/deploy.sh', 'cp a/prod.yaml.example .mifal/prod/prod.yaml', 'Add the names to env_allow.'],
}
const OK: ProdStatus = {
  prod: 'configured', problems: [], setup_steps: [], url: 'https://prod.example',
  current: { status: 'ok', release: 'r2222222', url: 'https://prod.example', db_revision: 'rev2', summary: 'live r2222222', logs_hint: null },
  history: [
    { at: '2026-01-02T10:00:00Z', action: 'rollback', release: 'r1111111', sha: '1111111111', db_revision: 'rev1', result: 'ok', summary: '', ticket: null, run: null },
    { at: '2026-01-01T10:00:00Z', action: 'deploy', release: 'r2222222', sha: '2222222222', db_revision: 'rev2', result: 'ok', summary: '', ticket: '7', run: 2 },
    { at: '2026-01-01T09:00:00Z', action: 'deploy', release: 'r1111111', sha: '1111111111', db_revision: 'rev1', result: 'ok', summary: '', ticket: null, run: null },
  ],
}

function renderIt() {
  return renderApp(<ProductionSection repo="widgets" />)
}

beforeEach(() => {
  vi.resetAllMocks()
  stubMatchMedia()
})

describe('ProductionSection', () => {
  it('shows a loading state', () => {
    m.getProd.mockReturnValue(new Promise(() => {}))
    renderIt()
    expect(screen.getByTestId('prod-loading')).toBeInTheDocument()
  })

  it('shows the error with a retry', async () => {
    m.getProd.mockRejectedValueOnce(new Error('boom')).mockResolvedValue(NONE)
    renderIt()
    expect(await screen.findByTestId('prod-error')).toHaveTextContent('boom')
    await userEvent.click(screen.getByRole('button', { name: 'Try again' }))
    expect(await screen.findByTestId('prod-missing')).toBeInTheDocument()
  })

  it('shows the setup steps when production is missing', async () => {
    m.getProd.mockResolvedValue(NONE)
    renderIt()
    const missing = await screen.findByTestId('prod-missing')
    expect(missing).toHaveTextContent('not set up')
    expect(missing).toHaveTextContent('.mifal/prod/ does not exist')
    expect(missing).toHaveTextContent('Add the names to env_allow.')
    expect(screen.getByTestId('doctor-fix')).toHaveTextContent('mkdir -p .mifal/prod')
    expect(screen.queryByTestId('prod-dry-run')).toBeNull()
  })

  it('offers the wizard and keeps the manual steps collapsed', async () => {
    m.getProd.mockResolvedValue(NONE)
    m.prodSetupChat.mockReturnValue(new Promise(() => {}))
    renderIt()
    await userEvent.click(await screen.findByRole('button', { name: /Set up with the wizard/ }))
    expect(await screen.findByTestId('prod-wizard')).toBeInTheDocument()
    expect(screen.getByTestId('prod-manual')).not.toHaveAttribute('open')
  })

  it('shows the url, the live release and the history', async () => {
    m.getProd.mockResolvedValue(OK)
    renderIt()
    const link = await screen.findByRole('link', { name: /prod\.example/ })
    expect(link).toHaveAttribute('href', 'https://prod.example')
    expect(link).toHaveAttribute('rel', 'noopener noreferrer')
    expect(screen.getByTestId('prod-live-release')).toHaveTextContent('r2222222')
    expect(screen.getByTestId('prod-current')).toHaveTextContent('rev2')
    const rows = screen.getAllByTestId('prod-history-row')
    expect(rows).toHaveLength(3)
    expect(rows[0]).toHaveTextContent('Rollback')
    expect(rows[1]).toHaveTextContent('#7 run 2')
  })

  it('shows a failed current call', async () => {
    m.getProd.mockResolvedValue({ ...OK, current: { status: 'failed', release: '', url: '', db_revision: '', summary: 'ssh refused', logs_hint: 'Connection refused' } })
    renderIt()
    const cur = await screen.findByTestId('prod-current')
    expect(cur).toHaveAttribute('data-status', 'failed')
    expect(cur).toHaveTextContent('ssh refused')
    expect(cur).toHaveTextContent('Connection refused')
  })

  it('runs a dry run for a valid sha and shows the output', async () => {
    m.getProd.mockResolvedValue(OK)
    m.prodDryRun.mockResolvedValue({ result: { status: 'ok', release: 'r3333333', url: '', db_revision: 'rev2', summary: 'would deploy r3333333', logs_hint: null }, entry: OK.history[0] })
    renderIt()
    const go = await screen.findByTestId('prod-dry-go')
    expect(go).toBeDisabled()
    await userEvent.type(screen.getByTestId('prod-dry-sha'), 'zzz')
    expect(go).toBeDisabled()
    await userEvent.clear(screen.getByTestId('prod-dry-sha'))
    await userEvent.type(screen.getByTestId('prod-dry-sha'), '3333333abc')
    await userEvent.click(go)
    expect(await screen.findByTestId('prod-dry-output')).toHaveTextContent('would deploy r3333333')
    expect(m.prodDryRun).toHaveBeenCalledWith('widgets', '3333333abc')
  })

  it('needs the release name typed before the restore can be confirmed', async () => {
    m.getProd.mockResolvedValue(OK)
    m.prodRestore.mockResolvedValue({ result: { status: 'ok', release: 'r2222222', url: '', db_revision: '', summary: 'restored', logs_hint: null }, entry: { ...OK.history[0], action: 'restore', release: 'r2222222' } })
    renderIt()
    await userEvent.click(await screen.findByTestId('prod-restore-open'))
    const confirm = await screen.findByTestId('prod-restore-confirm')
    expect(confirm).toBeDisabled()
    await userEvent.type(screen.getByTestId('prod-restore-confirm-input'), 'r2222')
    expect(confirm).toBeDisabled()
    await userEvent.type(screen.getByTestId('prod-restore-confirm-input'), '222')
    expect(confirm).toBeEnabled()
    await userEvent.click(confirm)
    await waitFor(() => expect(m.prodRestore).toHaveBeenCalledWith('widgets', 'r2222222', 'r2222222'))
    expect(await screen.findByTestId('prod-restore-result')).toHaveTextContent('restored')
  })

  it('disables restore when there is no release', async () => {
    m.getProd.mockResolvedValue({ ...OK, current: { ...OK.current!, status: 'failed' }, history: [] })
    renderIt()
    expect(await screen.findByTestId('prod-restore-open')).toBeDisabled()
  })

  it('shows the Smoke tests card only while the toggle is on', async () => {
    m.getProd.mockResolvedValue(OK)
    m.getGlobalSettings.mockResolvedValue({ smoke_card: false })
    renderIt()
    await screen.findByTestId('prod-history')
    await waitFor(() => expect(m.getGlobalSettings).toHaveBeenCalled())
    expect(screen.queryByTestId('smoke-card')).toBeNull()
  })

  it('shows the Smoke tests card when the toggle is on', async () => {
    m.getProd.mockResolvedValue(OK)
    m.getGlobalSettings.mockResolvedValue({ smoke_card: true })
    ;(api as unknown as Record<string, ReturnType<typeof vi.fn>>).getSmoke = vi.fn().mockResolvedValue({
      state: 'none', api_checks: 0, flows: 0, ticket_specs: 0, error: null, branch: 'main', prod_url_missing: false,
      setup_ticket: null, setup_ticket_url: null, last_run: null, running_run: null,
    })
    renderIt()
    expect(await screen.findByTestId('smoke-card')).toBeInTheDocument()
  })
})
