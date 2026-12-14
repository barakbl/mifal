import { act, screen, waitFor, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { beforeEach, describe, expect, it, vi } from 'vitest'
import { renderApp, stubMatchMedia } from '@/features/repos/testUtils'
import { api } from '@/lib/api/client'
import type { PhaseStat, TimeReport } from '@/lib/api/types'
import { readFileSync } from 'node:fs'
import { resolve } from 'node:path'
import TimeReportPage, { PHASE_COLORS, fmtMs } from './TimeReportPage'

vi.mock('@/components/site-header', () => ({ SiteHeader: () => null }))
vi.mock('@/lib/api/client', async (orig) => {
  const mod = await orig<typeof import('@/lib/api/client')>()
  return { ...mod, api: { getTimeReport: vi.fn(), listRepos: vi.fn(), getAttention: vi.fn() } }
})
const m = api as unknown as Record<string, ReturnType<typeof vi.fn>>

const phase = (id: string, label: string, group: string, total: number, share: number, over = 0): PhaseStat => ({
  id, label, group, total_ms: total, median_ms: Math.round(total / 2), share, high_load_tickets: over,
})

const report = (over: Partial<TimeReport> = {}): TimeReport => ({
  last: 20,
  repos: ['test'],
  phases: [
    phase('coding', 'Coding', 'run', 600_000, 0.4),
    phase('test_wait', 'Waiting for a check slot', 'wait', 300_000, 0.2),
    phase('tests', 'Tests', 'check', 600_000, 0.4, 1),
  ],
  tickets: [
    { repo: 'test', repo_name: 'Test', number: 5, title: 'Add export', url: null, pr: 105, merged_at: null, total_ms: 900_000, phases: { coding: 300_000, tests: 600_000 }, high_load: ['tests'] },
    { repo: 'test', repo_name: 'Test', number: 6, title: 'Fix login', url: null, pr: 106, merged_at: null, total_ms: 600_000, phases: { coding: 300_000, test_wait: 300_000 }, high_load: [] },
  ],
  total_ms: 1_500_000,
  throughput: { days: 7, merged: 14, per_hour: 0.083, per_day: 2, series: [] },
  summary: 'Tests took 40% of the time; coding 40%; waiting for a check slot 20%.',
  ...over,
})

beforeEach(() => {
  vi.resetAllMocks()
  stubMatchMedia()
  m.listRepos.mockResolvedValue({ repos: [] })
  m.getAttention.mockResolvedValue({ items: [], counts: { total: 0, by_kind: {}, by_repo: {} } })
})

const open = (qs = '') => renderApp(<TimeReportPage />, { path: `/time${qs}`, route: '/time' })

describe('TimeReportPage', () => {
  it('formats durations', () => {
    expect([fmtMs(0), fmtMs(42_000), fmtMs(125_000), fmtMs(3_900_000)]).toEqual(['–', '42s', '2m 05s', '1h 05m'])
  })

  it('shows a skeleton, then the sentence, throughput, a stacked bar per ticket and the phase table', async () => {
    m.getTimeReport.mockReturnValue(new Promise(() => {}))
    const { unmount } = open()
    expect(screen.getByTestId('time-skeleton')).toBeInTheDocument()
    unmount()
    m.getTimeReport.mockResolvedValue(report())
    open()
    expect(await screen.findByTestId('time-summary')).toHaveTextContent('Tests took 40% of the time')
    expect(screen.getByTestId('tp-merged')).toHaveTextContent('14')
    expect(screen.getByTestId('tp-day')).toHaveTextContent('2.0')
    const rows = screen.getAllByTestId('time-ticket')
    expect(rows).toHaveLength(2)
    expect(within(rows[0]).getAllByTestId(/^seg-/).map((e) => e.dataset.testid)).toEqual(['seg-coding', 'seg-tests'])
    expect(within(rows[0]).getByTestId('seg-tests').closest('[data-hint]')).toHaveAccessibleDescription(expect.stringContaining('above the core count'))
    const table = screen.getByTestId('time-phases')
    expect(within(table).getByText('Waiting for a check slot')).toBeInTheDocument()
    expect(within(table).getAllByText('10m 00s').length).toBeGreaterThan(0)
    expect(screen.getByLabelText('Ran above the core count in 1 ticket')).toBeInTheDocument()
    expect(m.getTimeReport).toHaveBeenCalledWith({ repo: [], last: 20 })
  })

  it('asks for the repo and the count in the URL', async () => {
    m.getTimeReport.mockResolvedValue(report())
    const user = userEvent.setup()
    open('?repo=test&last=50')
    await screen.findByTestId('time-summary')
    expect(m.getTimeReport).toHaveBeenCalledWith({ repo: ['test'], last: 50 })
    await user.selectOptions(screen.getByLabelText('How many tickets'), '10')
    await waitFor(() => expect(m.getTimeReport).toHaveBeenLastCalledWith({ repo: ['test'], last: 10 }))
  })

  it('has a repo select that sets the repo in the URL', async () => {
    m.listRepos.mockResolvedValue({ repos: [{ id: 'test', name: 'Test' }, { id: 'other', name: 'Other' }] })
    m.getTimeReport.mockResolvedValue(report())
    const user = userEvent.setup()
    open()
    await user.selectOptions(await screen.findByTestId('time-repo'), 'other')
    await waitFor(() => expect(m.getTimeReport).toHaveBeenLastCalledWith({ repo: ['other'], last: 20 }))
    expect(screen.getByTestId('time-repo')).toHaveValue('other')
  })

  it('shows an empty state with no merged tickets', async () => {
    m.getTimeReport.mockResolvedValue(report({ tickets: [], phases: [], summary: '', total_ms: 0 }))
    open()
    expect(await screen.findByTestId('time-empty')).toBeInTheDocument()
  })

  it('shows an error with a retry', async () => {
    m.getTimeReport.mockRejectedValueOnce(new Error('boom')).mockResolvedValue(report())
    const user = userEvent.setup()
    open()
    expect(await screen.findByTestId('time-error')).toHaveTextContent('boom')
    await user.click(screen.getByRole('button', { name: /retry/i }))
    expect(await screen.findByTestId('time-summary')).toBeInTheDocument()
  })

  it('keeps the old report on screen while a new Last N loads', async () => {
    m.getTimeReport.mockResolvedValueOnce(report()).mockReturnValue(new Promise(() => {}))
    const user = userEvent.setup()
    open()
    await screen.findByTestId('time-summary')
    await user.selectOptions(screen.getByLabelText('How many tickets'), '10')
    await waitFor(() => expect(m.getTimeReport).toHaveBeenLastCalledWith({ repo: [], last: 10 }))
    expect(screen.getByTestId('time-summary')).toBeInTheDocument()
    expect(screen.queryByTestId('time-skeleton')).toBeNull()
    expect(screen.getByTestId('time-summary').closest('[aria-busy]')).toHaveAttribute('aria-busy', 'true')
  })

  it('tells when a refresh failed and keeps the last report, with a retry', async () => {
    m.getTimeReport.mockResolvedValueOnce(report()).mockRejectedValueOnce(new Error('boom')).mockResolvedValue(report())
    const user = userEvent.setup()
    const { qc } = open()
    await screen.findByTestId('time-summary')
    void act(() => qc.invalidateQueries({ queryKey: ['time-report'] }))
    const notice = await screen.findByTestId('time-refresh-error')
    expect(notice).toHaveTextContent('Couldn’t refresh the time report')
    expect(screen.getByTestId('time-summary')).toBeInTheDocument()
    await user.click(within(notice).getByRole('button', { name: /retry/i }))
    await waitFor(() => expect(screen.queryByTestId('time-refresh-error')).toBeNull())
  })

  it('takes its phase colours from CSS variables that exist in light and dark', () => {
    const css = readFileSync(resolve(process.cwd(), 'src/index.css'), 'utf8')
    const light = css.slice(css.indexOf(':root {'), css.indexOf('.dark {'))
    const dark = css.slice(css.indexOf('.dark {'))
    for (const [id, v] of Object.entries(PHASE_COLORS)) {
      expect(v).toBe(`var(--phase-${id})`)
      expect(light).toContain(`--phase-${id}:`)
      expect(dark).toContain(`--phase-${id}:`)
    }
    expect(light).toContain('--phase-other:')
  })
})
