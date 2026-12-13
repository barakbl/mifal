import { screen, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { beforeEach, describe, expect, it, vi } from 'vitest'
import { api } from '@/lib/api/client'
import type { ContextReport, RunContext } from '@/lib/api/types'
import { ContextSummary } from './ContextSummary'
import { ContextTab } from './ContextTab'
import { availableTabs } from './lib/model'
import { chartPoints, sectionOffset, startingSegments } from './lib/context'
import { buildSteps } from './fixtures'
import { renderWithProviders } from './testUtils'

vi.mock('@/lib/api/client', async (orig) => {
  const mod = await orig<typeof import('@/lib/api/client')>()
  return { ...mod, api: { getStepContext: vi.fn(), getRunContext: vi.fn() } }
})
const m = api as unknown as Record<string, ReturnType<typeof vi.fn>>

const report: ContextReport = {
  version: 1, created_at: '2026-12-10T00:00:00Z', role: 'coder', node_name: 'Coder', estimate: 'chars/3.5',
  prompt_chars: 700, prompt_tokens: 200, first_turn_tokens: 9200, overhead_tokens: 9000, model: 'claude-sonnet-5-5', preset: 'claude_code', tool_count: 12,
  sections: [
    { id: 'agent_file', title: 'Agent file', source: '.mifal/agents/coder.md', chars: 100, tokens: 29, cut: false },
    { id: 'issue', title: 'Issue and comments', source: 'issue #7', chars: 400, tokens: 115, cut: false },
    { id: 'progress', title: 'Progress so far', source: 'run steps', chars: 200, tokens: 57, cut: true },
  ],
  hidden: [
    { kind: 'tool', name: 'Read', origin: 'mifal', detail: '' },
    { kind: 'command', name: 'claude.ai eifo:what_to_watch_tonight (MCP)', origin: 'personal', detail: '' },
    { kind: 'skill', name: 'deep-research', origin: 'personal', detail: '' },
    { kind: 'skill', name: 'my-skill', origin: 'repo', detail: '' },
  ],
  turns: [
    { turn: 1, input: 10, cache_read: 9000, cache_write: 190, output: 50, context: 9200, compaction: false, seq: 1 },
    { turn: 2, input: 10, cache_read: 30000, cache_write: 190, output: 50, context: 30200, compaction: false, seq: 4 },
    { turn: 3, input: 10, cache_read: 12000, cache_write: 190, output: 50, context: 12200, compaction: true, seq: 7 },
  ],
  heaviest: [
    { tool: 'Read', label: 'src/big.py', tokens: 4000, seq: 3, tool_use_id: 'a', entry_id: 'aaaaaaaaaaa3' },
    { tool: 'Bash', label: 'pytest -q', tokens: 900, seq: 6, tool_use_id: 'b', entry_id: null },
  ],
  start_tokens: 9200, peak_tokens: 30200,
  warnings: [{ code: 'personal_setup', message: "The owner's personal Claude setup was loaded (2 items)", section: null }],
}

beforeEach(() => vi.resetAllMocks())

describe('Context helpers', () => {
  it('builds the starting bar: preset, personal items, then every prompt section', () => {
    const segs = startingSegments(report)
    expect(segs.map((s) => s.key)).toEqual(['preset', 'personal', 'agent_file', 'issue', 'progress'])
    expect(segs.find((s) => s.key === 'personal')?.tokens).toBe(80) // two personal items at the fixed rate
    expect(segs.reduce((n, s) => n + s.tokens, 0)).toBe(9000 + 29 + 115 + 57)
  })
  it('finds where a section starts in the prompt and where the growth line goes', () => {
    expect(sectionOffset(report, 'issue')).toBeCloseTo(100 / 700)
    const pts = chartPoints(report)
    expect(pts).toHaveLength(3)
    expect(pts[1].y).toBeLessThan(pts[0].y) // higher context is higher up
    expect(pts[2].compaction).toBe(true)
  })
  it('offers the Context tab on agent steps with a prompt only', () => {
    const steps = buildSteps()
    const agent = steps.find((s) => s.node_type === 'agent')!
    const check = steps.find((s) => s.node_type === 'check')!
    expect(availableTabs({ ...agent, files: { ...agent.files, prompt: 'prompt.md' } })).toContain('context')
    expect(availableTabs({ ...agent, files: { ...agent.files, prompt: null } })).not.toContain('context')
    expect(availableTabs({ ...check, files: { ...check.files, prompt: 'prompt.md' } })).not.toContain('context')
  })
})

describe('ContextTab', () => {
  it('shows the bar, the growth line with its compaction, the top results and the personal items', async () => {
    m.getStepContext.mockResolvedValue(report)
    renderWithProviders(<ContextTab ticket="7" seq={1} stepId="04-coder" onOpenSection={() => {}} />)
    expect(await screen.findByTestId('context-tab')).toBeInTheDocument()
    expect(screen.queryByTestId('context-warnings')).toBeNull()
    expect(screen.getByTestId('context-start-total')).toHaveTextContent('chars/3.5')
    expect(screen.getAllByTestId('context-section').map((b) => b.getAttribute('data-section'))).toEqual([null, null, 'agent_file', 'issue', 'progress'])
    expect(screen.getByText(/Progress so far \(cut short\)/)).toBeInTheDocument()
    expect(screen.getByTestId('context-growth')).toHaveAccessibleName(/peak 30k, compacted at turn 3/)
    expect(screen.getAllByTestId('context-compaction')).toHaveLength(1)
    const rows = within(screen.getByTestId('context-heaviest')).getAllByRole('listitem')
    expect(rows).toHaveLength(2)
    expect(rows[0]).toHaveTextContent('Read')
    expect(rows[0]).toHaveTextContent('4,000 tok')
    expect(screen.getByTestId('context-trace-link')).toHaveAttribute('href', expect.stringContaining('?tr=aaaaaaaaaaa3'))
    const personal = [...document.querySelectorAll('[data-origin="personal"]')].map((n) => n.textContent ?? '')
    expect(personal.some((t) => t.includes('claude.ai eifo:what_to_watch_tonight (MCP)'))).toBe(true)
    expect(personal.some((t) => t.includes('deep-research'))).toBe(true)
    // personal items are a tuning note, not an error: warn colours, never the failure colours
    expect(document.querySelector('[data-origin="personal"]')?.className).toContain('status-warn')
    expect(document.querySelector('[data-origin="personal"]')?.className).not.toContain('status-fail')
    expect(screen.getByText(/Progress so far/).closest('span')).toHaveAttribute('title', 'Progress so far')
    expect(screen.getByTestId('context-growth-axis')).toHaveTextContent('turn 1')
  })

  it('opens the prompt at a section when it is clicked', async () => {
    m.getStepContext.mockResolvedValue(report)
    const onOpen = vi.fn()
    renderWithProviders(<ContextTab ticket="7" seq={1} stepId="04-coder" onOpenSection={onOpen} />)
    await userEvent.click((await screen.findAllByTestId('context-section'))[3])
    expect(onOpen).toHaveBeenCalledWith(expect.objectContaining({ role: 'coder' }), 'issue')
  })

  it('says there is no data for a run without context.json', async () => {
    m.getStepContext.mockResolvedValue(null)
    renderWithProviders(<ContextTab ticket="7" seq={1} stepId="04-coder" onOpenSection={() => {}} />)
    expect(await screen.findByTestId('context-empty')).toHaveTextContent('No context data for this run')
  })
})

describe('ContextTab running', () => {
  it('says the context appears when the step finishes', async () => {
    m.getStepContext.mockResolvedValue(null)
    renderWithProviders(<ContextTab ticket="7" seq={1} stepId="04-coder" running onOpenSection={() => {}} />)
    expect(await screen.findByTestId('context-empty')).toHaveTextContent('appears when the step finishes')
  })
})

describe('ContextSummary', () => {
  const summary: RunContext = {
    steps: [
      { step_id: '02-planner', node_name: 'Planner', role: 'planner', start_tokens: 9000, peak_tokens: 20000, warnings: [] },
      { step_id: '04-coder', node_name: 'Coder', role: 'coder', start_tokens: 12000, peak_tokens: 83000, warnings: [{ code: 'prompt_large', message: 'big', section: null }] },
    ],
    largest: '04-coder', warnings: 1,
  }
  it('lists the context of each step, the largest and the warning', async () => {
    m.getRunContext.mockResolvedValue(summary)
    const goto = vi.fn()
    renderWithProviders(<ContextSummary ticket="7" seq={1} onGotoStep={goto} />)
    expect(await screen.findByTestId('run-context')).toBeInTheDocument()
    expect(screen.getAllByTestId('run-context-step')).toHaveLength(2)
    expect(screen.getByTestId('run-context-largest')).toHaveTextContent('Coder')
    expect(screen.getByTestId('run-context')).not.toHaveTextContent(/\d+k tokens/)
    expect(screen.getByTestId('run-context')).toHaveTextContent('per turn')
    expect(screen.getByTestId('run-context-warnings')).toHaveTextContent('1 warning')
    await userEvent.click(screen.getByTestId('run-context-largest'))
    expect(goto).toHaveBeenCalledWith('04-coder')
  })
  it('shows nothing for a run without context data', async () => {
    m.getRunContext.mockResolvedValue({ steps: [], largest: null, warnings: 0 })
    renderWithProviders(<ContextSummary ticket="7" seq={1} onGotoStep={() => {}} />)
    await vi.waitFor(() => expect(m.getRunContext).toHaveBeenCalled())
    expect(screen.queryByTestId('run-context')).toBeNull()
  })
})
