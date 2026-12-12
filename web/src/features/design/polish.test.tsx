// The studio on a phone and from the keyboard: the budget chip, the overflow menu, the "no compare" note, roving tabs,
// the pin draft coming into view, paused reasons and touch-target sizes. jsdom has no layout, so these check classes.
import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { render, screen, waitFor } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { MemoryRouter, Route, Routes } from 'react-router'
import { beforeEach, describe, expect, it, vi } from 'vitest'
import { api } from '@/lib/api/client'
import type { BriefState, ChatState, DesignOptionState, DesignVersion, OptionsPlan, Pin, StudioJob, StudioState } from '@/lib/api/types'
import DesignStudioPage from './DesignStudioPage'

vi.mock('@/lib/api/client', async (orig) => {
  const mod = await orig<typeof import('@/lib/api/client')>()
  return {
    ...mod,
    api: {
      getDesign: vi.fn(), getBrief: vi.fn(), saveBrief: vi.fn(), approveBrief: vi.fn(), raiseDesignBudget: vi.fn(), closeReview: vi.fn(),
      getDesignOption: vi.fn(), buildDesignOption: vi.fn(), applyDesignChanges: vi.fn(), restoreDesignVersion: vi.fn(),
      listPins: vi.fn(), addPin: vi.fn(), patchPin: vi.fn(), getDesignChat: vi.fn(), sendDesignChat: vi.fn(), listRepos: vi.fn(),
      getOptionsPlan: vi.fn(), proposeDirections: vi.fn(), startOptions: vi.fn(), rebuildOptions: vi.fn(), pickOption: vi.fn(),
      getDesignReview: vi.fn(), startDesignReview: vi.fn(), decideFinding: vi.fn(), getDesignShots: vi.fn(), takeDesignShots: vi.fn(),
    },
  }
})
vi.mock('sonner', () => ({ toast: { success: vi.fn(), error: vi.fn(), info: vi.fn() } }))
vi.mock('@/components/site-header', () => ({ SiteHeader: () => <header /> }))
const m = api as unknown as Record<string, ReturnType<typeof vi.fn>>

const job = (over: Partial<StudioJob> = {}): StudioJob => ({
  id: 'j1', kind: 'build', status: 'running', model: 'claude-opus-5-5', started_at: '', ended_at: null, duration_ms: null, cost_usd: 0,
  cap_usd: 5, num_turns: null, prompt_file: null, output_file: null, error: null, option: 'a', version: 'v1', ...over,
})
const studio = (versions: string[], over: Partial<StudioState> = {}): StudioState => ({
  ticket: '9', seq: 1, status: 'waiting', stage: 'Design studio', budget_usd: 10, spent_usd: 1, remaining_usd: 9, paused: false,
  jobs: [], options: versions.length ? [{ id: 'a', versions }] : [], ...over,
})
const version = (id: string): DesignVersion => ({
  id, kind: 'build', from_version: null, job: 'j1', cost_usd: 1.25, summary: '', unreached: [], shots_checked: false, created_at: '',
})
const detail = (versions: DesignVersion[]): DesignOptionState => ({
  id: 'a', versions, building: null, failed: null, brief_changed: false, pending_messages: 0,
})
const brief = (): BriefState => ({ markdown: '# T\n', has_ui: true, approved: true, comment_url: null, demos_exist: false })
const chat = (): ChatState => ({ messages: [], paused: false })
const plan = (ids: string[]): OptionsPlan => ({
  rounds: ids.length ? [{ n: 1, brief_sha: 'x', options: ids.map((id) => ({ id, name: '', direction: '', round: 1 })) }] : [],
  current: ids.length ? 1 : 0, picked: ids.length === 1 ? ids[0] : null, brief_changed: false, build_cap_usd: 5,
})
const pin = (id: string): Pin => ({
  id, selector: '#main', rx: 0.5, ry: 0.5, text: `comment ${id}`, status: 'approved', reason: '', created_at: '', source: 'you',
})

function renderPage() {
  return render(
    <QueryClientProvider client={new QueryClient({ defaultOptions: { queries: { retry: false }, mutations: { retry: false } } })}>
      <MemoryRouter initialEntries={['/r/test/design/9']}>
        <Routes><Route path="/r/:repo/design/:issue" element={<DesignStudioPage />} /></Routes>
      </MemoryRouter>
    </QueryClientProvider>,
  )
}

