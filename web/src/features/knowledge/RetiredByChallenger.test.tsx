import { screen, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { beforeEach, describe, expect, it, vi } from 'vitest'
import { FACT_CHECKS, NOTE_IDS, retiredAction } from '@/features/challenger/screensFixtures'
import { renderWithProviders } from '@/features/runs/testUtils'
import { api, HttpError } from '@/lib/api/client'
import { FactCheckBadge, factState, latestByNote } from './FactCheckBadge'
import { RetiredByChallenger } from './RetiredByChallenger'

vi.mock('@/lib/api/client', async (orig) => {
  const mod = await orig<typeof import('@/lib/api/client')>()
  return { ...mod, api: { getChallengeActions: vi.fn(), undoChallengeAction: vi.fn() } }
})
const actions = api.getChallengeActions as unknown as ReturnType<typeof vi.fn>
const undo = api.undoChallengeAction as unknown as ReturnType<typeof vi.fn>

const NOW = Date.parse('2026-12-20T12:00:00Z')
const list = (...a: ReturnType<typeof retiredAction>[]) => ({ count: a.length, limit: 5, actions: a })

beforeEach(() => vi.resetAllMocks())

describe('fact check badges', () => {
  it('the newest check of a note decides, and only note checks count', () => {
    const map = latestByNote([...FACT_CHECKS, { ...FACT_CHECKS[0], id: 9, subject_kind: 'challenge', subject: NOTE_IDS.flipped }])
    expect(factState(map.get(NOTE_IDS.holds)!)).toBe('holds')
    expect(factState(map.get(NOTE_IDS.flipped)!)).toBe('flipped')
    expect(factState(map.get(NOTE_IDS.running)!)).toBe('running')
    expect(map.has(NOTE_IDS.none)).toBe(false)
  })

  it('reads holds, flipped, running, error (also a timeout) and none', () => {
    const states = [['holds', 'Fact check · holds'], ['flipped', 'Fact check · flipped'], [null, 'Fact check · running'], ['error', 'Fact check · error'], ['timeout', 'Fact check · error']] as const
    for (const [result, text] of states) {
      const { unmount } = renderWithProviders(<FactCheckBadge check={{ ...FACT_CHECKS[0], last_result: result }} />)
      expect(screen.getByTestId('fact-badge')).toHaveTextContent(text)
      unmount()
    }
    renderWithProviders(<FactCheckBadge check={undefined} />)
    expect(screen.getByTestId('fact-none')).toHaveTextContent('No fact check')
  })
})

describe('RetiredByChallenger', () => {
  it('lists what the Challenger retired with its reason and Undo, and not what was undone', async () => {
    actions.mockResolvedValue(list(retiredAction(NOW), retiredAction(NOW, { id: 10, title: 'Put back already', undone: true, undoable: false }), retiredAction(NOW, { id: 11, action: 'filler_off', title: 'A filler' })))
    renderWithProviders(<RetiredByChallenger />)
    const card = await screen.findByTestId('retired-by-challenger-9')
    expect(card).toHaveTextContent('Retired by the Challenger · 17 Dec · ch-0139')
    expect(card).toHaveTextContent('eifo deploys need the VM restarted')
    expect(within(card).getByTestId('retired-by-challenger-why')).toHaveTextContent('Its fact check flipped')
    expect(card).toHaveTextContent('until 24 Dec')
    expect(screen.queryByTestId('retired-by-challenger-10')).toBeNull()
    expect(screen.queryByTestId('retired-by-challenger-11')).toBeNull()
    expect(actions).toHaveBeenCalledWith('test', 30)
  })

  it('renders no section when nothing was retired', async () => {
    actions.mockResolvedValue(list())
    renderWithProviders(<RetiredByChallenger />)
    await vi.waitFor(() => expect(actions).toHaveBeenCalled())
    expect(screen.queryByTestId('retired-by-challenger')).toBeNull()
  })

  it('renders no section while the Challenger is off', async () => {
    actions.mockRejectedValue(new HttpError(404, 'off', { reason: 'feature_off' }))
    renderWithProviders(<RetiredByChallenger />)
    await vi.waitFor(() => expect(actions).toHaveBeenCalled())
    expect(screen.queryByTestId('retired-by-challenger')).toBeNull()
  })

  it('Undo puts the note back; a refusal shows its reason on the card', async () => {
    actions.mockResolvedValue(list(retiredAction(NOW)))
    undo.mockRejectedValueOnce(new HttpError(409, 'error: the note changed since. next: nothing to do', {})).mockResolvedValue({ undone: true, event: 9, action: 'retire_note', note: 'n' })
    renderWithProviders(<RetiredByChallenger />)
    await userEvent.click(await screen.findByTestId('retired-by-challenger-undo'))
    expect(await screen.findByTestId('retired-by-challenger-error')).toHaveTextContent('the note changed since')
    await userEvent.click(screen.getByTestId('retired-by-challenger-undo'))
    expect(undo).toHaveBeenLastCalledWith('test', 9)
    expect(actions.mock.calls.length).toBeGreaterThan(1) // the list is read again after Undo
  })
})
