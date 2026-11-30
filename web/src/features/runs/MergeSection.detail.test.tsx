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
})
