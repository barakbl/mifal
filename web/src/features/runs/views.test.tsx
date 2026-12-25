import { screen, waitFor, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { useNavigate } from 'react-router'
import { beforeEach, describe, expect, it, vi } from 'vitest'
import { api } from '@/lib/api/client'
import { CheckResultView } from './CheckResultView'
import { DiffBody } from './DiffView'
import { checkResult, diffPatch, specRows, trace, verdict } from './fixtures'
import { JsonTree } from './JsonTree'
import { renderWithProviders } from './testUtils'
import { TraceView } from './TraceView'
import { VerdictView } from './VerdictView'

vi.mock('@/lib/api/client', async (orig) => {
  const mod = await orig<typeof import('@/lib/api/client')>()
  return { ...mod, api: { getTrace: vi.fn(), getStepFile: vi.fn() } }
})
const m = api as unknown as Record<string, ReturnType<typeof vi.fn>>

beforeEach(() => vi.resetAllMocks())

describe('TraceView', () => {
  const setup = (running = false) => {
    m.getTrace.mockResolvedValue({ entries: trace, next_offset: trace.length, done: true })
    renderWithProviders(<TraceView ticket="42" seq={2} step="13-coder" running={running} start={trace[0].ts} lineHint={trace.length} />)
  }

  it('renders every entry kind with tool results under their tool calls', async () => {
    setup()
    const tools = await screen.findAllByTestId('trace-tool')
    expect(tools).toHaveLength(4)
    expect(tools[0]).toHaveTextContent('Read')
    expect(tools[0]).toHaveTextContent('src/api/issues.py')
    expect(screen.getByText(/Prompt \(12 KB\)/)).toBeInTheDocument()
    expect(screen.getByText('Thinking…')).toBeInTheDocument()
    expect(screen.getByTestId('trace-result')).toHaveTextContent('$0.18')
    expect(screen.getByTestId('trace-result')).toHaveTextContent('fresh input / output 9.0k / 1.2k (cache not counted)')
    expect(screen.getByRole('alert')).toHaveTextContent('Rate limited')
    expect(screen.getByText('+4.0s')).toBeInTheDocument()
  })

  it('shows a missing-entry notice when the hash targets another step', async () => {
    m.getTrace.mockResolvedValue({ entries: trace.map((t, i) => ({ ...t, id: `${i}`.padStart(12, 'a') })), next_offset: trace.length, done: true })
    window.location.hash = '#tr-ffffffffffff'
    try {
      renderWithProviders(<TraceView ticket="42" seq={2} step="13-coder" running={false} start={trace[0].ts} lineHint={trace.length} />)
      expect(await screen.findByTestId('trace-target-missing')).toHaveTextContent('tr:ffffffffffff')
    } finally {
      window.location.hash = ''
    }
  })

  it('shows each entry id and links a tool result to its tool call', async () => {
    const withIds = trace.map((t, i) => ({
      ...t, id: `${i}`.padStart(12, 'a'),
      refs: t.kind === 'tool_result' ? [`tr:${`${i - 1}`.padStart(12, 'a')}`] : undefined,
    }))
    m.getTrace.mockResolvedValue({ entries: withIds, next_offset: withIds.length, done: true })
    renderWithProviders(<TraceView ticket="42" seq={2} step="13-coder" running={false} start={trace[0].ts} lineHint={trace.length} />)
    const tools = await screen.findAllByTestId('trace-tool')
    expect(document.getElementById('tr-aaaaaaaaaaa3')).not.toBeNull()
    expect(within(tools[0].closest('li')!).getByTestId('trace-id')).toHaveTextContent('tr:aaaaaaaaaaa3')
    await userEvent.click(within(tools[0]).getByRole('button'))
    expect(within(tools[0]).getByTestId('trace-ref')).toHaveAttribute('href', '#tr-aaaaaaaaaaa3')
  })

  it('highlights the target when the router navigates to it (no hashchange)', async () => {
    const withIds = trace.map((t, i) => ({ ...t, id: `${i}`.padStart(12, 'a') }))
    m.getTrace.mockResolvedValue({ entries: withIds, next_offset: withIds.length, done: true })
    function Go() {
      const nav = useNavigate()
      return <button onClick={() => nav('?tr=aaaaaaaaaaa3#step-13-coder')}>go</button>
    }
    renderWithProviders(<><Go /><TraceView ticket="42" seq={2} step="13-coder" running={false} start={trace[0].ts} lineHint={trace.length} /></>)
    await screen.findAllByTestId('trace-tool')
    expect(document.querySelector('[data-highlight="true"]')).toBeNull()
    await userEvent.click(screen.getByText('go'))
    await waitFor(() => expect(document.getElementById('tr-aaaaaaaaaaa3')).toHaveAttribute('data-highlight', 'true'))
  })

  it('expands a tool call to input and output; errors open by default', async () => {
    setup()
    const tools = await screen.findAllByTestId('trace-tool')
    expect(within(tools[0]).queryByText('Output')).not.toBeInTheDocument()
    await userEvent.click(within(tools[0]).getByRole('button'))
    expect(within(tools[0]).getByText('Input')).toBeInTheDocument()
    expect(within(tools[0]).getByText('Output')).toBeInTheDocument()
    // the failing Bash call is expanded already
    expect(within(tools[1]).getByText('Error output')).toBeInTheDocument()
  })

  it('loads the full output of a truncated result', async () => {
    setup()
    m.getStepFile.mockResolvedValue('FULL OUTPUT '.repeat(10))
    await userEvent.click(await screen.findByRole('button', { name: /Show full output \(54 KB\)/ }))
    expect(m.getStepFile).toHaveBeenCalledWith('test', '42', 2, '13-coder', 'blobs/3.txt', null)
    expect(await screen.findByText(/FULL OUTPUT/)).toBeInTheDocument()
    expect(screen.queryByRole('button', { name: /Show full output/ })).not.toBeInTheDocument()
  })

  it('filters by kind and searches', async () => {
    setup()
    await screen.findAllByTestId('trace-tool')
    await userEvent.click(screen.getByRole('button', { name: /Tools/ }))
    expect(screen.queryByTestId('trace-result')).not.toBeInTheDocument()
    expect(screen.getAllByTestId('trace-tool')).toHaveLength(4)
    await userEvent.click(screen.getByRole('button', { name: /Errors/ }))
    expect(screen.getAllByTestId('trace-tool')).toHaveLength(1)
    await userEvent.click(screen.getByRole('button', { name: /All/ }))
    await userEvent.type(screen.getByLabelText('Search trace'), 'decode_cursor')
    expect(screen.getAllByTestId('trace-tool')).toHaveLength(1)
    await userEvent.clear(screen.getByLabelText('Search trace'))
    await userEvent.type(screen.getByLabelText('Search trace'), 'zzzz-nothing')
    expect(screen.getByText('No entries match.')).toBeInTheDocument()
  })

  it('shows an empty state', async () => {
    m.getTrace.mockResolvedValue({ entries: [], next_offset: 0, done: true })
    renderWithProviders(<TraceView ticket="42" seq={2} step="02-planner" running={false} start={null} lineHint={0} />)
    expect(await screen.findByText('No trace yet')).toBeInTheDocument()
  })

  it('pages through long traces', async () => {
    const many = Array.from({ length: 700 }, (_, i) => ({ ...trace[2], seq: i, text: `msg ${i}` }))
    m.getTrace.mockImplementation(async (_r: string, _t: string, _s: number, _st: string, offset: number, limit: number) => {
      const entries = many.slice(offset, offset + limit)
      return { entries, next_offset: offset + entries.length, done: offset + limit >= many.length }
    })
    renderWithProviders(<TraceView ticket="42" seq={2} step="03-coder" running={false} start={null} lineHint={700} />)
    expect(await screen.findByRole('button', { name: /earlier of 500/ })).toBeInTheDocument()
    expect(m.getTrace).toHaveBeenCalledTimes(2)
    expect(screen.getByText('msg 699')).toBeInTheDocument()
    expect(screen.queryByText('msg 0')).not.toBeInTheDocument()
  })
})

describe('VerdictView', () => {
  it('groups findings by severity, blocking first', () => {
    renderWithProviders(<VerdictView verdict={verdict} />)
    const headings = screen.getAllByRole('heading', { level: 4 }).map((h) => h.textContent)
    expect(headings[0]).toMatch(/^Blocking/)
    expect(headings[1]).toMatch(/^Should fix/)
    expect(headings[2]).toMatch(/^Nice to have/)
    expect(screen.getByText('Changes requested')).toBeInTheDocument()
    expect(screen.getByText(/Reject malformed cursors/)).toBeInTheDocument()
    expect(screen.getByText('src/api/comments.py:41')).toBeInTheDocument()
  })
  it('offers "Save as idea" on each finding only when the run is known', () => {
    const { unmount } = renderWithProviders(<VerdictView verdict={verdict} />)
    expect(screen.queryByTestId('save-as-idea')).toBeNull()
    unmount()
    renderWithProviders(<VerdictView verdict={verdict} ticket="42" />)
    expect(screen.getAllByTestId('save-as-idea')).toHaveLength(verdict.findings.length)
  })
  it('shows why a finding was not confirmed, and what the checker looked at', () => {
    const f = { ...verdict.findings[0], check: { status: 'not_confirmed' as const, reason: 'The guard exists', looked_at: ['a.py', 'b.py'] } }
    const g = { ...verdict.findings[1], check: { status: 'not_confirmed' as const, reason: ' ', looked_at: [] } }
    renderWithProviders(<VerdictView verdict={{ ...verdict, findings: [f, g, { ...verdict.findings[2], check: { status: 'confirmed' as const, reason: 'x', looked_at: [] } }] }} />)
    const boxes = screen.getAllByTestId('finding-not-confirmed')
    expect(boxes).toHaveLength(2)
    expect(boxes[0]).toHaveTextContent('Not confirmed: The guard exists')
    expect(boxes[0]).toHaveTextContent('Looked at: a.py, b.py')
    expect(boxes[1]).toHaveTextContent('No reason given.')
  })
  it('shows the evidence lists, and nothing for a verdict recorded before them', () => {
    const { unmount } = renderWithProviders(<VerdictView verdict={verdict} />)
    expect(screen.queryByTestId('verdict-evidence')).not.toBeInTheDocument()
    unmount()
    renderWithProviders(<VerdictView verdict={{ ...verdict, files_read: ['src/pipeline.py'], claims_checked: ['Retry is bounded: read http.py'] }} />)
    expect(within(screen.getByTestId('verdict-files-read')).getByText('src/pipeline.py')).toBeInTheDocument()
    expect(within(screen.getByTestId('verdict-claims')).getByText('Retry is bounded: read http.py')).toBeInTheDocument()
  })
  it('shows what happened to each finding next to it, and nothing for one without an outcome', () => {
    const outcomes = ['fixed', 'raised_again', 'withdrawn', 'open_at_delivery', 'not_reached', 'follow_up', 'ticket', 'closed', 'duplicate_of', 'not_confirmed'] as const
    const labels = ['Fixed', 'Raised again', 'Withdrawn', 'Open at delivery', 'Not reached', 'Follow-up', 'Ticket', 'Closed', 'Duplicate', 'Not confirmed']
    const findings = outcomes.map((outcome) => ({ ...verdict.findings[0], summary: `finding ${outcome}`, outcome }))
    renderWithProviders(<VerdictView verdict={{ ...verdict, findings: [...findings, { ...verdict.findings[1], outcome: null }] }} />)
    const chips = screen.getAllByTestId('finding-outcome')
    expect(chips.map((c) => c.textContent)).toEqual(labels)
    expect(within(screen.getAllByTestId('finding')[0]).getByTestId('finding-outcome')).toHaveTextContent('Fixed')
    expect(within(screen.getAllByTestId('finding')[10]).queryByTestId('finding-outcome')).not.toBeInTheDocument()
  })
  it('shows a counter on a finding the reviewer raised in several rounds, and nothing on a new one', () => {
    renderWithProviders(<VerdictView verdict={{ ...verdict, findings: [{ ...verdict.findings[0], raised: 3 }, { ...verdict.findings[1], raised: 1 }] }} />)
    const badges = screen.getAllByTestId('finding-raised')
    expect(badges).toHaveLength(1)
    expect(badges[0]).toHaveTextContent('raised 3×')
  })
  it('shows the Spec review table with a verdict badge and evidence per requirement, and nothing without one', () => {
    const { unmount } = renderWithProviders(<VerdictView verdict={verdict} />)
    expect(screen.queryByTestId('spec-coverage')).not.toBeInTheDocument()
    unmount()
    renderWithProviders(<VerdictView verdict={{ ...verdict, spec: specRows }} />)
    const rows = screen.getAllByTestId('spec-row')
    expect(rows).toHaveLength(4)
    expect(screen.getByTestId('spec-coverage-count')).toHaveTextContent('1 of 4 met')
    expect(within(rows[0]).getByTestId('spec-verdict')).toHaveTextContent('Met')
    expect(within(rows[0]).getByText('src/inbox.tsx:42')).toBeInTheDocument()
    expect(within(rows[1]).getByTestId('spec-verdict')).toHaveTextContent('Partial')
    expect(within(rows[2]).getByTestId('spec-verdict')).toHaveTextContent('Missing')
    expect(within(rows[2]).queryByTestId('spec-evidence')).not.toBeInTheDocument()
    expect(within(rows[3]).getByTestId('spec-verdict')).toHaveTextContent("Can't verify")
  })
  it('shows a declared stub as "stub → #950" instead of the verdict word', () => {
    const rows = [{ requirement: 'R63', verdict: 'cant_verify' as const, evidence: [], why: 'Declared stub (#950)', stub: '#950' }]
    renderWithProviders(<VerdictView verdict={{ ...verdict, spec: rows }} />)
    expect(screen.getByTestId('spec-verdict')).toHaveTextContent('stub → #950')
  })
  it('handles an approval without findings', () => {
    renderWithProviders(<VerdictView verdict={{ verdict: 'approve', summary: 'LGTM', findings: [] }} />)
    expect(screen.getByText('Approved')).toBeInTheDocument()
    expect(screen.getByText('No findings.')).toBeInTheDocument()
  })
})

describe('JsonTree', () => {
  it('collapses and expands nodes, showing long strings in a pre', async () => {
    renderWithProviders(<JsonTree value={{ a: { b: { c: 1 } }, list: [1, 2], text: 'x'.repeat(200), ok: true, nothing: null }} defaultDepth={1} />)
    const tree = screen.getByTestId('json-tree')
    expect(within(tree).getByText('a')).toBeInTheDocument()
    expect(within(tree).queryByText('c')).not.toBeInTheDocument()
    await userEvent.click(within(tree).getByRole('button', { name: /a/ }))
    expect(within(tree).getByText('b')).toBeInTheDocument()
    expect(tree.querySelector('pre')).toHaveTextContent('x'.repeat(200))
    expect(within(tree).getByText('true')).toBeInTheDocument()
    expect(within(tree).getByText('null')).toBeInTheDocument()
  })
})

describe('CheckResultView', () => {
  it('shows pass/fail hero, exit code and duration', () => {
    renderWithProviders(<CheckResultView result={checkResult} />)
    expect(screen.getByText('Failed')).toBeInTheDocument()
    expect(screen.getByText('exit 1')).toBeInTheDocument()
    expect(screen.getByText('14s')).toBeInTheDocument()
  })
})

describe('DiffBody', () => {
  it('renders files, counts and line numbers; collapses a file on click', async () => {
    renderWithProviders(<DiffBody patch={diffPatch} stats={[{ path: 'src/api/issues.py', additions: 3, deletions: 1 }]} />)
    const files = screen.getAllByTestId('diff-file')
    expect(files).toHaveLength(2)
    expect(files[0]).toHaveTextContent('@@ -80,7 +80,12 @@')
    expect(within(files[0]).getByText('+3')).toBeInTheDocument()
    const toggle = within(files[0]).getByRole('button', { name: /issues.py/ })
    expect(toggle).toHaveAttribute('aria-expanded', 'true')
    await userEvent.click(toggle)
    await waitFor(() => expect(within(files[0]).queryByText(/@@ -80/)).not.toBeInTheDocument())
  })
  it('collapses files of large diffs by default', () => {
    const big = 'diff --git a/big.txt b/big.txt\n--- a/big.txt\n+++ b/big.txt\n@@ -0,0 +1,700 @@\n' + Array.from({ length: 700 }, (_, i) => `+line ${i}`).join('\n')
    renderWithProviders(<DiffBody patch={big} />)
    expect(screen.getByText(/Large diff/)).toBeInTheDocument()
    expect(within(screen.getByTestId('diff-file')).getByRole('button')).toHaveAttribute('aria-expanded', 'false')
  })
})
