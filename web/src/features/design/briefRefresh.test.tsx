// #1501: a build or an Apply that ends writes the designer's answers into the brief, so the page loads the brief again.
import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { render, waitFor } from '@testing-library/react'
import { MemoryRouter, Route, Routes } from 'react-router'
import { beforeEach, describe, expect, it, vi } from 'vitest'
import { api, qk } from '@/lib/api/client'
import type { StudioState } from '@/lib/api/types'
import DesignStudioPage from './DesignStudioPage'

vi.mock('@/lib/api/client', async (orig) => {
  const mod = await orig<typeof import('@/lib/api/client')>()
  return {
    ...mod,
    api: { getDesign: vi.fn(), getBrief: vi.fn(), getOptionsPlan: vi.fn(), listRepos: vi.fn(), getScreens: vi.fn(), getFinishGate: vi.fn(), listPins: vi.fn() },
  }
})
vi.mock('sonner', () => ({ toast: Object.assign(vi.fn(), { success: vi.fn(), error: vi.fn() }) }))
vi.mock('@/components/site-header', () => ({ SiteHeader: () => <header /> }))
const m = api as unknown as Record<string, ReturnType<typeof vi.fn>>

const studio = (over: Partial<StudioState> = {}): StudioState => ({
  ticket: '9', seq: 1, status: 'waiting', stage: 'Design studio', budget_usd: 10, spent_usd: 1, remaining_usd: 9, paused: false, jobs: [],
  options: [{ id: 'a', versions: ['v3'] }], ...over,
})

beforeEach(() => {
  vi.clearAllMocks()
  m.getDesign.mockResolvedValue(studio())
  m.getBrief.mockResolvedValue({ markdown: '# T\n', has_ui: true, approved: true, comment_url: null, demos_exist: true })
  m.getOptionsPlan.mockResolvedValue({
    rounds: [{ n: 1, brief_sha: '', options: [{ id: 'a', name: 'A', direction: 'One' }] }], current: 1, picked: 'a', brief_changed: false, build_cap_usd: 5,
  })
  m.getScreens.mockResolvedValue({ version: 'v3', screens: [] })
  m.getFinishGate.mockResolvedValue({ can_finish: false, review_version: 'v3', blockers: [], missing_shots: [] })
  m.listPins.mockResolvedValue([])
})

describe('the brief after a build or an Apply', () => {
  it('is loaded again when the design gains a version, and not when nothing changed', async () => {
    const client = new QueryClient({ defaultOptions: { queries: { retry: false }, mutations: { retry: false } } })
    render(
      <QueryClientProvider client={client}>
        <MemoryRouter initialEntries={['/r/test/design/9']}>
          <Routes><Route path="/r/:repo/design/:issue" element={<DesignStudioPage />} /></Routes>
        </MemoryRouter>
      </QueryClientProvider>,
    )
    await waitFor(() => expect(m.getBrief).toHaveBeenCalled())
    await waitFor(() => expect(m.getDesign).toHaveBeenCalledTimes(1))
    await waitFor(() => expect(m.getScreens).toHaveBeenCalled())
    const mounted = m.getBrief.mock.calls.length
    await client.invalidateQueries({ queryKey: qk.design('test', 9), exact: true })
    await waitFor(() => expect(m.getDesign).toHaveBeenCalledTimes(2))
    expect(m.getBrief).toHaveBeenCalledTimes(mounted)
    m.getDesign.mockResolvedValue(studio({ options: [{ id: 'a', versions: ['v3', 'v4'] }] }))
    await client.invalidateQueries({ queryKey: qk.design('test', 9), exact: true })
    await waitFor(() => expect(m.getBrief).toHaveBeenCalledTimes(mounted + 1))
  })
})