beforeEach(() => {
  vi.resetAllMocks()
  m.getBrief.mockResolvedValue(brief())
  m.listPins.mockResolvedValue([])
  m.getDesignChat.mockResolvedValue(chat())
  m.getOptionsPlan.mockResolvedValue(plan(['a']))
  m.getDesignOption.mockResolvedValue(detail([version('v1'), version('v2')]))
  m.getDesignReview.mockResolvedValue({
    review: null, findings: [], gate: { can_finish: false, review_version: null, blockers: [] },
    shots: { status: 'none', error: '', shots: [], made_at: '' },
  })
  Element.prototype.scrollIntoView = vi.fn()
})

describe('the phone header', () => {
  it('keeps the cost visible in a chip and shows that a job is working', async () => {
    m.getDesign.mockResolvedValue(studio(['v1'], { spent_usd: 2.5, jobs: [job({ status: 'running', cost_usd: 0.4 })] }))
    renderPage()
    const chip = await screen.findByTestId('budget-chip')
    expect(chip).toHaveTextContent('$2.50 of $10.00')
    expect(chip).toHaveTextContent('Working')
    expect(chip.className).toContain('md:hidden')
    expect(chip.className).toContain('sticky')
  })

  it('moves Close design and Raise budget into the overflow menu; the desktop buttons stay but hide on a phone', async () => {
    m.getDesign.mockResolvedValue(studio(['v1']))
    renderPage()
    expect(await screen.findByTestId('close-design')).toHaveClass('max-md:hidden')
    expect(screen.getByTestId('raise-budget')).toHaveClass('max-md:hidden')
    await userEvent.click(await screen.findByTestId('more-actions'))
    await userEvent.click(await screen.findByTestId('close-design-menu'))
    expect(await screen.findByTestId('close-design-dialog')).toBeInTheDocument()
  })

  it('raises the budget from the menu', async () => {
    m.getDesign.mockResolvedValue(studio(['v1']))
    renderPage()
    await userEvent.click(await screen.findByTestId('more-actions'))
    await userEvent.click(await screen.findByTestId('raise-budget-menu'))
    expect(await screen.findByTestId('budget-input')).toBeInTheDocument()
  })

  it('when paused: says so in the chip and offers Raise budget in the alert, full width', async () => {
    m.getDesign.mockResolvedValue(studio(['v1'], { spent_usd: 10, remaining_usd: 0, paused: true }))
    renderPage()
    expect(await screen.findByTestId('budget-chip')).toHaveTextContent('Paused')
    const inline = screen.getByTestId('raise-budget-inline')
    expect(inline.className).toContain('max-md:h-11')
    await userEvent.click(inline)
    expect(await screen.findByTestId('budget-input')).toBeInTheDocument()
  })

  it('explains a missing Build button when the budget is used up', async () => {
    m.getDesign.mockResolvedValue(studio([], { options: [{ id: 'a', versions: [] }], spent_usd: 10, remaining_usd: 0, paused: true }))
    renderPage()
    expect(await screen.findByTestId('build-paused')).toHaveTextContent('Raise it')
    expect(screen.queryByTestId('build-option')).not.toBeInTheDocument()
  })
})

describe('versions on a phone', () => {
  it('says that comparing needs a wider screen, and the compare button is desktop only', async () => {
    m.getDesign.mockResolvedValue(studio(['v1', 'v2']))
    renderPage()
    const note = await screen.findByTestId('no-compare-note')
    expect(note).toHaveTextContent('wider screen')
    expect(note.className).toContain('md:hidden')
    expect(screen.getByTestId('compare-toggle')).toHaveClass('hidden', 'md:inline-flex')
  })

  it('restores an older version from the overflow menu', async () => {
    m.getDesign.mockResolvedValue(studio(['v1', 'v2']))
    m.restoreDesignVersion.mockResolvedValue({})
    renderPage()
    await userEvent.selectOptions(await screen.findByTestId('version-select'), 'v1')
    expect(screen.getByTestId('restore-version')).toHaveClass('max-md:hidden')
    await userEvent.click(screen.getByTestId('option-more-actions'))
    await userEvent.click(await screen.findByTestId('restore-version-menu'))
    await waitFor(() => expect(m.restoreDesignVersion).toHaveBeenCalledWith('test', 9, 'a', 'v1'))
  })
})

