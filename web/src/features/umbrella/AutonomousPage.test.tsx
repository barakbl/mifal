import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { act, fireEvent, render, screen, waitFor, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { MemoryRouter, Route, Routes } from 'react-router'
import { beforeEach, describe, expect, it, vi } from 'vitest'
import { TooltipProvider } from '@/components/ui/tooltip'
import { api, HttpError } from '@/lib/api/client'
import { AutonomousPage } from './AutonomousPage'
import type { UmbrellaResult } from '@/lib/api/types'
import { lanesOf, logOf, resultOf, UMBRELLA, type Scenario } from './fixtures'

vi.mock('@/lib/api/client', async (orig) => {
  const mod = await orig<typeof import('@/lib/api/client')>()
  return { ...mod, api: { getUmbrellaResult: vi.fn(), getUmbrellaLog: vi.fn(), fixUmbrella: vi.fn(), approveUmbrella: vi.fn(), dropPromise: vi.fn(), raiseUmbrellaLimit: vi.fn(), retryIntegration: vi.fn() } }
})
const m = api as unknown as Record<string, ReturnType<typeof vi.fn>>

function setup(scenario: Scenario, result: UmbrellaResult = resultOf(scenario)) {
  m.getUmbrellaResult.mockResolvedValue(result)
  m.getUmbrellaLog.mockResolvedValue(logOf())
  const qc = new QueryClient({ defaultOptions: { queries: { retry: false }, mutations: { retry: false } } })
  render(
    <QueryClientProvider client={qc}>
      <TooltipProvider>
        <MemoryRouter initialEntries={['/r/test/runs/1522/1']}>
          <Routes><Route path="/r/:repo/runs/:ticket/:seq" element={<AutonomousPage n={UMBRELLA} />} /></Routes>
        </MemoryRouter>
      </TooltipProvider>
    </QueryClientProvider>,
  )
  return qc
}

beforeEach(() => { vi.resetAllMocks() })

describe('while it runs', () => {
  it('shows the one line, the promises, the money and the tickets, and asks for nothing', async () => {
    setup('running')
    expect(await screen.findByTestId('umbrella-now')).toHaveTextContent('Gate, round 2: 3 fix tickets are running')
    expect(screen.getByTestId('promises-count')).toHaveTextContent('31 of 43 met')
    expect(screen.getByTestId('umbrella-promises')).toHaveTextContent('4 more are built and wait for the gate')
    expect(screen.getByTestId('money-line')).toHaveTextContent('$58 used, about $97 expected, limit $150')
    expect(screen.getByTestId('raise-limit')).toBeInTheDocument()
    expect(screen.getAllByTestId('umbrella-ticket')).toHaveLength(5)
    // nothing on the page asks for an answer: no bar, no result, no checkbox, no Approve or Fix
    expect(screen.queryByTestId('decision-bar')).toBeNull()
    expect(screen.queryByTestId('umbrella-result')).toBeNull()
    expect(screen.queryAllByRole('checkbox')).toHaveLength(0)
    expect(screen.queryByRole('button', { name: /Approve|Fix/ })).toBeNull()
  })

  it('"Set aside" is a state of its own, and each ticket has its estimate and real cost', async () => {
    setup('running')
    const rows = await screen.findAllByTestId('umbrella-ticket')
    const aside = rows.find((r) => r.dataset.state === 'set_aside')!
    expect(within(aside).getByTestId('ticket-state')).toHaveTextContent('Set aside')
    expect(within(aside).getByTestId('ticket-money')).toHaveTextContent('est. $6 · $11 spent')
    expect(within(rows[2]).getByTestId('ticket-state')).toHaveTextContent('Running')
    expect(within(rows[4]).getByTestId('ticket-state')).toHaveTextContent('Waiting')
  })

  it('lists the log newest first', async () => {
    setup('running')
    const rows = await screen.findAllByTestId('umbrella-log-row')
    expect(rows.map((r) => r.dataset.kind)).toEqual(['estimate', 'set_aside', 'decided', 'contract', 'start'])
  })

  it('raises the limit only with a higher number', async () => {
    const user = userEvent.setup()
    m.raiseUmbrellaLimit.mockResolvedValue(logOf())
    setup('running')
    await user.click(await screen.findByTestId('raise-limit'))
    const input = await screen.findByTestId('raise-limit-input')
    await user.clear(input)
    await user.type(input, '100')
    expect(screen.getByTestId('raise-limit-confirm')).toBeDisabled()
    await user.clear(input)
    await user.type(input, '300')
    await user.click(screen.getByTestId('raise-limit-confirm'))
    await waitFor(() => expect(m.raiseUmbrellaLimit).toHaveBeenCalledWith('test', UMBRELLA, 300))
  })
})

describe('when it is the owner’s turn', () => {
  it('puts the summary first, then the open promises, and approves with nothing chosen', async () => {
    const user = userEvent.setup()
    m.approveUmbrella.mockResolvedValue(resultOf('everything_met'))
    setup('everything_met')
    expect(await screen.findByTestId('summary-line')).toHaveTextContent('41 of 43 promises met, all tests green, $97 of $150, 9 hours')
    expect(screen.queryByTestId('part-not-met')).toBeNull() // an empty part is not shown
    expect(screen.queryByTestId('part-aside')).toBeNull()
    expect(screen.getByTestId('part-person')).toBeInTheDocument()
    const bar = screen.getByTestId('bar-main')
    expect(bar).toHaveTextContent('Approve and merge')
    expect(bar).toBeEnabled()
    await user.click(bar)
    await user.click(await screen.findByTestId('approve-confirm'))
    await waitFor(() => expect(m.approveUmbrella).toHaveBeenCalledWith('test', UMBRELLA))
  })

  it('shows the parts in the ticket’s order', async () => {
    setup('some_not_met')
    await screen.findByTestId('umbrella-result')
    const order = ['result-summary', 'part-not-met', 'part-problems', 'part-person', 'part-changes', 'part-decided', 'part-aside']
    const positions = order.map((id) => screen.getByTestId(id))
    for (let i = 1; i < positions.length; i++) {
      expect(positions[i - 1].compareDocumentPosition(positions[i]) & Node.DOCUMENT_POSITION_FOLLOWING).toBeTruthy()
    }
    // only "yours to decide" has a box; what mifal did on its own is a closed list without one
    const decided = within(screen.getByTestId('part-decided')).getAllByTestId('result-row')
    expect(decided).toHaveLength(1)
    expect(decided[0]).toHaveTextContent('Yours to decide')
    const own = screen.getByTestId('decided-own')
    expect(own).toHaveTextContent('What mifal did on its own (1)')
    expect(within(own).queryAllByRole('checkbox')).toHaveLength(0)
    expect((own as HTMLDetailsElement).open).toBe(false)
  })

  it('the open remarks come right after the other problems, and the first line says Ready to merge', async () => {
    setup('ready_with_remarks')
    expect(await screen.findByTestId('summary-why')).toHaveTextContent('Ready to merge. 1 check could not run.')
    expect(screen.getByTestId('summary-line')).toHaveTextContent('25 of 27 promises met')
    const order = ['result-summary', 'part-problems', 'part-remarks', 'part-person', 'part-decided']
    const nodes = order.map((id) => screen.getByTestId(id))
    for (let i = 1; i < nodes.length; i++) expect(nodes[i - 1].compareDocumentPosition(nodes[i]) & Node.DOCUMENT_POSITION_FOLLOWING).toBeTruthy()
    const part = screen.getByTestId('part-remarks')
    expect(within(part).getAllByTestId('result-row')).toHaveLength(8)
    expect(part).toHaveTextContent('Fix runs the final check again (last time: $3.02, 6 minutes).')
    expect(within(part).getAllByTestId('result-row')[0]).toHaveTextContent('Said by Code review, UI review, Spec review')
    expect(within(part).getByTestId('remarks-nice')).toHaveTextContent('3 nice-to-have remarks are in the review run')
    expect(within(part).getByRole('link', { name: 'the review run' })).toHaveAttribute('href', expect.stringContaining('/runs/1522/7'))
    expect(screen.getByTestId('decided-own')).toHaveTextContent('What mifal did on its own (9)')
  })

  it('with no decision of the owner, "Decided without you" has no list box, only the closed list', async () => {
    const base = resultOf('ready_with_remarks')
    setup('ready_with_remarks', { ...base, decided: base.decided.map((d) => ({ ...d, yours: false })) })
    const part = await screen.findByTestId('part-decided')
    expect(within(part).queryAllByTestId('result-row')).toHaveLength(0)
    expect(part.querySelectorAll(':scope > ul')).toHaveLength(0)
    expect(within(part).getByTestId('decided-own')).toHaveTextContent('What mifal did on its own (10)')
  })

  it('ticking two remarks sends both ids, and the confirm window says how many remarks stay open', async () => {
    const user = userEvent.setup()
    m.fixUmbrella.mockResolvedValue(resultOf('ready_with_remarks'))
    m.approveUmbrella.mockResolvedValue(resultOf('ready_with_remarks'))
    setup('ready_with_remarks')
    await screen.findByTestId('umbrella-result')
    await user.click(screen.getByTestId('bar-main'))
    expect(await screen.findByTestId('approve-sheet')).toHaveTextContent('8 remarks stay open.')
    await user.click(screen.getByRole('button', { name: 'Cancel' }))
    const choice = (row: string) => screen.getAllByTestId('row-choice').find((c) => (c as HTMLInputElement).dataset.row === row)!
    await user.click(choice('remark:00000001'))
    await user.click(choice('remark:00000003'))
    await user.click(screen.getByTestId('bar-main'))
    await waitFor(() => expect(m.fixUmbrella).toHaveBeenCalledWith('test', UMBRELLA, ['remark:00000001', 'remark:00000003'], ''))
  })

  it('shows no remarks part when there are none', async () => {
    setup('everything_met')
    await screen.findByTestId('umbrella-result')
    expect(screen.queryByTestId('part-remarks')).toBeNull()
    expect(screen.queryByTestId('remarks-nice')).toBeNull()
  })

  it('says why Approve is not possible and offers Check again', async () => {
    const user = userEvent.setup()
    m.fixUmbrella.mockResolvedValue(resultOf('some_not_met'))
    setup('some_not_met')
    expect(await screen.findByTestId('approve-blocked')).toHaveTextContent('2 promises are open')
    expect(screen.getByTestId('bar-main')).toBeDisabled()
    await user.click(screen.getByTestId('bar-check-again'))
    await waitFor(() => expect(m.fixUmbrella).toHaveBeenCalledWith('test', UMBRELLA, [], ''))
  })

  it('stopped at the limit: says so, and Approve says what is needed', async () => {
    setup('limit')
    expect(await screen.findByTestId('summary-why')).toHaveTextContent('It stopped at the limit')
    expect(screen.getByTestId('approve-blocked')).toHaveTextContent('raise the limit')
    expect(screen.getByTestId('raise-limit')).toBeInTheDocument()
  })

  it('a chosen row turns the main button into "Fix N chosen" with a field for own words', async () => {
    const user = userEvent.setup()
    m.fixUmbrella.mockResolvedValue(resultOf('some_not_met'))
    setup('some_not_met')
    await screen.findByTestId('umbrella-result')
    expect(screen.queryByTestId('bar-words')).toBeNull()
    const choice = (row: string) => screen.getAllByTestId('row-choice').find((c) => (c as HTMLInputElement).dataset.row === row)!
    await user.click(choice('promise:C7'))
    expect(screen.getByTestId('bar-main')).toHaveTextContent('Fix 1 chosen')
    await user.click(choice('person:C40'))
    expect(screen.getByTestId('bar-main')).toHaveTextContent('Fix 2 chosen')
    await user.type(screen.getByTestId('bar-words'), 'Keep the tags')
    await user.click(screen.getByTestId('bar-main'))
    await waitFor(() => expect(m.fixUmbrella).toHaveBeenCalledWith('test', UMBRELLA, ['promise:C7', 'person:C40'], 'Keep the tags'))
  })

  it('a refusal shows in the bar and the choice and the words stay', async () => {
    const user = userEvent.setup()
    m.fixUmbrella.mockRejectedValue(new HttpError(409, 'error: the limit is reached, so nothing new starts. next: raise the limit first', {}))
    setup('some_not_met')
    await screen.findByTestId('umbrella-result')
    await user.click(screen.getAllByTestId('row-choice')[0])
    await user.type(screen.getByTestId('bar-words'), 'Keep the tags')
    await user.click(screen.getByTestId('bar-main'))
    expect(await screen.findByTestId('bar-error')).toHaveTextContent('raise the limit first')
    expect((screen.getAllByTestId('row-choice')[0] as HTMLInputElement).checked).toBe(true)
    expect(screen.getByTestId('bar-words')).toHaveValue('Keep the tags')
  })

  it('"Something else" opens the words field with nothing chosen, and the button becomes Fix', async () => {
    const user = userEvent.setup()
    setup('everything_met')
    await user.click(await screen.findByTestId('bar-something-else'))
    await user.type(screen.getByTestId('bar-words'), 'Also a keyboard shortcut')
    expect(screen.getByTestId('bar-main')).toHaveTextContent(/^Fix$/)
  })

  it('a promise that could not be checked, and a dropped change, cannot be chosen; Drop asks first', async () => {
    const user = userEvent.setup()
    m.dropPromise.mockResolvedValue(resultOf('some_not_met'))
    setup('some_not_met')
    await screen.findByTestId('umbrella-result')
    const problems = within(screen.getByTestId('part-problems')).getAllByTestId('result-row')
    expect(within(problems[0]).getByRole('checkbox')).toBeInTheDocument()
    expect(within(problems[1]).queryByRole('checkbox')).toBeNull()
    await user.click(screen.getAllByTestId('drop-promise')[0])
    expect(m.dropPromise).not.toHaveBeenCalled()
    await user.click(await screen.findByTestId('drop-confirm'))
    await waitFor(() => expect(m.dropPromise).toHaveBeenCalledWith('test', UMBRELLA, 'C7'))
  })

  it('lists the tickets that were not built because the lane they wait for was set aside, and says so in the hint of Set aside (#1584)', async () => {
    setup('some_not_met', { ...resultOf('some_not_met'), not_built: [{ ticket: 1530, reason: 'Waits for lane #1526, which was not built' }] })
    await screen.findByTestId('umbrella-result')
    const part = screen.getByTestId('part-not-built')
    const rows = within(part).getAllByTestId('result-row')
    expect(rows).toHaveLength(1)
    expect(rows[0]).toHaveTextContent('#1530')
    expect(rows[0]).toHaveTextContent('Waits for lane #1526, which was not built')
    expect(within(rows[0]).queryByRole('checkbox')).toBeNull() // nothing to choose: trying the lane again releases it
    expect(screen.getByTestId('part-aside')).toHaveTextContent('Tickets that wait for them were not built')
  })

  it('shows no "Not built" part when nothing was left out, and the old hint', async () => {
    setup('some_not_met')
    await screen.findByTestId('umbrella-result')
    expect(screen.queryByTestId('part-not-built')).toBeNull()
    expect(screen.getByTestId('part-aside')).toHaveTextContent('Nothing waits for them.')
  })

  it('stuck: shows the reason and Check again', async () => {
    m.getUmbrellaResult.mockResolvedValue({ ...resultOf('running'), phase: 'stuck', now: 'Stopped: Every ticket was set aside', failure: 'Every ticket was set aside' })
    m.getUmbrellaLog.mockResolvedValue(logOf())
    m.retryIntegration.mockResolvedValue({ ok: true, message: 'Checking again' })
    const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } })
    render(<QueryClientProvider client={qc}><MemoryRouter initialEntries={['/r/test/x']}><Routes><Route path="/r/:repo/x" element={<AutonomousPage n={UMBRELLA} />} /></Routes></MemoryRouter></QueryClientProvider>)
    expect(await screen.findByTestId('umbrella-stuck')).toHaveTextContent('Every ticket was set aside')
    await userEvent.setup().click(screen.getByTestId('stuck-check-again'))
    await waitFor(() => expect(m.retryIntegration).toHaveBeenCalledWith('test', UMBRELLA))
  })
})

