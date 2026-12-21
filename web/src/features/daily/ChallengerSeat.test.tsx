import { screen, within } from '@testing-library/react'
import { beforeEach, describe, expect, it, vi } from 'vitest'
import { FEW, NEW_CARD, OWNER_CARD, TESTING_CARD, YOUR_CALL_CARD } from '@/features/challenger/fixtures'
import { renderWithProviders } from '@/features/runs/testUtils'
import { api } from '@/lib/api/client'
import type { DailyEntry, DailyRecap, DailyState } from '@/lib/api/types'
import { ChallengerSeat, SEAT_MAX, seatIds } from './ChallengerSeat'
import { challengerLine } from './RecapSection'
import { Transcript } from './Transcript'
import { entry, recap } from './testData'

vi.mock('@/lib/api/client', async (orig) => {
  const mod = await orig<typeof import('@/lib/api/client')>()
  return { ...mod, api: { getChallenges: vi.fn() } }
})
const getChallenges = api.getChallenges as unknown as ReturnType<typeof vi.fn>

beforeEach(() => {
  vi.resetAllMocks()
  getChallenges.mockResolvedValue([...FEW, NEW_CARD, TESTING_CARD, OWNER_CARD])
})

describe('seatIds', () => {
  it('is null for an entry that is not the Challenger seat, and keeps at most three ids', () => {
    expect(seatIds({})).toBeNull()
    expect(seatIds({ challenges: 'x' })).toBeNull()
    expect(seatIds({ challenges: [1, 2, 3, 4, 5] })).toEqual([1, 2, 3])
    expect(SEAT_MAX).toBe(3)
    expect(seatIds({ challenges: [] })).toEqual([])
  })
})

describe('ChallengerSeat', () => {
  it('names at most three challenges as links with an evidence and a cost chip, then says nothing else', async () => {
    renderWithProviders(<ChallengerSeat ids={[YOUR_CALL_CARD.id, OWNER_CARD.id, NEW_CARD.id]} />)
    const first = await screen.findByTestId(`seat-challenge-${YOUR_CALL_CARD.id}`)
    expect(within(first).getByRole('link')).toHaveAttribute('href', `/r/test/challenger?open=${YOUR_CALL_CARD.id}`)
    expect(within(first).getByTestId('chip-evidence')).toHaveTextContent('Data')
    expect(within(first).getByTestId('chip-cost')).toHaveAttribute('data-basis', 'measured')
    expect(screen.getAllByTestId(/^seat-challenge-/)).toHaveLength(3)
    expect(screen.getByTestId('seat-nothing-else')).toHaveTextContent('Nothing else from me today.')
  })

  it('marks a cost that is not a dollar amount as an estimate, and drops an id that is not a challenge', async () => {
    renderWithProviders(<ChallengerSeat ids={[OWNER_CARD.id, 99999]} />)
    const only = await screen.findByTestId(`seat-challenge-${OWNER_CARD.id}`)
    expect(within(only).getByTestId('chip-cost')).toHaveAttribute('data-basis', 'measured') // "$ a round" is money
    expect(screen.queryByTestId('seat-challenge-99999')).toBeNull()
    expect(screen.getAllByTestId(/^seat-challenge-/)).toHaveLength(1)
  })
})

describe('the seat in the transcript', () => {
  const ENTRY = (over: Partial<DailyEntry> = {}) => entry(5, { kind: 'agent_report', speaker: 'Challenger', agent: 'challenger.md', text: 'Three you can answer in a minute.', data: { challenges: [YOUR_CALL_CARD.id] }, ...over })
  const state: DailyState = { status: 'done', speaking: null, waiting_for: [], present: 1 }

  it('a report that carries challenges speaks last with the seat; another report does not', async () => {
    renderWithProviders(<Transcript entries={[entry(1, { kind: 'agent_report', speaker: 'Coder', data: {} }), ENTRY()]} state={state} userId="u" userName="Dana" starting={false} />)
    expect(await screen.findByTestId('challenger-seat')).toBeInTheDocument()
    expect(screen.getAllByTestId('seat-last')).toHaveLength(1)
    expect(screen.getAllByTestId('challenger-seat')).toHaveLength(1)
  })
})

describe('the recap line', () => {
  const line = (over: Partial<DailyRecap['challenger'] & object>) => challengerLine(recap({ challenger: { new: 0, proven: 0, retired: 0, spent_usd: 6.4, cap_usd: 25, ...over } }))

  it('is the server words: new, proven and waiting, retired, and the spend', () => {
    expect(line({ new: 2, proven: 1, retired: 1 })).toBe('Challenger: 2 new, 1 proven and waiting for you, retired 1 note, $6.40 of $25 used')
    expect(line({ retired: 3, cap_usd: 12.5 })).toBe('Challenger: retired 3 notes, $6.40 of $12.50 used')
  })

  it('is silent when nothing was raised, proven or retired, whatever was spent', () => {
    expect(line({})).toBeNull()
    expect(challengerLine(recap())).toBeNull() // a daily from before the Challenger
  })
})