describe('the keyboard', () => {
  it('moves between the demo views with the arrow keys, Home and End', async () => {
    m.getDesign.mockResolvedValue(studio(['v1']))
    renderPage()
    const demo = await screen.findByTestId('view-demo')
    expect(demo).toHaveAttribute('tabindex', '0')
    expect(screen.getByTestId('view-shots')).toHaveAttribute('tabindex', '-1')
    demo.focus()
    await userEvent.keyboard('{ArrowRight}')
    expect(screen.getByTestId('view-shots')).toHaveAttribute('aria-selected', 'true')
    expect(screen.getByTestId('view-shots')).toHaveFocus()
    await userEvent.keyboard('{ArrowRight}') // wraps round
    expect(screen.getByTestId('view-demo')).toHaveAttribute('aria-selected', 'true')
    await userEvent.keyboard('{End}')
    expect(screen.getByTestId('view-shots')).toHaveAttribute('aria-selected', 'true')
    await userEvent.keyboard('{Home}')
    expect(screen.getByTestId('view-demo')).toHaveAttribute('aria-selected', 'true')
  })

  it('moves between the options with the arrow keys', async () => {
    m.getDesign.mockResolvedValue({ ...studio(['v1']), options: [{ id: 'a', versions: ['v1'] }, { id: 'b', versions: ['v1'] }] })
    m.getOptionsPlan.mockResolvedValue(plan(['a', 'b']))
    renderPage()
    const a = await screen.findByTestId('tab-a')
    a.focus()
    await userEvent.keyboard('{ArrowRight}')
    expect(screen.getByTestId('tab-b')).toHaveAttribute('aria-selected', 'true')
    expect(screen.getByTestId('tab-b')).toHaveFocus()
    expect(screen.getByTestId('no-side-by-side-note')).toHaveClass('md:hidden')
  })

  it('roves each option list on its own when Earlier rounds exist, and keeps both reachable with Tab', async () => {
    m.getDesign.mockResolvedValue({ ...studio(['v1']), options: [{ id: 'a', versions: ['v1'] }, { id: 'b', versions: ['v1'] }] })
    const opt = (id: string, round: number) => ({ id, name: '', direction: '', round })
    m.getOptionsPlan.mockResolvedValue({
      rounds: [{ n: 1, brief_sha: 'x', options: [opt('c', 1), opt('d', 1)] }, { n: 2, brief_sha: 'y', options: [opt('a', 2), opt('b', 2)] }],
      current: 2, picked: null, brief_changed: false, build_cap_usd: 5,
    } satisfies OptionsPlan)
    renderPage()
    await screen.findByTestId('tab-c')
    const a = screen.getByTestId('tab-a')
    // The selected tab is the stop of its list; the other list keeps its first tab in the Tab order.
    expect(a).toHaveAttribute('tabindex', '0')
    expect(screen.getByTestId('tab-b')).toHaveAttribute('tabindex', '-1')
    expect(screen.getByTestId('tab-c')).toHaveAttribute('tabindex', '0')
    expect(screen.getByTestId('tab-d')).toHaveAttribute('tabindex', '-1')
    a.focus()
    await userEvent.keyboard('{ArrowRight}')
    expect(screen.getByTestId('tab-b')).toHaveFocus()
    expect(screen.getByTestId('tab-b')).toHaveAttribute('aria-selected', 'true')
    // Now the selected option is in the active list: arrows in the earlier list move there.
    screen.getByTestId('tab-c').focus()
    await userEvent.keyboard('{ArrowRight}')
    expect(screen.getByTestId('tab-d')).toHaveFocus()
    expect(screen.getByTestId('tab-d')).toHaveAttribute('aria-selected', 'true')
    // The earlier tabs hold the selection now; the active list keeps its first tab in the Tab order.
    expect(screen.getByTestId('tab-a')).toHaveAttribute('tabindex', '0')
    expect(screen.getByTestId('tab-b')).toHaveAttribute('tabindex', '-1')
  })
})

