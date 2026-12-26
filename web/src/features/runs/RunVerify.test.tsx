import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { render, screen, waitFor } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { MemoryRouter, Route, Routes } from 'react-router'
import { beforeEach, describe, expect, it, vi } from 'vitest'
import { api } from '@/lib/api/client'
import type { RunRecord, VerifyInfo } from '@/lib/api/types'
import { RunVerify } from './RunVerify'

vi.mock('@/lib/api/client', async (orig) => {
  const mod = await orig<typeof import('@/lib/api/client')>()
  return { ...mod, api: { verifyAction: vi.fn(), sandboxDecision: vi.fn() } }
})
const m = api as unknown as Record<string, ReturnType<typeof vi.fn>>

const info = (over: Partial<VerifyInfo> = {}): VerifyInfo => ({
  sha: 'abcdef1234567', pr: 4, mode: 'ask', suites: [], wait_s: 0, on_failure: null, awaiting_approval: false, approved_at: null,
  release: '', url: '', phase: 'deploy', toggle: null,
  failed_pass: null, recovery: null, rolled_back_to: null, revert_pr: null, fix_seq: null, manual: false, ...over,
})
const record = (over: Partial<RunRecord> = {}) => ({ ticket: '12', seq: 3, kind: 'verify', status: 'waiting', workflow_id: 'default', verify: info(), ...over }) as unknown as RunRecord

function setup(r: RunRecord) {
  const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } })
  return render(
    <QueryClientProvider client={qc}>
      <MemoryRouter initialEntries={['/r/widgets/runs/12/3']}>
        <Routes><Route path="/r/:repo/runs/:ticket/:seq" element={<RunVerify record={r} />} /></Routes>
      </MemoryRouter>
    </QueryClientProvider>,
  )
}

beforeEach(() => {
  vi.resetAllMocks()
})

describe('RunVerify sandbox hold', () => {
  it('shows the failed checks and the log tail, and answers with the chosen action', async () => {
    m.sandboxDecision.mockResolvedValue({})
    const sandbox = {
      name: 'local', phase: 'done', result: 'failed', hold: 'crash', reason: 'the app exited', checks: [], log_tail: 'Traceback (most recent call last)\nValueError: boom',
      url: '', passed_sha: '', without_sandbox: false,
    }
    setup(record({ verify: info({ phase: 'sandbox', sandbox } as Partial<VerifyInfo>) }))
    expect(screen.getByTestId('run-sandbox-log')).toHaveTextContent('ValueError: boom')
    // a scrolling region must be reachable by keyboard and have a name
    expect(screen.getByRole('region', { name: 'Sandbox log tail' })).toHaveAttribute('tabindex', '0')
    await userEvent.click(screen.getByTestId('run-sandbox-fix'))
    expect(m.sandboxDecision).toHaveBeenCalledWith('widgets', '12', 3, 'fix', undefined)
  })
})

describe('RunVerify', () => {
  it('shows the commit, the release and the prod link', () => {
    setup(record({ status: 'succeeded', verify: info({ release: 'r1', url: 'https://prod.example' }) }))
    expect(screen.getByTestId('run-verify-sha')).toHaveTextContent('abcdef1')
    expect(screen.getByTestId('run-verify-release')).toHaveTextContent('release r1')
    expect(screen.getByTestId('run-verify-url')).toHaveAttribute('href', 'https://prod.example')
    expect(screen.queryByTestId('run-approve-deploy')).not.toBeInTheDocument()
  })

  it('Ask mode: a waiting run has no approve button, it says it goes live with the next deploy and links to the button', () => {
    setup(record({ verify: info({ awaiting_approval: true }) }))
    expect(screen.getByTestId('run-verify-awaiting')).toHaveTextContent('Goes live with the next deploy')
    expect(screen.getByTestId('run-verify-deploy-link')).toHaveAttribute('href', '/r/widgets/deploy')
    expect(screen.queryByTestId('run-approve-deploy')).not.toBeInTheDocument()
    expect(screen.queryByTestId('run-cancel-deploy')).not.toBeInTheDocument()
  })

  it('a run that ended because its commit is live says since when', () => {
    setup(record({ status: 'succeeded', verify: info({ live_note: 'Live since 20 Dec, with release abc1234' }) }))
    expect(screen.getByTestId('run-verify-live')).toHaveTextContent('Live since 20 Dec, with release abc1234')
  })

  it('renders nothing for other run kinds', () => {
    const { container } = setup(record({ kind: 'issue' }))
    expect(container).toBeEmptyDOMElement()
  })

  it('a failed run: Roll back now, Toggle off and Retry verify each ask first', async () => {
    m.verifyAction.mockResolvedValue({})
    setup(record({ status: 'failed', verify: info({ toggle: 'new-checkout' }) }))
    await userEvent.click(screen.getByTestId('run-rollback'))
    await userEvent.click(await screen.findByRole('button', { name: 'Keep as is' }))
    expect(m.verifyAction).not.toHaveBeenCalled() // declined: nothing happens
    await userEvent.click(screen.getByTestId('run-rollback'))
    await userEvent.click(await screen.findByTestId('run-verify-confirm'))
    await waitFor(() => expect(m.verifyAction).toHaveBeenCalledWith('widgets', '12', 3, 'rollback'))
    await userEvent.click(screen.getByTestId('run-toggle-off'))
    await userEvent.click(await screen.findByTestId('run-verify-confirm'))
    await waitFor(() => expect(m.verifyAction).toHaveBeenCalledWith('widgets', '12', 3, 'toggle-off'))
    await userEvent.click(screen.getByTestId('run-retry-verify'))
    await userEvent.click(await screen.findByTestId('run-verify-confirm'))
    await waitFor(() => expect(m.verifyAction).toHaveBeenCalledWith('widgets', '12', 3, 'retry-verify'))
  })

  it('hides the actions while one is running', () => {
    setup(record({ status: 'failed', verify: info({ toggle: 'new-checkout', recovery: 'rolling_back' }) }))
    expect(screen.getByTestId('run-verify-recovery')).toHaveTextContent('Rolling prod back…')
    expect(screen.queryByTestId('run-rollback')).not.toBeInTheDocument()
  })

  it('shows what the failure policy did and hides the actions that no longer apply', () => {
    setup(record({ status: 'failed', verify: info({ toggle: 'new-checkout', recovery: 'rolled_back', rolled_back_to: 'r1', revert_pr: 9, fix_seq: 5 }) }))
    expect(screen.getByTestId('run-verify-recovery')).toHaveTextContent('Rolled back to r1 · revert PR #9 · fix run 5')
    expect(screen.queryByTestId('run-rollback')).not.toBeInTheDocument()
    expect(screen.queryByTestId('run-toggle-off')).not.toBeInTheDocument()
    expect(screen.getByTestId('run-retry-verify')).toBeInTheDocument()
  })

  it('a succeeded run offers a manual rollback but no retry', () => {
    setup(record({ status: 'succeeded' }))
    expect(screen.getByTestId('run-rollback')).toBeInTheDocument()
    expect(screen.queryByTestId('run-retry-verify')).not.toBeInTheDocument()
  })
})
