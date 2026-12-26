import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { render, screen, waitFor, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { MemoryRouter, Route, Routes } from 'react-router'
import { beforeEach, describe, expect, it, vi } from 'vitest'
import { ThemeProvider } from '@/app/theme'
import { TooltipProvider } from '@/components/ui/tooltip'
import { api } from '@/lib/api/client'
import type { Board, BoardCard, CardVerify } from '@/lib/api/types'
import { REPOS } from '@/test/repos'
import BoardPage from './BoardPage'
import { card, column, makeBoard, run } from './fixtures'
import { isDraggable } from './lib'
import { MERGE_OUTCOME } from './merge'
import { installMemoryStorage } from '@/features/review/testStorage'

vi.mock('@/features/runs/RunSheet', () => ({ RunSheet: () => <div /> }))
vi.mock('@/lib/api/client', async (orig) => {
  const mod = await orig<typeof import('@/lib/api/client')>()
  return {
    ...mod,
    api: {
      getWorkflowBoard: vi.fn(), getRuntime: vi.fn(), moveIssue: vi.fn(), cancelIssue: vi.fn(), retryIssue: vi.fn(), getIssue: vi.fn(),
      listWorkflows: vi.fn(), listWorkflowTypes: vi.fn(), listRuns: vi.fn(), listRepos: vi.fn(), getProdVerify: vi.fn(), setProdVerify: vi.fn(),
      getDeployMerged: vi.fn().mockResolvedValue({ state: 'empty', configured: true }), verifyAction: vi.fn(), sandboxDecision: vi.fn(),
    },
  }
})
const m = api as unknown as Record<string, ReturnType<typeof vi.fn>>

const verify = (over: Partial<CardVerify> = {}): CardVerify => ({
  seq: 2, status: 'running', phase: 'deploy', awaiting_approval: false, release: '', url: '', sha: 'abc1234', error: null,
  toggle: null, recovery: null, rolled_back_to: null, revert_pr: null, fix_seq: null, ...over,
})

function prodBoard(over: Partial<Board> = {}): Board {
  const base = makeBoard()
  const cols = base.columns.filter((c) => c.kind !== 'failed' && c.kind !== 'done')
  const columns = [
    ...cols, column('done', 'Merge', 'done'), column('deploying', 'Deploying', 'deploying'), column('verifying', 'Verifying', 'verifying'),
    column('verified', 'Done', 'verified'), column('failed', 'Failed', 'failed'),
  ]
  const issueRun = run({ ticket: '70', status: 'succeeded', current: [], pr: { number: 9, url: 'https://github.com/acme/widgets/pull/9' } })
  const cards: BoardCard[] = [
    card(70, 'done', { title: 'Held in the line', run: issueRun, merge_state: 'train', merge_detail: 'In line, #2, after #71', merge_step: 'queued', merge_line_pos: 2, merge_line_after: 71 }),
    card(71, 'deploying', { title: 'Needs a go', run: { ...issueRun, ticket: '71' }, merge_state: 'merged', verify: verify({ status: 'waiting', awaiting_approval: true }) }),
    card(72, 'verifying', { title: 'Smoke running', run: { ...issueRun, ticket: '72' }, verify: verify({ phase: 'smoke', release: 'r1a2b3c4', url: 'https://prod.example' }) }),
    card(73, 'verified', { title: 'Shipped', run: { ...issueRun, ticket: '73' }, verify: verify({ status: 'succeeded', phase: 'outcome', release: 'r9f8e7d6', url: 'https://prod.example' }) }),
    card(74, 'failed', {
      title: 'Smoke failed', run: { ...issueRun, ticket: '74' },
      verify: verify({ status: 'failed', phase: 'smoke', release: 'r0000001', error: { reason: 'verify_failed', message: 'The smoke tests failed: GET /api/health returned 500', step: '02-smoke' } }),
    }),
  ]
  return { ...base, columns, cards, merge_enabled: true, prod_verify: true, prod_verify_mode: 'ask', deploys_paused: false, ...over }
}

const wfSummary = (id: string) => ({
  meta: { id, name: 'Development', description: 'd', type: 'dev', created_at: '2026-11-01T00:00:00Z', active_version: 1, filter_labels: [] },
  latest_version: 1, has_draft: false, draft_updated_at: null, node_count: 4, issues: [],
  counts: { workflow: id, name: id, type: 'dev', active_version: 1, backlog: 0, ready: 0, running: 0, failed: 0, in_review: 0, review: 0, done: 0 },
})
const TYPES = [{ id: 'dev', name: 'Development', icon: 'code', color: 'blue', builtin: true, has_template: true, template_count: 1 }]

function setup(board: Board) {
  window.matchMedia = vi.fn().mockImplementation((q: string) => ({
    matches: false, media: q, addEventListener: vi.fn(), removeEventListener: vi.fn(), addListener: vi.fn(), removeListener: vi.fn(),
  })) as unknown as typeof window.matchMedia
  Element.prototype.scrollIntoView = vi.fn()
  Element.prototype.scrollTo = vi.fn()
  window.ResizeObserver = class { observe() {} unobserve() {} disconnect() {} } as unknown as typeof ResizeObserver
  m.getWorkflowBoard.mockResolvedValue(board)
  m.getRuntime.mockResolvedValue(board.runtime)
  m.listWorkflows.mockResolvedValue([wfSummary('default')])
  m.listWorkflowTypes.mockResolvedValue(TYPES)
  m.listRuns.mockResolvedValue([])
  m.listRepos.mockResolvedValue(REPOS)
  m.getProdVerify.mockResolvedValue({ mode: board.prod_verify_mode, available: true, paused: !!board.deploys_paused })
  m.setProdVerify.mockImplementation(async (_r: string, _w: string, mode: string) => ({ mode, available: true, paused: false }))
  const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } })
  return render(
    <ThemeProvider>
      <QueryClientProvider client={qc}>
        <TooltipProvider>
          <MemoryRouter initialEntries={['/r/test/w/default']}>
            <Routes><Route path="/r/:repo/w/:workflow" element={<BoardPage />} /></Routes>
          </MemoryRouter>
        </TooltipProvider>
      </QueryClientProvider>
    </ThemeProvider>,
  )
}

