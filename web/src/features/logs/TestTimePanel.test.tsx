import { screen } from '@testing-library/react'
import { beforeEach, describe, expect, it, vi } from 'vitest'
import { renderApp, stubMatchMedia } from '@/features/repos/testUtils'
import { api } from '@/lib/api/client'
import type { TestTime } from '@/lib/api/types'
import { TestTimePanel, fmtSeconds } from './TestTimePanel'

vi.mock('@/lib/api/client', async (orig) => {
  const mod = await orig<typeof import('@/lib/api/client')>()
  return { ...mod, api: { listRepos: vi.fn(), getTestTime: vi.fn() } }
})
const m = api as unknown as Record<string, ReturnType<typeof vi.fn>>

const data = (over: Partial<TestTime> = {}): TestTime => ({
  totals: [
    { sha: 'a'.repeat(40), short_sha: 'aaaaaaa', at: '2026-11-20T10:00:00Z', seconds: 194 },
    { sha: 'b'.repeat(40), short_sha: 'bbbbbbb', at: '2026-11-27T10:00:00Z', seconds: 651 },
  ],
  slowest: [{ file: 'tests/test_engine.py', seconds: 120, delta_s: null }, { file: 'tests/test_api.py', seconds: 80, delta_s: null }],
  growth: [{ file: 'tests/test_engine.py', seconds: 120, delta_s: 45 }],
  check: null,
  ...over,
})

function renderPanel() {
  return renderApp(<TestTimePanel />, { path: '/r/widgets/logs', route: '/r/:repo/logs' })
}

describe('TestTimePanel', () => {
  beforeEach(() => {
    vi.clearAllMocks()
    stubMatchMedia()
    m.listRepos.mockResolvedValue({ repos: [], last_repo: null })
  })

  it('shows the empty state when CI has reported nothing', async () => {
    m.getTestTime.mockResolvedValue({ totals: [], slowest: [], growth: [], check: null })
    renderPanel()
    expect(await screen.findByTestId('test-time-empty')).toHaveTextContent('No CI test times yet')
    expect(screen.queryByTestId('test-time-chart')).toBeNull()
  })

  it('shows the total over time, the slowest files and the growth', async () => {
    m.getTestTime.mockResolvedValue(data())
    renderPanel()
    expect(await screen.findByTestId('test-time-chart')).toHaveTextContent('10 min 51 s')
    const slow = screen.getAllByTestId('test-time-slowest-row')
    expect(slow).toHaveLength(2)
    expect(slow[0]).toHaveTextContent('tests/test_engine.py')
    expect(slow[0]).toHaveTextContent('2 min')
    expect(screen.getByTestId('test-time-growth-row')).toHaveTextContent('+45 s')
  })

  it('says so when nothing grew', async () => {
    m.getTestTime.mockResolvedValue(data({ growth: [] }))
    renderPanel()
    expect(await screen.findByTestId('test-time-growth')).toHaveTextContent('Nothing grew yet.')
  })

  it('shows the Run tests duration next to its timeout, amber when the timeout is over 10 times too large', async () => {
    m.getTestTime.mockResolvedValue(data({ check: { name: 'Run tests', duration_s: 183, timeout_s: 6000 } }))
    renderPanel()
    const hint = await screen.findByTestId('test-time-check')
    expect(hint).toHaveTextContent('Run tests took 3 min 3 s of a 6,000 s timeout')
    expect(hint).toHaveAttribute('data-loose', 'true')
  })

  it('does not warn about a timeout that is close to the duration', async () => {
    m.getTestTime.mockResolvedValue(data({ check: { name: 'Run tests', duration_s: 300, timeout_s: 600 } }))
    renderPanel()
    expect(await screen.findByTestId('test-time-check')).toHaveAttribute('data-loose', 'false')
  })

  it('shows an error with a retry', async () => {
    m.getTestTime.mockRejectedValue(new Error('boom'))
    renderPanel()
    expect(await screen.findByTestId('test-time-error')).toBeInTheDocument()
  })

  it('formats seconds', () => {
    expect([fmtSeconds(34), fmtSeconds(60), fmtSeconds(651), fmtSeconds(3900)]).toEqual(['34 s', '1 min', '10 min 51 s', '1 h 5 min'])
  })

  it('shows a skeleton while loading', async () => {
    m.getTestTime.mockReturnValue(new Promise(() => {}))
    renderPanel()
    expect(await screen.findByTestId('test-time-skeleton')).toHaveAttribute('aria-busy', 'true')
  })

  it('asks for a second commit when there is only one total', async () => {
    m.getTestTime.mockResolvedValue(data({ totals: [data().totals[0]], growth: [] }))
    renderPanel()
    expect(await screen.findByTestId('test-time-growth')).toHaveTextContent('Needs a second commit to compare.')
    expect(screen.getByTestId('test-time-chart').querySelector('circle')).not.toBeNull()
  })

  it('labels the chart with its peak and a screen reader summary', async () => {
    const t = (sha: string, day: string, seconds: number) => ({ sha: sha.repeat(40), short_sha: sha.repeat(7), at: `2026-11-${day}T10:00:00Z`, seconds })
    m.getTestTime.mockResolvedValue(data({ totals: [t('a', '20', 100), t('b', '21', 900), t('c', '22', 200)] }))
    renderPanel()
    expect(await screen.findByTestId('test-time-max')).toHaveTextContent('15 min')
    expect(screen.getByTestId('test-time-summary')).toHaveTextContent(/highest 15 min on Nov 21/)
    expect(screen.getByRole('img')).toHaveAccessibleName(expect.stringContaining('highest 15 min'))
  })
})
