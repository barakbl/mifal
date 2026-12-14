import { render, screen } from '@testing-library/react'
import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { describe, expect, it, vi } from 'vitest'
import type { MergeStageRecord } from '@/lib/api/types'
import { MergeSection } from './MergeSection'

vi.mock('@/lib/api/client', async (orig) => ({ ...(await orig<typeof import('@/lib/api/client')>()), api: {} }))
vi.mock('@/lib/repo', () => ({ useRepoId: () => 'r' }))

describe('MergeSection failure text', () => {
  it('keeps the raw detail line breaks in a scrollable <pre> under the summary', () => {
    const stage = {
      n: 1, status: 'failed', pr: 5, head: 'abcdef012', category: 'tests', cost_usd: 0, started_at: null, finished_at: null,
      run_seq: 1, steps: [], resolve_dirs: [], tokens: { input: 0, output: 0, cache_read: 0, cache_write: 0 },
      detail: 'Merge failed: tests.\nline two\nline three', summary: 'Tests failed after rebase: 5 failed',
    } as unknown as MergeStageRecord
    render(<QueryClientProvider client={new QueryClient()}><MergeSection ticket="7" seq={1} stages={[stage]} /></QueryClientProvider>)
    const pre = screen.getByTestId('merge-detail')
    expect(pre.tagName).toBe('PRE')
    expect(pre.textContent).toBe('Merge failed: tests.\nline two\nline three')
    expect(pre.className).toContain('max-h-60')
    expect(screen.getByTestId('merge-summary')).toHaveTextContent('Tests failed after rebase: 5 failed')
  })

  it('shows "Adds 34 s of tests" with the new slow tests, and nothing without a warning', () => {
    const base = {
      n: 1, status: 'succeeded', pr: 5, head: 'abcdef012', category: null, cost_usd: 0, started_at: null, finished_at: null,
      run_seq: 1, steps: [], resolve_dirs: [], tokens: { input: 0, output: 0, cache_read: 0, cache_write: 0 }, detail: '',
    }
    const stage = { ...base, test_time: { added_s: 34, budget_s: 20, slow: ['tests/test_a.py::test_heavy'] } } as unknown as MergeStageRecord
    const { rerender } = render(<QueryClientProvider client={new QueryClient()}><MergeSection ticket="7" seq={1} stages={[stage]} /></QueryClientProvider>)
    const line = screen.getByTestId('merge-test-time')
    expect(line).toHaveTextContent('Adds 34 s of tests')
    expect(line).toHaveTextContent('tests/test_a.py::test_heavy')
    expect(line).toHaveTextContent('the merge is not blocked')
    rerender(<QueryClientProvider client={new QueryClient()}><MergeSection ticket="7" seq={1} stages={[base as unknown as MergeStageRecord]} /></QueryClientProvider>)
    expect(screen.queryByTestId('merge-test-time')).toBeNull()
  })

  it('says a new slow test alone triggered the warning when the added time is within the budget', () => {
    const stage = {
      n: 1, status: 'succeeded', pr: 5, head: 'abcdef012', category: null, cost_usd: 0, started_at: null, finished_at: null,
      run_seq: 1, steps: [], resolve_dirs: [], tokens: { input: 0, output: 0, cache_read: 0, cache_write: 0 }, detail: '',
      test_time: { added_s: 3, budget_s: 20, slow: ['tests/test_a.py::test_heavy'] },
    } as unknown as MergeStageRecord
    render(<QueryClientProvider client={new QueryClient()}><MergeSection ticket="7" seq={1} stages={[stage]} /></QueryClientProvider>)
    const line = screen.getByTestId('merge-test-time')
    expect(line).toHaveTextContent('A new test is over 5 s')
    expect(line).not.toHaveTextContent('Adds 3 s')
  })

  it('names the changed tests that failed the stability job', () => {
    const base = {
      n: 1, status: 'succeeded', pr: 5, head: 'abcdef012', category: null, cost_usd: 0, started_at: null, finished_at: null,
      run_seq: 1, steps: [], resolve_dirs: [], tokens: { input: 0, output: 0, cache_read: 0, cache_write: 0 }, detail: '',
    }
    const stage = { ...base, stability: { tests: ['tests/test_a.py::test_racy'], runs: 10 } } as unknown as MergeStageRecord
    render(<QueryClientProvider client={new QueryClient()}><MergeSection ticket="7" seq={1} stages={[stage]} /></QueryClientProvider>)
    const line = screen.getByTestId('merge-stability')
    expect(line).toHaveTextContent('Not stable')
    expect(line).toHaveTextContent('tests/test_a.py::test_racy')
    expect(line).toHaveTextContent('10 times')
  })
})
