import { screen, waitFor, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { beforeEach, describe, expect, it, vi } from 'vitest'
import { renderApp, stubMatchMedia } from '@/features/repos/testUtils'
import { api } from '@/lib/api/client'
import { HttpError } from '@/lib/api/client'
import type { IdeaTriagePreview } from '@/lib/api/types'
import { ActionRow } from '../detail/ActionRow'
import { makeIdea } from '../fixtures'
import { TriageDialog } from './TriageDialog'
import { blocker, previewBody } from './lib'

vi.mock('@/lib/api/client', async (orig) => {
  const mod = await orig<typeof import('@/lib/api/client')>()
  return { ...mod, api: { listRepos: vi.fn(), previewIdeaTriage: vi.fn(), triageIdea: vi.fn(), ideaFileUrl: () => '/x.png' } }
})
const m = api as unknown as Record<string, ReturnType<typeof vi.fn>>

const PREVIEW: IdeaTriagePreview = {
  one: { title: 'Saved carts', body: '## Problem\nCarts vanish.', tags: ['feature'], blocked_by: [] },
  several: [], split_error: '', cost_usd: 0,
  images: [{ file_id: 1, name: 'cart.png' }],
  questions: [
    { text: 'Which wins?', choice: 'ask', answer: '', constraint: '', ticket: 0 },
    { text: 'How long?', choice: 'ask', answer: '', constraint: '', ticket: 0 },
  ],
}
const idea = makeIdea(7, { maturity: 'ready', title: 'Saved carts', brief: '## Problem\nx' })

const open = () => renderApp(<TriageDialog idea={idea} open onOpenChange={() => {}} slug="me/widgets" />, { path: '/r/widgets/ideas/7', route: '/r/:repo/ideas/:id' })

beforeEach(() => {
  vi.clearAllMocks()
  stubMatchMedia(false)
  m.previewIdeaTriage.mockResolvedValue(PREVIEW)
})

describe('TriageDialog', () => {
  it('sends nothing before Create, and every question starts as Ask me', async () => {
    open()
    expect(await screen.findByLabelText('Title')).toHaveValue('Saved carts')
    expect(m.previewIdeaTriage).toHaveBeenCalledWith('widgets', 7, false)
    expect(m.triageIdea).not.toHaveBeenCalled()
    expect(screen.queryAllByTestId('triage-question')).toHaveLength(0) // the open questions start closed (D20)
    expect(screen.getByTestId('triage-status')).toHaveTextContent('2 open · 2 ask me')
    await userEvent.click(screen.getByRole('button', { name: 'Review' }))
    for (const card of screen.getAllByTestId('triage-question')) expect(card).toHaveAttribute('data-choice', 'ask')
    expect(screen.getByTestId('triage-status')).toHaveTextContent('2 open · 2 ask me')
  })

  it('sends each choice: answer, coder decides with a constraint, drop', async () => {
    m.triageIdea.mockResolvedValue({ tickets: [{ number: 12, title: 'Saved carts', url: '', tags: [] }], umbrella: null, warnings: [] })
    open()
    await userEvent.click(await screen.findByRole('button', { name: 'Review' }))
    const [first, second] = await screen.findAllByTestId('triage-question')
    await userEvent.click(within(first).getByRole('radio', { name: 'Answer' }))
    await userEvent.type(within(first).getByLabelText(/Answer to/), 'The newer cart')
    await userEvent.click(within(second).getByRole('radio', { name: 'Coder decides' }))
    await userEvent.type(within(second).getByLabelText(/Constraint for/), 'max 30 days')
    await userEvent.click(screen.getByTestId('triage-create'))
    await waitFor(() => expect(m.triageIdea).toHaveBeenCalledTimes(1))
    const body = m.triageIdea.mock.calls[0][2]
    expect(body.mode).toBe('one')
    expect(body.questions.map((q: { choice: string; answer: string; constraint: string }) => [q.choice, q.answer, q.constraint])).toEqual([['answer', 'The newer cart', ''], ['coder', '', 'max 30 days']])
    expect(await screen.findByTestId('triage-created')).toHaveTextContent('The idea is now In work → #12')
  })

  it('Open Triage leads to the Triage list of the idea repo, with the repo name encoded (#1379)', async () => {
    m.triageIdea.mockResolvedValue({ tickets: [{ number: 12, title: 'Saved carts', url: '', tags: [] }], umbrella: null, warnings: [] })
    const { router } = renderApp(<TriageDialog idea={idea} open onOpenChange={() => {}} slug="me/widgets" />, { path: '/r/a%20%26b/ideas/7', route: '/r/:repo/ideas/:id' })
    await userEvent.click(await screen.findByTestId('triage-create'))
    await userEvent.click(await screen.findByRole('button', { name: 'Open Triage' }))
    await waitFor(() => expect(router.state.location.pathname).toBe('/triage'))
    expect(router.state.location.search).toBe('?repo=a%20%26b')
  })

  it('Create waits for the answer of an Answer question', async () => {
    open()
    await userEvent.click(await screen.findByRole('button', { name: 'Review' }))
    const [first] = await screen.findAllByTestId('triage-question')
    await userEvent.click(within(first).getByRole('radio', { name: 'Answer' }))
    expect(screen.getByTestId('triage-create')).toBeDisabled()
    expect(screen.getByTestId('triage-status')).toHaveTextContent('Write an answer')
  })

  it('keeps the form after a GitHub failure and offers Try again', async () => {
    m.triageIdea.mockRejectedValueOnce(new HttpError(502, 'GitHub failed: rate limited. Nothing was created; the brief is unchanged. next: try again'))
    open()
    const title = await screen.findByLabelText('Title')
    await userEvent.clear(title)
    await userEvent.type(title, 'My title')
    await userEvent.click(screen.getByTestId('triage-create'))
    expect(await screen.findByTestId('triage-error')).toHaveTextContent('GitHub failed')
    expect(screen.getByTestId('triage-error')).toHaveTextContent('rate limited')
    expect(screen.getByTestId('triage-error')).not.toHaveTextContent('next: try again')
    expect(screen.getByLabelText('Title')).toHaveValue('My title')
    const retry = screen.getByRole('button', { name: 'Try again' })
    m.triageIdea.mockResolvedValueOnce({ tickets: [{ number: 3, title: 'My title', url: '', tags: [] }], umbrella: null, warnings: [] })
    await userEvent.click(retry)
    expect(await screen.findByTestId('triage-created')).toBeInTheDocument()
    expect(m.triageIdea).toHaveBeenCalledTimes(2)
  })

  it('keeps the Created screen when the preview would now answer 409', async () => {
    m.triageIdea.mockResolvedValue({ tickets: [{ number: 5, title: 'Saved carts', url: '', tags: [] }], umbrella: null, warnings: [] })
    open()
    await screen.findByLabelText('Title')
    m.previewIdeaTriage.mockRejectedValue(new HttpError(409, 'idea #7 is in work. next: reopen it first'))
    await userEvent.click(screen.getByTestId('triage-create'))
    expect(await screen.findByTestId('triage-created')).toBeInTheDocument()
    expect(m.previewIdeaTriage).toHaveBeenCalledTimes(1)
    expect(screen.queryByTestId('triage-load-error')).toBeNull()
  })

  it('asks for the AI split only when Several tickets is picked', async () => {
    m.previewIdeaTriage.mockImplementation((_r: string, _i: number, split: boolean) => Promise.resolve(split
      ? { ...PREVIEW, several: [{ title: 'A', body: '- a', tags: [], blocked_by: [] }, { title: 'B', body: '- b', tags: [], blocked_by: [0] }] }
      : PREVIEW))
    open()
    await screen.findByLabelText('Title')
    expect(m.previewIdeaTriage).not.toHaveBeenCalledWith('widgets', 7, true)
    await userEvent.click(screen.getByRole('radio', { name: 'Several tickets' }))
    expect(await screen.findAllByTestId('triage-ticket')).toHaveLength(2)
    expect(screen.getByTestId('triage-create')).toHaveTextContent('Create 2 issues')
  })
})

describe('triage lib', () => {
  it('never writes an answer for an Ask me question', () => {
    const text = previewBody(PREVIEW.one, PREVIEW.questions, [], 'Idea #7')
    expect(text).toContain('## Open questions\n- Which wins?\n- How long?')
    expect(text).not.toContain('## Answers')
  })
  it('blocks an empty answer and a blank title', () => {
    expect(blocker([{ ...PREVIEW.one, title: ' ' }], [])).toMatch(/title/)
    expect(blocker([PREVIEW.one], [{ ...PREVIEW.questions[0], choice: 'answer' }])).toMatch(/Write an answer/)
    expect(blocker([PREVIEW.one], PREVIEW.questions)).toBeNull()
  })
})

describe('ActionRow', () => {
  it('has no Move to Triage for an In work idea, and keeps Close and Delete', () => {
    renderApp(<ActionRow idea={makeIdea(7, { maturity: 'in_work' })} onTriage={() => {}} onClose={() => {}} onReopen={() => {}} onDelete={() => {}} />, { path: '/r/widgets/ideas/7', route: '/r/:repo/ideas/:id' })
    expect(screen.queryByRole('button', { name: /Move to Triage/ })).toBeNull()
    expect(screen.getByRole('button', { name: /Close idea/ })).toBeInTheDocument()
    expect(screen.getByRole('button', { name: /Delete/ })).toBeInTheDocument()
  })
})
