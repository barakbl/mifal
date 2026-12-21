import { screen, within } from '@testing-library/react'
import { beforeEach, describe, expect, it, vi } from 'vitest'
import { OWN, OWN_EMPTY, challengerNumbers, markers } from '@/features/challenger/screensFixtures'
import { renderWithProviders } from '@/features/runs/testUtils'
import { api, HttpError } from '@/lib/api/client'
import { ChallengerSection } from './ChallengerSection'

vi.mock('@/lib/api/client', async (orig) => {
  const mod = await orig<typeof import('@/lib/api/client')>()
  return { ...mod, api: { getChallengerNumbers: vi.fn(), getChallengerOwn: vi.fn(), getChallengeMarkers: vi.fn() } }
})
const numbers = api.getChallengerNumbers as unknown as ReturnType<typeof vi.fn>
const own = api.getChallengerOwn as unknown as ReturnType<typeof vi.fn>
const marks = api.getChallengeMarkers as unknown as ReturnType<typeof vi.fn>

const NOW = Date.parse('2026-12-20T12:00:00Z')
const DAY = 86_400_000
const REPOS = [{ id: 'alpha', name: 'alpha' }, { id: 'beta', name: 'beta' }]
const off = () => new HttpError(404, 'error: the Challenger is off', { reason: 'feature_off' })

const show = (repos: string[] = []) => renderWithProviders(<ChallengerSection from={NOW - 7 * DAY} to={NOW} repos={repos} repoOptions={REPOS} />)

beforeEach(() => {
  vi.resetAllMocks()
  marks.mockImplementation((repo: string) => Promise.resolve(repo === 'alpha' ? markers(NOW) : []))
  own.mockResolvedValue(OWN)
})

describe('ChallengerSection', () => {
  it('all repos: the lead number, the four tiles, the repo table and the own numbers', async () => {
    numbers.mockResolvedValue(challengerNumbers(NOW, 'all'))
    show()
    expect(await screen.findByTestId('lead-value')).toHaveTextContent('62%')
    expect(screen.getByTestId('challenger-lead')).toHaveTextContent('919 runs')
    expect(screen.getByTestId('lead-change')).toHaveTextContent('+8 pts')
    expect(screen.getByTestId('tile-rework')).toHaveTextContent('38%')
    expect(screen.getByTestId('tile-cost')).toHaveTextContent('$9.62')
    expect(screen.getByTestId('tile-brain')).toHaveTextContent('4.1k tokens a run')
    expect(screen.getByTestId('tile-help')).toHaveTextContent('23')
    expect(screen.getByTestId('tile-help')).toHaveTextContent('2.5% of 919 runs')
    const table = screen.getByTestId('challenger-repos')
    expect(within(table).getByTestId('challenger-repo-alpha')).toHaveTextContent('61%')
    expect(within(table).getByTestId('challenger-repo-beta')).toHaveTextContent('64%')
    expect(screen.getAllByTestId('challenger-marker')).toHaveLength(2) // the markers of every repo are drawn
  })

  it('one repo: no repo table, and the scope is that repo', async () => {
    numbers.mockResolvedValue(challengerNumbers(NOW, 'one'))
    show(['alpha'])
    expect(await screen.findByTestId('lead-value')).toHaveTextContent('61%')
    expect(screen.queryByTestId('challenger-repos')).toBeNull()
    expect(numbers).toHaveBeenCalledWith(expect.objectContaining({ repo: ['alpha'] }))
  })

  it('not enough data: one message with the count, no chart and no tiles, the own numbers still show', async () => {
    numbers.mockResolvedValue(challengerNumbers(NOW, 'few'))
    show(['alpha'])
    expect(await screen.findByTestId('challenger-not-enough')).toHaveTextContent('6 of 10 merged tickets so far')
    expect(screen.queryByTestId('challenger-chart')).toBeNull()
    expect(screen.queryByTestId('challenger-tiles')).toBeNull()
    expect(await screen.findByTestId('own-opened')).toHaveTextContent('46')
  })

  it('the own numbers: every count, the hit rate, the oldest waiting and the two gains apart', async () => {
    numbers.mockResolvedValue(challengerNumbers(NOW, 'all'))
    show()
    await screen.findByTestId('own-opened')
    const want: Record<string, string> = {
      'own-opened': '46', 'own-proven': '19', 'own-not-proven': '8', 'own-accepted': '11', 'own-dismissed': '6', 'own-done': '7', 'own-undone': '1',
      'own-hit': '41%', 'own-oldest': '4 days',
    }
    for (const [id, text] of Object.entries(want)) expect(screen.getByTestId(id)).toHaveTextContent(text)
    expect(screen.getByTestId('gain-measured')).toHaveTextContent('$61 a week')
    expect(screen.getByTestId('gain-estimated')).toHaveTextContent('≈ $118 a week')
    expect(screen.getByTestId('gain-estimated')).toHaveTextContent('never added to measured')
    expect(screen.queryByText(/\$179/)).toBeNull() // never one total
  })

  it('a null value reads as a dash, and a hit rate over too few changes shows the counts', async () => {
    numbers.mockResolvedValue(challengerNumbers(NOW, 'all'))
    own.mockResolvedValue({ ...OWN_EMPTY, hit_rate: { n: 3, k: 1, rate: 0.33, few: true } })
    show()
    await screen.findByTestId('own-opened')
    expect(screen.getByTestId('own-oldest')).toHaveTextContent('—')
    expect(screen.getByTestId('own-hit')).toHaveTextContent('1 of 3')
  })

  it('renders nothing while the Challenger is off', async () => {
    numbers.mockRejectedValue(off())
    own.mockRejectedValue(off())
    show()
    await vi.waitFor(() => expect(numbers).toHaveBeenCalled())
    await vi.waitFor(() => expect(screen.queryByTestId('challenger-section')).toBeNull())
  })

  it('says it could not load the numbers, and Retry fetches again', async () => {
    numbers.mockRejectedValueOnce(new Error('offline')).mockResolvedValue(challengerNumbers(NOW, 'all'))
    show()
    const err = await screen.findByTestId('challenger-error')
    expect(err).toHaveTextContent('Could not load')
    err.querySelector('button')?.click()
    expect(await screen.findByTestId('lead-value')).toBeInTheDocument()
  })
})
