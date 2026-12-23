import { useState } from 'react'
import { screen, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { beforeEach, describe, expect, it, vi } from 'vitest'
import { renderWithProviders } from '@/features/runs/testUtils'
import { api } from '@/lib/api/client'
import { brainNumber, brainStats } from './brainFixtures'
import { BrainSection } from './BrainSection'

vi.mock('@/lib/api/client', async (orig) => {
  const mod = await orig<typeof import('@/lib/api/client')>()
  return { ...mod, api: { getDashboardBrain: vi.fn() } }
})
const get = api.getDashboardBrain as unknown as ReturnType<typeof vi.fn>

const NOW = Date.parse('2026-12-23T00:00:00Z')
const DAY = 86_400_000
const REPOS = [{ id: 'alpha', name: 'alpha' }, { id: 'beta', name: 'beta' }]
const show = (repos: string[] = []) => renderWithProviders(<BrainSection from={NOW - 7 * DAY} to={NOW} repos={repos} repoOptions={REPOS} tz="UTC" />)

beforeEach(() => vi.resetAllMocks())

describe('BrainSection', () => {
  it('shows the four rows, the chart, "Do the notes help?" and "Is the judge right?"', async () => {
    get.mockResolvedValue(brainStats({ 'entered.total': 3, 'entered.owner': 1, 'entered.judge': 2, 'judge.let_in': 41, 'judge.let_in_wrong': 3, 'judge.dropped': 5, 'judge.dropped_overruled': 1 }))
    show()
    expect(await screen.findByTestId('brain-totals')).toHaveTextContent('40 notes at the start, +3 got in, −1 left, 42 at the end')
    for (const id of ['brain-entered', 'brain-refused', 'brain-left', 'brain-waiting', 'brain-help', 'brain-judge']) expect(screen.getByTestId(id)).toBeInTheDocument()
    expect(screen.getByTestId('brain-chart')).toBeInTheDocument()
    expect(screen.getByTestId('brain-judge')).toHaveTextContent('3 of 41')
    expect(screen.getByTestId('brain-judge')).toHaveTextContent('1 of 5')
    expect(screen.getByTestId('brain-filter-hint')).toHaveTextContent('Only the repo and time range filters apply')
  })

  it('every number opens its list on the Knowledge page with the resolved window', async () => {
    get.mockResolvedValue(brainStats({ 'entered.judge': 2 }))
    show(['beta'])
    const link = within(await screen.findByTestId('brain-entered.judge')).getByRole('link')
    const href = link.getAttribute('href') ?? ''
    expect(href.startsWith('/r/beta/knowledge?')).toBe(true)
    const qs = new URLSearchParams(href.split('?')[1])
    expect(qs.get('view')).toBe('history')
    expect(qs.get('list')).toBe('entered.judge')
    expect(qs.get('from')).toBe('2026-12-16T00:00:00+00:00')
    expect(qs.get('repos')).toBe('beta')
  })

  it('all repos: the list opens on the first repo and carries no repo filter', async () => {
    get.mockResolvedValue(brainStats({ 'entered.owner': 1 }))
    show()
    const href = within(await screen.findByTestId('brain-entered.owner')).getByRole('link').getAttribute('href') ?? ''
    expect(href.startsWith('/r/alpha/knowledge?')).toBe(true)
    expect(new URLSearchParams(href.split('?')[1]).get('repos')).toBeNull()
  })

  it('a number that was not recorded says so, never 0, and has no link', async () => {
    const s = brainStats({ 'entered.judge': null, 'entered.owner': 2 })
    s.numbers = s.numbers.map((n) => (n.key === 'entered.owner' ? brainNumber(n.key, 2, { recorded_since: '2026-12-20T00:00:00Z' }) : n))
    get.mockResolvedValue(s)
    show()
    const judge = await screen.findByTestId('brain-entered.judge')
    expect(judge).toHaveTextContent('not recorded')
    expect(judge).not.toHaveTextContent('0')
    expect(within(judge).queryByRole('link')).toBeNull()
    expect(screen.getByTestId('brain-since-entered.owner')).toHaveTextContent('recorded since 20 Dec 2026')
  })

  it('top reasons sit under a refused row', async () => {
    const s = brainStats({ 'not_let_in.owner': 4 })
    s.numbers = s.numbers.map((n) => (n.key === 'not_let_in.owner' ? brainNumber(n.key, 4, { reasons: [{ code: 'out_of_date', count: 3 }, { code: 'wrong', count: 1 }] }) : n))
    get.mockResolvedValue(s)
    show()
    expect(await screen.findByTestId('brain-reasons-not_let_in.owner')).toHaveTextContent('out of date 3 · wrong 1')
  })

  it('hides "Is the judge right?" while Auto was never on', async () => {
    get.mockResolvedValue(brainStats({}, { judge_shown: false }))
    show()
    await screen.findByTestId('brain-help')
    expect(screen.queryByTestId('brain-judge')).toBeNull()
    expect(screen.queryByTestId('brain-not_let_in.judge')).toBeNull()
  })

  it('under 20 failures the page says "too few to tell"', async () => {
    get.mockResolvedValue(brainStats({ 'help.failures': 7 }, { too_few_failures: true }))
    show()
    expect(await screen.findByTestId('brain-too-few')).toHaveTextContent('too few to tell')
    expect(screen.queryByTestId('brain-help.with_note')).toBeNull()
  })

  it('an empty brain is one sentence and no chart', async () => {
    get.mockResolvedValue(brainStats({}, { empty: true, weeks: [], totals: { start: 0, entered: 0, left: 0, end: 0 } }))
    show()
    expect(await screen.findByTestId('brain-empty')).toHaveTextContent('The brain is empty')
    expect(screen.queryByTestId('brain-chart')).toBeNull()
    expect(screen.queryByTestId('brain-entered')).toBeNull()
  })

  it('the chart has a text alternative: a label and a table', async () => {
    get.mockResolvedValue(brainStats())
    show()
    const chart = await screen.findByTestId('brain-chart')
    expect(chart).toHaveAttribute('role', 'img')
    expect(chart.getAttribute('aria-label')).toMatch(/week of 14 Dec, 2 in, 0 out, 41 notes/)
    const table = screen.getByTestId('brain-chart-table')
    expect(within(table).getAllByRole('row')).toHaveLength(3)
    expect(screen.getAllByTestId('brain-bar-entered')).toHaveLength(2)
  })

  it('an error offers a retry', async () => {
    get.mockRejectedValueOnce(new Error('boom'))
    get.mockResolvedValue(brainStats())
    show()
    await userEvent.click(await screen.findByRole('button', { name: 'Retry' }))
    expect(await screen.findByTestId('brain-totals')).toBeInTheDocument()
  })

  it('the totals and the "of N" denominators open their lists too', async () => {
    get.mockResolvedValue(brainStats({ 'judge.let_in': 41, 'judge.let_in_wrong': 3 }))
    show()
    const totals = await screen.findByTestId('brain-totals')
    const keys = within(totals).getAllByRole('link').map((a) => new URLSearchParams((a.getAttribute('href') ?? '').split('?')[1]).get('list'))
    expect(keys).toEqual(['notes.start', 'entered.total', 'left.total', 'notes.end'])
    const judge = within(screen.getByTestId('brain-judge.let_in_wrong')).getAllByRole('link')
    expect(judge.map((a) => new URLSearchParams((a.getAttribute('href') ?? '').split('?')[1]).get('list'))).toEqual(['judge.let_in_wrong', 'judge.let_in'])
    expect(screen.getByTestId('brain-judge.let_in_wrong')).toHaveTextContent('3 of 41')
  })

  it('keeps the numbers on screen while a later window loads', async () => {
    get.mockResolvedValueOnce(brainStats())
    function Rolling() {
      const [shift, setShift] = useState(0)
      return (
        <>
          <button type="button" onClick={() => setShift(60_000)}>tick</button>
          <BrainSection from={NOW - 7 * DAY + shift} to={NOW + shift} repos={[]} repoOptions={REPOS} tz="UTC" />
        </>
      )
    }
    renderWithProviders(<Rolling />)
    expect(await screen.findByTestId('brain-totals')).toBeInTheDocument()
    get.mockReturnValue(new Promise(() => {}))
    await userEvent.click(screen.getByRole('button', { name: 'tick' }))
    expect(screen.getByTestId('brain-totals')).toBeInTheDocument()
    expect(screen.queryByTestId('brain-loading')).toBeNull()
  })
})
