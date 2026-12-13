import { screen, waitFor, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { beforeEach, describe, expect, it, vi } from 'vitest'
import { api } from '@/lib/api/client'
import { buildPhase6Run, diffPatch, events, stepDetail } from './fixtures'
import { RunView } from './RunView'
import { renderWithProviders } from './testUtils'
import { buildFlow } from './lib/model'
import { toast } from 'sonner'
import type { RunDetail } from '@/lib/api/types'

vi.mock('@/lib/api/client', async (orig) => {
  const mod = await orig<typeof import('@/lib/api/client')>()
  return {
    ...mod,
    api: {
      getRun: vi.fn(), listRuns: vi.fn(), getRunEvents: vi.fn(), getStep: vi.fn(), getTrace: vi.fn(), getStepFile: vi.fn(), getSetupLog: vi.fn(), retryRetro: vi.fn(),
      cancelIssue: vi.fn(), retryIssue: vi.fn(), getWorkflowBoard: vi.fn(), listWorkflows: vi.fn(), listWorkflowTypes: vi.fn(),
    },
  }
})
vi.mock('sonner', () => ({ toast: { success: vi.fn(), error: vi.fn(), info: vi.fn(), message: vi.fn() } }))
vi.mock('@/lib/api/events', () => ({ onTrace: () => () => {} }))
const m = api as unknown as Record<string, ReturnType<typeof vi.fn>>

function setup(detail: RunDetail = buildPhase6Run()) {
  m.getRun.mockResolvedValue(detail)
  m.listRuns.mockResolvedValue([])
  m.getRunEvents.mockResolvedValue(events)
  m.getStep.mockImplementation(async (_r: string, _t: string, _s: number, id: string) => stepDetail(detail.record.steps.find((s) => s.id === id)!, { diff_files: [{ path: '.mifal/checks/run-tests.sh', additions: 1, deletions: 1 }] }))
  m.getStepFile.mockImplementation(async (_r: string, _t: string, _s: number, _id: string, name: string) => (name === 'diff.patch' ? diffPatch : 'log'))
  m.getSetupLog.mockResolvedValue('added 120 packages\n')
  renderWithProviders(<RunView ticket="42" seq={2} onSelectSeq={vi.fn()} />)
}
const row = async (id: string) => (await screen.findAllByTestId('step-row')).find((r) => r.getAttribute('data-step') === id)!

beforeEach(() => {
  vi.resetAllMocks()
  window.history.replaceState(null, '', '/')
})

describe('setup row', () => {
  it('shows status, command and duration, and loads setup.log on demand', async () => {
    setup()
    const el = await screen.findByTestId('setup-row')
    expect(el).toHaveTextContent('Installed')
    expect(within(el).getByTestId('setup-command')).toHaveTextContent('npm ci')
    expect(el).toHaveTextContent('12s')
    expect(m.getSetupLog).not.toHaveBeenCalled()
    await userEvent.click(within(el).getByTestId('setup-toggle'))
    expect(await screen.findByText(/added 120 packages/)).toBeInTheDocument()
    expect(m.getSetupLog).toHaveBeenCalledWith('test', '42', 2)
  })

  it('opens the log of a failed setup right away and is absent without setup', async () => {
    setup(buildPhase6Run({ setup: { status: 'fail', command: 'npm ci', exit_code: 1, started_at: null, duration_ms: 3000, log: 'setup.log', summary: 'exit 1' } }))
    expect(await screen.findByText(/added 120 packages/)).toBeInTheDocument()
    expect(screen.getByTestId('setup-row')).toHaveAttribute('data-status', 'fail')
  })

  it('renders nothing for runs without setup', async () => {
    setup(buildPhase6Run({ setup: null }))
    await screen.findAllByTestId('step-row')
    expect(screen.queryByTestId('setup-row')).toBeNull()
  })
})

describe('check steps', () => {
  it('shows the environment badge, source and baseline line', async () => {
    setup()
    const r = await row('03-run-tests')
    expect(within(r).getByTestId('failure-category')).toHaveTextContent('Environment')
    expect(within(r).getByTestId('check-source')).toHaveTextContent('Test · profile')
    await userEvent.click(within(r).getByTestId('step-toggle'))
    expect(await within(r).findByTestId('baseline-line')).toHaveTextContent('On main (abc1234): failed')
  })

  it('shows "Already failing on <base>" for preexisting failures', async () => {
    const d = buildPhase6Run({ base_branch: 'develop' })
    d.record.steps[2] = { ...d.record.steps[2], failure_category: 'preexisting' }
    setup(d)
    expect(within(await row('03-run-tests')).getByTestId('failure-category')).toHaveTextContent('Already failing on develop')
  })

  it('lists the new failures and the ones already failing on the base', async () => {
    const d = buildPhase6Run({ base_branch: 'develop' })
    d.record.steps[2] = {
      ...d.record.steps[2], failure_category: 'preexisting',
      new_failed_tests: ['tests/test_a.py::test_new'], base_failed_tests: ['tests/test_b.py::test_old'],
    }
    setup(d)
    const r = await row('03-run-tests')
    await userEvent.click(within(r).getByTestId('step-toggle'))
    expect(await within(r).findByTestId('new-failures')).toHaveTextContent('tests/test_a.py::test_new')
    expect(within(r).getByTestId('base-failures')).toHaveTextContent('Already failing on develop')
    expect(within(r).getByTestId('base-failures')).toHaveTextContent('tests/test_b.py::test_old')
  })

  it('styles a skipped check and shows its summary', async () => {
    setup()
    const r = await row('06-lint')
    await userEvent.click(within(r).getByTestId('step-toggle'))
    expect(await within(r).findByTestId('check-skipped')).toHaveTextContent('Skipped: No lint command in this repo')
    expect(r.querySelector('.border-dashed')).not.toBeNull()
  })
})

describe('repair step', () => {
  it('shows diagnosis, fix, script diff, env names and learnings', async () => {
    setup()
    const r = await row('04-repair-run-tests')
    await userEvent.click(within(r).getByTestId('step-toggle'))
    const v = await within(r).findByTestId('repair-view')
    expect(within(v).getByTestId('repair-diagnosis')).toHaveTextContent('pytest')
    expect(within(v).getByTestId('repair-cause')).toHaveTextContent('Check script')
    expect(within(v).getByTestId('repair-applied')).toHaveTextContent('python -m pytest -q')
    expect(within(v).getByTestId('repair-env')).toHaveTextContent('DATABASE_URL')
    expect(within(v).getByTestId('repair-learnings')).toHaveTextContent('Run tests with python -m pytest')
    await waitFor(() => expect(within(v).getAllByTestId('diff-file').length).toBeGreaterThan(0))
    expect(m.getStepFile).toHaveBeenCalledWith('test', '42', 2, '04-repair-run-tests', 'diff.patch', null)
  })
})

describe('run header retro', () => {
  it('links "N learnings proposed" to the knowledge page', async () => {
    setup()
    const link = await screen.findByTestId('run-learnings')
    expect(link).toHaveTextContent('2 learnings proposed')
    expect(link).toHaveAttribute('href', '/r/test/knowledge')
  })

  it('stays quiet without items and shows a running status', async () => {
    setup(buildPhase6Run({ retro: { status: 'running', cost_usd: 0, items: [], error: null, finished_at: null } }))
    expect(await screen.findByTestId('retro-status')).toHaveTextContent('Reviewing')
    expect(screen.queryByTestId('run-learnings')).toBeNull()
  })

  it('says the retro failed, with the reason and a Retry that runs it again', async () => {
    setup(buildPhase6Run({ retro: { status: 'failed', cost_usd: 0, items: [], error: 'The retro agent ended with status timeout', finished_at: null } }))
    m.retryRetro.mockResolvedValue({})
    expect(await screen.findByTestId('retro-status')).toHaveTextContent('No learnings: the retro failed (The retro agent ended with status timeout)')
    await userEvent.click(screen.getByTestId('retro-retry'))
    await waitFor(() => expect(m.retryRetro).toHaveBeenCalledWith('test', '42', 2))
    await waitFor(() => expect(toast.success).toHaveBeenCalledWith('Retro started'))
  })

  it('shows the whole failure reason, wrapped, not cut to 60 characters', async () => {
    const error = `The retro agent ended with status timeout after ${'a very long wait '.repeat(8)}end`
    setup(buildPhase6Run({ retro: { status: 'failed', cost_usd: 0, items: [], error, finished_at: null } }))
    const el = await screen.findByTestId('retro-status')
    expect(el).toHaveTextContent(error)
    expect(el.className).toContain('break-words')
  })

  it('renders nothing when there is no retro', async () => {
    setup(buildPhase6Run({ retro: null }))
    await screen.findAllByTestId('step-row')
    expect(screen.queryByTestId('run-retro')).toBeNull()
  })
})

describe('flow strip tolerance', () => {
  it('ignores repair steps and steps on unknown node ids', () => {
    const d = buildPhase6Run()
    const steps = [...d.record.steps, { ...d.record.steps[3], id: '07-repair-setup', index: 7, node_id: '__setup__' }]
    const flow = buildFlow(d.columns, steps, d.workflow)
    const tests = flow.flatMap((c) => c.nodes).filter((n) => n.nodeId === 'tests')
    expect(tests).toHaveLength(1)
    // the check's chip follows the check step (passed), not the repair step
    expect(tests[0].stepId).toBe('05-run-tests')
    expect(flow.flatMap((c) => c.nodes).some((n) => n.nodeId === '__setup__')).toBe(false)
  })
})
