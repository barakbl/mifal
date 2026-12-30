// #1414: the designer's assumptions in Refine (Right / correct / take back), what the review says about the product's rules,
// and the unanswered guesses listed before Finish (never a blocker).
import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { render, screen, waitFor } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { MemoryRouter, Route, Routes } from 'react-router'
import { beforeEach, describe, expect, it, vi } from 'vitest'
import { api } from '@/lib/api/client'
import type { Assumption, FinishGate, ReviewInfo, ScreensState } from '@/lib/api/types'
import { AssumptionsCard } from './AssumptionsCard'
import { FinishPopup } from './FinishPopup'
import { RulesLine } from './RulesLine'
import { useAnswerAssumption } from './useAssumptions'

vi.mock('@/lib/api/client', async (orig) => {
  const mod = await orig<typeof import('@/lib/api/client')>()
  return { ...mod, api: { answerAssumption: vi.fn(), getScreens: vi.fn(), getFinishGate: vi.fn(), approveScreen: vi.fn(), decideFindings: vi.fn(), getBrief: vi.fn() } }
})
vi.mock('sonner', () => ({ toast: Object.assign(vi.fn(), { success: vi.fn(), error: vi.fn(), info: vi.fn() }) }))
vi.mock('./FinishDialog', () => ({ FinishDialog: ({ open }: { open: boolean }) => (open ? <div data-testid="split-stub" /> : null) }))
const m = api as unknown as Record<string, ReturnType<typeof vi.fn>>

const item = (id: string, over: Partial<Assumption> = {}): Assumption => ({
  id, text: 'An experiment takes 6 to 60 tickets.', screen: 'New experiment', settles: 'The limits in docs/lab.md', status: 'open', version: 'v1',
  correction: '', pin: null, answered_at: '', ...over,
})

function wrap(ui: React.ReactNode) {
  return render(
    <QueryClientProvider client={new QueryClient({ defaultOptions: { queries: { retry: false }, mutations: { retry: false } } })}>
      <MemoryRouter initialEntries={['/r/test']}><Routes><Route path="/r/:repo" element={ui} /></Routes></MemoryRouter>
    </QueryClientProvider>,
  )
}

/** The card with the real hook: what a click sends. */
function Connected({ items, editable = true }: { items: Assumption[]; editable?: boolean }) {
  const answer = useAnswerAssumption(9, 'a')
  return <AssumptionsCard items={items} editable={editable} busy={answer.isPending} onAnswer={(id, body) => answer.mutateAsync({ id, body })} />
}

beforeEach(() => {
  vi.clearAllMocks()
  m.answerAssumption.mockResolvedValue(item('s1', { status: 'right' }))
  m.getScreens.mockResolvedValue({ version: 'v2', screens: [] } satisfies ScreensState)
  m.getFinishGate.mockResolvedValue({ can_finish: true, review_version: 'v2', blockers: [] })
})

describe('AssumptionsCard', () => {
  it('shows nothing when the designer assumed nothing', () => {
    wrap(<Connected items={[]} />)
    expect(screen.queryByTestId('assumptions')).not.toBeInTheDocument()
  })

  it('lists each guess with its screen and what would settle it, and counts the open ones', () => {
    wrap(<Connected items={[item('s1'), item('s2', { text: 'Not now goes back to draft.', screen: '', status: 'right' })]} />)
    expect(screen.getByRole('heading', { name: /Assumptions to check/ })).toBeInTheDocument()
    expect(screen.getByTestId('assumptions-open')).toHaveTextContent('1 open')
    const rows = screen.getAllByTestId('assumption')
    expect(rows).toHaveLength(2)
    expect(rows[0]).toHaveTextContent('An experiment takes 6 to 60 tickets.')
    expect(rows[0]).toHaveTextContent('On New experiment')
    expect(rows[0]).toHaveTextContent('Would settle it: The limits in docs/lab.md')
    expect(rows[1]).toHaveAttribute('data-status', 'right')
  })

  it('Right confirms it', async () => {
    const user = userEvent.setup()
    wrap(<Connected items={[item('s1')]} />)
    await user.click(screen.getByTestId('assumption-right'))
    expect(m.answerAssumption).toHaveBeenCalledWith(expect.anything(), 9, 'a', 's1', { answer: 'right' })
  })

  it('a correction needs a text and is sent as the answer', async () => {
    const user = userEvent.setup()
    wrap(<Connected items={[item('s1')]} />)
    await user.click(screen.getByTestId('assumption-correct'))
    expect(screen.getByTestId('assumption-correct-save')).toBeDisabled()
    await user.type(screen.getByTestId('assumption-correction'), 'An experiment takes 10 to 60 tickets.')
    await user.click(screen.getByTestId('assumption-correct-save'))
    expect(m.answerAssumption).toHaveBeenCalledWith(expect.anything(), 9, 'a', 's1', { answer: 'correct', correction: 'An experiment takes 10 to 60 tickets.' })
  })

  it('a failed correction keeps the form and the text, and shows the error next to it', async () => {
    const user = userEvent.setup()
    m.answerAssumption.mockRejectedValueOnce(new Error('disk full'))
    wrap(<Connected items={[item('s1')]} />)
    await user.click(screen.getByTestId('assumption-correct'))
    await user.type(screen.getByTestId('assumption-correction'), 'Ten to sixty.')
    await user.click(screen.getByTestId('assumption-correct-save'))
    expect(await screen.findByTestId('assumption-error')).toHaveTextContent('disk full')
    expect(screen.getByTestId('assumption-correction')).toHaveValue('Ten to sixty.')
    m.answerAssumption.mockResolvedValueOnce(item('s1', { status: 'corrected', correction: 'Ten to sixty.' }))
    await user.click(screen.getByTestId('assumption-correct-save'))
    await waitFor(() => expect(screen.queryByTestId('assumption-correction')).not.toBeInTheDocument())
    expect(screen.queryByTestId('assumption-error')).not.toBeInTheDocument()
  })

  it('a confirmed one can be taken back; a corrected one says it is on the changes list', async () => {
    const user = userEvent.setup()
    wrap(<Connected items={[item('s1', { status: 'right' }), item('s2', { status: 'corrected', correction: 'Not now is refused.', pin: 'p4' })]} />)
    expect(screen.getByTestId('assumption-confirmed')).toBeInTheDocument()
    expect(screen.getByTestId('assumption-corrected')).toHaveTextContent('Not now is refused.')
    expect(screen.getByTestId('assumption-corrected')).toHaveTextContent('(p4)')
    await user.click(screen.getByTestId('assumption-reopen'))
    expect(m.answerAssumption).toHaveBeenCalledWith(expect.anything(), 9, 'a', 's1', { answer: 'reopen' })
  })

  it('cannot be answered on a version that is not the latest', () => {
    wrap(<Connected items={[item('s1')]} editable={false} />)
    expect(screen.getByTestId('assumption-right')).toBeDisabled()
    expect(screen.getByTestId('assumption-correct')).toBeDisabled()
    expect(screen.getByTestId('assumptions-locked')).toBeInTheDocument()
  })
})

