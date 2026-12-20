import { screen, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { beforeEach, describe, expect, it, vi } from 'vitest'
import { makeList, makeRepo, renderApp, stubMatchMedia } from '@/features/repos/testUtils'
import { api } from '@/lib/api/client'
import type { BrainImpact, BrainImpactNote } from '@/lib/api/types'
import KnowledgePage from './KnowledgePage'
import { sortImpact } from './impact'
import { profileView, view } from './testData'

vi.mock('sonner', () => ({ toast: { success: vi.fn(), error: vi.fn(), info: vi.fn() } }))
vi.mock('@/components/site-header', () => ({ SiteHeader: () => null }))
vi.mock('@/lib/api/client', async (orig) => {
  const mod = await orig<typeof import('@/lib/api/client')>()
  return {
    ...mod,
    api: {
      listRepos: vi.fn(), getBrain: vi.fn(), getBrainMap: vi.fn(), getBrainImpact: vi.fn(), setNoteFiller: vi.fn(),
      getProfile: vi.fn(), listEnvCandidates: vi.fn(), getRetiredNotes: vi.fn(),
    },
  }
})
const m = api as unknown as Record<string, ReturnType<typeof vi.fn>>

const note = (id: string, over: Partial<BrainImpactNote> = {}): BrainImpactNote => ({
  id, title: id.toUpperCase(), delivered: 0, relevant: 0, with_note: 0, missed: 0, fixed_after: { n: 0, m: 0 },
  last_delivered: null, filler_off_since: null, flags: [], ...over,
})
const IMPACT: BrainImpact = {
  summary: { steps: 120, avg_brain_bytes: 6200, filler_share: 0.4, warned: 3, with_note: 1, missed: 2 },
  baseline: { fixed: 107, total: 141 },
  notes: [
    note('a', { delivered: 40, relevant: 0, flags: ['only_filler'], last_delivered: '2026-12-19T10:00:00Z' }),
    note('b', { delivered: 12, relevant: 5, with_note: 2, fixed_after: { n: 1, m: 2 }, flags: ['failure_with_it'] }),
    note('c', { delivered: 3, relevant: 3, missed: 2, flags: ['missed', 'code_changed'], filler_off_since: '2026-12-01' }),
  ],
}

function renderImpact(data: BrainImpact = IMPACT) {
  m.getBrain.mockResolvedValue(view([]))
  m.getBrainImpact.mockResolvedValue(data)
  return renderApp(<KnowledgePage />, { path: '/r/widgets/knowledge?view=impact', route: '/r/:repo/knowledge' })
}
const order = () => within(screen.getByRole('list', { name: 'Impact by note' })).getAllByRole('listitem').map((li) => li.getAttribute('data-testid')).filter((id) => id?.startsWith('impact-'))

describe('Knowledge page: Impact view (#1192)', () => {
  beforeEach(() => {
    vi.clearAllMocks()
    stubMatchMedia()
    m.listRepos.mockResolvedValue(makeList([makeRepo()]))
    m.getProfile.mockResolvedValue(profileView())
    m.listEnvCandidates.mockResolvedValue([])
    m.getRetiredNotes.mockResolvedValue([])
    m.setNoteFiller.mockResolvedValue({ filler_off_since: null })
  })

  it('shows the 7-day summary, the baseline and one row per note with its numbers', async () => {
    renderImpact()
    expect(await screen.findByTestId('impact-view')).toBeInTheDocument()
    expect(screen.getByTestId('impact-stat-steps')).toHaveTextContent('120')
    expect(screen.getByTestId('impact-stat-bytes')).toHaveTextContent('6.1 KB')
    expect(screen.getByTestId('impact-stat-filler')).toHaveTextContent('40%')
    expect(screen.getByTestId('impact-stat-with')).toHaveTextContent('1')
    expect(screen.getByTestId('impact-stat-missed')).toHaveTextContent('2')
    expect(screen.getByTestId('impact-baseline')).toHaveTextContent('107 of 141 (76%)')
    const b = screen.getByTestId('impact-b')
    expect(within(b).getByTestId('impact-delivered')).toHaveTextContent('12')
    expect(within(b).getByTestId('impact-relevant')).toHaveTextContent('5')
    expect(within(b).getByTestId('impact-with')).toHaveTextContent('2')
    expect(within(b).getByTestId('impact-fixed')).toHaveTextContent('1 of 2')
    expect(within(screen.getByTestId('impact-a')).getByTestId('impact-last')).toHaveTextContent(/ago|never/)
    expect(within(screen.getByTestId('impact-a')).getByTestId('impact-fixed')).toHaveTextContent('–')
  })

  it('shows the four flags', async () => {
    renderImpact()
    await screen.findByTestId('impact-view')
    expect(within(screen.getByTestId('impact-a')).getByTestId('flag-only_filler')).toHaveTextContent('only ever filler')
    expect(within(screen.getByTestId('impact-b')).getByTestId('flag-failure_with_it')).toHaveTextContent('failure still happens with it')
    const c = screen.getByTestId('impact-c')
    expect(within(c).getByTestId('flag-missed')).toHaveTextContent('missed delivery')
    expect(within(c).getByTestId('flag-code_changed')).toHaveTextContent('cites code that changed')
  })

  it('sorts by a column and flips the direction', async () => {
    const user = userEvent.setup()
    renderImpact()
    await screen.findByTestId('impact-view')
    expect(order()).toEqual(['impact-a', 'impact-b', 'impact-c'])
    await user.selectOptions(screen.getByTestId('impact-sort'), 'missed')
    expect(order()[0]).toBe('impact-c')
    await user.selectOptions(screen.getByTestId('impact-sort'), 'with_note')
    expect(order()[0]).toBe('impact-b')
    await user.selectOptions(screen.getByTestId('impact-sort'), 'fixed_after')
    expect(order()[0]).toBe('impact-b')
    await user.click(screen.getByTestId('impact-sort-dir'))
    expect(order()[2]).toBe('impact-b')
    await user.selectOptions(screen.getByTestId('impact-sort'), 'title')
    expect(order()).toEqual(['impact-a', 'impact-b', 'impact-c'])
  })

  it('lays the three main numbers under the title on the phone and keeps the rest from sm up', async () => {
    renderImpact()
    await screen.findByTestId('impact-view')
    const row = screen.getByTestId('impact-b')
    expect(within(row).getByTestId('impact-numbers').className).toMatch(/basis-full/)
    const hiddenOnPhone = (id: string) => within(row).getByTestId(id).parentElement?.className ?? ''
    expect(hiddenOnPhone('impact-relevant')).toMatch(/max-sm:hidden/)
    expect(hiddenOnPhone('impact-fixed')).toMatch(/max-sm:hidden/)
    expect(hiddenOnPhone('impact-last')).toMatch(/max-sm:hidden/)
    for (const id of ['impact-delivered', 'impact-with', 'impact-missed']) expect(hiddenOnPhone(id)).not.toMatch(/max-sm:hidden/)
    expect(screen.getByTestId('impact-header').className).toMatch(/hidden/)
  })

  it('says since when a note is not used as filler and turns it back on', async () => {
    const user = userEvent.setup()
    renderImpact()
    const c = await screen.findByTestId('impact-c')
    expect(within(c).getByTestId('filler-off')).toHaveTextContent('Not used as filler since 2026-12-01')
    expect(within(screen.getByTestId('impact-a')).queryByTestId('filler-off')).toBeNull()
    await user.click(within(c).getByTestId('filler-on'))
    expect(m.setNoteFiller).toHaveBeenCalledWith('widgets', 'c', true)
  })

  it('says so when no note was delivered', async () => {
    renderImpact({ ...IMPACT, notes: [] })
    expect(await screen.findByTestId('impact-empty')).toBeInTheDocument()
  })
})

describe('sortImpact', () => {
  it('puts notes with no fix round last when sorting by the fix rate, and keeps the title order on ties', () => {
    const rows = [note('x', { fixed_after: { n: 0, m: 0 } }), note('y', { fixed_after: { n: 1, m: 2 } }), note('z', { fixed_after: { n: 2, m: 2 } })]
    expect(sortImpact(rows, 'fixed_after', 'desc').map((r) => r.id)).toEqual(['z', 'y', 'x'])
    expect(sortImpact([note('b'), note('a')], 'delivered', 'desc').map((r) => r.id)).toEqual(['a', 'b'])
  })
})