beforeEach(() => {
  vi.resetAllMocks()
  installMemoryStorage()
})

const sbx = (over: Partial<NonNullable<CardVerify['sandbox']>> = {}): NonNullable<CardVerify['sandbox']> => ({
  name: 'local', phase: 'up', hold: null, result: null, reason: '', without_sandbox: false, ...over,
})

function sandboxBoard(): Board {
  const base = prodBoard()
  const columns = [...base.columns]
  columns.splice(columns.findIndex((c) => c.kind === 'deploying'), 0, column('sandbox', 'Sandbox', 'sandbox'))
  const issueRun = run({ ticket: '80', status: 'succeeded', current: [], pr: { number: 9, url: 'https://github.com/acme/widgets/pull/9' } })
  const mk = (n: number, v: CardVerify) => card(n, 'sandbox', { title: `Sandbox ${n}`, run: { ...issueRun, ticket: String(n) }, merge_state: 'merged', verify: v })
  const cards = [
    mk(80, verify({ status: 'running', phase: 'sandbox', sandbox: sbx() })),
    mk(81, verify({ status: 'running', phase: 'sandbox', sandbox: sbx({ phase: 'smoke' }) })),
    mk(82, verify({ status: 'waiting', phase: 'sandbox', sandbox: sbx({ phase: 'done', hold: 'smoke_failed', result: 'failed', reason: 'GET /api/orders returned 500' }) })),
    mk(83, verify({ status: 'waiting', phase: 'sandbox', sandbox: sbx({ phase: 'done', hold: 'cannot_start', result: 'cannot_start', reason: 'docker: command not found' }) })),
  ]
  return { ...base, columns, cards, prod_verify_mode: 'auto' }
}

