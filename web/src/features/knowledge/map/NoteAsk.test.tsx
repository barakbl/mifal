import { screen, waitFor, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { beforeEach, describe, expect, it, vi } from 'vitest'
import { makeList, makeRepo, renderApp, stubMatchMedia } from '@/features/repos/testUtils'
import { api, HttpError } from '@/lib/api/client'
import { askChat, askMsg, brainMap, mapNote, noteDetail } from '../testData'
import { BrainMapView } from './BrainMap'
import { lineDiff } from './askText'

vi.mock('sonner', () => ({ toast: { success: vi.fn(), error: vi.fn(), info: vi.fn() } }))
vi.mock('@/lib/api/client', async (orig) => {
  const mod = await orig<typeof import('@/lib/api/client')>()
  return { ...mod, api: { listRepos: vi.fn(), getBrainMap: vi.fn(), putBrainMapPositions: vi.fn(), getBrainNote: vi.fn(), recheckBrainNote: vi.fn(), getBrainAsk: vi.fn(), askBrainNote: vi.fn(), proposeBrainFix: vi.fn() } }
})
const m = api as unknown as Record<string, ReturnType<typeof vi.fn>>
const ID = 'repos/acme/widgets/gotchas/uv'

async function openAsk() {
  renderApp(<BrainMapView view="map" onView={() => {}} />, { path: `/r/widgets/knowledge?view=map&note=${encodeURIComponent(ID)}`, route: '/r/:repo/knowledge' })
  await userEvent.click(await screen.findByRole('button', { name: /ask about this note/i }))
  return screen.findByTestId('note-ask')
}

beforeEach(() => {
  vi.resetAllMocks()
  stubMatchMedia()
  window.ResizeObserver = class { observe() {} unobserve() {} disconnect() {} } as unknown as typeof ResizeObserver
  Element.prototype.scrollIntoView = vi.fn()
  m.listRepos.mockResolvedValue(makeList([makeRepo()]))
  m.getBrainMap.mockResolvedValue(brainMap([mapNote({ id: ID })]))
  m.getBrainNote.mockResolvedValue(noteDetail())
  m.getBrainAsk.mockResolvedValue(askChat())
})

describe('Ask about this note', () => {
  it('shows the empty state with suggestions and sends one', async () => {
    m.askBrainNote.mockResolvedValue(askChat([askMsg({ role: 'user', content: 'Is this still true on main?', cost_usd: null }), askMsg()]))
    const ask = await openAsk()
    expect(within(ask).getByTestId('ask-empty')).toHaveTextContent('It reads only')
    expect(within(ask).getByTestId('ask-foot')).toHaveTextContent('Each answer shows its cost')
    await userEvent.click(within(ask).getByRole('button', { name: 'Is this still true on main?' }))
    expect(m.askBrainNote).toHaveBeenCalledWith('widgets', ID, 'Is this still true on main?')
    expect(await within(ask).findByTestId('ask-cost')).toHaveTextContent('Answer cost $0.04')
    expect(within(ask).getByTestId('ask-foot')).toHaveTextContent('This chat so far: $0.04')
  })

  it('shows the asking state, then the answer; Enter sends and Shift+Enter does not', async () => {
    let done: (c: unknown) => void = () => undefined
    m.askBrainNote.mockReturnValue(new Promise((r) => { done = r }))
    const ask = await openAsk()
    const box = await within(ask).findByLabelText('Your question')
    await userEvent.type(box, 'one{Shift>}{Enter}{/Shift}two')
    expect(m.askBrainNote).not.toHaveBeenCalled()
    await userEvent.type(box, '{Enter}')
    expect(m.askBrainNote).toHaveBeenCalledWith('widgets', ID, 'one\ntwo')
    expect(await within(ask).findByTestId('ask-typing')).toBeInTheDocument()
    expect(within(ask).getByLabelText('Your question')).toBeDisabled()
    done(askChat([askMsg({ role: 'user', content: 'one\ntwo', cost_usd: null }), askMsg()]))
    expect(await within(ask).findByTestId('ask-answer')).toHaveTextContent('still matches')
    expect(within(ask).queryByTestId('ask-typing')).toBeNull()
  })

  it('keeps the chat of the note', async () => {
    m.getBrainAsk.mockResolvedValue(askChat([askMsg({ role: 'user', content: 'Q1', cost_usd: null }), askMsg({ cost_usd: 0.07 })]))
    const ask = await openAsk()
    expect(await within(ask).findByTestId('ask-user')).toHaveTextContent('Q1')
    expect(m.getBrainAsk).toHaveBeenCalledWith('widgets', ID)
    expect(within(ask).getByTestId('ask-cost')).toHaveTextContent('$0.07')
  })

  it('shows an error with Retry that asks the same question again', async () => {
    m.askBrainNote.mockRejectedValueOnce(new HttpError(502, 'The assistant could not answer: boom'))
    m.askBrainNote.mockResolvedValueOnce(askChat([askMsg({ role: 'user', content: 'Why?', cost_usd: null }), askMsg()]))
    const ask = await openAsk()
    await userEvent.type(await within(ask).findByLabelText('Your question'), 'Why?{Enter}')
    const err = await within(ask).findByRole('alert')
    expect(err).toHaveTextContent('boom')
    await userEvent.click(within(err).getByRole('button', { name: /retry/i }))
    expect(m.askBrainNote).toHaveBeenCalledTimes(2)
    expect(m.askBrainNote).toHaveBeenLastCalledWith('widgets', ID, 'Why?')
    expect(await within(ask).findByTestId('ask-answer')).toBeInTheDocument()
    expect(within(ask).queryByRole('alert')).toBeNull()
  })

  it('offers Propose fix once, then says it was sent to the pending diff', async () => {
    const proposal = { body_md: '# Run tests with uv\n\nUse `uv run pytest --locked`.', why: 'The flag is needed.' }
    m.getBrainAsk.mockResolvedValue(askChat([askMsg({ role: 'user', content: 'Fix?', cost_usd: null }), askMsg({ proposal })]))
    m.proposeBrainFix.mockResolvedValue(askChat([askMsg({ role: 'user', content: 'Fix?', cost_usd: null }), askMsg({ proposal, proposed: true })]))
    const ask = await openAsk()
    const card = await within(ask).findByTestId('ask-proposal')
    expect(card).toHaveTextContent('The flag is needed.')
    await userEvent.click(within(card).getByRole('button', { name: /propose fix/i }))
    await waitFor(() => expect(m.proposeBrainFix).toHaveBeenCalledTimes(1))
    expect(m.proposeBrainFix).toHaveBeenCalledWith('widgets', ID, 1)
    expect(await within(card).findByTestId('ask-proposed')).toHaveTextContent('Sent to the pending diff')
    expect(within(card).queryByRole('button', { name: /propose fix/i })).toBeNull()
    expect(within(card).getByRole('link', { name: /notes tab/i })).toHaveAttribute('href', '/r/widgets/knowledge')
  })

  it('the close button returns to the note', async () => {
    const ask = await openAsk()
    await userEvent.click(within(ask).getByRole('button', { name: /close ask/i }))
    expect(await screen.findByTestId('note-overview')).toBeInTheDocument()
  })
  it('keeps an unsent question after Back and Ask again on the same note', async () => {
    const ask = await openAsk()
    await userEvent.type(await within(ask).findByLabelText('Your question'), 'half a thought')
    await userEvent.click(within(ask).getByRole('button', { name: 'Close Ask' }))
    expect(screen.queryByRole('button', { name: 'Close Ask' })).toBeNull()
    await userEvent.click(await screen.findByRole('button', { name: /ask about this note/i }))
    expect(await screen.findByLabelText('Your question')).toHaveValue('half a thought')
  })

  it('keeps a failed question and its Retry after Back and Ask again', async () => {
    m.askBrainNote.mockRejectedValueOnce(new HttpError(502, 'The assistant could not answer: boom'))
    m.askBrainNote.mockResolvedValueOnce(askChat([askMsg({ role: 'user', content: 'Why?', cost_usd: null }), askMsg()]))
    const ask = await openAsk()
    await userEvent.type(await within(ask).findByLabelText('Your question'), 'Why?{Enter}')
    await within(ask).findByRole('alert')
    await userEvent.click(within(ask).getByRole('button', { name: 'Close Ask' }))
    await userEvent.click(await screen.findByRole('button', { name: /ask about this note/i }))
    const err = await screen.findByRole('alert')
    expect(err).toHaveTextContent('boom')
    await userEvent.click(within(err).getByRole('button', { name: /retry/i }))
    expect(m.askBrainNote).toHaveBeenLastCalledWith('widgets', ID, 'Why?')
  })
})

describe('lineDiff', () => {
  it('marks added and removed lines', () => {
    expect(lineDiff('a\nb\nc', 'a\nB\nc')).toBe(' a\n+B\n-b\n c')
  })
})
