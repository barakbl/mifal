import { screen, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { beforeEach, describe, expect, it, vi } from 'vitest'
import { oldQuestion, shapedQuestion } from '@/features/review/questionFixtures'
import { makeList, makeRepo, renderApp, stubMatchMedia } from '@/features/repos/testUtils'
import { api } from '@/lib/api/client'
import { makeAttention, makeItem } from './fixtures'
import InboxPage from './InboxPage'

vi.mock('@/components/site-header', () => ({ SiteHeader: () => null }))
vi.mock('@/lib/api/client', async (orig) => {
  const mod = await orig<typeof import('@/lib/api/client')>()
  return { ...mod, api: { getAttention: vi.fn(), answerStepTime: vi.fn(), setReviewed: vi.fn(), runMerge: vi.fn(), retryIssue: vi.fn(), listRepos: vi.fn() } }
})
const m = api as unknown as Record<string, ReturnType<typeof vi.fn>>

beforeEach(() => {
  vi.resetAllMocks()
  stubMatchMedia()
  m.listRepos.mockResolvedValue(makeList([makeRepo()]))
})

const question = (over = {}) => makeItem({ id: 'q', kind: 'question', action: 'answer', title: 'Test a lower turn limit', link: '/r/widgets/runs/12/1', ...over })

describe('questions in the Inbox (#1474)', () => {
  it('shows a full question read-only, in order, with the answer link', async () => {
    m.getAttention.mockResolvedValue(makeAttention([question({ questions: [shapedQuestion()] })]))
    renderApp(<InboxPage />, { path: '/inbox', route: '/inbox' })
    const card = await screen.findByTestId('inbox-question-0')
    const text = card.textContent!
    expect(text.indexOf('Where we are:')).toBeLessThan(text.indexOf('What:'))
    expect(text.indexOf('Why it matters:')).toBeLessThan(text.indexOf('What should count when a side runs out of turns?'))
    expect(text.indexOf('You get: an honest test')).toBeLessThan(text.indexOf('The catch: one unlucky run'))
    expect(text.indexOf('Easy to change later')).toBeLessThan(text.indexOf('mifal would pick'))
    expect(within(card).queryAllByRole('button')).toHaveLength(0) // read-only: answering stays on the run page
    expect(screen.getByTestId('inbox-action')).toHaveAttribute('href', '/r/widgets/runs/12/1#answer')
  })

  it('shows the first question and puts the others behind "Show N more questions"', async () => {
    const second = shapedQuestion({ id: 'd3', question: 'Should the report say so?' })
    m.getAttention.mockResolvedValue(makeAttention([question({ questions: [shapedQuestion(), second, second] })]))
    renderApp(<InboxPage />, { path: '/inbox', route: '/inbox' })
    const more = await screen.findByTestId('inbox-questions-more')
    expect(more).toHaveTextContent('Show 2 more questions')
    expect(screen.queryByTestId('inbox-question-1')).toBeNull()
    await userEvent.click(more)
    expect(screen.getByTestId('inbox-question-1')).toHaveTextContent('Should the report say so?')
    expect(screen.queryByTestId('inbox-questions-more')).toBeNull()
  })

  it('a manager item shows the question above its options', async () => {
    const item = makeItem({
      id: 'm', kind: 'manager', action: 'manager_apply', title: 'Test a lower turn limit', link: '/r/widgets/runs/12/1', problem_key: 'k',
      questions: [shapedQuestion()],
      options: [{ index: 0, label: 'Answer for me', why: 'It is the pick.', action: 'answer', recommended: true, draft: 'Count it as a result' }],
    })
    m.getAttention.mockResolvedValue(makeAttention([item]))
    renderApp(<InboxPage />, { path: '/inbox', route: '/inbox' })
    const card = await screen.findByTestId('inbox-question-0')
    const options = screen.getByTestId('manager-options')
    expect(card.compareDocumentPosition(options) & Node.DOCUMENT_POSITION_FOLLOWING).toBeTruthy()
  })

  it('an item with only an old question looks as before', async () => {
    m.getAttention.mockResolvedValue(makeAttention([question({ questions: [oldQuestion()] }), question({ id: 'q2', questions: [] })]))
    renderApp(<InboxPage />, { path: '/inbox', route: '/inbox' })
    await screen.findAllByTestId('inbox-row')
    expect(screen.queryByTestId('inbox-questions')).toBeNull()
    expect(screen.getAllByTestId('inbox-summary')).toHaveLength(2)
  })
})