describe('Sandbox column', () => {
  it('sits between Merge and Deploying and shows what the sandbox is doing', async () => {
    setup(sandboxBoard())
    await screen.findByTestId('column-sandbox')
    const titles = screen.getAllByRole('heading', { level: 2 }).map((h) => h.textContent)
    expect(titles.slice(titles.indexOf('Merge'), titles.indexOf('Merge') + 3)).toEqual(['Merge', 'Sandbox', 'Deploying'])
    expect(within(screen.getByTestId('verify-80')).getByText('Starting in sandbox local')).toBeInTheDocument()
    expect(within(screen.getByTestId('verify-81')).getByText('Smoke tests in the sandbox')).toBeInTheDocument()
    expect(within(screen.getByTestId('verify-82')).getByText('Waiting for you: sandbox smoke failed')).toBeInTheDocument()
    expect(within(screen.getByTestId('verify-83')).getByText('Waiting for you: sandbox local could not start')).toBeInTheDocument()
    expect(isDraggable(sandboxBoard().columns.find((c) => c.kind === 'sandbox'))).toBe(false)
  })

  it('a failed Stop shows an inline alert, and reopening Deploy shows no old error', async () => {
    m.sandboxDecision.mockRejectedValue(new Error('stop failed on the server'))
    setup(sandboxBoard())
    const c = within(await screen.findByTestId('verify-82'))
    await userEvent.click(c.getByTestId('card-82-sandbox-stop'))
    await userEvent.click(await screen.findByTestId('card-82-sandbox-stop-yes'))
    expect(await within(screen.getByTestId('card-82-sandbox-stop-confirm')).findByRole('alert')).toHaveTextContent('stop failed on the server')
    await userEvent.click(screen.getByRole('button', { name: /cancel/i }))
    await waitFor(() => expect(screen.queryByTestId('card-82-sandbox-stop-confirm')).toBeNull())
    await userEvent.click(c.getByTestId('card-82-sandbox-deploy'))
    await screen.findByTestId('card-82-sandbox-yes')
    expect(screen.queryByText('stop failed on the server')).toBeNull()
  })

  it('a failed smoke offers Deploy anyway (typed yes), Fix run and Stop', async () => {
    m.sandboxDecision.mockResolvedValue({})
    setup(sandboxBoard())
    const c = within(await screen.findByTestId('verify-82'))
    expect(c.queryByTestId('card-82-sandbox-retry')).toBeNull()
    await userEvent.click(c.getByTestId('card-82-sandbox-fix'))
    expect(m.sandboxDecision).toHaveBeenCalledWith('test', '82', 2, 'fix', undefined)
    await userEvent.click(c.getByTestId('card-82-sandbox-stop'))
    expect(m.sandboxDecision).toHaveBeenCalledTimes(1) // Stop asks first
    await userEvent.click(await screen.findByTestId('card-82-sandbox-stop-yes'))
    expect(m.sandboxDecision).toHaveBeenLastCalledWith('test', '82', 2, 'stop', undefined)
    await waitFor(() => expect(screen.queryByTestId('card-82-sandbox-stop-confirm')).toBeNull()) // closes once saved
    await userEvent.click(c.getByTestId('card-82-sandbox-deploy'))
    await waitFor(() => expect(screen.getByTestId('card-82-sandbox-yes')).toHaveFocus()) // the typed box takes focus
    expect(screen.getByRole('alertdialog')).toHaveTextContent('sandbox smoke test failed')
    expect(screen.getByTestId('card-82-sandbox-yes-go')).toBeDisabled()
    await userEvent.keyboard('yes')
    await userEvent.click(screen.getByTestId('card-82-sandbox-yes-go'))
    expect(m.sandboxDecision).toHaveBeenLastCalledWith('test', '82', 2, 'deploy_anyway', 'yes')
  })

  it('a sandbox that cannot start offers the wizard, Retry, Deploy without the sandbox and Stop, but no Fix run', async () => {
    m.sandboxDecision.mockResolvedValue({})
    setup(sandboxBoard())
    const c = within(await screen.findByTestId('verify-83'))
    expect(c.getByTestId('card-83-sandbox-repair')).toHaveAttribute('href', expect.stringContaining('/settings#sandboxes'))
    expect(c.queryByTestId('card-83-sandbox-fix')).toBeNull()
    await userEvent.click(c.getByTestId('card-83-sandbox-retry'))
    expect(m.sandboxDecision).toHaveBeenCalledWith('test', '83', 2, 'retry', undefined)
    await userEvent.click(c.getByTestId('card-83-sandbox-deploy'))
    await waitFor(() => expect(screen.getByTestId('card-83-sandbox-yes')).toHaveFocus())
    expect(screen.getByRole('alertdialog')).toHaveTextContent('sandbox never ran')
    await userEvent.keyboard('yes')
    await userEvent.click(screen.getByTestId('card-83-sandbox-yes-go'))
    expect(m.sandboxDecision).toHaveBeenLastCalledWith('test', '83', 2, 'deploy_without_sandbox', 'yes')
  })
})

