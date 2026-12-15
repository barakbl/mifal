import { render, screen } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { MemoryRouter } from 'react-router'
import { describe, expect, it, vi } from 'vitest'
import type { PlannedOption, StudioJob, StudioState } from '@/lib/api/types'
import { buildProgress, buildTotals, optionCardStatus } from './options'
import { OptionCards } from './OptionCards'
import { deriveSteps, nextAction, type StudioInput } from './studioSteps'

const h = vi.hoisted(() => ({ build: vi.fn() }))
vi.mock('./hooks', () => ({ useBuildOption: () => ({ mutate: h.build, isPending: false }) }))
vi.mock('./DemoFrame', () => ({ DemoFrame: () => <div data-testid="demo-frame" /> }))
vi.mock('@/lib/repo', () => ({ useRepoId: () => 'alpha', repoPath: (r: string, p = '') => `/r/${r}${p}` }))

const job = (over: Partial<StudioJob>): StudioJob => ({
  id: 'j', kind: 'build', status: 'succeeded', model: null, started_at: '2026-12-01T10:00:00Z', ended_at: null, duration_ms: null,
  cost_usd: 1, cap_usd: 5, num_turns: null, prompt_file: null, output_file: null, error: null, option: 'a', ...over,
})
const opts: PlannedOption[] = ['a', 'b', 'c'].map((id) => ({ id, name: `Name ${id}`, direction: `Direction ${id}`, round: 1 }))
const state = (jobs: StudioJob[], built: string[]): StudioState => ({
  status: 'waiting', paused: false, budget_usd: 10, spent_usd: 3, remaining_usd: 7, jobs,
  options: built.map((id) => ({ id, versions: ['v1'] })),
} as unknown as StudioState)
const mount = (s: StudioState, picked: string | null = null, extra: Partial<Parameters<typeof OptionCards>[0]> = {}) =>
  render(<MemoryRouter><OptionCards number={9} state={s} options={opts} picked={picked} picking={false} onPick={() => {}} onRefine={() => {}} {...extra} /></MemoryRouter>)

describe('option card helpers', () => {
  it('status follows the jobs and the versions', () => {
    const jobs = [job({ option: 'a' }), job({ id: 'k', option: 'b', status: 'running', phase: 'working' }), job({ id: 'f', option: 'c', status: 'failed' })]
    expect(optionCardStatus(jobs, 'a', ['v1'])).toBe('built')
    expect(optionCardStatus(jobs, 'b', [])).toBe('building')
    expect(optionCardStatus(jobs, 'c', [])).toBe('failed')
    expect(optionCardStatus([], 'd', [], true)).toBe('waiting')
    expect(optionCardStatus([], 'd', [])).toBe('idle')
  })
  it('a finished build whose screenshots run is still building', () => {
    expect(optionCardStatus([job({ phase: 'screenshots' })], 'a', [])).toBe('building')
  })
  it('progress follows the phase', () => {
    expect(buildProgress(null)).toBe(0)
    expect(buildProgress({ phase: 'working', status: 'running' })).toBeLessThan(buildProgress({ phase: 'screenshots', status: 'running' }))
    expect(buildProgress({ phase: 'done', status: 'succeeded' })).toBe(1)
  })
  it('totals sum the newest build of each option', () => {
    const jobs = [job({ id: '1', cost_usd: 9, cap_usd: 9 }), job({ id: '2', cost_usd: 1.5, cap_usd: 4 }), job({ id: '3', option: 'b', cost_usd: 0.25, cap_usd: 4 })]
    expect(buildTotals(jobs, ['a', 'b', 'c'])).toEqual({ cost: 1.75, cap: 8 })
  })
})

describe('next action hints', () => {
  const base: StudioInput = {
    briefApproved: true, openQuestions: 0, planned: true, built: 2, failed: 1, hasOption: false, busy: false,
    screensDone: 0, screensTotal: 0, noShot: 0, openChanges: 0,
  }
  it('asks for a pick and mentions the failed option', () => {
    const n = nextAction(deriveSteps(base), base)
    expect(n.title).toBe('Pick one of the 2 built options')
    expect(n.hint).toContain('retry the failed option')
  })
  it('asks to retry when nothing is built', () => {
    const i = { ...base, built: 0 }
    expect(nextAction(deriveSteps(i), i).title).toBe('Retry the failed build')
  })
})

describe('OptionCards', () => {
  it('shows progress and totals while building, and a waiting card', () => {
    mount(state([job({ id: 'k', option: 'b', status: 'running', phase: 'screenshots', cost_usd: 2 }), job({ option: 'a' })], ['a']))
    expect(screen.getByTestId('option-status-a')).toHaveTextContent('Built')
    expect(screen.getByTestId('option-status-b')).toHaveTextContent('Building')
    expect(screen.getByTestId('option-status-c')).toHaveTextContent('Waiting')
    expect(screen.getByTestId('build-progress-b')).toHaveTextContent('Taking screenshots')
    expect(screen.getByTestId('build-totals')).toHaveTextContent('Cost so far')
  })
  it('a failed build says why, and retry starts it again without touching the others', async () => {
    mount(state([job({ option: 'a' }), job({ id: 'f', option: 'c', status: 'failed', error: 'it timed out', cost_usd: 0.4, cap_usd: 3 })], ['a']))
    const card = screen.getByTestId('option-card-c')
    expect(card).toHaveTextContent('No demo: the build stopped')
    expect(card).toHaveTextContent('it timed out')
    await userEvent.click(screen.getByTestId('option-retry-c'))
    expect(h.build).toHaveBeenCalledTimes(1)
    expect(screen.getByTestId('option-pick-a')).toBeEnabled()
  })
  it('pick calls back; once picked the card says so and offers Refine', async () => {
    const onPick = vi.fn()
    const onRefine = vi.fn()
    const s = state(['a', 'b'].map((o) => job({ id: o, option: o })), ['a', 'b'])
    const { unmount } = mount(s, null, { onPick })
    await userEvent.click(screen.getByTestId('option-pick-b'))
    expect(onPick).toHaveBeenCalledWith('b')
    unmount()
    mount(s, 'b', { onRefine })
    expect(screen.getByTestId('option-picked-b')).toBeInTheDocument()
    expect(screen.getByTestId('option-notpicked-a')).toHaveTextContent('Not picked')
    await userEvent.click(screen.getByTestId('option-refine'))
    expect(onRefine).toHaveBeenCalled()
  })
  it('a built option whose later change failed keeps its demo and says the change failed', () => {
    mount(state([job({ option: 'a' }), job({ id: 'f', option: 'a', kind: 'apply', status: 'failed', error: 'boom' })], ['a']))
    expect(screen.getByTestId('option-card-a')).toHaveTextContent('The last change failed')
    expect(screen.getByTestId('option-card-a')).not.toHaveTextContent('No demo')
  })
  it('keeps "Rebuild options from brief" and the brief-changed notice', () => {
    const s = state(['a', 'b'].map((o) => job({ id: o, option: o })), ['a', 'b'])
    const { unmount } = mount(s)
    expect(screen.getByTestId('rebuild-options')).toBeInTheDocument()
    expect(screen.queryByTestId('brief-changed-note')).toBeNull()
    unmount()
    mount(s, null, { briefChanged: true })
    expect(screen.getByTestId('brief-changed-note')).toBeInTheDocument()
  })
})
