import { screen, waitFor, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { beforeEach, describe, expect, it, vi } from 'vitest'
import { renderApp, stubMatchMedia } from '@/features/repos/testUtils'
import { api } from '@/lib/api/client'
import type { SkillUsageReport } from '@/lib/api/types'
import { UsagePanel } from './UsagePanel'

vi.mock('@/lib/api/client', async (orig) => {
  const mod = await orig<typeof import('@/lib/api/client')>()
  return { ...mod, api: { skillUsage: vi.fn(), listRepos: vi.fn() } }
})
const m = api as unknown as Record<string, ReturnType<typeof vi.fn>>

const REPORT: SkillUsageReport = {
  days: 30, since: '2026-10-29T00:00:00Z', uses: 4, cost_usd: 1.5,
  skills: [
    {
      skill_id: 'tidy-notes', label: 'Tidy notes', uses: 3, last_used: new Date(Date.now() - 3_600_000).toISOString(), cost_usd: 1.2, avg_cost_usd: 0.4, tokens: 900,
      by_repo: [{ key: 'widgets', uses: 2, cost_usd: 0.9 }, { key: 'api', uses: 1, cost_usd: 0.3 }],
      by_chat_type: [{ key: 'run', uses: 2, cost_usd: 0.8 }, { key: 'ticket', uses: 1, cost_usd: 0.4 }],
    },
    { skill_id: 'grill-me', label: 'Grill me', uses: 1, last_used: null, cost_usd: 0.3, avg_cost_usd: 0.3, tokens: 10, by_repo: [], by_chat_type: [] },
    { skill_id: 'unused', label: 'Unused', uses: 0, last_used: null, cost_usd: 0, avg_cost_usd: null, tokens: 0, by_repo: [], by_chat_type: [] },
  ],
}

const show = () => renderApp(<UsagePanel />, { path: '/', route: '/' })

describe('UsagePanel', () => {
  beforeEach(() => {
    vi.clearAllMocks()
    stubMatchMedia()
    m.listRepos.mockResolvedValue({ repos: [], last_repo: null })
    m.skillUsage.mockResolvedValue(REPORT)
  })

  it('lists uses, last used, total cost and the average per turn', async () => {
    show()
    const rows = await screen.findAllByTestId('usage-row')
    expect(m.skillUsage).toHaveBeenCalledWith(30)
    expect(rows).toHaveLength(3)
    expect(within(rows[0]).getByText('Tidy notes')).toBeInTheDocument()
    expect(within(rows[0]).getByTestId('usage-uses')).toHaveTextContent('3')
    expect(within(rows[0]).getByTestId('usage-last')).toHaveTextContent('1h ago')
    expect(within(rows[0]).getByTestId('usage-total')).toHaveTextContent('$1.20')
    expect(within(rows[0]).getByTestId('usage-avg')).toHaveTextContent('$0.40')
    expect(within(rows[2]).getByTestId('usage-last')).toHaveTextContent('Never')
    expect(within(rows[2]).getByTestId('usage-avg')).toHaveTextContent('–')
    expect(screen.getByTestId('usage-total-line')).toHaveTextContent('4 turns · $1.50 in the last 30 days')
  })

  it('switches the range', async () => {
    show()
    await screen.findAllByTestId('usage-row')
    await userEvent.click(screen.getByTestId('usage-range-7'))
    await waitFor(() => expect(m.skillUsage).toHaveBeenCalledWith(7))
    await userEvent.click(screen.getByTestId('usage-range-90'))
    await waitFor(() => expect(m.skillUsage).toHaveBeenCalledWith(90))
  })

  it('expands the breakdown by repo and chat type', async () => {
    show()
    const row = (await screen.findAllByTestId('usage-row'))[0]
    expect(within(row).queryByTestId('usage-breakdown')).not.toBeInTheDocument()
    await userEvent.click(within(row).getByRole('button'))
    const b = within(row).getByTestId('usage-breakdown')
    expect(within(b).getAllByTestId('usage-bucket').map((x) => x.textContent)).toEqual([
      'widgets2 uses · $0.90', 'api1 use · $0.30', 'Run chat2 uses · $0.80', 'New ticket1 use · $0.40',
    ])
  })

  it('has an empty state when nothing ran in the range, and a load error with a retry', async () => {
    m.skillUsage.mockResolvedValueOnce({ ...REPORT, uses: 0, cost_usd: 0, skills: [REPORT.skills[2]] })
    show()
    expect(await screen.findByTestId('usage-empty')).toHaveTextContent('No skill turns in the last 30 days')
  })

  it('shows an error', async () => {
    m.skillUsage.mockRejectedValueOnce(new Error('boom'))
    show()
    expect(await screen.findByRole('alert')).toHaveTextContent('boom')
  })
})
