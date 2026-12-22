import { act, fireEvent, screen, waitFor, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { beforeEach, describe, expect, it, vi } from 'vitest'
import { makeList, makeRepo, renderApp, stubMatchMedia } from '@/features/repos/testUtils'
import { api, HttpError } from '@/lib/api/client'
import { applyServerEvent } from '@/lib/api/events'
import { makeRecent, makeTicket, makeTriage } from './fixtures'
import TriagePage from './TriagePage'
import { BOARDS, SUGGESTION } from '@/features/board/newTicketTestKit'

vi.mock('@/components/site-header', () => ({ SiteHeader: () => null }))
vi.mock('@/lib/api/client', async (orig) => {
  const mod = await orig<typeof import('@/lib/api/client')>()
  return { ...mod, api: { getTriage: vi.fn(), applyTriage: vi.fn(), undoTriage: vi.fn(), closeTriage: vi.fn(), undoTriageBatch: vi.fn(), listRepos: vi.fn(), listWorkflows: vi.fn(), suggestBoard: vi.fn(), createIssue: vi.fn(), activeSkills: vi.fn() } }
})
const m = api as unknown as Record<string, ReturnType<typeof vi.fn>>

const three = [
  makeTicket({ number: 1, title: 'Refund webhook loops' }),
  makeTicket({ number: 2, title: 'Grid jumps on slow 3G', suggestion: { board: 'storefront', reason: '', confidence: 0.78, runner_ups: [] } }),
  makeTicket({ number: 3, title: 'Biometric prompt twice', suggestion: null }),
]

beforeEach(() => {
  vi.resetAllMocks()
  stubMatchMedia()
  m.listRepos.mockResolvedValue(makeList([makeRepo({ id: 'widgets', name: 'Widgets' }), makeRepo({ id: 'api', name: 'API' })]))
})

const open = (search = '') => renderApp(<TriagePage />, { path: `/triage${search}`, route: '/triage' })

describe('Triage list: Close', () => {
  it('closes one ticket from its row action', async () => {
    m.getTriage.mockResolvedValue(makeTriage(three))
    m.closeTriage.mockResolvedValue({ number: 1, state: 'triaged', via: 'closed' })
    open()
    const rows = await screen.findAllByTestId('triage-row')
    await userEvent.click(within(rows[0]).getByRole('button', { name: 'Close #1' }))
    await userEvent.click(within(await screen.findByTestId('close-dialog')).getByTestId('close-confirm'))
    await waitFor(() => expect(m.closeTriage).toHaveBeenCalledWith('widgets', 1, { reason: 'not_planned', comment: null, duplicate_of: null }))
    expect(m.closeTriage).toHaveBeenCalledTimes(1)
  })

  it('bulk close: a ticket that fails keeps its row and shows the error, the others still close', async () => {
    m.getTriage.mockResolvedValue(makeTriage(three))
    m.closeTriage.mockImplementation(async (_repo: string, n: number) => {
      if (n === 2) throw new HttpError(502, 'Could not close #2: GitHub said no')
      return { number: n, state: 'triaged', via: 'closed' }
    })
    open()
    await screen.findAllByTestId('triage-row')
    await userEvent.click(screen.getByTestId('triage-select-all'))
    await userEvent.click(screen.getByTestId('bulk-close'))
    const dialog = await screen.findByTestId('close-dialog')
    expect(within(dialog).queryByRole('radio', { name: /Duplicate/ })).toBeNull()
    await userEvent.type(within(dialog).getByTestId('close-comment'), 'old samples')
    await userEvent.click(within(dialog).getByTestId('close-confirm'))
    await waitFor(() => expect(m.closeTriage).toHaveBeenCalledTimes(3))
    for (const n of [1, 2, 3]) expect(m.closeTriage).toHaveBeenCalledWith('widgets', n, { reason: 'not_planned', comment: 'old samples', duplicate_of: null })
    const err = await screen.findByTestId('close-row-error')
    expect(err).toHaveTextContent('GitHub said no')
    expect(screen.getByTestId('close-summary')).toHaveTextContent('2 tickets closed, 1 failed')
  })
})

describe('Triage list: opening the wizard', () => {
  const items = [
    makeTicket({ repo: 'widgets', number: 1, title: 'One' }),
    makeTicket({ repo: 'api', number: 2, title: 'Two' }),
    makeTicket({ repo: 'widgets', number: 3, title: 'Three', suggestion: null }),
    makeTicket({ repo: 'widgets', number: 4, title: 'Four' }),
  ]
  beforeEach(() => m.getTriage.mockResolvedValue(makeTriage(items)))
  const here = (r: { router: { state: { location: { pathname: string; state: unknown } } } }) => r.router.state.location

  it('a row title opens that ticket with the queue of its repo; the checkbox and the #N link do not navigate', async () => {
    const r = open()
    const rows = await screen.findAllByTestId('triage-row')
    await userEvent.click(within(rows[0]).getByTestId('triage-select'))
    const link = within(rows[0]).getByTestId('triage-issue-link')
    link.addEventListener('click', (e) => e.preventDefault())
    await userEvent.click(link)
    expect(here(r).pathname).toBe('/triage')
    await userEvent.click(within(rows[2]).getByTestId('triage-title'))
    await waitFor(() => expect(here(r).pathname).toBe('/r/widgets/triage/3'))
    expect(here(r).state).toEqual({ queue: [1, 3, 4], age: 'any' })
  })

  it('Enter on a focused title opens the wizard', async () => {
    const r = open()
    const rows = await screen.findAllByTestId('triage-row')
    within(rows[1]).getByTestId('triage-title').focus()
    await userEvent.keyboard('{Enter}')
    await waitFor(() => expect(here(r).pathname).toBe('/r/api/triage/2'))
  })

  it('"Triage all" queues the whole visible list of the first ticket\'s repo', async () => {
    const r = open()
    await screen.findAllByTestId('triage-row')
    await userEvent.click(screen.getByTestId('start-triage'))
    await waitFor(() => expect(here(r).pathname).toBe('/r/widgets/triage/1'))
    expect(here(r).state).toEqual({ queue: [1, 3, 4], age: 'any' })
  })

  it('"Triage all" with a repo filter queues only the filtered tickets and says "filtered"', async () => {
    m.getTriage.mockResolvedValue(makeTriage([items[1]]))
    const r = open('?repo=api&age=week')
    await screen.findAllByTestId('triage-row')
    expect(m.getTriage).toHaveBeenCalledWith(expect.objectContaining({ repo: 'api' }))
    expect(screen.getByTestId('start-triage')).toHaveTextContent('Triage 1 filtered one by one')
    await userEvent.click(screen.getByTestId('start-triage'))
    await waitFor(() => expect(here(r).pathname).toBe('/r/api/triage/2'))
    expect(here(r).state).toEqual({ queue: [2], age: 'week' })
  })

  it('says how many the queue holds when the list spans repos', async () => {
    open()
    await screen.findAllByTestId('triage-row')
    expect(screen.getByTestId('start-triage')).toHaveTextContent('Triage 3 of 4 in Widgets one by one')
  })

  it('"Triage selected" queues only the selected tickets in list order, including one without a suggestion', async () => {
    const r = open()
    const rows = await screen.findAllByTestId('triage-row')
    await userEvent.click(within(rows[3]).getByTestId('triage-select'))
    await userEvent.click(within(rows[2]).getByTestId('triage-select'))
    expect(screen.getByTestId('bulk-apply')).toHaveTextContent('Apply suggestions (1)')
    await userEvent.click(screen.getByTestId('bulk-triage'))
    await waitFor(() => expect(here(r).pathname).toBe('/r/widgets/triage/3'))
    expect(here(r).state).toEqual({ queue: [3, 4], age: 'any' })
  })
})

describe('Triage list', () => {
  it('shows a skeleton with the loaded row\'s checkbox and chip slots while loading', () => {
    m.getTriage.mockReturnValue(new Promise(() => {}))
    open()
    const rows = screen.getAllByTestId('triage-skeleton-row')
    expect(rows.length).toBeGreaterThan(3)
    for (const r of rows) {
      expect(within(r).getByTestId('skeleton-checkbox')).toBeInTheDocument()
      expect(within(r).getByTestId('skeleton-chip')).toBeInTheDocument()
    }
  })

  it('lists title, repo, issue link, age and the suggestion chip; a ticket without one gets a compact chip that explains the threshold', async () => {
    m.getTriage.mockResolvedValue(makeTriage(three))
    open()
    const rows = await screen.findAllByTestId('triage-row')
    expect(rows).toHaveLength(3)
    expect(within(rows[0]).getByTestId('triage-title')).toHaveTextContent('Refund webhook loops')
    expect(within(rows[0]).getByText('Widgets')).toBeInTheDocument()
    expect(within(rows[0]).getByTestId('triage-issue-link')).toHaveAttribute('href', 'https://github.com/acme/widgets/issues/11')
    expect(within(rows[0]).getByTestId('suggestion-chip')).toHaveTextContent('checkout91%')
    const none = within(rows[2]).getByTestId('no-suggestion-chip')
    expect(none).toHaveTextContent('No suggestion')
    expect(within(rows[2]).getByTestId('triage-select')).toBeEnabled()
    await userEvent.click(none)
    expect(await screen.findByText(/less than 50% sure/)).toBeInTheDocument()
  })

  it('filters by repo and age through the API', async () => {
    m.getTriage.mockResolvedValue(makeTriage(three))
    const { router } = open()
    await screen.findAllByTestId('triage-row')
    expect(m.getTriage).toHaveBeenLastCalledWith({})
    await userEvent.selectOptions(screen.getByTestId('filter-repo'), 'api')
    await waitFor(() => expect(m.getTriage).toHaveBeenLastCalledWith({ repo: 'api' }))
    await userEvent.selectOptions(screen.getByTestId('filter-age'), 'older-week')
    await waitFor(() => expect(m.getTriage).toHaveBeenLastCalledWith({ repo: 'api', min_age_days: 7 }))
    expect(router.state.location.search).toBe('?repo=api&age=older-week')
  })

  it('starts from the filters in the URL (the board entry opens /triage?repo=)', async () => {
    m.getTriage.mockResolvedValue(makeTriage(three))
    open('?repo=widgets')
    await screen.findAllByTestId('triage-row')
    expect(m.getTriage).toHaveBeenCalledWith({ repo: 'widgets' })
    expect(screen.getByTestId('filter-repo')).toHaveValue('widgets')
  })

  it('"Autonomy for all" sends one level with every batch', async () => {
    const items = [makeTicket({ repo: 'widgets', number: 1 }), makeTicket({ repo: 'api', number: 2 })]
    m.getTriage.mockResolvedValue(makeTriage(items))
    m.applyTriage.mockImplementation((repo: string, numbers: number[]) => Promise.resolve({ batch: `b-${repo}`, applied: numbers, skipped: [] }))
    open()
    await screen.findAllByTestId('triage-row')
    await userEvent.click(screen.getByTestId('triage-select-all'))
    expect(screen.getByTestId('bulk-level-suggested')).toHaveAttribute('aria-checked', 'true')
    await userEvent.click(screen.getByTestId('bulk-level-1'))
    expect(screen.getByTestId('bulk-level-1')).toHaveAttribute('aria-checked', 'true')
    await userEvent.click(screen.getByTestId('bulk-apply'))
    await waitFor(() => expect(m.applyTriage).toHaveBeenCalledTimes(2))
    expect(m.applyTriage).toHaveBeenCalledWith('widgets', [1], 1)
    expect(m.applyTriage).toHaveBeenCalledWith('api', [2], 1)
  })

  it('"Apply & Ready" applies with ready:true and offers no undo bar (#581)', async () => {
    m.getTriage.mockResolvedValue(makeTriage([makeTicket({ repo: 'widgets', number: 1 })]))
    m.applyTriage.mockResolvedValue({ batch: 'b1', applied: [1], skipped: [] })
    open()
    await screen.findAllByTestId('triage-row')
    await userEvent.click(screen.getByTestId('triage-select-all'))
    await userEvent.click(screen.getByTestId('bulk-apply-ready'))
    await waitFor(() => expect(m.applyTriage).toHaveBeenCalledWith('widgets', [1], undefined, true))
    expect(screen.queryByTestId('undo-all')).toBeNull()
  })

  it('"Triage selected" hands the chosen level to the wizard', async () => {
    m.getTriage.mockResolvedValue(makeTriage([makeTicket({ repo: 'widgets', number: 1 }), makeTicket({ repo: 'widgets', number: 4 })]))
    const r = open()
    await screen.findAllByTestId('triage-row')
    await userEvent.click(screen.getByTestId('triage-select-all'))
    await userEvent.click(screen.getByTestId('bulk-level-2'))
    await userEvent.click(screen.getByTestId('bulk-triage'))
    await waitFor(() => expect(r.router.state.location.pathname).toBe('/r/widgets/triage/1'))
    expect(r.router.state.location.state).toEqual({ queue: [1, 4], age: 'any', level: 2 })
  })

  it('selects, applies the suggestions per repo and offers one click to undo the whole batch', async () => {
    const items = [makeTicket({ repo: 'widgets', number: 1 }), makeTicket({ repo: 'api', number: 2 }), makeTicket({ repo: 'widgets', number: 3, suggestion: null })]
    m.getTriage.mockResolvedValue(makeTriage(items))
    m.applyTriage.mockImplementation((repo: string, numbers: number[]) => Promise.resolve({ batch: `b-${repo}`, applied: numbers, skipped: [] }))
    m.undoTriageBatch.mockImplementation((_r: string, batch: string) => Promise.resolve({ batch, undone: [1], skipped: [] }))
    open()
    await screen.findAllByTestId('triage-row')
    await userEvent.click(screen.getByTestId('triage-select-all'))
    expect(screen.getByTestId('bulk-count')).toHaveTextContent('3 selected')
    expect(screen.getByTestId('bulk-apply')).toHaveTextContent('Apply suggestions (2)') // the one without a suggestion is skipped
    await userEvent.click(screen.getByTestId('bulk-apply'))
    await waitFor(() => expect(m.applyTriage).toHaveBeenCalledTimes(2))
    expect(m.applyTriage).toHaveBeenCalledWith('widgets', [1])
    expect(m.applyTriage).toHaveBeenCalledWith('api', [2])
    const bar = await screen.findByTestId('undo-batch-bar')
    expect(bar).toHaveTextContent('2 tickets triaged')
    expect(bar).toHaveAttribute('aria-live', 'polite')
    await userEvent.click(screen.getByTestId('undo-all'))
    await waitFor(() => expect(m.undoTriageBatch).toHaveBeenCalledTimes(2))
    expect(m.undoTriageBatch).toHaveBeenCalledWith('widgets', 'b-widgets')
    expect(m.undoTriageBatch).toHaveBeenCalledWith('api', 'b-api')
    await waitFor(() => expect(screen.queryByTestId('undo-batch-bar')).toBeNull())
  })

  it('after a partial undo, a second Undo all sends only the batches that are left', async () => {
    const items = [makeTicket({ repo: 'widgets', number: 1 }), makeTicket({ repo: 'api', number: 2 })]
    m.getTriage.mockResolvedValue(makeTriage(items))
    m.applyTriage.mockImplementation((repo: string, numbers: number[]) => Promise.resolve({ batch: `b-${repo}`, applied: numbers, skipped: [] }))
    m.undoTriageBatch.mockImplementation((_r: string, batch: string) => Promise.resolve(
      batch === 'b-widgets' ? { batch, undone: [1], skipped: [] } : { batch, undone: [], skipped: [{ number: 2, reason: 'moved_on' }] }))
    open()
    await screen.findAllByTestId('triage-row')
    await userEvent.click(screen.getByTestId('triage-select-all'))
    await userEvent.click(screen.getByTestId('bulk-apply'))
    await userEvent.click(await screen.findByTestId('undo-all'))
    await waitFor(() => expect(m.undoTriageBatch).toHaveBeenCalledTimes(2))
    expect(await screen.findByTestId('undo-batch-bar')).toHaveTextContent('1 could not be undone')
    m.undoTriageBatch.mockClear()
    await userEvent.click(screen.getByTestId('undo-all'))
    await waitFor(() => expect(m.undoTriageBatch).toHaveBeenCalledTimes(1))
    expect(m.undoTriageBatch).toHaveBeenCalledWith('api', 'b-api')
  })

  it('shortens the bulk close dialog to the first five numbers and a count', async () => {
    const items = Array.from({ length: 8 }, (_, i) => makeTicket({ number: i + 1, title: `T${i + 1}` }))
    m.getTriage.mockResolvedValue(makeTriage(items))
    open()
    await screen.findAllByTestId('triage-row')
    await userEvent.click(screen.getByTestId('triage-select-all'))
    await userEvent.click(screen.getByTestId('bulk-close'))
    const dialog = await screen.findByTestId('close-dialog')
    expect(dialog).toHaveTextContent('#1, #2, #3, #4, #5 +3 more')
    expect(dialog).not.toHaveTextContent('#6')
  })

  it('keeps the autonomy radios as direct children of their group', async () => {
    m.getTriage.mockResolvedValue(makeTriage(three))
    open()
    await userEvent.click((await screen.findAllByTestId('triage-select'))[0])
    const group = screen.getByRole('radiogroup', { name: 'Autonomy for all' })
    const radios = within(group).getAllByRole('radio')
    expect(radios.length).toBeGreaterThan(1)
    for (const r of radios) expect(r.parentElement).toBe(group)
  })

  it('says why a ticket was skipped and when a repo failed', async () => {
    m.getTriage.mockResolvedValue(makeTriage([makeTicket({ repo: 'widgets', number: 1 }), makeTicket({ repo: 'api', number: 2 })]))
    m.applyTriage.mockImplementation((repo: string) => repo === 'api'
      ? Promise.reject(new HttpError(502, 'GitHub is down'))
      : Promise.resolve({ batch: 'b1', applied: [], skipped: [{ number: 1, reason: 'already triaged' }] }))
    open()
    await screen.findAllByTestId('triage-row')
    await userEvent.click(screen.getByTestId('triage-select-all'))
    await userEvent.click(screen.getByTestId('bulk-apply'))
    const notes = await screen.findByTestId('apply-notes')
    expect(notes).toHaveTextContent('#1 skipped: already triaged')
    expect(notes).toHaveTextContent('api: GitHub is down')
    expect(screen.getByTestId('undo-batch-bar')).toHaveTextContent('Nothing was triaged')
    expect(screen.queryByTestId('undo-all')).toBeNull()
  })

  it('keeps the stale list readable (checkboxes and chips) but dimmed and inert on a failed refresh, and Retry refetches', async () => {
    m.getTriage.mockResolvedValueOnce(makeTriage(three))
    const { qc } = open()
    await screen.findAllByTestId('triage-row')
    m.getTriage.mockRejectedValueOnce(new HttpError(500, 'boom'))
    applyServerEvent(qc, { type: 'triage', repo: 'widgets' })
    const alert = await screen.findByTestId('triage-error')
    expect(alert).toHaveTextContent('boom')
    const list = screen.getByTestId('triage-list')
    expect(list).toHaveAttribute('data-stale', 'true')
    expect(list.className).toContain('opacity-60')
    expect(list).toHaveAttribute('aria-disabled', 'true')
    expect(list).toHaveAttribute('inert')
    expect(within(list).getAllByTestId('triage-select')).toHaveLength(3)
    expect(within(list).getAllByTestId('suggestion-chip')).toHaveLength(2)
    expect(screen.queryByTestId('bulk-bar')).toBeNull()

    m.getTriage.mockResolvedValue(makeTriage(three))
    await userEvent.click(screen.getByTestId('triage-retry'))
    await waitFor(() => expect(screen.queryByTestId('triage-error')).toBeNull())
    expect(screen.getByTestId('triage-list')).toHaveAttribute('data-stale', 'false')
  })

  it('shows only the error and Retry when there is no list to keep', async () => {
    m.getTriage.mockRejectedValueOnce(new HttpError(500, 'boom'))
    open()
    expect(await screen.findByTestId('triage-error')).toHaveTextContent('boom')
    expect(screen.queryByTestId('triage-list')).toBeNull()
    m.getTriage.mockResolvedValue(makeTriage(three))
    await userEvent.click(screen.getByTestId('triage-retry'))
    expect(await screen.findAllByTestId('triage-row')).toHaveLength(3)
  })

  it('empty: says everything is triaged and does not list recent tickets', async () => {
    m.getTriage.mockResolvedValue(makeTriage([], [makeRecent({ number: 21 }), makeRecent({ number: 22, title: 'Second one' })]))
    open()
    expect(await screen.findByTestId('triage-empty')).toHaveTextContent('All triaged')
    expect(screen.queryByTestId('empty-recent')).toBeNull()
    expect(screen.queryByTestId('recent-row')).toBeNull()
    expect(screen.queryByTestId('see-all-recent')).toBeNull()
  })

  it('a filter with no match offers to clear it', async () => {
    m.getTriage.mockResolvedValue(makeTriage([], [], 3))
    open('?age=day')
    expect(await screen.findByTestId('triage-no-match')).toBeInTheDocument()
    await userEvent.click(screen.getByRole('button', { name: 'Clear filters' }))
    await waitFor(() => expect(m.getTriage).toHaveBeenLastCalledWith({}))
  })

  it('refetches when the server says the list changed', async () => {
    m.getTriage.mockResolvedValue(makeTriage(three))
    const { qc } = open()
    await screen.findAllByTestId('triage-row')
    m.getTriage.mockResolvedValue(makeTriage([...three, makeTicket({ number: 4, title: 'Arrived just now' })]))
    act(() => applyServerEvent(qc, { type: 'triage_new', repo: 'widgets', number: 4, title: 'Arrived just now' }))
    expect(await screen.findByText('Arrived just now')).toBeInTheDocument()
    fireEvent.click(screen.getAllByTestId('triage-select')[0])
    expect(screen.getByTestId('bulk-count')).toHaveTextContent('1 selected')
  })
})

describe('Repo from the URL', () => {
  it('?repo= puts the combo on that repo and asks only for its tickets; without it the combo is All repos', async () => {
    m.getTriage.mockResolvedValue(makeTriage(three))
    open('?repo=api')
    await screen.findAllByTestId('triage-row')
    expect(screen.getByTestId('filter-repo')).toHaveValue('api')
    expect(m.getTriage).toHaveBeenCalledWith({ repo: 'api' })
  })

  it('without ?repo= the combo shows All repos', async () => {
    m.getTriage.mockResolvedValue(makeTriage(three))
    open()
    await screen.findAllByTestId('triage-row')
    expect(screen.getByTestId('filter-repo')).toHaveValue('')
  })
})

describe('New ticket', () => {
  beforeEach(() => {
    m.activeSkills.mockResolvedValue([])
    m.listWorkflows.mockResolvedValue(BOARDS)
    m.suggestBoard.mockResolvedValue(SUGGESTION)
  })

  it('has a New ticket button, also when nothing waits for triage', async () => {
    m.getTriage.mockResolvedValue(makeTriage([]))
    open()
    expect(await screen.findByTestId('triage-new-ticket')).toBeInTheDocument()
    expect(await screen.findByTestId('triage-empty')).toBeInTheDocument()
  })

  it('starts on the repo of ?repo=, and on the last repo from All repos', async () => {
    m.listRepos.mockResolvedValue(makeList([makeRepo({ id: 'widgets', name: 'Widgets' }), makeRepo({ id: 'api', name: 'API' })], { last_repo: 'api' }))
    m.getTriage.mockResolvedValue(makeTriage(three))
    const user = userEvent.setup()
    const { unmount } = open('?repo=widgets')
    await user.click(await screen.findByTestId('triage-new-ticket'))
    expect(await screen.findByTestId('new-ticket-repo')).toHaveTextContent('Widgets')
    unmount()
    open()
    await user.click(await screen.findByTestId('triage-new-ticket'))
    expect(await screen.findByTestId('new-ticket-repo')).toHaveTextContent('API')
  })

  it('opens the form, which ends with the board step showing Haiku\'s suggestion and the three save buttons', async () => {
    m.getTriage.mockResolvedValue(makeTriage(three))
    m.createIssue.mockResolvedValue({ number: 30, url: '', started: true, workflow: 'default' })
    const user = userEvent.setup()
    open('?repo=api')
    await user.click(await screen.findByTestId('triage-new-ticket'))
    expect(await screen.findByTestId('new-ticket-dialog')).toBeInTheDocument()
    await user.type(screen.getByTestId('ticket-title'), 'A new thing')
    await user.type(screen.getByLabelText('Acceptance criterion 1'), 'It works')
    await user.click(screen.getByTestId('ticket-choose-board'))
    expect(await screen.findByTestId('triage-suggested')).toHaveAttribute('aria-checked', 'true')
    expect(m.suggestBoard).toHaveBeenCalledWith('api', expect.objectContaining({ title: 'A new thing' }))
    expect(screen.getByTestId('triage-reason')).toHaveTextContent('Fits the default board')
    for (const id of ['ticket-save-start', 'ticket-save-backlog', 'ticket-save-untriaged']) expect(screen.getByTestId(id)).toBeEnabled()
    await user.click(screen.getByTestId('ticket-save-start'))
    await waitFor(() => expect(m.createIssue).toHaveBeenCalledWith('api', expect.objectContaining({ start: true, workflow: 'default' })))
  })
})
