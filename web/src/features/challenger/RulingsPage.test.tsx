import { screen, waitFor } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { beforeEach, describe, expect, it, vi } from 'vitest'
import { renderApp, stubMatchMedia } from '@/features/repos/testUtils'
import { api } from '@/lib/api/client'
import { RAISED_AGAIN_CARD, RULING, RULINGS } from './detailFixtures'
import RulingsPage from './RulingsPage'

vi.mock('@/components/site-header', () => ({ SiteHeader: () => null }))
vi.mock('sonner', () => ({ toast: Object.assign(vi.fn(), { success: vi.fn(), error: vi.fn() }) }))
vi.mock('@/lib/api/client', async (orig) => {
  const mod = await orig<typeof import('@/lib/api/client')>()
  return { ...mod, api: { listRepos: vi.fn(), getRulings: vi.fn(), revokeRuling: vi.fn(), dismissChallenge: vi.fn(), getChallenges: vi.fn() } }
})
const m = api as unknown as Record<string, ReturnType<typeof vi.fn>>

const page = () => {
  stubMatchMedia(false)
  return renderApp(<RulingsPage />, { path: '/r/widgets/challenger/rulings', route: '/r/:repo/challenger/rulings' })
}

beforeEach(() => {
  vi.resetAllMocks()
  m.listRepos.mockResolvedValue({ repos: [], last_repo: null })
  m.getChallenges.mockResolvedValue([])
})

describe('RulingsPage', () => {
  it('says there are no rulings yet and how one is made', async () => {
    m.getRulings.mockResolvedValue([])
    page()
    expect(await screen.findByTestId('rulings-empty')).toHaveTextContent('when you dismiss a card about you')
  })

  it('lists the rulings with reason, date and the cases then', async () => {
    m.getRulings.mockResolvedValue(RULINGS)
    page()
    const row = await screen.findByTestId('ruling-7')
    expect(row).toHaveTextContent('ru-07 · from ch-0122 · kept 2 Dec')
    expect(row).toHaveTextContent('3 cases then')
    expect(row).toHaveTextContent('“The wording is what makes a ticket readable outside the repo.”')
    expect(screen.getByTestId('ruling-6')).toBeInTheDocument()
  })

  it('revokes a ruling', async () => {
    m.getRulings.mockResolvedValue([RULING(7)])
    m.revokeRuling.mockResolvedValue(RULING(7, { revoked_at: '2026-12-20T09:00:00Z' }))
    page()
    await userEvent.click(await screen.findByTestId('ruling-revoke'))
    await waitFor(() => expect(m.revokeRuling).toHaveBeenCalledWith('widgets', 7))
  })

  it('marks a pattern raised again, with a link to the new card', async () => {
    m.getRulings.mockResolvedValue([RULING(7)])
    m.getChallenges.mockResolvedValue([RAISED_AGAIN_CARD])
    page()
    expect(await screen.findByTestId('ruling-again')).toHaveTextContent('Raised again: the cases more than doubled, from 3 to 6 in 30 days. ch-0160 is open.')
  })

  it('keeps the ruling: dismisses the new card with the reason of the ruling', async () => {
    m.getRulings.mockResolvedValue([RULING(7)])
    m.getChallenges.mockResolvedValue([RAISED_AGAIN_CARD])
    m.dismissChallenge.mockResolvedValue(RAISED_AGAIN_CARD)
    page()
    await userEvent.click(await screen.findByTestId('ruling-keep'))
    await waitFor(() => expect(m.dismissChallenge).toHaveBeenCalledWith('widgets', RAISED_AGAIN_CARD.id, RULING(7).reason))
  })

  it('offers no Keep the ruling when the pattern was not raised again', async () => {
    m.getRulings.mockResolvedValue([RULING(7)])
    page()
    await screen.findByTestId('ruling-revoke')
    expect(screen.queryByTestId('ruling-keep')).toBeNull()
  })

  it('does not mark a pattern whose cases have not doubled', async () => {
    m.getRulings.mockResolvedValue([RULING(7)])
    m.getChallenges.mockResolvedValue([{ ...RAISED_AGAIN_CARD, evidence: RAISED_AGAIN_CARD.evidence.slice(0, 5) }])
    page()
    await screen.findByTestId('ruling-revoke')
    expect(screen.queryByTestId('ruling-again')).toBeNull()
  })

  it('asks for revoked rulings on request and shows them as revoked', async () => {
    m.getRulings.mockResolvedValueOnce([RULING(7)]).mockResolvedValue([RULING(7), RULING(5, { revoked_at: '2026-12-10T09:00:00Z' })])
    page()
    await userEvent.click(await screen.findByTestId('show-revoked'))
    expect(await screen.findByTestId('ruling-revoked')).toHaveTextContent('Revoked 10 Dec')
    expect(m.getRulings).toHaveBeenLastCalledWith('widgets', true)
  })
})
