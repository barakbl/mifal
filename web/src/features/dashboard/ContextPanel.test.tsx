import { screen, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { beforeEach, describe, expect, it, vi } from 'vitest'
import { renderWithProviders } from '@/features/runs/testUtils'
import { api } from '@/lib/api/client'
import type { RepoContextStats } from '@/lib/api/types'
import { ContextPanel } from './ContextPanel'

vi.mock('@/lib/api/client', async (orig) => {
  const mod = await orig<typeof import('@/lib/api/client')>()
  return { ...mod, api: { getRepoContext: vi.fn() } }
})
const getRepoContext = api.getRepoContext as unknown as ReturnType<typeof vi.fn>

const stats: RepoContextStats = {
  days: 30, warn_prompt_tokens: 20000,
  roles: [
    { role: 'coder', steps: 12, median_start: 14000, median_peak: 83000 },
    { role: 'planner', steps: 5, median_start: 9000, median_peak: 31000 },
  ],
  sections: [
    { role: 'coder', id: 'brain', title: 'Brain briefing', median: 4200, points: [{ day: '2026-12-01', tokens: 3000 }, { day: '2026-12-08', tokens: 5000 }] },
    { role: 'coder', id: 'step', title: 'Your step', median: 300, points: [{ day: '2026-12-01', tokens: 300 }] },
  ],
}

beforeEach(() => vi.resetAllMocks())

describe('ContextPanel', () => {
  it('shows the median start and peak by role and the sections that have history', async () => {
    getRepoContext.mockResolvedValue(stats)
    renderWithProviders(<ContextPanel repo="test" />)
    const rows = within(await screen.findByTestId('context-roles')).getAllByRole('row')
    expect(rows[1]).toHaveTextContent('coder1214k83k')
    expect(rows[2]).toHaveTextContent('planner')
    const sections = within(screen.getByTestId('context-sections')).getAllByRole('listitem')
    expect(sections).toHaveLength(1) // a section with one day of data has no line yet
    expect(sections[0]).toHaveTextContent('Brain briefing')
    expect(sections[0]).toHaveTextContent('4.2k')
  })
  it('says there is no data yet', async () => {
    getRepoContext.mockResolvedValue({ ...stats, roles: [], sections: [] })
    renderWithProviders(<ContextPanel repo="test" />)
    expect(await screen.findByTestId('context-panel-empty')).toBeInTheDocument()
  })
  it('says it could not load, and Retry fetches again', async () => {
    getRepoContext.mockRejectedValueOnce(new Error('offline')).mockResolvedValue(stats)
    renderWithProviders(<ContextPanel repo="test" />)
    const err = await screen.findByTestId('context-panel-error')
    expect(err).toHaveTextContent('Could not load context')
    await userEvent.click(within(err).getByRole('button', { name: 'Retry' }))
    expect(await screen.findByTestId('context-roles')).toBeInTheDocument()
    expect(getRepoContext).toHaveBeenCalledTimes(2)
  })
})
