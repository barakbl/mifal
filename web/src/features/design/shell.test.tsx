// The studio shell: the step bar and the Finish checklist around the panels (the page derives them from the queries it already runs).
import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { render, screen, waitFor } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { MemoryRouter, Route, Routes, useLocation } from 'react-router'
import { beforeEach, describe, expect, it, vi } from 'vitest'
import { api } from '@/lib/api/client'
import type { BriefState, StudioState } from '@/lib/api/types'
import DesignStudioPage from './DesignStudioPage'

vi.mock('@/lib/api/client', async (orig) => {
  const mod = await orig<typeof import('@/lib/api/client')>()
  return { ...mod, api: { getDesign: vi.fn(), getBrief: vi.fn(), getOptionsPlan: vi.fn(), listRepos: vi.fn() } }
})
vi.mock('sonner', () => ({ toast: { success: vi.fn(), error: vi.fn(), info: vi.fn() } }))
vi.mock('@/components/site-header', () => ({ SiteHeader: () => <header /> }))
const m = api as unknown as Record<string, ReturnType<typeof vi.fn>>

const studio = (over: Partial<StudioState> = {}): StudioState => ({
  ticket: '9', seq: 1, status: 'waiting', stage: 'Design studio', budget_usd: 10, spent_usd: 1, remaining_usd: 9, paused: false, jobs: [], options: [], ...over,
})
const brief = (over: Partial<BriefState> = {}): BriefState => ({
  markdown: '# T\n\n## Open questions\n- Who may edit?\n', has_ui: true, approved: true, comment_url: null, demos_exist: false, ...over,
})
const Where = () => <span data-testid="where">{useLocation().search}</span>

function renderPage(path = '/r/test/design/9') {
  render(
    <QueryClientProvider client={new QueryClient({ defaultOptions: { queries: { retry: false }, mutations: { retry: false } } })}>
      <MemoryRouter initialEntries={[path]}>
        <Routes><Route path="/r/:repo/design/:issue" element={<><DesignStudioPage /><Where /></>} /></Routes>
      </MemoryRouter>
    </QueryClientProvider>,
  )
}

beforeEach(() => {
  vi.clearAllMocks()
  m.getDesign.mockResolvedValue(studio())
  m.getBrief.mockResolvedValue(brief())
  m.getOptionsPlan.mockResolvedValue({ rounds: [], current: 0, picked: null, brief_changed: false, build_cap_usd: 5 })
})

describe('the studio shell', () => {
  it('opens on the first step that is not done, with the one next action and the checklist', async () => {
    renderPage()
    await waitFor(() => expect(screen.getByTestId('step-options')).toHaveAttribute('aria-current', 'step'))
    expect(screen.getByTestId('step-brief')).toHaveAttribute('data-state', 'done')
    expect(screen.getByTestId('step-missing-brief')).toHaveTextContent('1')
    expect(screen.getByTestId('next-title')).toHaveTextContent('Propose design directions')
    expect(screen.getByTestId('cl-questions')).toHaveTextContent('1 open question')
  })

  it('a checklist item opens the step where it is fixed, and a done step can be opened again', async () => {
    const user = userEvent.setup()
    renderPage()
    await screen.findByTestId('options-setup')
    expect(screen.queryByTestId('brief-panel')).toBeNull()
    await user.click(document.querySelector('a[data-action="nav"].cl-item') as HTMLElement)
    expect(await screen.findByTestId('brief-panel')).toBeInTheDocument()
    expect(screen.getByTestId('where')).toHaveTextContent('step=brief')
    expect(screen.getByTestId('open-questions')).toBeInTheDocument()
    await user.click(screen.getByTestId('step-options'))
    await waitFor(() => expect(screen.queryByTestId('brief-panel')).toBeNull())
  })

  it('a step not started says what unlocks it and stays shut', async () => {
    const user = userEvent.setup()
    renderPage()
    await user.click(await screen.findByTestId('step-refine'))
    expect(screen.getByTestId('step-why')).toHaveTextContent('Build an option first.')
    expect(screen.getByTestId('step-options')).toHaveAttribute('aria-current', 'step')
  })

  it('a step asked for in the URL that is still locked falls back to the current one', async () => {
    renderPage('/r/test/design/9?step=approve')
    await waitFor(() => expect(screen.getByTestId('step-options')).toHaveAttribute('aria-current', 'step'))
  })
})
