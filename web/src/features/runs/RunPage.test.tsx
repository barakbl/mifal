import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { act, render, screen, waitFor } from '@testing-library/react'
import { MemoryRouter, Route, Routes } from 'react-router'
import { beforeEach, describe, expect, it, vi } from 'vitest'
import { TooltipProvider } from '@/components/ui/tooltip'
import { api, qk } from '@/lib/api/client'
import { buildFailedRun, buildRun, buildSteps } from './fixtures'
import RunPage from './RunPage'

vi.mock('@/lib/api/client', async (orig) => {
  const mod = await orig<typeof import('@/lib/api/client')>()
  return { ...mod, api: { getRun: vi.fn() } }
})
vi.mock('./RunView', () => ({ RunView: () => <div data-testid="run-view" /> }))
vi.mock('@/components/site-header', () => ({ SiteHeader: () => null }))

const m = api as unknown as Record<string, ReturnType<typeof vi.fn>>

function setup(path = '/r/test/runs/42/2') {
  const qc = new QueryClient({ defaultOptions: { queries: { retry: false, staleTime: 60_000 } } })
  render(
    <QueryClientProvider client={qc}>
      <TooltipProvider>
        <MemoryRouter initialEntries={[path]}>
          <Routes><Route path="/r/:repo/runs/:ticket/:seq" element={<RunPage />} /></Routes>
        </MemoryRouter>
      </TooltipProvider>
    </QueryClientProvider>,
  )
  return qc
}

beforeEach(() => {
  vi.resetAllMocks()
  document.title = 'mifal'
})

describe('RunPage title', () => {
  it('names the issue and the step the run is at, and follows it to the next step', async () => {
    const running = buildRun({}, buildSteps().map((s) => ({ ...s, status: s.node_name === 'Run tests' ? 'running' : s.status === 'running' ? 'succeeded' : s.status })))
    m.getRun.mockResolvedValue(running)
    const qc = setup()
    await waitFor(() => expect(document.title).toBe('#42 Paginate the issues endpoint · Run tests · mifal'))
    await screen.findByTestId('run-view')

    const next = buildRun({}, buildSteps().map((s) => ({ ...s, status: s.node_name === 'Coder' ? 'running' : s.status === 'running' ? 'succeeded' : s.status })))
    act(() => { qc.setQueryData(qk.run('test', '42', 2), next) })
    await waitFor(() => expect(document.title).toBe('#42 Paginate the issues endpoint · Coder · mifal'))
  })

  it('shows the final status once the run is over', async () => {
    m.getRun.mockResolvedValue(buildFailedRun())
    setup()
    await waitFor(() => expect(document.title).toBe('#42 Paginate the issues endpoint · Failed · mifal'))
  })

  it('uses only the ticket before the run loads', () => {
    m.getRun.mockReturnValue(new Promise(() => {}))
    setup()
    expect(document.title).toBe('#42 · mifal')
  })
})
