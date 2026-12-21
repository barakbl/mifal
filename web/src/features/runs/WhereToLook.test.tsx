import { render, screen, waitFor, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { beforeEach, describe, expect, it, vi } from 'vitest'
import { api } from '@/lib/api/client'
import type { WhereToLook as Block } from '@/lib/api/types'
import { buildRun, diffPatch, events, stepDetail, trace, verdict } from './fixtures'
import { pendingDiffFocus } from './lib/diffFocus'
import { RunView } from './RunView'
import { renderWithProviders } from './testUtils'
import { INSIDE_PLAN, NO_PLAN_FILES, WhereToLook } from './WhereToLook'

vi.mock('@/lib/api/client', async (orig) => {
  const mod = await orig<typeof import('@/lib/api/client')>()
  return {
    ...mod,
    api: {
      getRun: vi.fn(), listRuns: vi.fn(), getRunEvents: vi.fn(), getStep: vi.fn(), getTrace: vi.fn(), getStepFile: vi.fn(),
      cancelIssue: vi.fn(), retryIssue: vi.fn(), rerunReviews: vi.fn(), sendBack: vi.fn(), getWorkflowBoard: vi.fn(), listWorkflows: vi.fn(), listWorkflowTypes: vi.fn(),
    },
  }
})
vi.mock('@/lib/api/events', () => ({ onTrace: () => () => {} }))
const m = api as unknown as Record<string, ReturnType<typeof vi.fn>>

const BLOCK: Block = {
  outside_plan: ['docs/extra.md'], shared: ['uv.lock', '.github/workflows/ci.yml'],
  tests_removed: [{ path: 'tests/test_old.py', status: 'D', old_path: null }, { path: 'tests/test_new.py', status: 'R', old_path: 'tests/test_prev.py' }],
  rounds: [
    { round: 1, step: '03-coder', deviations: ['Put it in b.py, not a.py'], unsure: [], deviation_affects: { 'Put it in b.py, not a.py': '2' } },
    { round: 2, step: '13-coder', deviations: [], unsure: ['the cache key'] },
  ],
  diff_step: '03-coder', file_steps: { 'docs/extra.md': '03-coder' },
}

beforeEach(() => {
  vi.resetAllMocks()
  window.history.replaceState(null, '', '/')
})

describe('the Where to look block', () => {
  it('lists the three computed lists and the Coder notes with their round', () => {
    render(<WhereToLook block={BLOCK} onGotoStep={() => {}} />)
    const b = screen.getByTestId('where-to-look')
    expect(within(screen.getByTestId('wtl-outside')).getByText('docs/extra.md')).toBeInTheDocument()
    expect(within(screen.getByTestId('wtl-shared')).getAllByTestId('wtl-file').map((x) => x.textContent)).toEqual(['uv.lock', '.github/workflows/ci.yml'])
    const tests = screen.getByTestId('wtl-tests')
    expect(tests).toHaveTextContent('tests/test_old.py (deleted)')
    expect(tests).toHaveTextContent('tests/test_prev.py → tests/test_new.py')
    expect(within(screen.getByTestId('wtl-deviations')).getByText('Round 1')).toBeInTheDocument()
    expect(screen.getByTestId('wtl-deviations')).toHaveTextContent('Put it in b.py, not a.py (affects: 2)')
    expect(screen.getByTestId('wtl-deviations')).toHaveTextContent('Deviations')
    expect(screen.getByTestId('wtl-unsure')).toHaveTextContent('Not verified')
    expect(within(screen.getByTestId('wtl-unsure')).getByText('Round 2')).toBeInTheDocument()
    expect(b).not.toHaveTextContent(INSIDE_PLAN)
  })

  it('is one line when the change stays inside the plan', () => {
    render(<WhereToLook block={{ outside_plan: [], shared: [], tests_removed: [], rounds: [], diff_step: '03-coder' }} onGotoStep={() => {}} />)
    expect(screen.getByTestId('wtl-quiet')).toHaveTextContent(INSIDE_PLAN)
    expect(screen.queryByTestId('wtl-outside')).not.toBeInTheDocument()
  })

  it('says the plan named no files, and shows no outside-the-plan list', () => {
    render(<WhereToLook block={{ outside_plan: null, shared: ['uv.lock'], tests_removed: [], rounds: [], diff_step: null }} onGotoStep={() => {}} />)
    expect(screen.getByTestId('wtl-no-plan-files')).toHaveTextContent(NO_PLAN_FILES)
    expect(screen.queryByTestId('wtl-outside')).not.toBeInTheDocument()
    expect(screen.queryByTestId('wtl-quiet')).not.toBeInTheDocument()
    expect(screen.getByTestId('wtl-shared')).toBeInTheDocument()
  })

  it('renders nothing for an old record without the block', () => {
    const { container, rerender } = render(<WhereToLook block={undefined} onGotoStep={() => {}} />)
    expect(container).toBeEmptyDOMElement()
    rerender(<WhereToLook block={null} onGotoStep={() => {}} />)
    expect(container).toBeEmptyDOMElement()
  })

  it('opens the step that touched the file, falling back to the latest Coder step', async () => {
    const goto = vi.fn()
    render(<WhereToLook block={BLOCK} onGotoStep={goto} />)
    await userEvent.click(screen.getByText('docs/extra.md'))
    expect(goto).toHaveBeenLastCalledWith('03-coder')
    expect(pendingDiffFocus('03-coder')).toEqual({ step: '03-coder', path: 'docs/extra.md' })
    await userEvent.click(screen.getByText('uv.lock'))
    expect(goto).toHaveBeenLastCalledWith('03-coder')
  })
})

describe('the run page', () => {
  function setup(where: Block | null | undefined) {
    const detail = buildRun({ where_to_look: where })
    m.getRun.mockResolvedValue(detail)
    m.listRuns.mockResolvedValue([])
    m.getRunEvents.mockResolvedValue(events)
    m.getStep.mockImplementation(async (_r: string, _t: string, _s: number, id: string) => {
      const step = detail.record.steps.find((s) => s.id === id)!
      if (step.verdict) return stepDetail(step, { verdict })
      if (step.files.diff) return stepDetail(step, { diff_files: [{ path: 'src/api/issues.py', additions: 3, deletions: 1 }] })
      return stepDetail(step)
    })
    m.getTrace.mockResolvedValue({ entries: trace, next_offset: trace.length, done: false })
    m.getStepFile.mockImplementation(async (_r: string, _t: string, _s: number, _id: string, name: string) => (name === 'diff.patch' ? diffPatch : 'log text'))
    renderWithProviders(<RunView ticket="42" seq={2} onSelectSeq={vi.fn()} />)
  }

  it('shows the block above the timeline', async () => {
    setup(BLOCK)
    const block = await screen.findByTestId('where-to-look')
    const tabs = screen.getByRole('tablist', { name: 'Run sections' })
    expect(block.compareDocumentPosition(tabs) & Node.DOCUMENT_POSITION_FOLLOWING).toBeTruthy()
  })

  it('a declared stub says which requirement it leaves, who declared it and what it waits for (#1243)', async () => {
    setup({
      ...BLOCK,
      rounds: [{ round: 1, step: '03-coder', deviations: [], unsure: [], stubs: [{ file: 'web/src/ChallengeCard.tsx', line: 37, waits_on: 1217, what: 'enable the Undo button', requirement: 'R11' }] }],
    })
    const group = await screen.findByTestId('wtl-stubs')
    expect(group).toHaveTextContent('waits on #1217: enable the Undo button')
    expect(group).toHaveTextContent('requirement R11, declared by the Coder')
  })

  it('shows no block for an old record', async () => {
    setup(undefined)
    await screen.findByTestId('run-view')
    expect(screen.queryByTestId('where-to-look')).not.toBeInTheDocument()
  })

  it('a file link opens the Diff tab of the step and expands the file', async () => {
    setup({ ...BLOCK, outside_plan: ['src/api/issues.py'], file_steps: { 'src/api/issues.py': '03-coder' } })
    const scroll = vi.fn()
    Element.prototype.scrollIntoView = scroll
    await userEvent.click(await screen.findByText('src/api/issues.py'))
    await waitFor(() => expect(screen.getByTestId('diff-view')).toBeInTheDocument())
    // scrolled once the file was open, then the link is spent (no timer): it does not jump again
    const fileScrolls = () => (scroll.mock.contexts as HTMLElement[]).filter((el) => el.dataset?.testid === 'diff-file').length
    await waitFor(() => expect(fileScrolls()).toBe(1))
    await waitFor(() => expect(screen.getAllByTestId('diff-file')[0]).not.toHaveAttribute('data-focused'))
    expect(fileScrolls()).toBe(1)
  })
})
