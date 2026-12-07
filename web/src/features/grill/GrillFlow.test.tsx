import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { render, screen, waitFor } from '@testing-library/react'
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
const QUESTIONS = {
  questions: [
    { id: 'q1', text: 'Which scope?', why: 'It sets the size.', options: [{ id: 'o1', label: 'Small' }, { id: 'o2', label: 'Large' }] },
    { id: 'q2', text: 'Which risk?', why: '', options: [{ id: 'o1', label: 'Low' }, { id: 'o2', label: 'High' }] },
  ],
}
const FINISH: GrillFinishResponse = {
  summary: 'You chose small.', suggestions: ['Add a test'], proposal_draft: { title: 'New', summary: '', acceptance: [], context: '' }, proposal_graph: null,
}
const FEATURE_CTX: GrillContext = { kind: 'feature', feature: { title: 'Saved searches', body: 'Let people save a search.' } }
const BRIEF_FINISH: GrillFinishResponse = {
  summary: 'Decided.', suggestions: [], proposal_draft: null, proposal_graph: null, brief_markdown: '# Design brief\n',
  brief: {
    summary: 'A saved search list.', goals: ['Find fast'], users: ['Members'], screens: [{ name: 'List', purpose: 'Shows them', states: ['Empty'] }],
    data_shown: [], constraints: [], out_of_scope: [], open_questions: [], has_ui: true, has_ui_reason: 'People look at it.',
  },
}

