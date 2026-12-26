import { describe, expect, it, vi, beforeEach } from 'vitest'
import { screen, waitFor } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { PicksScreen } from './PicksScreen'
import { renderWithProviders } from '@/features/runs/testUtils'
import type { PickQuestion, PickRound } from '@/lib/api/types'

const m = vi.hoisted(() => ({ getPicks: vi.fn(), postPicks: vi.fn() }))
vi.mock('@/lib/api/client', async (orig) => ({ ...(await orig<typeof import('@/lib/api/client')>()), api: { ...(await orig<typeof import('@/lib/api/client')>()).api, getPicks: m.getPicks, postPicks: m.postPicks } }))

const opts = ['a', 'b', 'c'].map((id) => ({ id, label: `Label ${id}`, you_get: `get ${id}`, catch: `catch ${id}` }))
const q = (over: Partial<PickQuestion> = {}): PickQuestion => ({
  id: 'q1', question: 'Which one?', order: ['b', 'a', 'c'], options: opts, first: { question: 'q1', option: 'b' }, final: null,
  mifal: { option: 'a', why: 'It can be undone.', catch: 'catch b' }, assistant: null, not_sure: false, reason: null, not_counted: null,
  owner_you_get: 'get b', differs: true, ...over,
})
const round = (...qs: PickQuestion[]): PickRound => ({ round: 1, state: 'compare', assistant_state: 'open', measured: true, questions: qs })

beforeEach(() => { m.getPicks.mockReset(); m.postPicks.mockReset().mockResolvedValue({}) })

describe('PicksScreen', () => {
  it('shows both picks, mifal\'s one try word for word, and equal Keep mine / Switch buttons', async () => {
    m.getPicks.mockResolvedValue(round(q()))
    renderWithProviders(<PicksScreen number={5} ticket="5" seq={1} />)
    expect(await screen.findByTestId('picks-mifal-q1')).toHaveTextContent('Why: It can be undone.')
    expect(screen.getByTestId('picks-mifal-q1')).toHaveTextContent('The catch of your pick: catch b')
    expect(screen.getByTestId('picks-yours-q1')).toHaveTextContent('You get: get b')
    const keep = screen.getByTestId('keep-q1')
    const sw = screen.getByTestId('switch-mifal-q1')
    expect(keep.className).toBe(sw.className)
    expect(sw).toHaveTextContent('Switch')
    expect(screen.queryByText(/are you sure/i)).toBeNull()
  })

  it('keep sends the owner\'s own pick, switch sends mifal\'s', async () => {
    m.getPicks.mockResolvedValue(round(q()))
    renderWithProviders(<PicksScreen number={5} ticket="5" seq={1} />)
    await userEvent.click(await screen.findByTestId('keep-q1'))
    await waitFor(() => expect(m.postPicks).toHaveBeenCalledTimes(1))
    expect(m.postPicks.mock.calls[0].slice(2)).toEqual(['final', { round: 1, picks: [{ question: 'q1', option: 'b', text: null }] }])
    m.postPicks.mockClear()
    await userEvent.click(screen.getByTestId('switch-mifal-q1'))
    await waitFor(() => expect(m.postPicks).toHaveBeenCalledTimes(1))
    expect(m.postPicks.mock.calls[0][3]).toEqual({ round: 1, picks: [{ question: 'q1', option: 'a' }] })
  })

  it('three equal buttons when the assistant differs from both; the same-model note when it agrees with mifal', async () => {
    const asst = { option: 'c', why: 'Simplest.', catch: 'catch b', locked_at: '2026-12-26T17:20:00Z', late: false }
    m.getPicks.mockResolvedValue(round(q({ assistant: asst })))
    const { unmount } = renderWithProviders(<PicksScreen number={5} ticket="5" seq={1} />)
    expect(await screen.findByTestId('switch-assistant-q1')).toHaveTextContent('Switch to your assistant')
    expect(screen.getByTestId('switch-mifal-q1')).toHaveTextContent('Switch to mifal')
    expect(screen.getByTestId('picks-assistant-q1')).toHaveTextContent('before your answer')
    unmount()
    m.getPicks.mockResolvedValue(round(q({ assistant: { ...asst, option: 'a' } })))
    renderWithProviders(<PicksScreen number={5} ticket="5" seq={1} />)
    expect(await screen.findByTestId('picks-same-model-q1')).toHaveTextContent('may be the same kind of model')
  })

  it('a late assistant pick is shown as late and gets no button; "This wasn\'t in the question" marks the round', async () => {
    m.getPicks.mockResolvedValue(round(q({ assistant: { option: 'c', why: 'x', catch: '', locked_at: null, late: true } })))
    renderWithProviders(<PicksScreen number={5} ticket="5" seq={1} />)
    expect(await screen.findByTestId('picks-assistant-q1')).toHaveTextContent('late, not counted')
    expect(screen.queryByTestId('switch-assistant-q1')).toBeNull()
    await userEvent.click(screen.getByTestId('not-in-question-q1'))
    await waitFor(() => expect(m.postPicks).toHaveBeenCalledWith('test', 5, 'not-in-question', { round: 1, question: 'q1' }))
  })

  it('with several questions Keep mine is the default and one Send answers sends them all', async () => {
    m.getPicks.mockResolvedValue(round(q(), q({ id: 'q2', first: { question: 'q2', option: 'c' } })))
    renderWithProviders(<PicksScreen number={5} ticket="5" seq={1} />)
    await userEvent.click(await screen.findByTestId('switch-mifal-q2'))
    expect(m.postPicks).not.toHaveBeenCalled()
    await userEvent.click(screen.getByTestId('picks-send'))
    await waitFor(() => expect(m.postPicks).toHaveBeenCalledTimes(1))
    expect(m.postPicks.mock.calls[0][3].picks.map((p: { option: string }) => p.option)).toEqual(['b', 'a'])
  })

  it('with several questions the chosen button shows it, Keep mine by default, and Send answers sends them all', async () => {
    m.getPicks.mockResolvedValue(round(q(), q({ id: 'q2', question: 'Which other?' })))
    renderWithProviders(<PicksScreen number={5} ticket="5" seq={1} />)
    expect(await screen.findByTestId('keep-q2')).toHaveAttribute('aria-pressed', 'true')
    expect(screen.getByTestId('switch-mifal-q2')).toHaveAttribute('aria-pressed', 'false')
    await userEvent.click(screen.getByTestId('switch-mifal-q2'))
    expect(screen.getByTestId('switch-mifal-q2')).toHaveAttribute('aria-pressed', 'true')
    expect(screen.getByTestId('switch-mifal-q2').className).toContain('ring-2')
    expect(screen.getByTestId('keep-q2')).toHaveAttribute('aria-pressed', 'false')
    expect(m.postPicks).not.toHaveBeenCalled()
  })
})
