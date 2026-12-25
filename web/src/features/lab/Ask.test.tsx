import { screen, waitFor, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { beforeEach, describe, expect, it, vi } from 'vitest'
import { renderApp, stubMatchMedia } from '@/features/repos/testUtils'
import { featuresOn } from '@/test/features'
import { api, HttpError } from '@/lib/api/client'
import { labAsk, labBlocks, labDetail, MANY } from './fixtures'
import LabPage from './LabPage'
import { dropAskId, dropKept, keptKey, readAskId } from './wizardRules'

vi.mock('@/components/site-header', () => ({ SiteHeader: () => null }))
vi.mock('@/lib/api/client', async (orig) => {
  const mod = await orig<typeof import('@/lib/api/client')>()
  return {
    ...mod,
    api: {
      listRepos: vi.fn(), getFeatures: vi.fn(), getLabExperiments: vi.fn(), getLabBlocks: vi.fn(), getLabExperiment: vi.fn(), createLabExperiment: vi.fn(),
      editLabExperiment: vi.fn(), askLab: vi.fn(), getLabAsk: vi.fn(), cancelLabAsk: vi.fn(), createIssue: vi.fn(),
    },
  }
})
const m = api as unknown as Record<string, ReturnType<typeof vi.fn>>

const user = () => userEvent.setup()
function page(path = '/new') {
  stubMatchMedia(false)
  return renderApp(<LabPage />, { path: `/r/widgets/lab${path}`, route: '/r/:repo/lab/:id?' })
}
const stepOf = () => screen.getByTestId('wizard-step-count').textContent
const search = (router: ReturnType<typeof page>['router']) => new URLSearchParams(router.state.location.search)

beforeEach(() => {
  vi.resetAllMocks()
  window.scrollTo = vi.fn()
  window.sessionStorage.clear()
  dropKept(keptKey('widgets', null))
  dropAskId('widgets')
  m.listRepos.mockResolvedValue({ repos: [], last_repo: null })
  m.getFeatures.mockResolvedValue(featuresOn('mifal-1384-lab'))
  m.getLabExperiments.mockResolvedValue(MANY)
  m.getLabBlocks.mockResolvedValue(labBlocks())
})

/** Type a question and press "Draft the test"; the server's first answer is `first`, every read after it is `then`. */
async function ask(u: ReturnType<typeof user>, first: ReturnType<typeof labAsk>, then: ReturnType<typeof labAsk> = first, text = 'Do brain notes help the Planner?') {
  m.askLab.mockResolvedValue(first)
  m.getLabAsk.mockResolvedValue(then)
  await u.type(await screen.findByLabelText('What do you want to find out?'), text)
  await u.click(screen.getByRole('button', { name: 'Draft the test' }))
}

describe('asking in plain words (#1462)', () => {
  it('step 1 has one question field above the form, with the price and the way to fill the form by hand', async () => {
    page()
    const field = await screen.findByLabelText('What do you want to find out?')
    expect(field).toHaveAccessibleDescription(/One question costs at most \$0\.50\./)
    expect(screen.getByRole('button', { name: 'Draft the test' })).toBeInTheDocument()
    expect(screen.getByTestId('ask-or')).toHaveTextContent('Or fill in the form yourself')
    expect(screen.getByLabelText('Your question')).toBeInTheDocument() // the wizard without a question stays as it is
    expect(stepOf()).toBe('Step 1 of 4')
    expect(m.askLab).not.toHaveBeenCalled()
    expect(m.getLabAsk).not.toHaveBeenCalled()
  })

  it('an empty question is named next to the field and nothing is asked', async () => {
    const u = user()
    page()
    await u.click(await screen.findByRole('button', { name: 'Draft the test' }))
    expect(screen.getByLabelText('What do you want to find out?')).toHaveAccessibleDescription(/Write what you want to find out\./)
    expect(m.askLab).not.toHaveBeenCalled()
  })

  it('is not offered when a draft is edited or repeated, or for the self-check', async () => {
    const u = user()
    m.getLabExperiment.mockResolvedValue(labDetail({ id: 68, state: 'draft', replicates: null }))
    const { unmount } = page('/new?edit=68')
    await screen.findByRole('heading', { name: 'Edit the draft of experiment 68' })
    expect(screen.queryByLabelText('What do you want to find out?')).toBeNull()
    unmount()
    page()
    await u.click(await screen.findByRole('radio', { name: /The Lab itself/ }))
    expect(screen.queryByLabelText('What do you want to find out?')).toBeNull()
  })

  it('shows a waiting state that replaces the fields, keeps the address, and Cancel stops it with a clear note', async () => {
    const u = user()
    const { router } = page()
    await ask(u, labAsk('running'))
    const waiting = await screen.findByTestId('ask-waiting')
    expect(within(waiting).getByRole('status')).toHaveTextContent('mifal is drafting the test')
    expect(waiting).toHaveTextContent('This can take a minute or two. You can leave this page and come back.')
    expect(waiting).toHaveTextContent('Do brain notes help the Planner?')
    expect(screen.queryByLabelText('Your question')).toBeNull() // the panel replaces the fields
    expect(m.askLab).toHaveBeenCalledWith('widgets', 'Do brain notes help the Planner?')
    await waitFor(() => expect(search(router).get('ask')).toBe('a1b2c3'))
    m.cancelLabAsk.mockResolvedValue(labAsk('cancelled'))
    await u.click(screen.getByRole('button', { name: 'Cancel' }))
    expect(m.cancelLabAsk).toHaveBeenCalledWith('widgets', 'a1b2c3')
    const err = await screen.findByTestId('lab-error')
    expect(err).toHaveTextContent('The question was cancelled.')
    expect(err).toHaveTextContent('Part of the $0.50 may already be spent.')
    expect(screen.getByLabelText('What do you want to find out?')).toHaveValue('Do brain notes help the Planner?') // the question stays in the field
    expect(screen.getByLabelText('Your question')).toBeInTheDocument() // and the wizard is usable
  })

  it('a question in the address is read again after a reload and stays on step 1', async () => {
    m.getLabAsk.mockResolvedValue(labAsk('running'))
    page('/new?ask=a1b2c3')
    expect(await screen.findByTestId('ask-waiting')).toBeInTheDocument()
    expect(stepOf()).toBe('Step 1 of 4')
    expect(m.getLabAsk).toHaveBeenCalledWith('widgets', 'a1b2c3')
  })

  it('a question that mifal forgot (404) says so and offers to ask again', async () => {
    const u = user()
    m.getLabAsk.mockRejectedValue(new HttpError(404, 'error: no question a1b2c3. next: ask it again'))
    const { router } = page('/new?ask=a1b2c3')
    expect(await screen.findByTestId('ask-gone')).toHaveTextContent('This question is gone.')
    expect(screen.getByTestId('ask-gone')).toHaveTextContent('mifal was restarted')
    await u.click(screen.getByRole('button', { name: 'Ask again' }))
    await waitFor(() => expect(search(router).get('ask')).toBeNull())
    expect(await screen.findByLabelText('What do you want to find out?')).toBeInTheDocument()
  })

  it('a failed question shows the server\'s words and the cost, and the form is still there', async () => {
    const u = user()
    page()
    await ask(u, labAsk('running'), labAsk('failed'))
    const err = await screen.findByTestId('lab-error')
    expect(err).toHaveTextContent('mifal could not make a valid draft from the question.')
    expect(err).toHaveTextContent('tickets must be a whole number from 10 to 60')
    expect(err).toHaveTextContent('$0.09 was spent') // the amount is in the server's line, so the page, the CLI and the API say it the same way
    expect(screen.getByLabelText('What do you want to find out?')).toHaveValue('Do brain notes help the Planner?')
    expect(screen.getByRole('button', { name: 'Next' })).toBeInTheDocument()
  })

  it('an error of the start (the usage limit) is shown and nothing runs', async () => {
    const u = user()
    page()
    m.askLab.mockRejectedValue(new HttpError(409, 'error: the Claude usage limit is reached, so the question was not asked. next: ask again around 19:20'))
    await u.type(await screen.findByLabelText('What do you want to find out?'), 'Does it help?')
    await u.click(screen.getByRole('button', { name: 'Draft the test' }))
    const err = await screen.findByTestId('lab-error')
    expect(err).toHaveTextContent('The question was not asked.')
    expect(err).toHaveTextContent('the Claude usage limit is reached')
    expect(screen.getByRole('button', { name: 'Draft the test' })).toBeEnabled()
  })

  it('a draft fills the form, opens the last step with the earlier ones folded, and says why under each part', async () => {
    const u = user()
    const { router } = page()
    await ask(u, labAsk('running'), labAsk('draft'))
    await screen.findByTestId('ask-filled')
    await waitFor(() => expect(stepOf()).toBe('Step 4 of 4'))
    expect(screen.getByTestId('ask-filled')).toHaveTextContent('mifal filled in the form from your question. Check it before you save.')
    expect(screen.getByTestId('ask-filled')).toHaveTextContent('$0.04')
    expect(search(router).get('ask')).toBeNull() // the question leaves the address before the entries are written
    expect(screen.getByTestId('wizard-summary-kind')).toHaveTextContent('Do brain notes help the Planner name the right files?')
    expect(screen.getByTestId('wizard-why-blocks')).toHaveTextContent('Why: Effort is the nearest thing the Lab can change today.')
    expect(screen.getByTestId('wizard-why-h1')).toHaveTextContent('Why: More thinking should find more files.')
    expect(screen.getByTestId('wizard-why-min_difference')).toHaveTextContent('Why: Five points is worth a change.')
    expect(screen.getByTestId('wizard-why-tickets')).toHaveTextContent('Why: Twenty tickets give a fair look.')
    expect(screen.getByTestId('wizard-why-budget')).toHaveTextContent('Why: It covers both sides on every ticket.')
    expect(screen.getByLabelText('Number of tickets')).toHaveValue('20')
    expect(screen.getByLabelText('Most it may spend')).toHaveValue('24')
    expect(screen.queryByTestId('ask-panel')).toBeNull()
  })

  it('the warnings of a draft are shown next to what was filled in', async () => {
    const u = user()
    page()
    const answer = labAsk('draft')
    answer.result!.warnings = ['The plan uses 20 tickets, and with a reserve of one in five the bench can give 12 now.']
    await ask(u, labAsk('running'), answer)
    const notice = await screen.findByTestId('ask-filled')
    expect(within(notice).getByTestId('ask-filled-warning')).toHaveTextContent('the bench can give 12 now')
  })

  it('the warnings of the nearest test of a missing block are shown too', async () => {
    const u = user()
    page()
    const answer = labAsk('missing')
    answer.result!.warnings = ['The plan uses 20 tickets, and with a reserve of one in five the bench can give 12 now.']
    await ask(u, answer)
    await u.click(await screen.findByRole('button', { name: 'Use this test' }))
    expect(await screen.findByTestId('ask-filled-warning')).toHaveTextContent('the bench can give 12 now')
  })

  it('leaving the page and coming back through the list finds the running question and its Cancel button', async () => {
    const u = user()
    const { router } = page()
    await ask(u, labAsk('running'))
    await screen.findByTestId('ask-waiting')
    await waitFor(() => expect(readAskId('widgets')).toBe('a1b2c3'))
    await router.navigate('/r/widgets/lab') // the list, whose "New experiment" link has no ?ask=
    await screen.findByRole('link', { name: /New experiment/ })
    await router.navigate('/r/widgets/lab/new')
    expect(await screen.findByTestId('ask-waiting')).toHaveTextContent('Do brain notes help the Planner?')
    await waitFor(() => expect(search(router).get('ask')).toBe('a1b2c3'))
    m.cancelLabAsk.mockResolvedValue(labAsk('cancelled'))
    await u.click(screen.getByRole('button', { name: 'Cancel' }))
    expect(m.cancelLabAsk).toHaveBeenCalledWith('widgets', 'a1b2c3')
  })

  it('a question that filled the form is not found again on the next visit', async () => {
    const u = user()
    const { router } = page()
    await ask(u, labAsk('running'), labAsk('draft'))
    await screen.findByTestId('ask-filled')
    await waitFor(() => expect(stepOf()).toBe('Step 4 of 4')) // the steps are written: nothing moves the address after this
    expect(readAskId('widgets')).toBeNull()
    await router.navigate('/r/widgets/lab')
    await screen.findByRole('link', { name: /New experiment/ })
    window.sessionStorage.clear() // the typed form is not the point here: only that the question does not come back
    dropKept(keptKey('widgets', null))
    await router.navigate('/r/widgets/lab/new')
    expect(await screen.findByLabelText('What do you want to find out?')).toBeInTheDocument()
    expect(search(router).get('ask')).toBeNull()
  })

  it('a remembered question that mifal forgot is dropped, so it does not come back', async () => {
    window.sessionStorage.setItem('mifal.lab.ask.widgets', 'a1b2c3')
    m.getLabAsk.mockRejectedValue(new HttpError(404, 'error: no question a1b2c3. next: ask it again'))
    page()
    expect(await screen.findByTestId('ask-gone')).toBeInTheDocument()
    await waitFor(() => expect(readAskId('widgets')).toBeNull())
  })

  it('"Ask something else" forgets the question', async () => {
    const u = user()
    page()
    await ask(u, labAsk('cannot'))
    await u.click(await screen.findByRole('button', { name: 'Ask something else' }))
    expect(readAskId('widgets')).toBeNull()
  })

  it('what is filled in is saved as the plan the form writes, and an edited part loses its reason', async () => {
    const u = user()
    page()
    await ask(u, labAsk('draft'))
    await screen.findByTestId('ask-filled')
    await waitFor(() => expect(stepOf()).toBe('Step 4 of 4'))
    await u.clear(screen.getByLabelText('Number of tickets'))
    await u.type(screen.getByLabelText('Number of tickets'), '30')
    expect(screen.queryByTestId('wizard-why-tickets')).toBeNull() // edited: the reason no longer fits
    expect(screen.getByTestId('wizard-why-budget')).toBeInTheDocument()
    expect(screen.queryByRole('button', { name: 'Undo' })).toBeNull() // Undo cannot replace what was changed since
    m.createLabExperiment.mockResolvedValue(labDetail({ id: 70, state: 'draft', replicates: null }))
    await u.click(screen.getByRole('button', { name: 'Save draft' }))
    await waitFor(() => expect(m.createLabExperiment).toHaveBeenCalledTimes(1))
    const body = m.createLabExperiment.mock.calls[0][1] as Record<string, unknown>
    expect(body).toMatchObject({
      mode: 'trial', question: 'Do brain notes help the Planner name the right files?', main_measure: 'file_match', side_measures: ['cost_usd'], tickets: 30, budget_usd: 24, min_difference: 0.05,
      looks: [10, 20, 30], change: { field: 'planner_effort', a: { model: 'claude-opus-5-6', effort: 'medium' }, b: { model: 'claude-opus-5-6', effort: 'high' } },
    })
    expect(JSON.stringify(body)).not.toContain('Effort is the nearest')
    expect(Object.keys(body)).not.toContain('why')
  })

  it('Undo brings back what was typed before', async () => {
    const u = user()
    page()
    await u.type(await screen.findByLabelText('Your question'), 'My own question?')
    await ask(u, labAsk('draft'))
    await screen.findByTestId('ask-filled')
    await waitFor(() => expect(stepOf()).toBe('Step 4 of 4'))
    await u.click(screen.getByRole('button', { name: 'Undo' }))
    await waitFor(() => expect(stepOf()).toBe('Step 1 of 4'))
    expect(screen.queryByTestId('ask-filled')).toBeNull()
    expect(screen.getByLabelText('Your question')).toHaveValue('My own question?')
  })

  it('a plan the form cannot hold is shown as facts and saved as it is', async () => {
    const u = user()
    const answer = labAsk('unholdable')
    page()
    await ask(u, labAsk('running'), answer)
    const facts = await screen.findByTestId('ask-facts')
    expect(facts).toHaveTextContent('The step-by-step form cannot show this plan without changing it')
    expect(within(facts).getByTestId('ask-plan')).toHaveTextContent('Why: Effort is the nearest thing the Lab can change today.')
    expect(screen.queryByTestId('ask-filled')).toBeNull()
    expect(stepOf()).toBe('Step 1 of 4')
    m.createLabExperiment.mockResolvedValue(labDetail({ id: 71, state: 'draft', replicates: null }))
    await u.click(screen.getByRole('button', { name: 'Save draft' }))
    await waitFor(() => expect(m.createLabExperiment).toHaveBeenCalledWith('widgets', answer.result!.plan))
  })

  it('a question that cannot be tested says why, that Explore may help, and lets the owner ask something else', async () => {
    const u = user()
    const { router } = page()
    await ask(u, labAsk('running'), labAsk('cannot'))
    const box = await screen.findByTestId('ask-cannot')
    expect(box).toHaveTextContent('This cannot be tested.')
    expect(box).toHaveTextContent('it cannot be counted or repeated')
    expect(box).toHaveTextContent('An Explore may help')
    expect(box).toHaveTextContent('This question cost $0.04 of at most $0.50.')
    expect(screen.queryByLabelText('Your question')).toBeNull()
    await u.click(screen.getByRole('button', { name: 'Ask something else' }))
    await waitFor(() => expect(search(router).get('ask')).toBeNull())
    expect(await screen.findByLabelText('Your question')).toBeInTheDocument()
  })

  it('a missing block shows what is missing, the nearest test and the whole ticket; one click opens it once', async () => {
    const u = user()
    page()
    await ask(u, labAsk('running'), labAsk('missing'))
    const box = await screen.findByTestId('ask-missing')
    expect(box).toHaveTextContent("Not with today's blocks.")
    expect(box).toHaveTextContent('Brain notes on or off is missing.')
    expect(box).toHaveTextContent('The nearest test that is possible')
    expect(screen.getByTestId('ask-ticket-title')).toHaveTextContent('Lab block: Brain notes on or off')
    expect(screen.getByTestId('ask-ticket-body')).toHaveTextContent('**Why it is needed:** The two sides must differ in only the brain notes.')
    m.createIssue.mockResolvedValue({ number: 321, url: 'https://github.com/acme/widgets/issues/321', started: false, workflow: null })
    await u.click(screen.getByRole('button', { name: 'Open a ticket for the missing block' }))
    expect(m.createIssue).toHaveBeenCalledWith('widgets', { title: 'Lab block: Brain notes on or off', body: labAsk('missing').result!.ticket!.body, start: false })
    const done = await screen.findByTestId('ask-ticket-opened')
    expect(within(done).getByRole('link', { name: /#321/ })).toHaveAttribute('href', 'https://github.com/acme/widgets/issues/321')
    expect(done).toHaveTextContent('starts no run')
    expect(screen.queryByRole('button', { name: 'Open a ticket for the missing block' })).toBeNull() // never made twice
    expect(m.createIssue).toHaveBeenCalledTimes(1)
  })

  it('a ticket that was created but could not be placed is shown as created, never offered again', async () => {
    const u = user()
    page()
    await ask(u, labAsk('missing'))
    m.createIssue.mockRejectedValue(new HttpError(502, 'Created issue #322, but could not assign it: no board', { detail: 'Created issue #322, but could not assign it: no board', reason: 'created_not_placed', number: 322, url: 'https://github.com/acme/widgets/issues/322', board: null, stage: 'assign' }))
    await u.click(await screen.findByRole('button', { name: 'Open a ticket for the missing block' }))
    expect(await screen.findByTestId('ask-ticket-opened')).toHaveTextContent('could not be placed on a board')
    expect(screen.queryByRole('button', { name: 'Open a ticket for the missing block' })).toBeNull()
  })

  it('a ticket that was not created says so and can be tried again', async () => {
    const u = user()
    page()
    await ask(u, labAsk('missing'))
    m.createIssue.mockRejectedValue(new HttpError(500, 'GitHub is down'))
    await u.click(await screen.findByRole('button', { name: 'Open a ticket for the missing block' }))
    expect(await screen.findByText('The ticket was not opened.')).toBeInTheDocument()
    expect(screen.getByRole('button', { name: 'Try again' })).toBeEnabled()
  })

  it('"Use this test" puts the nearest test in the form', async () => {
    const u = user()
    page()
    await ask(u, labAsk('missing'))
    await u.click(await screen.findByRole('button', { name: 'Use this test' }))
    await screen.findByTestId('ask-filled')
    await waitFor(() => expect(stepOf()).toBe('Step 4 of 4'))
    expect(screen.getByLabelText('Number of tickets')).toHaveValue('20')
  })
  it('a brain-notes plan the form cannot show is told in its own words, not as two equal sides', async () => {
    const u = user()
    const answer = labAsk('unholdable')
    answer.result!.plan = { ...answer.result!.plan!, main_measure: 'taste', change: { field: 'planner_brain_notes', a: true, b: false } }
    page()
    await ask(u, labAsk('running'), answer)
    const plan = await screen.findByTestId('ask-plan')
    expect(plan).toHaveTextContent('A with the brain notes. B without the brain notes.')
  })

  it('the smallest difference of a cost plan is in dollars and of a turn limit in turns, never in points', async () => {
    const u = user()
    const answer = labAsk('unholdable')
    answer.result!.plan = { ...answer.result!.plan!, main_measure: 'taste', min_difference: 0.5, change: { field: 'planner_turns', a: 20, b: 40 } }
    page()
    await ask(u, labAsk('running'), answer)
    const plan = await screen.findByTestId('ask-plan')
    expect(plan).toHaveTextContent('A at most 20 turns. B at most 40 turns.')
    expect(plan).toHaveTextContent('0.5 taste')
    expect(plan).not.toHaveTextContent('50 points')
  })

  it('the ticket of a missing block stays reachable after "Use this test"', async () => {
    const u = user()
    page()
    await ask(u, labAsk('missing'))
    await u.click(await screen.findByRole('button', { name: 'Use this test' }))
    const kept = await screen.findByTestId('ask-kept-ticket')
    expect(kept).toHaveTextContent('Lab block: Brain notes on or off')
    expect(within(kept).getByRole('button', { name: 'Open a ticket for the missing block' })).toBeEnabled()
  })
})