describe('#1571: a lost request, too many rows, an umbrella on hold', () => {
  it('a refresh that fails keeps the page, the chosen rows and the words, and says when it was last read', async () => {
    const user = userEvent.setup()
    const qc = setup('some_not_met')
    await screen.findByTestId('umbrella-result')
    await user.click(screen.getAllByTestId('row-choice')[0])
    await user.type(screen.getByTestId('bar-words'), 'Keep the tags')
    m.getUmbrellaResult.mockRejectedValue(new HttpError(500, 'boom', {}))
    await act(async () => { await qc.refetchQueries({ queryKey: ['repo', 'test', 'umbrella'] }) })
    expect(await screen.findByTestId('umbrella-stale')).toHaveTextContent(/^Could not refresh\. Shown as of \d{2}:\d{2}\.$/)
    expect(screen.queryByTestId('umbrella-error')).toBeNull()
    expect(screen.getByTestId('umbrella-result')).toBeInTheDocument()
    expect((screen.getAllByTestId('row-choice')[0] as HTMLInputElement).checked).toBe(true)
    expect(screen.getByTestId('bar-words')).toHaveValue('Keep the tags')
  })

  it('with no result yet the error still takes the place of the page', async () => {
    m.getUmbrellaResult.mockRejectedValue(new HttpError(500, 'boom', {}))
    m.getUmbrellaLog.mockResolvedValue(logOf())
    const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } })
    render(<QueryClientProvider client={qc}><MemoryRouter initialEntries={['/r/test/x']}><Routes><Route path="/r/:repo/x" element={<AutonomousPage n={UMBRELLA} />} /></Routes></MemoryRouter></QueryClientProvider>)
    expect(await screen.findByTestId('umbrella-error')).toBeInTheDocument()
    expect(screen.queryByTestId('autonomous-page')).toBeNull()
  })

  it('above 30 chosen rows the button is off and says "Choose up to 30"; 30 are fine', async () => {
    const base = resultOf('some_not_met')
    const many = { ...base, not_met: Array.from({ length: 31 }, (_, i) => ({ id: `promise:P${i}`, text: `Promise ${i}`, state: 'not_met' as const, why: 'red', tried: [] as number[] })) }
    setup('some_not_met', many)
    await screen.findByTestId('umbrella-result')
    const boxes = screen.getAllByTestId('row-choice')
    expect(boxes.length).toBeGreaterThanOrEqual(31)
    for (const b of boxes.slice(0, 30)) fireEvent.click(b)
    expect(screen.getByTestId('bar-main')).toBeEnabled()
    expect(screen.queryByTestId('bar-too-many')).toBeNull()
    fireEvent.click(boxes[30])
    expect(screen.getByTestId('bar-main')).toBeDisabled()
    expect(screen.getByTestId('bar-too-many')).toHaveTextContent('Choose up to 30')
    expect(screen.getByTestId('bar-main')).toHaveAttribute('aria-describedby', 'bar-too-many')
  })

  it('an umbrella on hold says so and shows no spinner', async () => {
    setup('running', { ...resultOf('running'), on_hold: true, now: 'On hold: move it to Ready to go on' })
    expect(await screen.findByTestId('umbrella-now')).toHaveTextContent('On hold: move it to Ready to go on')
    expect(screen.getByTestId('umbrella-now').querySelector('.animate-spin')).toBeNull()
  })
})

