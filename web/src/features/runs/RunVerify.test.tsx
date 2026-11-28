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
  return { ...mod, api: { approveDeploy: vi.fn() } }
})
const m = api as unknown as Record<string, ReturnType<typeof vi.fn>>

const info = (over: Partial<VerifyInfo> = {}): VerifyInfo => ({
  sha: 'abcdef1234567', pr: 4, mode: 'ask', suites: [], wait_s: 0, on_failure: null, awaiting_approval: false, approved_at: null,
  release: '', url: '', phase: 'deploy', toggle: null, ...over,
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
  m.approveDeploy.mockResolvedValue({})
})

describe('RunVerify', () => {
  it('shows the commit, the release and the prod link', () => {
    setup(record({ status: 'succeeded', verify: info({ release: 'r1', url: 'https://prod.example' }) }))
    expect(screen.getByTestId('run-verify-sha')).toHaveTextContent('abcdef1')
    expect(screen.getByTestId('run-verify-release')).toHaveTextContent('release r1')
    expect(screen.getByTestId('run-verify-url')).toHaveAttribute('href', 'https://prod.example')
    expect(screen.queryByTestId('run-approve-deploy')).not.toBeInTheDocument()
  })

  it('Ask mode: waits for the approval and sends it from the run page', async () => {
    setup(record({ verify: info({ awaiting_approval: true }) }))
    expect(screen.getByTestId('run-verify-awaiting')).toBeInTheDocument()
    await userEvent.click(screen.getByTestId('run-approve-deploy'))
    await waitFor(() => expect(m.approveDeploy).toHaveBeenCalledWith('widgets', '12', 3))
  })

  it('renders nothing for other run kinds', () => {
    const { container } = setup(record({ kind: 'issue' }))
    expect(container).toBeEmptyDOMElement()
  })
})
