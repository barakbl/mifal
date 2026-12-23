import { act, cleanup, screen, waitFor } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { api } from '@/lib/api/client'
import type { JobStep, JobTracePage, StudioJob } from '@/lib/api/types'
import { renderWithProviders } from '@/features/runs/testUtils'
import { landedLine, Working } from './Working'
import { ago, usually } from './workingFormat'

vi.mock('@/lib/api/client', async (orig) => {
  const mod = await orig<typeof import('@/lib/api/client')>()
  return { ...mod, api: { getJobTrace: vi.fn() } }
})
const m = api as unknown as Record<string, ReturnType<typeof vi.fn>>

const T0 = Date.parse('2026-01-01T10:00:00Z')
const at = (secs: number) => new Date(T0 + secs * 1000).toISOString()
const step = (seq: number, label: string, secs: number, over: Partial<JobStep> = {}): JobStep => ({
  seq, ts: at(secs), tool: 'Edit', kind: 'edit', target: null, label, selfcheck: false, ...over,
})
const job = (over: Partial<StudioJob> = {}): StudioJob => ({
  id: 'j3', kind: 'build', status: 'running', model: null, started_at: at(0), ended_at: null, duration_ms: null, cost_usd: 0, cap_usd: 2,
  num_turns: null, prompt_file: null, output_file: null, error: null, phase: 'working', phase_at: at(0), last_activity_at: null, ...over,
})
const trace = (over: Partial<JobTracePage> = {}): JobTracePage => ({
  steps: [step(0, 'Reading styles.css', 10, { kind: 'read', tool: 'Read' }), step(1, 'Editing app.js', 12)], next_offset: 2, done: false,
  counts: { edits: 31, reads: 4, commands: 0, other: 0 }, latest: step(1, 'Editing app.js', 12), ...over,
})

function show(j: StudioJob, what = 'Building…') {
  renderWithProviders(<Working number={7} job={j} what={what} />)
}

beforeEach(() => {
  vi.useFakeTimers({ toFake: ['Date', 'setInterval', 'clearInterval'] })
  vi.setSystemTime(T0 + 65_000)
  m.getJobTrace.mockReset()
  m.getJobTrace.mockResolvedValue(trace())
})
afterEach(() => vi.useRealTimers())