function setup(over: Partial<React.ComponentProps<typeof GrillFlow>> = {}) {
  const onApply = vi.fn()
  const onClose = vi.fn()
  const qc = new QueryClient({ defaultOptions: { queries: { retry: false }, mutations: { retry: false } } })
  render(
    <QueryClientProvider client={qc}>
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

describe('GrillFlow', () => {
  it('defaults to Normal and sends the chosen level with the typed text and context', async () => {
    m.grillQuestions.mockResolvedValue(QUESTIONS)
    const user = userEvent.setup()
    setup()
    expect(screen.getByTestId('grill-level-normal')).toBeChecked()
    await user.click(screen.getByTestId('grill-level-deep'))
    await user.click(screen.getByTestId('grill-start'))
    await screen.findByTestId('grill-question')
    expect(m.grillQuestions.mock.calls[0]).toEqual(['test', { context: CTX, level: 'deep', text: 'my idea' }])
    expect(screen.getByTestId('grill-progress')).toHaveTextContent('Question 1 of 2')
  })

  it('walks the questions, shows the summary, and applies only after approval', async () => {
    m.grillQuestions.mockResolvedValue(QUESTIONS)
    m.grillFinish.mockResolvedValue(FINISH)
    const user = userEvent.setup()
    const { onApply } = setup()
    await user.click(screen.getByTestId('grill-start'))
    await screen.findByTestId('grill-question')
    expect(screen.getByTestId('grill-next')).toBeDisabled() // nothing preselected
    await user.click(screen.getByTestId('grill-option-o1'))
    await user.click(screen.getByTestId('grill-next'))
    await user.click(screen.getByTestId('grill-option-custom'))
    await user.type(screen.getByTestId('grill-custom'), 'Something odd')
    await user.click(screen.getByTestId('grill-next')) // "Finish"
    await screen.findByTestId('grill-summary')
    expect(m.grillFinish.mock.calls[0][1].answers).toEqual([
      { question: 'Which scope?', answer: 'Small', source: 'option' },
      { question: 'Which risk?', answer: 'Something odd', source: 'custom' },
    ])
    expect(screen.getByTestId('grill-suggestions')).toHaveTextContent('Add a test')
    expect(screen.getByTestId('preview')).toHaveTextContent('New')
    expect(onApply).not.toHaveBeenCalled() // seeing the summary applies nothing
    await user.click(screen.getByTestId('grill-approve'))
    expect(onApply).toHaveBeenCalledTimes(1)
    expect(onApply).toHaveBeenCalledWith(FINISH)
    expect(screen.getByTestId('grill-applied')).toBeInTheDocument()
  })

  it('discarding applies nothing', async () => {
    m.grillQuestions.mockResolvedValue({ questions: QUESTIONS.questions.slice(0, 1) })
    m.grillFinish.mockResolvedValue(FINISH)
    const user = userEvent.setup()
    const { onApply, onClose } = setup()
    await user.click(screen.getByTestId('grill-start'))
    await user.click(await screen.findByTestId('grill-option-o2'))
    await user.click(screen.getByTestId('grill-next'))
    await user.click(await screen.findByTestId('grill-discard'))
    expect(onApply).not.toHaveBeenCalled()
    expect(onClose).toHaveBeenCalled()
  })

  it('marks Deep research as costly and uses the suggestion only when accepted', async () => {
    m.grillQuestions.mockResolvedValue(QUESTIONS)
    m.grillFinish.mockResolvedValue(FINISH)
    m.grillResearch.mockResolvedValue({ suggested_option_id: 'o2', answer: 'Large fits.', context_notes: 'Because of X.', model: 'claude-fable-5-2' })
    const user = userEvent.setup()
    setup()
    await user.click(screen.getByTestId('grill-start'))
    await screen.findByTestId('grill-question')
    expect(screen.getByTestId('grill-costly')).toHaveTextContent('Costly')
    expect(screen.getByTestId('grill-research')).toHaveAccessibleDescription(/Einstein model/)
    await user.click(screen.getByTestId('grill-research'))
    expect(await screen.findByTestId('grill-research-result')).toHaveTextContent('Large fits.')
    expect(m.grillResearch.mock.calls[0][1]).toMatchObject({ question: QUESTIONS.questions[0], text: 'my idea' })
    expect(screen.getByTestId('grill-option-o2')).not.toBeChecked() // a suggestion is never preselected
    await user.click(screen.getByTestId('grill-use-research'))
    expect(screen.getByTestId('grill-option-o2')).toBeChecked()
    await user.click(screen.getByTestId('grill-next'))
    await user.click(screen.getByTestId('grill-skip'))
    await screen.findByTestId('grill-summary')
    expect(m.grillFinish.mock.calls[0][1].answers).toEqual([
      { question: 'Which scope?', answer: 'Large', source: 'research', notes: 'Because of X.' },
    ])
    expect(screen.getByTestId('grill-answers')).toHaveTextContent('Skipped')
  })

  it('shows a research failure inline and keeps the question usable', async () => {
    m.grillQuestions.mockResolvedValue(QUESTIONS)
    m.grillResearch.mockRejectedValue(new Error('too expensive'))
    const user = userEvent.setup()
    setup()
    await user.click(screen.getByTestId('grill-start'))
    await user.click(await screen.findByTestId('grill-research'))
    expect(await screen.findByTestId('grill-research-error')).toHaveTextContent('too expensive')
    await user.click(screen.getByTestId('grill-option-o1'))
    expect(screen.getByTestId('grill-next')).toBeEnabled()
  })

  it('shows an error with a retry when the questions fail', async () => {
    m.grillQuestions.mockRejectedValueOnce(new Error('boom')).mockResolvedValueOnce(QUESTIONS)
    const user = userEvent.setup()
    setup()
    await user.click(screen.getByTestId('grill-start'))
    expect(await screen.findByTestId('grill-error')).toHaveTextContent('boom')
    expect(screen.getByTestId('grill-level-quick')).toBeInTheDocument() // the picker is back, so the level can change
    await user.click(screen.getByTestId('grill-retry'))
    await screen.findByTestId('grill-question')
  })

  it('offers no approve button when nothing was proposed', async () => {
    m.grillQuestions.mockResolvedValue({ questions: QUESTIONS.questions.slice(0, 1) })
    m.grillFinish.mockResolvedValue({ ...FINISH, proposal_draft: null })
    const user = userEvent.setup()
    setup()
    await user.click(screen.getByTestId('grill-start'))
    await user.click(await screen.findByTestId('grill-option-o1'))
    await user.click(screen.getByTestId('grill-next'))
    await screen.findByTestId('grill-no-proposal')
    expect(screen.queryByTestId('grill-approve')).not.toBeInTheDocument()
  })

  it('warns when the target changed since the start', async () => {
    m.grillQuestions.mockResolvedValue({ questions: QUESTIONS.questions.slice(0, 1) })
    m.grillFinish.mockResolvedValue(FINISH)
    const user = userEvent.setup()
    setup({ stale: true })
    await user.click(screen.getByTestId('grill-start'))
    await user.click(await screen.findByTestId('grill-option-o1'))
    await user.click(screen.getByTestId('grill-next'))
    await waitFor(() => expect(screen.getByTestId('grill-stale')).toBeInTheDocument())
    expect(screen.getByTestId('grill-approve')).toHaveTextContent('Approve anyway')
  })

  it('a feature grill sends the feature context at the chosen level and applies the brief', async () => {
    m.grillQuestions.mockResolvedValue(QUESTIONS)
    m.grillFinish.mockResolvedValue(BRIEF_FINISH)
    const user = userEvent.setup()
    const { onApply } = setup({
      getContext: () => FEATURE_CTX, canApply: (r) => r.brief != null,
      preview: (r) => <p data-testid="preview">{r.brief?.summary}</p>, applyLabel: 'Use this brief',
    })
    await user.click(screen.getByTestId('grill-level-quick'))
    await user.click(screen.getByTestId('grill-start'))
    await user.click(await screen.findByTestId('grill-option-o1'))
    await user.click(screen.getByTestId('grill-next'))
    await user.click(await screen.findByTestId('grill-option-o2'))
    await user.click(screen.getByTestId('grill-next'))
    expect(await screen.findByTestId('preview')).toHaveTextContent('A saved search list.')
    expect(m.grillQuestions.mock.calls[0][1]).toMatchObject({ context: FEATURE_CTX, level: 'quick' })
    expect(m.grillFinish.mock.calls[0][1].context).toEqual(FEATURE_CTX)
    expect(onApply).not.toHaveBeenCalled()
    expect(screen.getByTestId('grill-approve')).toHaveTextContent('Use this brief')
    await user.click(screen.getByTestId('grill-approve'))
    expect(onApply).toHaveBeenCalledWith(BRIEF_FINISH)
  })
})
