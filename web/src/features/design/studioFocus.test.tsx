// #996: the Approve step opens while changes are open, a locked ask says why, and a "Fix ›" lands on its section even when
// the step is already shown or the same link is clicked twice.
import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { render, screen, waitFor } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { MemoryRouter, Route, Routes, useLocation } from 'react-router'
import { beforeEach, describe, expect, it, vi } from 'vitest'
import { api } from '@/lib/api/client'
import type { Pin, StudioState } from '@/lib/api/types'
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
const pin = (id: string): Pin => ({ id, selector: '#x', rx: 0.5, ry: 0.5, text: `Change ${id}`, status: 'proposed', reason: '', created_at: '2026-01-01T00:00:00Z', source: 'ui', screen: 'Board' } as Pin)
const Where = () => <span data-testid="where">{useLocation().search}</span>

function renderPage(path: string) {
  // only the sections a link asked for (they have an id): other components scroll things into view too
  const scrolled = vi.fn()
  Element.prototype.scrollIntoView = function (this: Element) { if (this.id) scrolled(this.id) }
  render(
    <QueryClientProvider client={new QueryClient({ defaultOptions: { queries: { retry: false }, mutations: { retry: false } } })}>
      <MemoryRouter initialEntries={[path]}>
        <Routes><Route path="/r/:repo/design/:issue" element={<><DesignStudioPage /><Where /></>} /></Routes>
      </MemoryRouter>
    </QueryClientProvider>,
  )
  return scrolled
}

beforeEach(() => {
  vi.clearAllMocks()
  m.getDesign.mockResolvedValue(studio())
  m.getBrief.mockResolvedValue({ markdown: '# T\n', has_ui: true, approved: true, comment_url: null, demos_exist: true })
  m.getOptionsPlan.mockResolvedValue({
    rounds: [{ n: 1, brief_sha: '', options: [{ id: 'a', name: 'A', direction: 'One' }] }], current: 1, picked: 'a', brief_changed: false, build_cap_usd: 5,
  })
  m.getScreens.mockResolvedValue({
    version: 'v3',
    screens: [{ screen: 'Board', status: 'has open items', reason: '', version: 'v3', open_items: 5, states: [{ state: 'default', file: 'b.png', reached: true, override: '' }] }],
  })
  m.getFinishGate.mockResolvedValue({ can_finish: false, review_version: 'v3', blockers: [], missing_shots: [] })
  m.listPins.mockResolvedValue(['1', '2', '3', '4', '5'].map(pin))
})

describe('Approve with open changes', () => {
  it('opens from ?step=approve and from the bar while 5 changes are open', async () => {
    const user = userEvent.setup()
    renderPage('/r/test/design/9?step=approve')
    expect(await screen.findByTestId('approve-grid')).toBeInTheDocument()
    expect(screen.queryByTestId('step-locked')).toBeNull()
    expect(screen.getByTestId('step-refine')).toHaveAttribute('data-state', 'current')
    await user.click(screen.getByTestId('step-refine'))
    await waitFor(() => expect(screen.queryByTestId('approve-grid')).toBeNull())
    await user.click(screen.getByTestId('step-approve'))
    expect(await screen.findByTestId('approve-grid')).toBeInTheDocument()
  })

  it('a checklist "Fix ›" on screens opens Approve filtered to To approve, and a second click scrolls again', async () => {
    const user = userEvent.setup()
    const scrolled = renderPage('/r/test/design/9?step=approve')
    await screen.findByTestId('approve-grid')
    await user.click(screen.getByTestId('filter-all'))
    await user.click(screen.getByTestId('cl-screens'))
    await waitFor(() => expect(screen.getByTestId('filter-to-approve')).toHaveAttribute('aria-pressed', 'true'))
    await waitFor(() => expect(scrolled.mock.calls).toEqual([['approve-screens']]))
    expect(document.getElementById('approve-screens')).toHaveAttribute('data-focus-flash')
    await user.click(screen.getByTestId('cl-screens'))
    await waitFor(() => expect(scrolled).toHaveBeenCalledTimes(2))
  })
})

describe('a locked ask says why', () => {
  it('names the build that is running', async () => {
    m.getDesign.mockResolvedValue(studio({ jobs: [{ id: 'j1', kind: 'build', status: 'running', option: 'a' } as never] }))
    renderPage('/r/test/design/9?step=approve')
    expect(await screen.findByTestId('step-locked')).toHaveTextContent('A build is running')
  })

  it('offers the way forward when nothing is built', async () => {
    m.getDesign.mockResolvedValue(studio({ options: [] }))
    renderPage('/r/test/design/9?step=approve')
    const note = await screen.findByTestId('step-locked')
    expect(note).toHaveTextContent('Build an option first.')
    expect(screen.getByTestId('step-locked-go')).toHaveTextContent('Go to Build')
  })
})
