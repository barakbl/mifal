import { screen } from '@testing-library/react'
import { beforeEach, describe, expect, it, vi } from 'vitest'
import { brainStats } from '@/features/dashboard/brainFixtures'
import { renderWithProviders } from '@/features/runs/testUtils'
import { api } from '@/lib/api/client'
import { BrainHistory } from './BrainHistory'

vi.mock('@/lib/api/client', async (orig) => {
  const mod = await orig<typeof import('@/lib/api/client')>()
  return { ...mod, api: { getDashboardBrain: vi.fn() } }
})
const get = api.getDashboardBrain as unknown as ReturnType<typeof vi.fn>

const params = (q: string) => new URLSearchParams(q)
const Q = 'view=history&list=entered.judge&from=2026-12-16T00:00:00%2B00:00&to=2026-12-23T00:00:00%2B00:00&tz=UTC&repos=alpha,beta'

beforeEach(() => vi.resetAllMocks())

describe('BrainHistory', () => {
  it('asks for the one list with the same window and repos, and shows its rows', async () => {
    get.mockResolvedValue(brainStats({ 'entered.judge': 2 }, {
      items: [
        { repo: 'alpha', id: 'repos/o/a/gotchas/x', title: 'X gotcha', at: '2026-12-18T10:00:00Z', reason: 'out_of_date', exists: true },
        { repo: 'alpha', id: 'repos/o/a/gotchas/y', title: 'Y gone', at: '2026-12-17T10:00:00Z', reason: null, exists: false },
      ],
    }))
    renderWithProviders(<BrainHistory params={params(Q)} />)
    expect(await screen.findByRole('heading', { name: 'Let in by the judge' })).toBeInTheDocument()
    expect(get).toHaveBeenCalledWith(expect.objectContaining({ list: 'entered.judge', repo: ['alpha', 'beta'], tz: 'UTC', from: '2026-12-16T00:00:00+00:00', to: '2026-12-23T00:00:00+00:00' }))
    expect(await screen.findByTestId('brain-history-count')).toHaveTextContent('2 rows')
    const rows = screen.getAllByTestId('brain-history-item')
    expect(rows).toHaveLength(2)
    expect(rows[0]).toHaveTextContent('out of date')
    expect(screen.getByRole('link', { name: 'X gotcha' }).getAttribute('href')).toContain('/r/alpha/knowledge?view=map&note=')
    expect(screen.queryByRole('link', { name: 'Y gone' })).toBeNull() // the note is not in the vault now
    expect(screen.getByTestId('brain-history-back')).toHaveAttribute('href', '/dashboard')
  })

  it('an empty list and a list that was not recorded say so', async () => {
    get.mockResolvedValue(brainStats({ 'entered.judge': 0 }, { items: [] }))
    const first = renderWithProviders(<BrainHistory params={params(Q)} />)
    expect(await screen.findByTestId('brain-history-empty')).toBeInTheDocument()
    first.unmount()
    get.mockResolvedValue(brainStats({ 'entered.judge': null }, { items: [] }))
    renderWithProviders(<BrainHistory params={params(Q)} />)
    expect(await screen.findByTestId('brain-history-unrecorded')).toBeInTheDocument()
  })

  it('a list that cannot load offers a retry', async () => {
    get.mockRejectedValue(new Error('boom'))
    renderWithProviders(<BrainHistory params={params(Q)} />)
    expect(await screen.findByTestId('brain-history-error')).toHaveTextContent('boom')
  })
})
