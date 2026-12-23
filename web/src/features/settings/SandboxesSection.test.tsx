import { screen, waitFor, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { beforeEach, describe, expect, it, vi } from 'vitest'
import { renderApp, stubMatchMedia } from '@/features/repos/testUtils'
import { useIsMobile } from '@/hooks/use-mobile'
import { api } from '@/lib/api/client'
import type { SandboxView } from '@/lib/api/types'
import { SandboxesSection, sandboxStatus } from './SandboxesSection'

vi.mock('sonner', () => ({ toast: { success: vi.fn(), error: vi.fn() } }))
vi.mock('@/hooks/use-mobile', () => ({ useIsMobile: vi.fn() }))
vi.mock('./SandboxSetupWizard', () => ({
  SandboxSetupWizard: ({ existing }: { existing?: { name: string; mode: string; failure?: string } }) => (
    <div data-testid="wizard">{existing ? `${existing.mode}:${existing.name}:${existing.failure ?? ''}` : 'new'}</div>
  ),
}))
vi.mock('@/lib/api/client', async (orig) => {
  const mod = await orig<typeof import('@/lib/api/client')>()
  return { ...mod, api: { getSandboxes: vi.fn(), testSandbox: vi.fn(), deleteSandbox: vi.fn(), setDefaultSandbox: vi.fn() } }
})
const m = api as unknown as Record<string, ReturnType<typeof vi.fn>>
const mobile = useIsMobile as unknown as ReturnType<typeof vi.fn>

const sb = (over: Partial<SandboxView> = {}): SandboxView => ({
  name: 'local', kind: 'local', url: 'http://127.0.0.1:{port}', default: true, status: 'idle', problems: [], last_job: null, held_by: null, last_test: null, ...over,
})
const FAILED = { ok: false, status: 'failed' as const, summary: 'port in use', logs_hint: null, log_tail: 'bind: address already in use', at: 'x' }
const PASSED = { ok: true, status: 'ok' as const, summary: 'ready in 3s', logs_hint: null, log_tail: '', at: 'x' }

beforeEach(() => {
  vi.resetAllMocks()
  stubMatchMedia()
  mobile.mockReturnValue(false)
})

const renderIt = () => renderApp(<SandboxesSection repo="widgets" />)

describe('SandboxesSection', () => {
  it('shows the empty state with the note about Verify and opens the wizard', async () => {
    m.getSandboxes.mockResolvedValue([])
    renderIt()
    const empty = await screen.findByTestId('sandboxes-empty')
    expect(within(empty).getByText('No sandbox yet')).toBeInTheDocument()
    expect(empty).toHaveTextContent('Verify')
    expect(empty).toHaveTextContent('verify stage')
    await userEvent.click(within(empty).getByRole('button', { name: 'Add a sandbox' }))
    expect(screen.getByTestId('wizard')).toHaveTextContent('new')
  })

  it('lists name, kind, URL, default chip and the status of the last test', async () => {
    m.getSandboxes.mockResolvedValue([
      sb({ last_test: PASSED }),
      sb({ name: 'staging', kind: 'ssh', url: 'https://staging.example.com', default: false, last_test: FAILED }),
      sb({ name: 'fresh', default: false }),
    ])
    renderIt()
    const rows = await screen.findAllByTestId('sandbox-row')
    expect(rows.map((r) => r.dataset.name)).toEqual(['local', 'staging', 'fresh'])
    expect(within(rows[0]).getByTestId('sandbox-default')).toBeInTheDocument()
    expect(within(rows[0]).getByTestId('sandbox-kind')).toHaveTextContent('Local')
    expect(within(rows[0]).getByTestId('sandbox-status')).toHaveTextContent('Passed: ready in 3s')
    expect(within(rows[1]).getByTestId('sandbox-kind')).toHaveTextContent('SSH')
    expect(within(rows[1]).getByText('https://staging.example.com')).toBeInTheDocument()
    expect(within(rows[1]).queryByTestId('sandbox-default')).toBeNull()
    expect(within(rows[1]).getByTestId('sandbox-status')).toHaveTextContent('Failed: port in use')
    expect(within(rows[2]).getByTestId('sandbox-status')).toHaveTextContent('Never run')
    expect(within(rows[0]).queryByRole('button', { name: 'Make default' })).toBeNull() // it is the default
    for (const n of ['Test', 'Edit', 'Make default', 'Repair', 'Remove']) expect(within(rows[1]).getByRole('button', { name: n })).toBeInTheDocument()
  })

  it('tests, makes default and removes after a confirm', async () => {
    m.getSandboxes.mockResolvedValue([sb(), sb({ name: 'staging', default: false })])
    m.testSandbox.mockResolvedValue(PASSED)
    m.setDefaultSandbox.mockResolvedValue([])
    m.deleteSandbox.mockResolvedValue({ deleted: 'staging' })
    renderIt()
    const row = (await screen.findAllByTestId('sandbox-row'))[1]
    await userEvent.click(within(row).getByRole('button', { name: 'Test' }))
    await waitFor(() => expect(m.testSandbox).toHaveBeenCalledWith('widgets', 'staging'))
    await userEvent.click(within(row).getByRole('button', { name: 'Make default' }))
    await waitFor(() => expect(m.setDefaultSandbox).toHaveBeenCalledWith('widgets', 'staging'))
    await userEvent.click(within(row).getByRole('button', { name: 'Remove' }))
    expect(m.deleteSandbox).not.toHaveBeenCalled()
    const dialog = await screen.findByRole('alertdialog')
    expect(dialog).toHaveTextContent('Remove sandbox staging?')
    await userEvent.click(within(dialog).getByRole('button', { name: 'Remove' }))
    await waitFor(() => expect(m.deleteSandbox).toHaveBeenCalledWith('widgets', 'staging'))
    await waitFor(() => expect(screen.queryByRole('alertdialog')).toBeNull())
    expect(document.body.textContent).not.toContain('Remove sandbox undefined')
  })

  it('opens the wizard on Edit', async () => {
    m.getSandboxes.mockResolvedValue([sb({ last_test: FAILED })])
    renderIt()
    await userEvent.click(within(await screen.findByTestId('sandbox-row')).getByRole('button', { name: 'Edit' }))
    expect(screen.getByTestId('wizard')).toHaveTextContent('edit:local:')
  })

  it('opens Repair with the summary and log tail of the last failure', async () => {
    m.getSandboxes.mockResolvedValue([sb({ last_test: FAILED })])
    renderIt()
    await userEvent.click(within(await screen.findByTestId('sandbox-row')).getByRole('button', { name: 'Repair' }))
    expect(screen.getByTestId('wizard').textContent).toContain('repair:local:port in use\nbind: address already in use')
  })

  it('at 360 px the actions are in an overflow menu', async () => {
    mobile.mockReturnValue(true)
    m.getSandboxes.mockResolvedValue([sb({ default: false })])
    m.testSandbox.mockResolvedValue(FAILED)
    renderIt()
    const row = await screen.findByTestId('sandbox-row')
    expect(within(row).queryByRole('button', { name: 'Test' })).toBeNull()
    await userEvent.click(within(row).getByRole('button', { name: 'Actions for local' }))
    const items = (await screen.findAllByRole('menuitem')).map((i) => i.textContent)
    expect(items).toEqual(['Test', 'Edit', 'Make default', 'Repair', 'Remove'])
    await userEvent.click(screen.getByRole('menuitem', { name: 'Test' }))
    await waitFor(() => expect(m.testSandbox).toHaveBeenCalledWith('widgets', 'local'))
  })

  it('names the reason of a broken or busy sandbox', () => {
    expect(sandboxStatus(sb({ status: 'broken', problems: ['sandbox.sh is missing'] }))).toEqual({ kind: 'broken', text: 'sandbox.sh is missing' })
    expect(sandboxStatus(sb({ status: 'busy', held_by: { holder: 'verify job A', kind: 'verify', sha: '', started_at: '' } })).text).toBe('In use by verify job A')
    expect(sandboxStatus(sb({ status: 'busy', held_by: { holder: 'test run', kind: 'test', sha: '', started_at: '' } })).text).toBe('In use by test run')
    expect(sandboxStatus(sb({ status: 'busy', held_by: { holder: 'delete', kind: 'delete', sha: '', started_at: '' } })).text).toBe('In use by delete')
    // an older verify job is not the holder
    expect(sandboxStatus(sb({ status: 'busy', last_job: { holder: 'verify job 3', kind: 'verify', sha: '', started_at: '' } })).text).toBe('In use')
  })
})