describe('Prod verify board', () => {
  it('shows Deploying, Verifying and Done after Merge, and the verify cards in them', async () => {
    setup(prodBoard())
    await screen.findByTestId('column-deploying')
    const titles = screen.getAllByRole('heading', { level: 2 }).map((h) => h.textContent)
    expect(titles.slice(titles.indexOf('Merge'))).toEqual(['Merge', 'Deploying', 'Verifying', 'Done', 'Failed'])
    expect(within(screen.getByTestId('column-deploying')).getByTestId('card-71')).toBeInTheDocument()
    expect(within(screen.getByTestId('column-verifying')).getByTestId('card-72')).toBeInTheDocument()
    expect(within(screen.getByTestId('column-verified')).getByTestId('card-73')).toBeInTheDocument()
    const shipped = within(screen.getByTestId('verify-73'))
    expect(shipped.getByText('Verified')).toBeInTheDocument()
    expect(shipped.getByTestId('verify-release-73')).toHaveTextContent('r9f8e7d6')
    expect(shipped.getByTestId('verify-url-73')).toHaveAttribute('href', 'https://prod.example')
    expect(within(screen.getByTestId('verify-72')).getByText('Verifying')).toBeInTheDocument()
  })

  it('a failed verify shows its reason in Failed, not the issue run', async () => {
    setup(prodBoard())
    const failed = within(await screen.findByTestId('card-74'))
    expect(failed.getByText('Verify failed')).toBeInTheDocument()
    expect(failed.getByTestId('verify-error-74')).toHaveTextContent('GET /api/health returned 500')
  })

  it('a failed verify card has Roll back now and Retry verify behind a confirmation', async () => {
    m.verifyAction.mockResolvedValue({})
    setup(prodBoard())
    const failed = within(await screen.findByTestId('card-74'))
    await userEvent.click(failed.getByTestId('card-74-rollback'))
    await userEvent.click(await screen.findByRole('button', { name: 'Keep as is' }))
    expect(m.verifyAction).not.toHaveBeenCalled()
    await userEvent.click(failed.getByTestId('card-74-retry-verify'))
    await userEvent.click(await screen.findByTestId('card-74-verify-confirm'))
    await waitFor(() => expect(m.verifyAction).toHaveBeenCalledWith('test', '74', 2, 'retry-verify'))
    expect(failed.queryByTestId('card-74-toggle-off')).not.toBeInTheDocument() // no toggle on this card
  })

  it('a PR held in the line says who it waits for', async () => {
    setup(prodBoard())
    const held = within(await screen.findByTestId('card-70'))
    expect(held.getByTestId('merge-line-70')).toHaveTextContent('Queued · 2nd (after #71)')
    expect(held.getByTestId('merge-state-70')).toHaveTextContent(MERGE_OUTCOME.train.label)
  })

  it('a PR that adds too much test time shows "Adds 34 s of tests" on its card; one under the budget shows nothing', async () => {
    const base = prodBoard()
    const run70 = base.cards.find((c) => c.number === 70)?.run
    const cards = [
      card(70, 'done', { title: 'Slow tests', run: run70, merge_state: 'merged', test_time_note: 'Adds 34 s of tests' }),
      card(71, 'done', { title: 'Fast tests', run: run70, merge_state: 'merged' }),
    ]
    setup({ ...base, cards })
    expect(await within(await screen.findByTestId('card-70')).findByTestId('test-time-70')).toHaveTextContent('Adds 34 s of tests')
    expect(within(screen.getByTestId('card-71')).queryByTestId('test-time-71')).not.toBeInTheDocument()
  })

  it('Ask mode: a waiting card has no button of its own and links to the one deploy button', async () => {
    setup(prodBoard())
    const block = within(await screen.findByTestId('verify-71'))
    expect(block.getByText('Waiting for the next deploy')).toBeInTheDocument()
    expect(block.getByTestId('verify-waits-71')).toHaveTextContent('Goes live with the next deploy')
    expect(block.getByRole('link', { name: 'Open the Deploy all merged button' })).toHaveAttribute('href', '/r/test/deploy')
    expect(block.queryByTestId('approve-deploy-71')).not.toBeInTheDocument()
    expect(block.queryByTestId('cancel-deploy-71')).not.toBeInTheDocument()
  })

  it('the autonomy control saves Off / Ask / Auto', async () => {
    setup(prodBoard())
    const trigger = await screen.findByTestId('prod-verify-mode')
    expect(trigger).toHaveTextContent('Ask before deploy')
    await userEvent.click(trigger)
    await userEvent.click(await screen.findByRole('option', { name: 'Auto' }))
    await waitFor(() => expect(m.setProdVerify).toHaveBeenCalledWith('test', 'default', 'auto'))
  })

  it('a board without a Prod verify node has no control and no extra columns', async () => {
    setup(makeBoard())
    await screen.findByTestId('column-ready')
    expect(screen.queryByTestId('prod-verify-control')).not.toBeInTheDocument()
    expect(screen.queryByTestId('column-deploying')).not.toBeInTheDocument()
  })

  it('shows the banner while all deploys are paused', async () => {
    setup(prodBoard({ deploys_paused: true }))
    expect(await screen.findByTestId('deploys-paused-banner')).toHaveTextContent('All deploys are paused')
  })

  it('cards of Deploying and Verifying are runtime-driven: not draggable', () => {
    expect(isDraggable(column('d', 'Deploying', 'deploying'))).toBe(false)
    expect(isDraggable(column('v', 'Verifying', 'verifying'))).toBe(false)
    expect(isDraggable(column('x', 'Done', 'verified'))).toBe(true)
  })
})