const review = (over: Partial<ReviewInfo>): ReviewInfo => ({
  id: 'r1', version: 'v1', status: 'done', reviewers: [], started_at: '', error: '', summaries: {}, ...over,
})

describe('RulesLine', () => {
  it('says which documents the rules were checked against, and what was left out', () => {
    wrap(<RulesLine review={review({ rules: 'checked', documents: ['docs/lab.md'], documents_unread: ['docs/api.yaml'], documents_left_out: [{ path: 'docs/old.md', reason: 'not in the repo' }] })} />)
    expect(screen.getByTestId('review-rules-text')).toHaveTextContent('Rules checked against docs/lab.md.')
    expect(screen.getByTestId('review-rules-unread')).toHaveTextContent('docs/api.yaml')
    expect(screen.getByTestId('review-rules-left-out')).toHaveTextContent('docs/old.md (not in the repo)')
  })

  it('says the rules were not checked when no document was opened or none was named', () => {
    const { unmount } = wrap(<RulesLine review={review({ rules: 'unread', documents_unread: ['docs/lab.md'] })} />)
    expect(screen.getByTestId('review-rules-text')).toHaveTextContent('The rules were not checked: no reviewer opened docs/lab.md.')
    unmount()
    wrap(<RulesLine review={review({ rules: 'no_documents' })} />)
    expect(screen.getByTestId('review-rules-text')).toHaveTextContent('The rules were not checked: the brief and the design issue name no document.')
  })

  it('says nothing for a review from before the check', () => {
    wrap(<RulesLine review={review({})} />)
    expect(screen.queryByTestId('review-rules')).not.toBeInTheDocument()
  })
})

describe('Finish with open assumptions', () => {
  const popup = (g: FinishGate, onGo = vi.fn()) => wrap(
    <FinishPopup open onOpenChange={() => {}} number={9} option="a" version="v2" gate={g} screens={{ version: 'v2', screens: [] }} pins={[]} state={{ briefApproved: true, openQuestions: 0, busy: false }} onGo={onGo} onDone={() => {}} />,
  )

  it('lists them before the tickets, never blocks, and the owner can go on', async () => {
    const user = userEvent.setup()
    popup({ can_finish: true, review_version: 'v2', blockers: [], open_assumptions: [item('s1'), item('s2', { text: 'Not now goes back to draft.', screen: '' })] })
    expect(await screen.findByTestId('popup-assumptions')).toHaveTextContent('2 assumptions nobody answered')
    expect(screen.getAllByTestId('popup-assumption')[0]).toHaveTextContent('An experiment takes 6 to 60 tickets. (New experiment)')
    expect(screen.getByTestId('popup-assumptions')).toHaveTextContent('“Not checked”')
    expect(screen.queryByTestId('split-stub')).not.toBeInTheDocument()  // it does not skip to the tickets
    await user.click(screen.getByTestId('finish-continue'))
    expect(await screen.findByTestId('split-stub')).toBeInTheDocument()
  })

  it('can send the owner to the card in Refine', async () => {
    const user = userEvent.setup()
    const onGo = vi.fn()
    popup({ can_finish: true, review_version: 'v2', blockers: [], open_assumptions: [item('s1')] }, onGo)
    await user.click(await screen.findByTestId('fix-assumptions'))
    expect(onGo).toHaveBeenCalledWith({ step: 'refine', anchor: 'assumptions' })
  })

  it('goes straight to the tickets when none is open', async () => {
    popup({ can_finish: true, review_version: 'v2', blockers: [], open_assumptions: [] })
    expect(await screen.findByTestId('split-stub')).toBeInTheDocument()
  })
})