describe('pins on a phone', () => {
  it('has pin number buttons of 44 px on a phone', async () => {
    m.getDesign.mockResolvedValue(studio(['v1']))
    m.listPins.mockResolvedValue([pin('p1')])
    renderPage()
    expect(await screen.findByLabelText('Show change 1 in the demo')).toHaveClass('max-md:size-11')
  })
})

describe('touch targets', () => {
  it('every control of the canvas is 44 px on a phone (or hidden there)', async () => {
    m.getDesign.mockResolvedValue(studio(['v1', 'v2'], { jobs: [job({ status: 'succeeded', cost_usd: 1 })] }))
    m.listPins.mockResolvedValue([pin('p1')])
    const { container } = renderPage()
    await screen.findByTestId('pin-p1')
    const ok = /(?:^|\s)(?:max-md:h-11|max-md:size-11|size-11|h-11|min-h-11|max-md:hidden|hidden|max-md:min-h-11|max-md:py-2)(?:\s|$)/
    const bad = Array.from(container.querySelectorAll('button, [role="tab"], select, summary'))
      .filter((el) => !ok.test(el.className) && !el.closest('.md\\:hidden, [class~="hidden"]'))
      .map((el) => `${el.tagName} ${el.getAttribute('data-testid') ?? el.getAttribute('aria-label') ?? el.textContent}`)
    expect(bad).toEqual([])
  })
})

describe('the changes list on a phone', () => {
  it('decides a finding with full-width 44 px buttons and shows the running review cost', async () => {
    const { ChangesPanel } = await import('./ChangesPanel')
    const { ReviewStatus } = await import('./ReviewStatus')
    const gate = { can_finish: false, review_version: null, blockers: [] }
    const shots = { status: 'ok' as const, error: '', shots: [], made_at: '' }
    const finding = { ...pin('f1'), status: 'proposed' as const, source: 'ui' as const, severity: 'blocking' as const, text: 'Tap target too small' }
    const noop = () => undefined
    const info = { id: 'r1', version: 'v1', reviewers: [], started_at: '', error: '', summaries: {} }
    const status = (cost: number, review: 'done' | 'running') => (
      <ReviewStatus
        loading={false} error={null} editable paused={false} starting={false} onReview={noop} onRetake={noop} onAskDesigner={noop} cost={cost}
        state={{ review: { ...info, status: review }, findings: [], gate, shots }}
      />
    )
    const list = (child: React.ReactNode) => (
      <ChangesPanel
        pins={[finding]} loading={false} error={null} editable draft={null} saving={false} focused={null} deciding={false}
        onFocus={noop} onJump={noop} onSaveDraft={noop} onCancelDraft={noop} onHold={noop} onDecide={noop} onBulk={noop}
      >{child}</ChangesPanel>
    )
    const view = render(list(status(0, 'done')))
    for (const id of ['approve-f1', 'reject-f1', 'carry-f1']) {
      expect(screen.getByTestId(id).className).toContain('max-md:h-11')
      expect(screen.getByTestId(id).className).toContain('max-md:flex-1')
    }
    view.rerender(list(status(0.75, 'running')))
    expect(screen.getByTestId('review-cost')).toHaveTextContent('$0.75 so far')
  })
})

describe('an applied change the self-check could not verify', () => {
  it('shows the badge and the reason, and Verify / Apply again sends it back to approved', async () => {
    const { ChangesPanel } = await import('./ChangesPanel')
    const noop = () => undefined
    const onHold = vi.fn()
    const item = { ...pin('p1'), status: 'applied' as const, unverified: true, reason: 'no after-shot shows it' }
    render(
      <ChangesPanel
        pins={[item]} loading={false} error={null} editable draft={null} saving={false} focused={null} deciding={false}
        onFocus={noop} onJump={noop} onSaveDraft={noop} onCancelDraft={noop} onHold={onHold} onDecide={noop} onBulk={noop}
      />,
    )
    expect(screen.getByTestId('pin-unverified-p1')).toHaveTextContent('Applied, unverified')
    expect(screen.getByTestId('pin-reason-p1')).toHaveTextContent('no after-shot shows it')
    await userEvent.click(screen.getByTestId('verify-p1'))
    expect(onHold).toHaveBeenCalledWith(expect.objectContaining({ id: 'p1' }), 'approved')
  })
})
