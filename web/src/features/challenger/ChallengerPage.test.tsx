import { screen, waitFor, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { beforeEach, describe, expect, it, vi } from 'vitest'
import { renderApp, stubMatchMedia } from '@/features/repos/testUtils'
import { api, HttpError } from '@/lib/api/client'
import ChallengerPage from './ChallengerPage'
import BudgetPage from './BudgetPage'
import { DRAFT_DETAIL } from './detailFixtures'
import { APPLIED_OWNER_CARD, BUDGET_AT, BUDGET_NEAR, BUDGET_UNDER, CLOSED_CARDS, DONE_BY_CHALLENGER_CARD, FEW, FORTY, NEW_CARD, OWNER_CARD, TESTING_CARD, YOUR_CALL_CARD } from './fixtures'

vi.mock('@/components/site-header', () => ({ SiteHeader: () => null }))
vi.mock('sonner', () => ({ toast: Object.assign(vi.fn(), { success: vi.fn(), error: vi.fn() }) }))
vi.mock('@/lib/api/client', async (orig) => {
  const mod = await orig<typeof import('@/lib/api/client')>()
  return { ...mod, api: { listRepos: vi.fn(), getChallenges: vi.fn(), getChallenge: vi.fn(), getFactCheck: vi.fn(), getGlobalSettings: vi.fn(), listRuns: vi.fn(), getChallengeBudgetFull: vi.fn(), undoChallenge: vi.fn(), getChallengeDropped: vi.fn(), getChallengeLastLook: vi.fn(), setFeature: vi.fn(), getFeatures: vi.fn() } }
})
const m = api as unknown as Record<string, ReturnType<typeof vi.fn>>

function page(query = '', mobile = false, id = '') {
  stubMatchMedia(mobile)
  return renderApp(<ChallengerPage />, { path: `/r/widgets/challenger${id}${query}`, route: '/r/:repo/challenger/:id?' })
}

beforeEach(() => {
  vi.resetAllMocks()
  m.listRepos.mockResolvedValue({ repos: [], last_repo: null })
  m.getChallenges.mockResolvedValue(FEW)
  m.getChallengeBudgetFull.mockResolvedValue(BUDGET_UNDER)
  m.getChallengeDropped.mockResolvedValue({ dropped: 0 })
  m.getChallengeLastLook.mockResolvedValue(null)
  m.getFeatures.mockResolvedValue({ toggles: [], new: [] })
  m.getChallenge.mockResolvedValue(DRAFT_DETAIL)
  m.getGlobalSettings.mockResolvedValue({ challenger: { look_max_usd: 1 } })
  m.listRuns.mockResolvedValue([])
})

describe('ChallengerPage', () => {
  it('opens the drawer of the card named by an older ?open= link', async () => {
    const { router } = page(`?open=${YOUR_CALL_CARD.id}`)
    expect(await screen.findByTestId('challenge-drawer')).toBeInTheDocument()
    expect(router.state.location.pathname).toBe(`/r/widgets/challenger/${YOUR_CALL_CARD.id}`)
  })

  it('opens the board with the drawer of the card at its address, over the board', async () => {
    page('', false, `/${YOUR_CALL_CARD.id}`)
    const drawer = await screen.findByTestId('challenge-drawer')
    expect(await within(drawer).findByTestId('detail-title')).toHaveTextContent(DRAFT_DETAIL.title)
    expect(screen.getByTestId('challenger-board')).toBeInTheDocument()
    expect(within(drawer).getByTestId('plain-summary')).toHaveTextContent(DRAFT_DETAIL.plain.summary)
  })

  it('a click on a card opens the drawer and Esc closes it, back on the board with the same filter', async () => {
    const { router } = page('?target=run')
    await userEvent.click(await within(await screen.findByTestId(`challenge-${YOUR_CALL_CARD.id}`)).findByRole('link'))
    expect(await screen.findByTestId('challenge-drawer')).toBeInTheDocument()
    expect(router.state.location.pathname).toBe(`/r/widgets/challenger/${YOUR_CALL_CARD.id}`)
    expect(router.state.location.search).toBe('?target=run')
    await userEvent.keyboard('{Escape}')
    await waitFor(() => expect(screen.queryByTestId('challenge-drawer')).toBeNull())
    expect(router.state.location.pathname).toBe('/r/widgets/challenger')
    expect(router.state.location.search).toBe('?target=run')
    expect(screen.getByTestId('filter-run')).toHaveAttribute('aria-pressed', 'true')
  })

  it('the close button of the drawer leads back to the board', async () => {
    const { router } = page('', false, `/${YOUR_CALL_CARD.id}`)
    await screen.findByTestId('detail-title')
    await userEvent.click(screen.getByTestId('drawer-close'))
    await waitFor(() => expect(router.state.location.pathname).toBe('/r/widgets/challenger'))
  })

  it('an unknown card says so in the drawer', async () => {
    m.getChallenge.mockRejectedValue(new HttpError(404, 'error: no challenge 999. next: open one from the board'))
    page('', false, '/999')
    expect(await screen.findByText(/no challenge 999/)).toBeInTheDocument()
    expect(screen.getByTestId('challenger-board')).toBeInTheDocument()
  })

  it('starts with All, each filter shows its count, and each column has its caption', async () => {
    page()
    await screen.findByTestId('challenger-board')
    const filters = screen.getByTestId('challenger-filters')
    expect(within(filters).getAllByRole('button')[0]).toHaveTextContent(/^All\s*\d+$/)
    expect(screen.getByTestId('count-all')).toHaveTextContent(String(FEW.length))
    for (const t of ['brain', 'run', 'setup', 'owner'] as const) expect(screen.getByTestId(`count-${t}`)).toHaveTextContent(String(FEW.filter((c) => c.target === t).length))
    expect(['new', 'testing', 'your_call', 'applied', 'closed'].map((s) => screen.getByTestId(`caption-${s}`).textContent)).toEqual(
      ['Not tested yet', 'Check running', 'Needs you', 'Following through', 'Last 30 days'])
    await userEvent.click(screen.getByTestId('filter-owner'))
    await userEvent.click(screen.getByTestId('filter-all'))
    expect(screen.getByTestId('filter-all')).toHaveAttribute('aria-pressed', 'true')
  })

  it('has "Challenge this…" on the board', async () => {
    page()
    expect(await screen.findByTestId('challenge-this')).toHaveTextContent('Challenge this…')
  })

  it('shows an empty state when there is nothing to doubt', async () => {
    m.getChallenges.mockResolvedValue([])
    page()
    expect(await screen.findByTestId('challenger-empty')).toHaveTextContent('Nothing to doubt yet')
    expect(screen.getByTestId('challenger-numbers')).toHaveTextContent('0 open · 0 waiting for you · 0 proven this month')
  })

  it('shows the board by state with the numbers of the header on desktop', async () => {
    page()
    const board = await screen.findByTestId('challenger-board')
    expect(within(board).getByTestId('column-your_call').querySelectorAll('article')).toHaveLength(2)
    expect(within(board).getByTestId('column-closed').querySelectorAll('article')).toHaveLength(4)
    expect(screen.getByTestId('challenger-numbers')).toHaveTextContent('6 open · 2 waiting for you')
  })

  it('defaults to the list ranked by cost on a phone, and the toggle switches to the board', async () => {
    page('', true)
    const list = await screen.findByTestId('challenger-list')
    const costs = [...list.querySelectorAll('[data-testid="card-cost"]')].map((e) => e.textContent)
    expect(costs[0]).toBe('$38.40 a week')
    await userEvent.click(screen.getByTestId('view-board'))
    expect(await screen.findByTestId('challenger-board')).toBeInTheDocument()
  })

  it('filters by target, and the chip toggles off again', async () => {
    m.getChallenges.mockResolvedValue(FORTY)
    page('?view=list')
    await screen.findByTestId('challenger-list')
    expect(screen.getAllByRole('article')).toHaveLength(40)
    await userEvent.click(screen.getByTestId('filter-owner'))
    await waitFor(() => expect(screen.getAllByRole('article').map((a) => within(a).getByTestId('card-target').textContent)).toEqual(Array(4).fill('About you')))
    expect(screen.getByTestId('filter-owner')).toHaveAttribute('aria-pressed', 'true')
    await userEvent.click(screen.getByTestId('filter-owner'))
    await waitFor(() => expect(screen.getAllByRole('article')).toHaveLength(40))
  })

  it('says so when a filter matches nothing', async () => {
    m.getChallenges.mockResolvedValue([NEW_CARD])
    page('?target=setup')
    expect(await screen.findByTestId('challenger-empty')).toHaveTextContent('Nothing here')
  })

  it('shows the budget meter under, near and at the cap, with what the cap means', async () => {
    for (const [b, level, note] of [[BUDGET_UNDER, 'under', '$13.60 left'], [BUDGET_NEAR, 'near', 'near the cap'], [BUDGET_AT, 'at', 'Paid work stopped']] as const) {
      m.getChallengeBudgetFull.mockResolvedValue(b)
      const { unmount } = page()
      const meter = await screen.findByTestId('budget-meter')
      expect(meter).toHaveAttribute('data-level', level)
      expect(meter).toHaveTextContent(note)
      expect(screen.getByTestId('meter-rule')).toHaveTextContent('paid work stops until next week; free work goes on')
      unmount()
    }
  })

  it('shows the cap banner with the server message only at the cap', async () => {
    m.getChallengeBudgetFull.mockResolvedValue(BUDGET_AT)
    page()
    expect(await screen.findByTestId('cap-banner')).toHaveTextContent('Free work goes on')
    expect(screen.getByTestId('cap-message')).toHaveTextContent('error: the weekly cap')
  })

  it('shows how many challenges were dropped for missing evidence', async () => {
    m.getChallengeDropped.mockResolvedValue({ dropped: 3 })
    page()
    expect(await screen.findByTestId('dropped-banner')).toHaveTextContent('3 challenges dropped')
  })

  it('shows a failed look', async () => {
    m.getChallengeLastLook.mockResolvedValue({ run: '12/1', at: '2026-12-20T10:00:00+00:00', outcome: 'failed', reason: 'The model timed out after 240 s.', cost_usd: 0.31 })
    page()
    expect(await screen.findByTestId('look-failed-banner')).toHaveTextContent('The model timed out after 240 s. $0.31 spent. Nothing changed.')
  })

  it('shows no failed-look banner when the newest look worked, when there is none, or from the URL', async () => {
    m.getChallengeLastLook.mockResolvedValue({ run: '12/2', at: '2026-12-20T11:00:00+00:00', outcome: 'card', reason: '', cost_usd: 0.2 })
    page('?look_failed=x&look_cost=1')
    await screen.findByTestId('challenger-numbers')
    await waitFor(() => expect(m.getChallengeLastLook).toHaveBeenCalled())
    expect(screen.queryByTestId('look-failed-banner')).toBeNull()
  })

  it('shows no failed-look banner when no look was ever saved', async () => {
    page()
    await screen.findByTestId('challenger-numbers')
    await waitFor(() => expect(m.getChallengeLastLook).toHaveBeenCalled())
    expect(screen.queryByTestId('look-failed-banner')).toBeNull()
  })

  it('offers to turn the Challenger on while the toggle is off', async () => {
    m.getChallenges.mockRejectedValue(new HttpError(404, 'error: the Challenger is off. next: turn it on', { reason: 'feature_off' }))
    m.setFeature.mockResolvedValue({})
    page()
    await userEvent.click(await screen.findByTestId('challenger-turn-on'))
    expect(m.setFeature).toHaveBeenCalledWith('mifal-1204-challenger', { state: 'on' })
  })

  it('shows another failure as an error with a retry', async () => {
    m.getChallenges.mockRejectedValue(new HttpError(500, 'boom'))
    page()
    expect(await screen.findByText('Couldn’t load the challenges', {}, { timeout: 5000 })).toBeInTheDocument()
  })
})

describe('ChallengeCard states', () => {
  const footer = async (c: (typeof FEW)[number]) => {
    m.getChallenges.mockResolvedValue([c])
    page('?view=list')
    const card = await screen.findByTestId(`challenge-${c.id}`)
    return { card, footer: within(card).getByTestId('card-footer') }
  }

  it('New: the title is a question and the summary is there; no verdict', async () => {
    const { card, footer: f } = await footer(NEW_CARD)
    expect(within(card).getByTestId('card-title').textContent).toMatch(/\?$/)
    expect(within(card).getByTestId('card-summary')).toHaveTextContent(NEW_CARD.plain.summary)
    expect(f).toHaveTextContent('New')
    expect(within(card).getByTestId('card-evidence')).toHaveTextContent('Data')
  })
  it('Testing: the card is short, the fact check script is only in the drawer', async () => {
    const { card, footer: f } = await footer(TESTING_CARD)
    expect(f).toHaveTextContent('Testing')
    expect(within(card).queryByTestId('card-fact-checks')).toBeNull()
    expect(card.textContent).not.toContain('MERGE_CHECK_TIMEOUT_S')
    expect(within(card).getByTestId('card-evidence')).toHaveTextContent('Fact check')
  })
  it('Your call: waits for you; the facts and the proposal are not on the card', async () => {
    const { card, footer: f } = await footer(YOUR_CALL_CARD)
    expect(f).toHaveTextContent('Your call')
    expect(within(card).queryByTestId('card-proposal')).toBeNull()
    expect(within(card).queryByTestId('card-facts')).toBeNull()
  })
  it('Applied by owner: the ticket on the one state line', async () => {
    const { card, footer: f } = await footer(APPLIED_OWNER_CARD)
    expect(f).toHaveTextContent('Applied by you')
    expect(f).toHaveTextContent('#1194')
    expect(within(card).queryByTestId('card-effect')).toBeNull()
    expect(within(card).queryByTestId('card-undo')).toBeNull()
  })
  it('Done by the Challenger: Undo calls the undo API and refetches', async () => {
    m.undoChallenge.mockResolvedValue({ ...DONE_BY_CHALLENGER_CARD, state: 'closed' })
    const { card, footer: f } = await footer(DONE_BY_CHALLENGER_CARD)
    expect(f).toHaveTextContent('Done by the Challenger')
    const undo = within(card).getByTestId('card-undo')
    expect(undo).toBeEnabled()
    const calls = m.getChallenges.mock.calls.length
    await userEvent.click(undo)
    await waitFor(() => expect(m.undoChallenge).toHaveBeenCalledWith('widgets', DONE_BY_CHALLENGER_CARD.id))
    await waitFor(() => expect(m.getChallenges.mock.calls.length).toBeGreaterThan(calls))
  })
  it('Done by the Challenger: a refused Undo shows the reason on the card', async () => {
    m.undoChallenge.mockRejectedValue(new HttpError(409, 'error: the note changed since. next: leave it'))
    const { card } = await footer(DONE_BY_CHALLENGER_CARD)
    await userEvent.click(within(card).getByTestId('card-undo'))
    expect(await within(card).findByTestId('card-undo-error')).toHaveTextContent('the note changed since')
  })
  it.each(CLOSED_CARDS.map((c) => [c.outcome, c] as const))('Closed: %s', async (outcome, c) => {
    const { footer: f } = await footer(c)
    expect(f).toHaveTextContent(`Closed: ${outcome!.replace(/_/g, ' ')}`)
  })
  it('About the owner: tagged as about you', async () => {
    const { card } = await footer(OWNER_CARD)
    expect(within(card).getByTestId('card-target')).toHaveTextContent('About you')
  })
})

describe('R75/R77 every card', () => {
  it('has a title that is a question and its summary, and never "the ugly part", with no verdict', async () => {
    m.getChallenges.mockResolvedValue(FORTY)
    page('?view=list')
    await screen.findByTestId(`challenge-${FORTY[0].id}`)
    for (const c of FORTY) {
      const card = screen.getByTestId(`challenge-${c.id}`)
      expect(within(card).getByTestId('card-title').textContent).toMatch(/\?$/)
      expect(within(card).getByTestId('card-summary')).toHaveTextContent(c.plain.summary)
      expect(within(card).queryByTestId('card-ugly')).toBeNull()
    }
  })
})

describe('BudgetPage', () => {
  const open = () => {
    stubMatchMedia()
    return renderApp(<BudgetPage />, { path: '/r/widgets/challenger/budget', route: '/r/:repo/challenger/budget' })
  }
  it('shows spend against the cap, by kind, by challenge and the past weeks', async () => {
    m.getChallengeBudgetFull.mockResolvedValue(BUDGET_UNDER)
    open()
    expect(await screen.findByTestId('budget-bar')).toHaveTextContent('$11.40 of $25.00')
    expect(screen.getByTestId('budget-by-kind')).toHaveTextContent('Looks')
    expect(screen.getByTestId('budget-by-challenge')).toHaveTextContent('Do web tickets need a second code round?')
    expect(screen.getByTestId('budget-by-challenge')).toHaveTextContent('Not tied to a challenge')
    expect(screen.getByTestId('budget-weeks').querySelectorAll('li')).toHaveLength(7)
    expect(screen.queryByTestId('cap-banner')).toBeNull()
  })
  it('shows the cost estimate line only when the API sends it (#1289)', async () => {
    m.getChallengeBudgetFull.mockResolvedValue(BUDGET_UNDER)
    open()
    await screen.findByTestId('budget-bar')
    expect(screen.queryByTestId('budget-cost-estimates')).toBeNull()
  })
  it('shows the cost estimate line (#1289)', async () => {
    m.getChallengeBudgetFull.mockResolvedValue({ ...BUDGET_UNDER, cost_estimates: { cards: 8, inside_range: 6, median_ratio: 1.2, text: 'Cost estimates: 6 of 8 were inside the range. Real costs were 1.2 times the estimate.' } })
    open()
    expect(await screen.findByTestId('budget-cost-estimates')).toHaveTextContent('6 of 8 were inside the range')
  })
  it('at the cap says paid work stopped and free work goes on', async () => {
    m.getChallengeBudgetFull.mockResolvedValue(BUDGET_AT)
    open()
    expect(await screen.findByTestId('budget-bar')).toHaveAttribute('data-level', 'at')
    expect(screen.getByTestId('cap-banner')).toHaveTextContent('Free work goes on')
    expect(screen.getByTestId('budget-week')).toHaveTextContent('paid work stops until next week; free work goes on')
  })
})
