import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { render, screen, waitFor, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { MemoryRouter, Route, Routes } from 'react-router'
import { beforeEach, describe, expect, it, vi } from 'vitest'
import { api } from '@/lib/api/client'
import type { GrillContext, GrillFinishResponse } from '@/lib/api/types'
import { GrillFlow } from './GrillFlow'

vi.mock('@/lib/api/client', async (orig) => {
  const mod = await orig<typeof import('@/lib/api/client')>()
  return { ...mod, api: { grillQuestions: vi.fn(), grillResearch: vi.fn(), grillFinish: vi.fn() } }
})
const m = api as unknown as Record<string, ReturnType<typeof vi.fn>>

const CTX: GrillContext = { kind: 'ticket', draft: { title: 'T', summary: '', acceptance: [], context: '', messages: [] } }
const opts = (why = true) => [
  { id: 'o1', label: 'Small', ...(why ? { why: 'Cheapest to ship.' } : {}) },
  { id: 'o2', label: 'Large', ...(why ? { why: 'Covers every caller.' } : {}) },
  { id: 'o3', label: 'Medium' },
]
const q = (id: string, text: string) => ({ id, text, why: '', options: opts(), recommended: { option_id: 'o1', why: 'Safest.' }, runner_up: { option_id: 'o2', why: 'Fastest.' } })
const ROUND1 = { questions: [q('q1', 'Which scope?'), q('q2', 'Which risk?'), q('q3', 'Which owner?')], round: 1, done: false }
const ROUND2 = { questions: [q('q4', 'Which rollout?')], round: 2, done: false }
const DONE = { questions: [], round: 3, done: true }
const FINISH: GrillFinishResponse = {
  summary: 'You chose small.', suggestions: ['Add a test'], proposal_draft: { title: 'New', summary: '', acceptance: [], context: '' }, proposal_graph: null,
}

function setup(over: Partial<React.ComponentProps<typeof GrillFlow>> = {}) {
  const onApply = vi.fn()
  const onClose = vi.fn()
  const qc = new QueryClient({ defaultOptions: { queries: { retry: false }, mutations: { retry: false } } })
  render(
    <QueryClientProvider client={qc}>
      <input data-testid="host-input" aria-label="Host chat input" />
      <MemoryRouter initialEntries={['/r/test']}>
        <Routes>
          <Route
            path="/r/:repo"
            element={
              <GrillFlow
                getContext={() => CTX}
                text="my idea"
                canApply={(r) => r.proposal_draft !== null}
                preview={(r) => <p data-testid="preview">{r.proposal_draft?.title}</p>}
                applyLabel="Approve and apply"
                onApply={onApply}
                onClose={onClose}
                {...over}
              />
            }
          />
        </Routes>
      </MemoryRouter>
    </QueryClientProvider>,
  )
  return { onApply, onClose }
}

beforeEach(() => {
  vi.resetAllMocks()
})

const active = () => document.activeElement as HTMLElement

describe('GrillFlow', () => {
  it('offers two depths, In depth first chosen, and credits the method', async () => {
    setup()
    expect(screen.getByTestId('grill-level-in_depth')).toBeChecked()
    expect(screen.getByTestId('grill-level-shallow')).not.toBeChecked()
    expect(screen.getByText('One round: the decisions everything else depends on.')).toBeInTheDocument()
    expect(screen.getByText(/Round after round until nothing is left open/)).toBeInTheDocument()
    const link = screen.getByRole('link', { name: 'grilling' })
    expect(link).toHaveAttribute('href', 'https://github.com/mattpocock/skills/tree/main/skills/productivity/grilling')
    expect(screen.getByTestId('grill-credit')).toHaveTextContent('Method: grilling by Matt Pocock')
  })

  it('is answered from the keyboard alone, round after round, and ends in a summary grouped by round', async () => {
    m.grillQuestions.mockResolvedValueOnce(ROUND1).mockResolvedValueOnce(ROUND2).mockResolvedValueOnce(DONE)
    m.grillFinish.mockResolvedValue(FINISH)
    const user = userEvent.setup()
    setup()
    await user.keyboard('1') // shallow ...
    expect(screen.getByTestId('grill-level-shallow')).toBeChecked()
    await user.keyboard('2{Enter}') // ... then In depth, and start
    expect(await screen.findByTestId('grill-round-header')).toHaveTextContent('Round 1 · 3 questions · up to 6 rounds')
    expect(m.grillQuestions.mock.calls[0][1]).toEqual({ context: CTX, level: 'in_depth', text: 'my idea', rounds: [] })
    expect(screen.getByTestId('grill-round-status')).toHaveTextContent('Round 1 · 3 questions')
    // nothing is checked in advance and the focus is on option 1
    expect(screen.queryAllByRole('radio', { checked: true })).toHaveLength(0)
    expect(active()).toBe(screen.getByTestId('grill-option-o1'))
    await user.keyboard('{Enter}') // Q1: the recommended
    expect(screen.getByTestId('grill-tab-1')).toHaveAttribute('aria-selected', 'true')
    expect(active()).toBe(screen.getByTestId('grill-option-o1'))
    await user.keyboard('2{Enter}') // Q2: the runner-up
    expect(screen.getByTestId('grill-tab-2')).toHaveAttribute('aria-selected', 'true')
    await user.keyboard('4') // Q3: "Something else…" is the last number and opens its text box
    expect(active()).toBe(screen.getByTestId('grill-custom'))
    await user.keyboard('Own 2 idea{Enter}1') // typing triggers no shortcut
    expect(screen.getByTestId('grill-custom')).toHaveValue('Own 2 idea\n1')
    expect(screen.getByTestId('grill-tab-2')).toHaveAttribute('aria-selected', 'true')
    await user.keyboard('{Escape}') // leaves the box, keeps the text
    expect(active()).toBe(screen.getByTestId('grill-option-custom'))
    expect(screen.getByTestId('grill-custom')).toHaveValue('Own 2 idea\n1')
    await user.keyboard('{ArrowLeft}')
    expect(screen.getByTestId('grill-tab-1')).toHaveAttribute('aria-selected', 'true')
    expect(screen.getByTestId('grill-option-o2')).toHaveAttribute('aria-checked', 'true') // the answer is still there
    await user.keyboard('{ArrowRight}{ArrowRight}')
    expect(screen.getByTestId('grill-tab-review')).toHaveAttribute('aria-selected', 'true')
    expect(screen.getByTestId('grill-review-list')).toHaveTextContent('Small')
    expect(screen.getByTestId('grill-review-answer-1')).toHaveTextContent('Large')
    expect(screen.getByTestId('grill-review-answer-2')).toHaveTextContent('Own 2 idea')
    await user.keyboard('{Enter}') // Send round
    await waitFor(() => expect(screen.getByTestId('grill-round-header')).toHaveTextContent('Round 2 · 1 question · up to 6 rounds'))
    const round1 = [
      { question: 'Which scope?', answer: 'Small', source: 'option', pick: 'recommended' },
      { question: 'Which risk?', answer: 'Large', source: 'option', pick: 'runner_up' },
      { question: 'Which owner?', answer: 'Own 2 idea\n1', source: 'custom', pick: 'custom' },
    ]
    expect(m.grillQuestions.mock.calls[1][1]).toMatchObject({ level: 'in_depth', rounds: [{ questions: ROUND1.questions, answers: round1 }] })
    // round 1 stays above, collapsed, and read-only
    expect(screen.getByTestId('grill-past-toggle-1')).toHaveTextContent('Round 1 · 3 answered')
    expect(screen.getByTestId('grill-past-toggle-1')).toHaveAttribute('aria-expanded', 'false')
    await user.keyboard('{Enter}{Enter}') // Q4: the recommended, then Send from Review
    await waitFor(() => expect(m.grillFinish).toHaveBeenCalledTimes(1)) // the server said done: finish by itself
    expect(m.grillQuestions.mock.calls[2][1]).toMatchObject({ rounds: [{ questions: ROUND1.questions, answers: round1 }, { questions: ROUND2.questions, answers: [{ question: 'Which rollout?', answer: 'Small', source: 'option', pick: 'recommended' }] }] })
    expect(m.grillFinish.mock.calls[0][1].answers).toEqual([...round1, { question: 'Which rollout?', answer: 'Small', source: 'option', pick: 'recommended' }])
    await screen.findByTestId('grill-summary')
    const r1 = within(screen.getByTestId('grill-summary-round-1'))
    expect(r1.getAllByTestId('grill-tag').map((t) => t.textContent)).toEqual(['Recommended', 'Runner-up', 'Your own'])
    expect(within(screen.getByTestId('grill-summary-round-2')).getByTestId('grill-tag')).toHaveTextContent('Recommended')
  })

  it('asks the questions of a round that is also `done`, then finishes without another request', async () => {
    m.grillQuestions.mockResolvedValueOnce(ROUND1).mockResolvedValueOnce({ ...ROUND2, done: true })
    m.grillFinish.mockResolvedValue(FINISH)
    const user = userEvent.setup()
    setup()
    await user.keyboard('2{Enter}')
    await screen.findByTestId('grill-round-header')
    await user.keyboard('{Enter}{Enter}{Enter}{Enter}') // three answers, then Send from Review
    await waitFor(() => expect(screen.getByTestId('grill-round-header')).toHaveTextContent('Round 2 · 1 question'))
    await user.keyboard('{Enter}{Enter}')
    await screen.findByTestId('grill-summary')
    expect(m.grillQuestions).toHaveBeenCalledTimes(2)
    expect(m.grillFinish.mock.calls[0][1].answers).toHaveLength(4)
  })

  it('shows the badges and whys and lists the options in the server order, "Something else…" last', async () => {
    m.grillQuestions.mockResolvedValue({ ...ROUND1, questions: [q('q1', 'Which scope?')] })
    const user = userEvent.setup()
    setup()
    await user.keyboard('{Enter}')
    await screen.findByTestId('grill-round')
    const rows = screen.getAllByRole('radio')
    expect(rows.map((r) => r.textContent)).toEqual([
      expect.stringContaining('1SmallRecommendedSafest.'),
      expect.stringContaining('2LargeRunner-upFastest.'),
      expect.stringContaining('3Medium'),
      expect.stringContaining('4Something else…'),
    ])
    expect(screen.getByTestId('grill-badge-o1')).toHaveTextContent('Recommended')
    expect(screen.getByTestId('grill-badge-o2')).toHaveTextContent('Runner-up')
    expect(screen.queryByTestId('grill-badge-o3')).not.toBeInTheDocument()
    expect(screen.getByRole('tablist')).toBeInTheDocument()
    expect(screen.getByRole('radiogroup')).toBeInTheDocument()
    expect(screen.getByTestId('grill-key-hint')).toHaveClass('hidden')
  })

  it('moves with the arrows and picks with a number without leaving the question', async () => {
    m.grillQuestions.mockResolvedValue({ ...ROUND1, questions: [q('q1', 'Which scope?')] })
    const user = userEvent.setup()
    setup()
    await user.keyboard('{Enter}')
    await screen.findByTestId('grill-round')
    await user.keyboard('{ArrowDown}{ArrowDown}')
    expect(active()).toBe(screen.getByTestId('grill-option-o3'))
    await user.keyboard('{ArrowUp}')
    expect(active()).toBe(screen.getByTestId('grill-option-o2'))
    await user.keyboard('3')
    expect(screen.getByTestId('grill-option-o3')).toHaveAttribute('aria-checked', 'true')
    expect(screen.getByTestId('grill-tab-0')).toHaveAttribute('aria-selected', 'true')
    await user.keyboard('{Enter}')
    expect(screen.getByTestId('grill-tab-review')).toHaveAttribute('aria-selected', 'true')
  })

  it('fires no shortcut while typing in the host input, and Esc never closes the flow', async () => {
    const user = userEvent.setup()
    const { onClose } = setup()
    await user.click(screen.getByTestId('grill-level-shallow'))
    await user.type(screen.getByTestId('host-input'), '2{Enter}')
    expect(screen.getByTestId('grill-level-shallow')).toBeChecked()
    expect(m.grillQuestions).not.toHaveBeenCalled()
    await user.keyboard('{Escape}')
    expect(onClose).not.toHaveBeenCalled()
    m.grillQuestions.mockResolvedValue({ ...ROUND1, questions: [q('q1', 'Which scope?')] })
    await user.click(screen.getByTestId('grill-start'))
    await screen.findByTestId('grill-round')
    await user.type(screen.getByTestId('host-input'), '2{ArrowLeft}')
    expect(screen.queryAllByRole('radio', { checked: true })).toHaveLength(0)
    screen.getByTestId('grill-option-o1').focus()
    await user.keyboard('{Escape}')
    expect(onClose).not.toHaveBeenCalled()
    expect(screen.getByTestId('grill-flow')).toBeInTheDocument()
    await user.click(screen.getByTestId('grill-close'))
    expect(onClose).toHaveBeenCalledTimes(1)
  })

  it('Finish now after round 1 sends round 1\'s answers only', async () => {
    m.grillQuestions.mockResolvedValueOnce(ROUND1).mockResolvedValueOnce(ROUND2)
    m.grillFinish.mockResolvedValue(FINISH)
    const user = userEvent.setup()
    setup()
    await user.keyboard('{Enter}')
    await screen.findByTestId('grill-round')
    await user.keyboard('{Enter}{ArrowRight}{ArrowRight}{Enter}') // Q1 recommended, skip Q2 and Q3, send
    await waitFor(() => expect(screen.getByTestId('grill-round-header')).toHaveTextContent('Round 2 · 1 question'))
    await user.click(screen.getByTestId('grill-tab-review'))
    await user.click(screen.getByTestId('grill-finish-now'))
    await screen.findByTestId('grill-summary')
    expect(m.grillFinish.mock.calls[0][1].answers).toEqual([{ question: 'Which scope?', answer: 'Small', source: 'option', pick: 'recommended' }])
    expect(screen.getByTestId('grill-summary-round-1')).toHaveTextContent('Skipped')
  })

  it('opens an earlier round read-only', async () => {
    m.grillQuestions.mockResolvedValueOnce({ ...ROUND1, questions: [q('q1', 'Which scope?')] }).mockResolvedValueOnce(ROUND2)
    const user = userEvent.setup()
    setup()
    await user.keyboard('{Enter}')
    await screen.findByTestId('grill-round')
    await user.keyboard('2{Enter}{Enter}')
    await waitFor(() => expect(screen.getByTestId('grill-round-header')).toHaveTextContent('Round 2 · 1 question'))
    await user.click(screen.getByTestId('grill-past-toggle-1'))
    const past = screen.getByTestId('grill-past-1')
    expect(past).toHaveTextContent('Which scope?')
    expect(past).toHaveTextContent('Large')
    expect(past).toHaveTextContent('Runner-up')
    expect(within(past).queryAllByRole('radio')).toHaveLength(0)
  })

  it('Shallow asks one round and goes to the summary after Send', async () => {
    m.grillQuestions.mockResolvedValue({ ...ROUND1 })
    m.grillFinish.mockResolvedValue(FINISH)
    const user = userEvent.setup()
    setup()
    await user.click(screen.getByTestId('grill-level-shallow'))
    await user.click(screen.getByTestId('grill-start'))
    expect(await screen.findByTestId('grill-round-header')).toHaveTextContent(/^Round 1 · 3 questions$/)
    await user.keyboard('{Enter}{Enter}{Enter}{Enter}')
    await screen.findByTestId('grill-summary')
    expect(m.grillQuestions).toHaveBeenCalledTimes(1)
    expect(m.grillFinish.mock.calls[0][1]).toMatchObject({ level: 'shallow' })
    expect(m.grillFinish.mock.calls[0][1].answers).toHaveLength(3)
  })

  it('applies only after approval, and discarding applies nothing', async () => {
    m.grillQuestions.mockResolvedValue({ ...ROUND1, questions: [q('q1', 'Which scope?')] })
    m.grillFinish.mockResolvedValue(FINISH)
    const user = userEvent.setup()
    const { onApply, onClose } = setup()
    await user.click(screen.getByTestId('grill-level-shallow'))
    await user.click(screen.getByTestId('grill-start'))
    await screen.findByTestId('grill-round')
    await user.keyboard('{Enter}{Enter}')
    await screen.findByTestId('grill-summary')
    expect(screen.getByTestId('grill-suggestions')).toHaveTextContent('Add a test')
    expect(screen.getByTestId('preview')).toHaveTextContent('New')
    expect(onApply).not.toHaveBeenCalled()
    await user.click(screen.getByTestId('grill-approve'))
    expect(onApply).toHaveBeenCalledWith(FINISH)
    expect(screen.getByTestId('grill-applied')).toBeInTheDocument()
    await user.click(screen.getByTestId('grill-done'))
    expect(onClose).toHaveBeenCalled()
  })

  it('marks Deep research as costly, shows the suggestion and the runner-up, and uses it only when accepted', async () => {
    m.grillQuestions.mockResolvedValue({ ...ROUND1, questions: [q('q1', 'Which scope?')] })
    m.grillFinish.mockResolvedValue(FINISH)
    m.grillResearch.mockResolvedValue({
      suggested_option_id: 'o3', answer: 'Medium fits.', context_notes: 'Because of X.', model: 'claude-fable-5-2',
      runner_up_option_id: 'o1', runner_up_why: 'Fastest.',
    })
    const user = userEvent.setup()
    setup()
    await user.click(screen.getByTestId('grill-level-shallow'))
    await user.click(screen.getByTestId('grill-start'))
    await screen.findByTestId('grill-round')
    expect(screen.getByTestId('grill-costly')).toHaveTextContent('Costly')
    expect(screen.getByTestId('grill-research')).toHaveAccessibleDescription(/Einstein model/)
    await user.keyboard('{Enter}') // Enter on the focused option is not a click on Deep research
    await user.click(screen.getByTestId('grill-tab-0'))
    await user.click(screen.getByTestId('grill-research'))
    expect(await screen.findByTestId('grill-research-suggested')).toHaveTextContent('Medium')
    expect(screen.getByTestId('grill-research-runner-up')).toHaveTextContent('Small · Fastest.')
    expect(m.grillResearch.mock.calls[0][1]).toMatchObject({ text: 'my idea' })
    expect(screen.getByTestId('grill-option-o3')).toHaveAttribute('aria-checked', 'false') // never applied in advance
    await user.click(screen.getByTestId('grill-use-research'))
    expect(screen.getByTestId('grill-option-o3')).toHaveAttribute('aria-checked', 'true')
    await user.click(screen.getByTestId('grill-tab-review'))
    await user.click(screen.getByTestId('grill-send'))
    await screen.findByTestId('grill-summary')
    expect(m.grillFinish.mock.calls[0][1].answers).toEqual([
      { question: 'Which scope?', answer: 'Medium', source: 'research', notes: 'Because of X.', pick: 'other' },
    ])
    expect(screen.getByTestId('grill-tag')).toHaveTextContent('Other')
  })

  it('shows a research failure inline and keeps the question usable', async () => {
    m.grillQuestions.mockResolvedValue({ ...ROUND1, questions: [q('q1', 'Which scope?')] })
    m.grillResearch.mockRejectedValue(new Error('too expensive'))
    const user = userEvent.setup()
    setup()
    await user.click(screen.getByTestId('grill-start'))
    await user.click(await screen.findByTestId('grill-research'))
    expect(await screen.findByTestId('grill-research-error')).toHaveTextContent('too expensive')
    await user.click(screen.getByTestId('grill-option-o1'))
    expect(screen.getByTestId('grill-option-o1')).toHaveAttribute('aria-checked', 'true')
  })

  it('shows an error with a retry when the questions fail', async () => {
    m.grillQuestions.mockRejectedValueOnce(new Error('boom')).mockResolvedValueOnce(ROUND1)
    const user = userEvent.setup()
    setup()
    await user.click(screen.getByTestId('grill-start'))
    expect(await screen.findByTestId('grill-error')).toHaveTextContent('boom')
    expect(screen.getByTestId('grill-level-in_depth')).toBeInTheDocument() // the picker is back, so the depth can change
    await user.click(screen.getByTestId('grill-retry'))
    await screen.findByTestId('grill-round')
  })

  it('keeps the round when the next round fails, and retries it', async () => {
    m.grillQuestions.mockResolvedValueOnce({ ...ROUND1, questions: [q('q1', 'Which scope?')] }).mockRejectedValueOnce(new Error('nope')).mockResolvedValueOnce(ROUND2)
    const user = userEvent.setup()
    setup()
    await user.keyboard('{Enter}')
    await screen.findByTestId('grill-round')
    await user.keyboard('{Enter}{Enter}')
    expect(await screen.findByTestId('grill-error')).toHaveTextContent('nope')
    expect(screen.getByTestId('grill-round-header')).toHaveTextContent('Round 1')
    // keys keep working inside the card after the failure
    await waitFor(() => expect(screen.getByTestId('grill-round').contains(active())).toBe(true))
    await user.click(screen.getByTestId('grill-retry'))
    await waitFor(() => expect(screen.getByTestId('grill-round-header')).toHaveTextContent('Round 2 · 1 question'))
  })

  it('moves on with the Next button for pointer and touch users', async () => {
    m.grillQuestions.mockResolvedValueOnce({ ...ROUND1, questions: [q('q1', 'Which scope?'), q('q2', 'Which risk?')] })
    const user = userEvent.setup()
    setup()
    await user.keyboard('{Enter}')
    await screen.findByTestId('grill-round')
    await user.click(screen.getByTestId('grill-option-o1'))
    expect(screen.getByTestId('grill-next')).toHaveTextContent('Next')
    await user.click(screen.getByTestId('grill-next'))
    expect(screen.getByTestId('grill-question')).toHaveTextContent('Which risk?')
    expect(screen.getByTestId('grill-next')).toHaveTextContent('Review')
    await user.click(screen.getByTestId('grill-next'))
    expect(screen.getByTestId('grill-tab-review')).toHaveAttribute('aria-selected', 'true')
  })

  it('offers no approve button when nothing was proposed', async () => {
    m.grillQuestions.mockResolvedValue({ ...ROUND1, questions: [q('q1', 'Which scope?')] })
    m.grillFinish.mockResolvedValue({ ...FINISH, proposal_draft: null })
    const user = userEvent.setup()
    setup()
    await user.click(screen.getByTestId('grill-level-shallow'))
    await user.click(screen.getByTestId('grill-start'))
    await screen.findByTestId('grill-round')
    await user.keyboard('{Enter}{Enter}')
    await screen.findByTestId('grill-no-proposal')
    expect(screen.queryByTestId('grill-approve')).not.toBeInTheDocument()
  })

  it('warns when the target changed since the start', async () => {
    m.grillQuestions.mockResolvedValue({ ...ROUND1, questions: [q('q1', 'Which scope?')] })
    m.grillFinish.mockResolvedValue(FINISH)
    const user = userEvent.setup()
    setup({ stale: true })
    await user.click(screen.getByTestId('grill-level-shallow'))
    await user.click(screen.getByTestId('grill-start'))
    await screen.findByTestId('grill-round')
    await user.keyboard('{Enter}{Enter}')
    await waitFor(() => expect(screen.getByTestId('grill-stale')).toBeInTheDocument())
    expect(screen.getByTestId('grill-approve')).toHaveTextContent('Approve anyway')
  })
})

describe('GrillFlow for a feature', () => {
  it('shows the brief preview and approves it', async () => {
    const brief = { title: 'Feat', goals: ['g'], users: [], screens: [], data_shown: [], constraints: [], out_of_scope: [], open_questions: [], has_ui: false }
    m.grillQuestions.mockResolvedValue({ ...ROUND1, questions: [q('q1', 'Which scope?')] })
    m.grillFinish.mockResolvedValue({ summary: 's', suggestions: [], proposal_draft: null, proposal_graph: null, brief })
    const { onApply } = setup({
      getContext: () => ({ kind: 'feature', feature: { title: 'Feat', description: '' } }),
      canApply: (r) => !!r.brief,
      preview: (r) => <p data-testid="preview">{r.brief?.title}</p>,
      applyLabel: 'Use this brief',
    })
    await userEvent.click(screen.getByTestId('grill-level-shallow'))
    await userEvent.click(screen.getByTestId('grill-start'))
    await screen.findByTestId('grill-round')
    await userEvent.keyboard('{Enter}{Enter}')
    expect(await screen.findByTestId('preview')).toHaveTextContent('Feat')
    expect(m.grillQuestions.mock.calls[0][1].context.kind).toBe('feature')
    await userEvent.click(screen.getByTestId('grill-approve'))
    expect(onApply).toHaveBeenCalledWith(expect.objectContaining({ brief }))
  })
})