describe('the numbers for each lane (#1585)', () => {
  const phases: Array<[string, Scenario]> = [['your_turn', 'everything_met'], ['merging', 'everything_met'], ['done', 'everything_met']]
  it.each(phases)('shows a card for each lane in %s', async (phase, scenario) => {
    setup(scenario, { ...resultOf(scenario), phase, lanes: lanesOf() })
    const cards = await screen.findAllByTestId('umbrella-lane')
    expect(cards).toHaveLength(2)
    const posts = cards[0]
    expect(within(posts).getByTestId('lane-steps')).toHaveTextContent('3')
    expect(within(posts).getByTestId('lane-time')).toHaveTextContent('1 h 30 min')
    expect(within(posts).getByTestId('lane-cost')).toHaveTextContent('$12')
    expect(within(posts).getByTestId('lane-rounds')).toHaveTextContent('4')
    expect(within(posts).getByTestId('lane-review')).toHaveTextContent('2 blocking, 3 smaller')
    expect(within(posts).getByTestId('lane-final')).toHaveTextContent('1 blocking, 0 smaller')
    expect(within(posts).getByRole('link', { name: '#1530' })).toHaveAttribute('href', '/r/test/runs/1530/1')
    // a lane that was not reviewed says so, and has no link to a run it does not have
    expect(within(cards[1]).getByTestId('lane-review')).toHaveTextContent('not reviewed')
    expect(within(cards[1]).getByTestId('lane-final')).toHaveTextContent('not reviewed')
    expect(within(cards[1]).queryByRole('link')).toBeNull()
    expect(screen.getByTestId('umbrella-lanes')).toHaveTextContent("what the lane's own review missed")
  })

  it('shows nothing without lanes', async () => {
    setup('everything_met')
    expect(await screen.findByTestId('autonomous-page')).toBeInTheDocument()
    expect(screen.queryByTestId('umbrella-lanes')).toBeNull()
  })

  it('does not show the lanes while the umbrella runs', async () => {
    setup('running', { ...resultOf('running'), lanes: lanesOf() })
    expect(await screen.findByTestId('autonomous-page')).toBeInTheDocument()
    expect(screen.queryByTestId('umbrella-lanes')).toBeNull()
  })
})