describe('Working', () => {
  it('shows the phase, a ticking elapsed time and the usual duration', async () => {
    show(job({ typical_s: [300, 480] }))
    expect(screen.getByTestId('design-working-phase')).toHaveTextContent('Working on the demo · 1m05s (usually 5–8 min)')
    act(() => { vi.advanceTimersByTime(3000) })
    expect(screen.getByTestId('design-working-phase')).toHaveTextContent('1m08s')
    await screen.findByTestId('design-working-steps-toggle')
  })

  it('shows no hint without history', async () => {
    show(job({ typical_s: null }))
    expect(screen.getByTestId('design-working-phase')).not.toHaveTextContent('usually')
    await screen.findByTestId('design-working-steps-toggle')
  })

  it('names the phase of the self-check and the screenshots', () => {
    show(job({ phase: 'screenshots' }))
    expect(screen.getByTestId('design-working-phase')).toHaveTextContent('Taking screenshots')
  })

  it('says when the last step was and the latest step with its counts, steps collapsed', async () => {
    show(job({ last_activity_at: at(61) }))
    expect(screen.getByTestId('design-working-last')).toHaveTextContent('Last step 4 s ago')
    const toggle = await screen.findByTestId('design-working-steps-toggle')
    expect(toggle).toHaveTextContent('Editing app.js')
    expect(toggle).toHaveTextContent('31 edits, 4 reads')
    expect(toggle).toHaveAttribute('aria-expanded', 'false')
    expect(screen.queryByTestId('design-working-steps')).toBeNull()
    expect(screen.queryByTestId('design-working-stale')).toBeNull()
  })

  it('lists the recent steps when expanded', async () => {
    show(job({ last_activity_at: at(61) }))
    await userEvent.setup({ advanceTimers: (ms) => vi.advanceTimersByTime(ms) }).click(await screen.findByTestId('design-working-steps-toggle'))
    const list = screen.getByTestId('design-working-steps')
    expect(list).toHaveTextContent('Editing app.js')
    expect(list).toHaveTextContent('Reading styles.css')
    expect(list.className).toContain('max-h-48')
  })

  it('says nothing for a quiet agent that may be thinking, warns calmly after five quiet minutes, and it is not an alert', async () => {
    vi.setSystemTime(T0 + 61_000 + 180_000)
    show(job({ last_activity_at: at(61) }))
    expect(screen.queryByTestId('design-working-stale')).toBeNull() // 3 min of thinking is not stuck
    cleanup()
    vi.setSystemTime(T0 + 61_000 + 360_000)
    show(job({ last_activity_at: at(61) }))
    const note = screen.getByTestId('design-working-stale')
    expect(note).toHaveTextContent('No activity for 6 min. The agent may be thinking')
    expect(note).not.toHaveAttribute('role', 'alert')
    await screen.findByTestId('design-working-steps-toggle')
  })

  it('drops "so far" while the cost is unknown and shows it once there is one', async () => {
    show(job({ cost_usd: 0 }))
    expect(screen.getByTestId('design-working-last')).toHaveTextContent('up to $2.00')
    expect(screen.getByTestId('design-working-last')).not.toHaveTextContent('so far')
    await screen.findByTestId('design-working-steps-toggle')
  })

  it('shows the cost so far when the job has one', async () => {
    show(job({ cost_usd: 0.55 }))
    expect(screen.getByTestId('design-working-last')).toHaveTextContent('$0.55 so far, up to $2.00')
    await screen.findByTestId('design-working-steps-toggle')
  })

  it('says how many changes an apply carries', async () => {
    show(job({ kind: 'apply', applying: 15, version: 'v2' }), 'Applying changes into v2…')
    expect(screen.getByText('Applying 15 changes into v2…')).toBeInTheDocument()
    await screen.findByTestId('design-working-steps-toggle')
  })

  it('has no steps line before the trace has a step', async () => {
    m.getJobTrace.mockResolvedValue(trace({ steps: [], latest: null, counts: { edits: 0, reads: 0, commands: 0, other: 0 } }))
    show(job())
    await waitFor(() => expect(m.getJobTrace).toHaveBeenCalled())
    expect(screen.queryByTestId('design-working-steps-toggle')).toBeNull()
    expect(screen.getByTestId('design-working-last')).toHaveTextContent('No step yet')
  })
})

describe('formatting', () => {
  it('ago and usually', () => {
    expect(ago(4000)).toBe('4 s ago')
    expect(ago(180_000)).toBe('3 min ago')
    expect(usually([300, 480])).toBe('usually 5–8 min')
    expect(usually([300, 310])).toBe('usually about 5 min')
    expect(usually([20, 60])).toBe('usually about a minute')
    expect(usually(null)).toBeNull()
  })
})

describe('Working: failures and what landed (#768)', () => {
  it('says the steps are unavailable when the trace fails', async () => {
    m.getJobTrace.mockRejectedValue(new Error('boom'))
    show(job())
    expect(await screen.findByTestId('design-working-steps-unavailable')).toBeInTheDocument()
    expect(screen.queryByTestId('design-working-steps-toggle')).toBeNull()
  })

  it('counts the changes of an apply job that are applied in its version', () => {
    const ended = job({ kind: 'apply', status: 'done' as StudioJob['status'], applying: 3, version: 'v2' })
    expect(landedLine(ended, [{ applied_in: 'v2' }, { applied_in: 'v2' }, { applied_in: 'v1' }, { applied_in: null }])).toBe('2 of 3 changes landed')
    expect(landedLine({ ...ended, applying: 1 }, [{ applied_in: 'v2' }])).toBe('1 of 1 change landed')
    expect(landedLine({ ...ended, status: 'running' }, [])).toBeNull()
    expect(landedLine(job({ kind: 'build' }), [])).toBeNull()
  })
})
