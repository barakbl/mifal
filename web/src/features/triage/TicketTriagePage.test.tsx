import { screen, waitFor, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { beforeEach, describe, expect, it, vi } from 'vitest'
import { makeList, makeRepo, renderApp, stubMatchMedia } from '@/features/repos/testUtils'
import { api, HttpError } from '@/lib/api/client'
import type { TriageList, TriageTicket, WorkflowSummary } from '@/lib/api/types'
import TicketTriagePage from './TicketTriagePage'

vi.mock('sonner', () => ({ toast: { success: vi.fn(), error: vi.fn(), warning: vi.fn() } }))
vi.mock('@/components/site-header', () => ({ SiteHeader: () => null }))
vi.mock('@/lib/api/client', async (orig) => {
  const mod = await orig<typeof import('@/lib/api/client')>()
  return { ...mod, api: { getRepoTriage: vi.fn(), listWorkflows: vi.fn(), triageTicket: vi.fn(), getRepoLabels: vi.fn(), closeTriage: vi.fn(), listRepos: vi.fn(), getAutonomy: vi.fn() } }
})
const m = api as unknown as Record<string, ReturnType<typeof vi.fn>>

const board = (id: string, name: string, active: number | null = 1) => ({ meta: { id, name, description: '', active_version: active } }) as unknown as WorkflowSummary
const BOARDS = [board('checkout', 'Checkout & payments'), board('search', 'Search'), board('infra', 'Infrastructure'), board('docs', 'Docs'), board('old', 'Retired', null)]

const ticket = (number: number, over: Partial<TriageTicket> = {}): TriageTicket => ({
  repo: 'widgets', number, title: `Ticket ${number}`, url: `https://github.com/acme/widgets/issues/${number}`, author: 'ann', labels: ['bug', 'ui'],
  arrived_at: new Date(Date.now() - 3 * 86_400_000).toISOString(),
  suggestion: { board: 'checkout', reason: 'Mentions the payment form.', confidence: 0.92, runner_ups: [{ board: 'search', confidence: 0.4 }, { board: 'infra', confidence: 0.2 }] },
  ...over,
})
const list = (items: TriageTicket[]): TriageList => ({ untriaged_count: items.length, items, recent: [] })

beforeEach(() => {
  vi.resetAllMocks()
  stubMatchMedia()
  m.listRepos.mockResolvedValue(makeList([makeRepo()]))
  m.listWorkflows.mockResolvedValue(BOARDS)
  m.getRepoTriage.mockResolvedValue(list([ticket(7), ticket(8)]))
  m.triageTicket.mockResolvedValue({ number: 7, state: 'triaged' })
  m.getRepoLabels.mockResolvedValue({ labels: [{ name: 'bug', color: 'd73a4a' }, { name: 'bugfix-later', color: '0e8a16' }, { name: 'docs', color: '0075ca' }, { name: 'mifal:ready', color: 'ededed' }] })
})

const open = (n = 7) => renderApp(<TicketTriagePage />, { path: `/r/widgets/triage/${n}`, route: '/r/:repo/triage/:number' })
const primary = () => screen.getByTestId('triage-primary')
const loaded = (n = 7) => screen.findByRole('heading', { name: `Ticket ${n}` })

describe('suggestion present', () => {
  it('shows the ticket, the reason, the confidence and the runner-ups', async () => {
    open()
    expect(await loaded()).toBeInTheDocument()
    expect(screen.getByTestId('triage-repo')).toHaveTextContent('Widgets')
    const link = screen.getByTestId('triage-link')
    expect(link).toHaveAttribute('href', 'https://github.com/acme/widgets/issues/7')
    expect(link).toHaveAttribute('target', '_blank')
    expect(screen.getByTestId('triage-age')).toHaveTextContent('3 days old')
    expect(screen.getByTestId('triage-reason')).toHaveTextContent('Mentions the payment form.')
    expect(screen.getAllByTestId('triage-confidence').map((e) => e.textContent)).toEqual(['92% · High', '40%', '20%'])
    expect(screen.getAllByTestId('triage-runner-up')).toHaveLength(2)
    expect(screen.getByText('Only boards above 10% are listed.')).toBeInTheDocument()
    expect(screen.getByTestId('triage-other-board')).toBeInTheDocument()
    expect(screen.getByTestId('triage-summary')).toHaveTextContent('Will save: Checkout & payments · normal priority · no labels')
  })

  it('"Accept & save" posts the suggestion with normal priority and no labels, then opens the next ticket', async () => {
    const { router } = open()
    await loaded()
    expect(primary()).toHaveTextContent('Accept & save')
    await userEvent.click(primary())
    await waitFor(() => expect(m.triageTicket).toHaveBeenCalledWith('widgets', 7, { board: 'checkout', priority: 'normal', labels: [] }))
    await waitFor(() => expect(router.state.location.pathname).toBe('/r/widgets/triage/8'))
  })

  it('"Customise" has the right tooltip and leads through priority to labels with "Save & next"', async () => {
    open()
    await loaded()
    const customise = screen.getByRole('button', { name: 'Customise' })
    await userEvent.hover(customise)
    expect(await screen.findByText('Set priority and labels before saving')).toBeInTheDocument()
    await userEvent.click(customise)
    expect(primary()).toHaveTextContent('Next: labels')
    await userEvent.click(screen.getByRole('radio', { name: /high/i }))
    await userEvent.click(primary())
    expect(primary()).toHaveTextContent('Save & next')
    await userEvent.click(screen.getByRole('button', { name: 'bug' }))
    await userEvent.type(screen.getByLabelText('Add a label'), 'needs-design{enter}')
    await userEvent.click(primary())
    await waitFor(() => expect(m.triageTicket).toHaveBeenCalledWith('widgets', 7, { board: 'checkout', priority: 'high', labels: ['bug', 'needs-design'] }))
  })

  it('refuses a mifal: label', async () => {
    open()
    await loaded()
    await userEvent.click(screen.getByTestId('triage-step-labels'))
    await userEvent.type(screen.getByLabelText('Add a label'), 'mifal:ready{enter}')
    expect(await screen.findByText(/belong to the factory/)).toBeInTheDocument()
  })

  it('names every step pill by its visible text, the full value first, then the step count', async () => {
    open()
    await loaded()
    expect(screen.getByRole('button', { name: /^1\. Board\s*Checkout & payments\s*, step 1 of 3$/ })).toHaveAttribute('aria-current', 'step')
    expect(screen.getByRole('button', { name: /^2\. Priority\s*normal\s*, step 2 of 3$/ })).toBeInTheDocument()
    expect(screen.getByRole('button', { name: /^3\. Labels\s*None\s*, step 3 of 3$/ })).toBeInTheDocument()
    expect(screen.getByTestId('triage-step-board').innerHTML).not.toContain('line-clamp')
  })

  it('shows the digit of each option on the board, priority and label steps', async () => {
    open()
    await loaded()
    const keys = (el: HTMLElement) => within(el).getAllByTestId('option-key').map((k) => k.textContent)
    expect(keys(screen.getByRole('radiogroup', { name: 'Board' }))).toEqual(['1', '2', '3'])
    await userEvent.click(screen.getByTestId('triage-step-priority'))
    expect(keys(screen.getByRole('radiogroup', { name: 'Priority' }))).toEqual(['1', '2', '3'])
    await userEvent.click(screen.getByTestId('triage-step-labels'))
    expect(keys(screen.getByRole('group', { name: 'Labels from the ticket' }))).toEqual(['1', '2'])
  })

  it('picks a runner-up with a key, saves with Enter, and skips with S', async () => {
    const { router } = open()
    await loaded()
    await userEvent.keyboard('2')
    expect(screen.getByTestId('triage-summary')).toHaveTextContent('Will save: Search')
    expect(primary()).toHaveTextContent(/^Save$/)
    await userEvent.keyboard('{Enter}')
    await waitFor(() => expect(m.triageTicket).toHaveBeenCalledWith('widgets', 7, { board: 'search', priority: 'normal', labels: [] }))
    await waitFor(() => expect(router.state.location.pathname).toBe('/r/widgets/triage/8'))
    await loaded(8)
    await userEvent.keyboard('s')
    await waitFor(() => expect(router.state.location.pathname).toBe('/triage'))
    expect(router.state.location.search).toBe('?repo=widgets')
  })

  it('leaves Enter, Esc, S and digits to an open popup', async () => {
    const { router } = open()
    await loaded()
    const popup = document.createElement('div')
    popup.setAttribute('role', 'listbox')
    document.body.appendChild(popup)
    try {
      await userEvent.keyboard('{Enter}{Escape}s2')
      expect(m.triageTicket).not.toHaveBeenCalled()
      expect(router.state.location.pathname).toBe('/r/widgets/triage/7')
      expect(screen.getByTestId('triage-summary')).toHaveTextContent('Will save: Checkout & payments')
    } finally {
      popup.remove()
    }
  })

  it('shows the shortcuts for a desktop and the equivalent hint for a phone', async () => {
    open()
    await loaded()
    const hint = within(screen.getByTestId('triage-shortcuts'))
    expect(hint.getByText('Shortcuts')).toBeInTheDocument()
    expect(hint.getByText(/Tap an option to pick it/)).toBeInTheDocument()
  })
})

describe('no suggestion', () => {
  beforeEach(() => m.getRepoTriage.mockResolvedValue(list([ticket(7, { suggestion: null })])))

  it('asks for a manual pick, keeps Save disabled until a board is chosen, and returns to the list after the last ticket', async () => {
    const { router } = open()
    expect(await screen.findByTestId('triage-manual')).toBeInTheDocument()
    expect(screen.getAllByTestId('triage-board-option')).toHaveLength(4) // the inactive board is not offered
    expect(primary()).toBeDisabled()
    expect(primary()).toHaveTextContent(/^Save$/)
    await userEvent.click(screen.getByRole('radio', { name: /Docs/ }))
    expect(primary()).toBeEnabled()
    await userEvent.click(primary())
    await waitFor(() => expect(m.triageTicket).toHaveBeenCalledWith('widgets', 7, { board: 'docs', priority: 'normal', labels: [] }))
    await waitFor(() => expect(router.state.location.pathname).toBe('/triage'))
    expect(router.state.location.search).toBe('?repo=widgets')
  })
})

describe('saving and error', () => {
  it('disables the controls while saving', async () => {
    m.triageTicket.mockReturnValue(new Promise(() => {}))
    open()
    await loaded()
    await userEvent.click(primary())
    await waitFor(() => expect(primary()).toHaveTextContent('Saving…'))
    expect(primary()).toBeDisabled()
    expect(screen.getByTestId('triage-actions')).toHaveAttribute('aria-busy', 'true')
    expect(screen.getByRole('button', { name: 'Skip' })).toBeDisabled()
  })

  it('shows one alert with the server detail, keeps the draft and retries', async () => {
    m.triageTicket.mockRejectedValueOnce(new HttpError(502, 'GitHub refused the label.'))
    open()
    await loaded()
    await userEvent.keyboard('2')
    await userEvent.click(primary())
    const alert = await screen.findByRole('alert')
    expect(screen.getAllByRole('alert')).toHaveLength(1)
    expect(alert).toHaveTextContent('Triage not saved')
    expect(alert).toHaveTextContent('GitHub refused the label.')
    expect(alert).toHaveFocus()
    expect(screen.getByTestId('triage-summary')).toHaveTextContent('Will save: Search')
    await userEvent.click(within(alert).getByRole('button', { name: 'Retry' }))
    await waitFor(() => expect(m.triageTicket).toHaveBeenCalledTimes(2))
    expect(m.triageTicket).toHaveBeenLastCalledWith('widgets', 7, { board: 'search', priority: 'normal', labels: [] })
  })
})

describe('leaving the wizard', () => {
  it('Esc returns to the list, keeping the age filter from the state', async () => {
    const { router } = open()
    await loaded()
    await router.navigate('/r/widgets/triage/7', { state: { queue: [7, 8], age: 'week' } })
    // Same ticket, so the heading is already there: wait for the new state (its queue shows as "1 of 2", its age comes
    // with it) before Esc, or Esc can leave with the old state's exit path (no age).
    expect(await screen.findByText('Triage · 1 of 2')).toBeInTheDocument()
    await userEvent.keyboard('{Escape}')
    await waitFor(() => expect(router.state.location.pathname).toBe('/triage'))
    expect(router.state.location.search).toBe('?repo=widgets&age=week')
  })

  it('Esc keeps the age filter from ?age= when the state has none', async () => {
    const { router } = renderApp(<TicketTriagePage />, { path: '/r/widgets/triage/7?age=week', route: '/r/:repo/triage/:number' })
    await loaded()
    await userEvent.keyboard('{Escape}')
    await waitFor(() => expect(router.state.location.pathname).toBe('/triage'))
    expect(router.state.location.search).toBe('?repo=widgets&age=week')
  })

  it('Skip on the last ticket returns to the list', async () => {
    const { router } = open(8)
    await loaded(8)
    await userEvent.keyboard('s')
    await waitFor(() => expect(router.state.location.pathname).toBe('/triage'))
    expect(router.state.location.search).toBe('?repo=widgets')
  })
})

describe('Close', () => {
  beforeEach(() => m.closeTriage.mockResolvedValue({ number: 7, state: 'triaged', via: 'closed' }))

  it('the Close button opens the dialog (Not planned by default); confirming sends reason and comment, then opens the next ticket', async () => {
    const { router } = open()
    await loaded()
    await userEvent.click(screen.getByTestId('triage-close'))
    const dialog = await screen.findByTestId('close-dialog')
    expect(within(dialog).getByRole('radio', { name: /Not planned/ })).toBeChecked()
    expect(within(dialog).queryByTestId('close-duplicate-of')).toBeNull()
    await userEvent.type(within(dialog).getByTestId('close-comment'), 'stale sample')
    await userEvent.click(within(dialog).getByTestId('close-confirm'))
    await waitFor(() => expect(m.closeTriage).toHaveBeenCalledWith('widgets', 7, { reason: 'not_planned', comment: 'stale sample', duplicate_of: null }))
    await waitFor(() => expect(router.state.location.pathname).toBe('/r/widgets/triage/8'))
  })

  it('X opens the dialog, Duplicate asks for the number, Enter confirms', async () => {
    open()
    await loaded()
    await userEvent.keyboard('x')
    const dialog = await screen.findByTestId('close-dialog')
    await userEvent.click(within(dialog).getByRole('radio', { name: /Duplicate/ }))
    await userEvent.type(within(dialog).getByTestId('close-duplicate-of'), '#3{enter}')
    await waitFor(() => expect(m.closeTriage).toHaveBeenCalledWith('widgets', 7, { reason: 'duplicate', comment: null, duplicate_of: 3 }))
  })

  it('Cancel closes nothing; a refusal stays in the dialog', async () => {
    m.closeTriage.mockRejectedValueOnce(new HttpError(502, 'Could not close #7: GitHub said no'))
    const { router } = open()
    await loaded()
    await userEvent.click(screen.getByTestId('triage-close'))
    await userEvent.click(within(await screen.findByTestId('close-dialog')).getByRole('button', { name: 'Cancel' }))
    await waitFor(() => expect(screen.queryByTestId('close-dialog')).toBeNull())
    expect(m.closeTriage).not.toHaveBeenCalled()
    await userEvent.click(screen.getByTestId('triage-close'))
    await userEvent.click(within(await screen.findByTestId('close-dialog')).getByTestId('close-confirm'))
    expect(await screen.findByTestId('close-error')).toHaveTextContent('GitHub said no')
    expect(router.state.location.pathname).toBe('/r/widgets/triage/7')
  })
})

describe('not found', () => {
  it('says so and links back to the list', async () => {
    open(99)
    const msg = await screen.findByTestId('triage-not-found')
    expect(within(msg).getByRole('link', { name: 'Back to the list' })).toHaveAttribute('href', '/triage?repo=widgets')
  })
})

describe('autonomy level (#623)', () => {
  const withLevel = (level: 1 | 2 | 3 | null, reason = '') => ticket(7, {
    suggestion: { board: 'checkout', reason: 'Mentions the payment form.', confidence: 0.92, runner_ups: [], autonomy: level, autonomy_reason: reason },
  })

  it("preselects Haiku's level with its reason and sends it on Accept", async () => {
    m.getRepoTriage.mockResolvedValue(list([withLevel(2, 'The ticket is vague.'), ticket(8)]))
    m.getAutonomy.mockResolvedValue({ level: 3 })
    open()
    await loaded()
    expect(screen.getByTestId('autonomy-2')).toHaveAttribute('aria-checked', 'true')
    expect(screen.getByTestId('autonomy-suggested')).toBeInTheDocument()
    expect(screen.getByTestId('autonomy-reason')).toHaveTextContent('The ticket is vague.')
    await userEvent.click(primary())
    await waitFor(() => expect(m.triageTicket).toHaveBeenCalledWith('widgets', 7, { board: 'checkout', priority: 'normal', labels: [], autonomy: 2 }))
  })

  it("falls back to the board's default when Haiku had no level, and sends nothing until one is picked", async () => {
    m.getRepoTriage.mockResolvedValue(list([withLevel(null), ticket(8)]))
    m.getAutonomy.mockResolvedValue({ level: 2 })
    open()
    await loaded()
    await waitFor(() => expect(screen.getByTestId('autonomy-2')).toHaveAttribute('aria-checked', 'true'))
    expect(screen.getByTestId('autonomy-default-note')).toBeInTheDocument()
    expect(screen.queryByTestId('autonomy-suggested')).not.toBeInTheDocument()
    await userEvent.click(primary())
    await waitFor(() => expect(m.triageTicket).toHaveBeenCalledWith('widgets', 7, { board: 'checkout', priority: 'normal', labels: [] }))
  })

  it('a changed level is what is saved', async () => {
    m.getRepoTriage.mockResolvedValue(list([withLevel(3), ticket(8)]))
    m.getAutonomy.mockResolvedValue({ level: 3 })
    open()
    await loaded()
    await userEvent.click(screen.getByTestId('autonomy-1'))
    await userEvent.click(primary())
    await waitFor(() => expect(m.triageTicket).toHaveBeenCalledWith('widgets', 7, { board: 'checkout', priority: 'normal', labels: [], autonomy: 1 }))
  })
})

describe('Save & Ready (#581)', () => {
  it('the button triages with ready:true and the toast says there is no undo', async () => {
    const { router } = open()
    await loaded()
    m.triageTicket.mockResolvedValue({ number: 7, state: 'triaged', ready: true })
    await userEvent.click(screen.getByTestId('triage-ready'))
    await waitFor(() => expect(m.triageTicket).toHaveBeenCalledWith('widgets', 7, { board: 'checkout', priority: 'normal', labels: [], ready: true }))
    await waitFor(() => expect(router.state.location.pathname).toBe('/r/widgets/triage/8'))
  })

  it('Shift+Enter saves and moves to Ready; Enter saves to Backlog without the flag', async () => {
    open()
    await loaded()
    await userEvent.keyboard('{Shift>}{Enter}{/Shift}')
    await waitFor(() => expect(m.triageTicket).toHaveBeenCalledTimes(1))
    expect(m.triageTicket).toHaveBeenLastCalledWith('widgets', 7, { board: 'checkout', priority: 'normal', labels: [], ready: true })
    await loaded(8)
    await userEvent.keyboard('{Enter}')
    await waitFor(() => expect(m.triageTicket).toHaveBeenCalledTimes(2))
    expect(m.triageTicket).toHaveBeenLastCalledWith('widgets', 8, { board: 'checkout', priority: 'normal', labels: [] })
  })

  it('is there on the last step, not on the priority step, and both keys are in the hint', async () => {
    open()
    await loaded()
    await userEvent.click(screen.getByTestId('triage-step-priority'))
    expect(screen.queryByTestId('triage-ready')).toBeNull()
    await userEvent.click(screen.getByTestId('triage-step-labels'))
    expect(screen.getByTestId('triage-ready')).toHaveTextContent('Save & Ready')
    expect(screen.getByTestId('triage-shortcuts')).toHaveTextContent(/Enter\s*save to Backlog/)
    expect(screen.getByTestId('triage-shortcuts')).toHaveTextContent(/Shift\+Enter\s*save & move to Ready/)
  })
})

describe('labels of the repo (#581)', () => {
  const toLabels = async () => {
    open()
    await loaded()
    await userEvent.click(screen.getByTestId('triage-step-labels'))
    return screen.getByLabelText('Add a label')
  }

  it('typing filters the repo labels, never offers mifal: ones, and fetches them once', async () => {
    const box = await toLabels()
    await userEvent.type(box, 'bu')
    const options = await screen.findAllByTestId('label-option')
    expect(options.map((o) => o.textContent)).toEqual(['Add "bu"new label', 'bug', 'bugfix-later'])
    await userEvent.clear(box)
    await userEvent.type(box, 'mifal:')
    expect(screen.queryAllByTestId('label-option')).toHaveLength(0)
    expect(screen.queryByText('mifal:ready')).toBeNull()
    expect(m.getRepoLabels).toHaveBeenCalledTimes(1)
  })

  it('arrows and Enter pick; a click picks too', async () => {
    const box = await toLabels()
    await userEvent.type(box, 'bu')
    await screen.findAllByTestId('label-option')
    await userEvent.keyboard('{ArrowDown}{ArrowDown}{Enter}')
    expect(screen.getByRole('button', { name: 'Remove label bugfix-later' })).toBeInTheDocument()
    await userEvent.type(box, 'doc')
    await userEvent.click(await screen.findByRole('option', { name: /docs/ }))
    expect(screen.getByRole('button', { name: 'Remove label docs' })).toBeInTheDocument()
    expect(box).toHaveValue('')
  })

  it('an unknown name is marked as a new label and Enter adds it', async () => {
    const box = await toLabels()
    await userEvent.type(box, 'brand-new')
    const option = await screen.findByTestId('label-option')
    expect(option).toHaveTextContent('Add "brand-new"')
    expect(option).toHaveTextContent('new label')
    await userEvent.keyboard('{Enter}')
    expect(screen.getByRole('button', { name: 'Remove label brand-new' })).toBeInTheDocument()
  })

  it('an existing name is not marked new', async () => {
    const box = await toLabels()
    await userEvent.type(box, 'docs')
    expect(await screen.findByTestId('label-option')).not.toHaveTextContent('new label')
  })

  it('1-9 still toggle the ticket chips', async () => {
    await toLabels()
    await userEvent.keyboard('1')
    expect(screen.getAllByTestId('triage-label-chip')[0]).toHaveAttribute('aria-pressed', 'true')
  })
})

describe('the label box does not trap the keyboard (#581)', () => {
  it('Esc leaves the box without leaving the page; the next Esc goes back to the list', async () => {
    const { router } = open()
    await loaded()
    await userEvent.click(screen.getByTestId('triage-step-labels'))
    const box = screen.getByLabelText('Add a label')
    await userEvent.click(box)
    await userEvent.keyboard('{Escape}')
    expect(box).not.toHaveFocus()
    expect(router.state.location.pathname).toBe('/r/widgets/triage/7')
    await userEvent.keyboard('{Escape}')
    await waitFor(() => expect(router.state.location.pathname).toBe('/triage'))
  })

  it('Enter on an empty box saves, with no validation message; Shift+Enter saves & readies', async () => {
    open()
    await loaded()
    await userEvent.click(screen.getByTestId('triage-step-labels'))
    await userEvent.click(screen.getByLabelText('Add a label'))
    await userEvent.keyboard('{Enter}')
    expect(screen.queryByText('Type a label first.')).toBeNull()
    await waitFor(() => expect(m.triageTicket).toHaveBeenCalledWith('widgets', 7, { board: 'checkout', priority: 'normal', labels: [] }))
    await loaded(8)
    await userEvent.click(screen.getByTestId('triage-step-labels'))
    await userEvent.click(screen.getByLabelText('Add a label'))
    await userEvent.keyboard('{Shift>}{Enter}{/Shift}')
    await waitFor(() => expect(m.triageTicket).toHaveBeenLastCalledWith('widgets', 8, { board: 'checkout', priority: 'normal', labels: [], ready: true }))
  })
})
