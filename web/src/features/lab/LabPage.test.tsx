import { fireEvent, screen, waitFor, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { beforeEach, describe, expect, it, vi } from 'vitest'
import { renderApp, stubMatchMedia } from '@/features/repos/testUtils'
import { featuresOn } from '@/test/features'
import { api, HttpError, qk } from '@/lib/api/client'
import { EMPTY, labBefore, labDecided, labDetail, labEnded, labResult, labStopped, labTicketPlans, MANY } from './fixtures'
import LabPage from './LabPage'
import { saveBlob } from '@/lib/save-blob'

vi.mock('@/components/site-header', () => ({ SiteHeader: () => null }))
vi.mock('@/lib/api/client', async (orig) => {
  const mod = await orig<typeof import('@/lib/api/client')>()
  return { ...mod, api: { listRepos: vi.fn(), getFeatures: vi.fn(), getLabExperiments: vi.fn(), getLabExperiment: vi.fn(), submitLabExperiment: vi.fn(), approveLabExperiment: vi.fn(), stopLabExperiment: vi.fn(), decideLabExperiment: vi.fn(), getLabTicketPlans: vi.fn(), labExperimentPdf: vi.fn() } }
})
vi.mock('@/lib/save-blob', () => ({ saveBlob: vi.fn() }))
const m = api as unknown as Record<string, ReturnType<typeof vi.fn>>

function page(id = '') {
  stubMatchMedia(false)
  return renderApp(<LabPage />, { path: `/r/widgets/lab${id}`, route: '/r/:repo/lab/:id?' })
}

beforeEach(() => {
  vi.resetAllMocks()
  window.scrollTo = vi.fn() // jsdom has none; the page scrolls to the top when a row opens on a phone
  m.listRepos.mockResolvedValue({ repos: [], last_repo: null })
  m.getFeatures.mockResolvedValue(featuresOn('mifal-1384-lab'))
  m.getLabExperiments.mockResolvedValue(MANY)
  m.getLabExperiment.mockImplementation((_repo: string, id: number) => {
    const row = MANY.items.find((e) => e.id === id)
    return Promise.resolve(labDetail({ id, question: row?.question, updated: row?.updated }))
  })
})

describe('LabPage', () => {
  it('shows the groups with their counts and the chance sentence the server wrote', async () => {
    page()
    expect(await screen.findByTestId('lab-chance')).toHaveTextContent(MANY.count.chance_text)
    expect(screen.getByRole('heading', { name: 'Waits for you 2' })).toBeInTheDocument()
    expect(screen.getByRole('heading', { name: 'Running now 1' })).toBeInTheDocument()
    expect(screen.getByRole('heading', { name: 'Drafts 2' })).toBeInTheDocument()
    expect(screen.getByRole('heading', { name: 'Ended 64' })).toBeInTheDocument()
    expect(screen.getByTestId('verdict-guide')).toBeInTheDocument()
    expect(m.getLabExperiments).toHaveBeenCalledWith('widgets')
  })

  it('asks for nothing and says how to turn the Lab on while the toggle is off (R42)', async () => {
    m.getFeatures.mockResolvedValue(featuresOn())
    page()
    const off = await screen.findByTestId('lab-off')
    expect(within(off).getByRole('heading', { name: 'The Lab is turned off' })).toBeInTheDocument()
    expect(within(off).getByRole('link', { name: 'Toggles' })).toHaveAttribute('href', '/toggles')
    expect(off).toHaveTextContent('mifal-1384-lab')
    expect(screen.queryByTestId('lab-list-pane')).toBeNull()
    expect(m.getLabExperiments).not.toHaveBeenCalled()
  })

  it('makes no Lab request while it does not know the toggle, and never says "turned off" for a failed read', async () => {
    m.getFeatures.mockRejectedValue(new HttpError(500, 'error: the toggles are unreadable'))
    page()
    const box = await screen.findByTestId('lab-error')
    expect(box).toHaveTextContent('error: the toggles are unreadable')
    expect(screen.queryByTestId('lab-off')).toBeNull()
    expect(m.getLabExperiments).not.toHaveBeenCalled()
    m.getFeatures.mockResolvedValue(featuresOn('mifal-1384-lab'))
    await userEvent.click(within(box).getByRole('button', { name: 'Try again' }))
    expect(await screen.findByTestId('lab-chance')).toBeInTheDocument()
  })

  it('keeps the list on screen when a later read of the toggles fails', async () => {
    const { qc } = page()
    expect(await screen.findByTestId('lab-chance')).toBeInTheDocument()
    m.getFeatures.mockRejectedValue(new HttpError(500, 'error: the toggles are unreadable'))
    await qc.invalidateQueries({ queryKey: qk.features() })
    await waitFor(() => expect(m.getFeatures).toHaveBeenCalledTimes(2))
    expect(qc.getQueryState(qk.features())?.status).toBe('error')
    expect(screen.getByTestId('lab-chance')).toBeInTheDocument()
    expect(screen.queryByTestId('lab-error')).toBeNull()
  })

  it('shows the turned-off page when the list answers feature_off', async () => {
    m.getLabExperiments.mockRejectedValue(new HttpError(404, 'error: the Lab is off. next: turn on mifal-1384-lab', { reason: 'feature_off' }))
    page()
    expect(await screen.findByTestId('lab-off')).toBeInTheDocument()
  })

  it('shows the empty state with one button to the wizard and no header button', async () => {
    m.getLabExperiments.mockResolvedValue(EMPTY)
    page()
    const empty = await screen.findByTestId('lab-empty')
    expect(within(empty).getByRole('heading', { name: 'No experiments yet' })).toBeInTheDocument()
    expect(within(empty).getByRole('link', { name: 'Write the first draft' })).toHaveAttribute('href', '/r/widgets/lab/new')
    expect(screen.queryByRole('link', { name: /New experiment/ })).toBeNull()
  })

  it('shows the error box inside the list pane with the server\'s words, and Try again reads the list again', async () => {
    m.getLabExperiments.mockRejectedValue(new HttpError(422, 'error: the Lab did not answer within 10 seconds'))
    page()
    const box = await within(await screen.findByTestId('lab-list-pane')).findByTestId('lab-error', undefined, { timeout: 5000 })
    expect(box).toHaveTextContent('The experiments could not be loaded.')
    expect(box).toHaveTextContent('error: the Lab did not answer within 10 seconds')
    m.getLabExperiments.mockResolvedValue(MANY)
    await userEvent.click(within(box).getByRole('button', { name: 'Try again' }))
    expect(await screen.findByTestId('lab-chance')).toBeInTheDocument()
  }, 10_000)

  it('shows six rows of bones while the list loads', async () => {
    m.getLabExperiments.mockReturnValue(new Promise(() => {}))
    page()
    const bones = await screen.findByTestId('lab-loading')
    expect(bones.querySelectorAll('[data-slot="skeleton"]')).toHaveLength(12)
    expect(screen.queryByTestId('lab-chance')).toBeNull()
  })

  it('shows 20 ended rows and "Show N more of M", then up to 20 more each time', async () => {
    page()
    const ended = await screen.findByTestId('lab-group-ended')
    expect(within(ended).getAllByRole('listitem')).toHaveLength(20)
    await userEvent.click(within(ended).getByRole('button', { name: 'Show 20 more of 44' }))
    expect(within(ended).getAllByRole('listitem')).toHaveLength(40)
    await userEvent.click(within(ended).getByRole('button', { name: 'Show 20 more of 24' }))
    await userEvent.click(within(ended).getByRole('button', { name: 'Show 4 more of 4' }))
    expect(within(ended).getAllByRole('listitem')).toHaveLength(64)
    expect(within(ended).queryByRole('button')).toBeNull()
  })

  it('opens an experiment in the reading pane without asking for more, and marks its row', async () => {
    const { router } = page()
    await userEvent.click(await screen.findByRole('link', { name: /Does Fable 5.2 name the right files/ }))
    expect(router.state.location.pathname).toBe('/r/widgets/lab/66')
    const pane = await screen.findByTestId('lab-pane')
    expect(within(pane).getByRole('heading', { name: /Does Fable 5.2/ })).toBeInTheDocument()
    expect(document.getElementById('experiment-66')).toHaveAttribute('aria-current', 'page')
    await waitFor(() => expect(m.getLabExperiment).toHaveBeenCalledTimes(1)) // the detail is read once, the list is not read again
    expect(m.getLabExperiment).toHaveBeenCalledWith('widgets', 66)
    expect(m.getLabExperiments).toHaveBeenCalledTimes(1)
  })

  it('says there is no such experiment for an unknown number', async () => {
    m.getLabExperiment.mockRejectedValue(new HttpError(404, 'error: no experiment 999. next: mifal lab list'))
    page('/999')
    expect(await screen.findByRole('heading', { name: 'There is no experiment 999' })).toBeInTheDocument()
  })

  it('the wizard\'s address shows the New experiment pane', async () => {
    page('/new')
    const pane = await screen.findByTestId('lab-new')
    expect(within(pane).getByRole('heading', { name: 'New experiment' })).toBeInTheDocument()
    await waitFor(() => expect(m.getLabExperiments).toHaveBeenCalled())
  })

  it('back to the list gives the focus to the row that was opened', async () => {
    const { router } = page()
    await userEvent.click(await screen.findByRole('link', { name: /Does Fable 5.2 name the right files/ }))
    await userEvent.click(await screen.findByRole('link', { name: 'All experiments' }))
    expect(router.state.location.pathname).toBe('/r/widgets/lab')
    await waitFor(() => expect(document.getElementById('experiment-66')).toHaveFocus())
  })

  describe('one experiment (#1419)', () => {
    const open = async (id: number, over: Parameters<typeof labDetail>[0] extends infer T ? Partial<T> : never = {}) => {
      m.getLabExperiment.mockResolvedValue(labDetail({ id, ...over }))
      const r = page(`/${id}`)
      await screen.findByTestId('lab-timeline')
      return r
    }
    const waiting = () => open(67)

    it('shows the five steps with the current one open and the earlier ones folded to a line (R7, R32, R33, R34)', async () => {
      await waiting()
      const steps = Array.from(document.querySelectorAll('[data-step]')).map((li) => `${li.getAttribute('data-step')}:${li.getAttribute('data-kind')}`)
      expect(steps).toEqual(['question:done', 'plan:done', 'approval:current', 'run:next', 'verdict:next'])
      expect(screen.getByTestId('lab-summary-plan')).toHaveTextContent('High effort against medium effort, 24 tickets')
      const review = screen.getByTestId('lab-review')
      expect(review).toHaveTextContent('Experiment 12 leaned towards high effort')
      expect(review).toHaveTextContent('Read: Experiment 12')
      expect(review).toHaveTextContent('24, each planned once per side')
      expect(review).toHaveTextContent('After 12 and 24 tickets')
      expect(review).toHaveTextContent('5 points of file match')
      expect(review).toHaveTextContent('File match is how well the files named in the plan fit the files that were merged')
      expect(review).toHaveTextContent('About $19.92 and 3.5 hours')
      expect(review).toHaveTextContent('A: $0.32 a plan, from 34 earlier plans with this model')
      expect(within(review).getByTestId('lab-max-spend')).toHaveTextContent('$26.00')
      expect(review.querySelector('[data-side="A"]')).toHaveTextContent('As it is nowMedium effort')
      expect(review.querySelector('[data-side="B"]')).toHaveTextContent('The changeHigh effort')
      expect(screen.getByRole('link', { name: 'Repeats experiment 12' })).toHaveAttribute('href', '/r/widgets/lab/12')
    })

    it('a done or current step folds and unfolds with its header (R82)', async () => {
      await waiting()
      const plan = screen.getByRole('button', { name: /Plan/ })
      expect(plan).toHaveAttribute('aria-expanded', 'false')
      await userEvent.click(plan)
      expect(plan).toHaveAttribute('aria-expanded', 'true')
      expect(document.getElementById(plan.getAttribute('aria-controls') ?? '')).toBeVisible()
      expect(screen.queryByTestId('lab-summary-plan')).toBeNull()
      const approval = screen.getByRole('button', { name: /Approval/ })
      await userEvent.click(approval)
      expect(approval).toHaveAttribute('aria-expanded', 'false')
    })

    it('one click on "Approve and sign" sends nothing; the second sends one approval (R49, R84)', async () => {
      m.approveLabExperiment.mockResolvedValue(labDetail({ id: 67, state: 'running', locked_at: '2026-12-24T10:00:00+00:00', plan_hash: 'abc123' }))
      await waiting()
      await userEvent.click(screen.getByRole('button', { name: 'Approve and sign' }))
      const box = screen.getByTestId('lab-confirm')
      expect(within(box).getByRole('heading', { name: 'Spend up to $26.00?' })).toHaveFocus()
      expect(box).toHaveTextContent('High effort against medium effort on 24 tickets. The estimate is $19.92 and 3.5 hours.')
      expect(box).toHaveTextContent('The plan is locked and cannot be changed any more.')
      expect(box).toHaveTextContent('It starts after experiment 66 ends.') // 66 is running in the list
      expect(m.approveLabExperiment).not.toHaveBeenCalled()
      expect(m.submitLabExperiment).not.toHaveBeenCalled()
      await userEvent.click(within(box).getByRole('button', { name: 'Approve up to $26.00' }))
      expect(m.approveLabExperiment).toHaveBeenCalledTimes(1)
      expect(m.approveLabExperiment).toHaveBeenCalledWith('widgets', 67)
      expect(await screen.findByTestId('lab-notice')).toHaveTextContent('Approved up to $26.00. The plan is locked.')
      expect(screen.getByTestId('lab-summary-approval')).toHaveTextContent('Signed by you, up to $26.00')
    })

    it('"Back to the review" and Escape close the confirm box and give the focus back; nothing is sent (R85)', async () => {
      await waiting()
      await userEvent.click(screen.getByRole('button', { name: 'Approve and sign' }))
      await userEvent.click(screen.getByRole('button', { name: 'Back to the review' }))
      expect(screen.queryByTestId('lab-confirm')).toBeNull()
      expect(screen.getByRole('button', { name: 'Approve and sign' })).toHaveFocus()
      await userEvent.click(screen.getByRole('button', { name: 'Approve and sign' }))
      await userEvent.click(within(screen.getByTestId('lab-confirm')).getByText(/Signed by you on/)) // a click on its text keeps Escape working
      await userEvent.keyboard('{Escape}')
      expect(screen.queryByTestId('lab-confirm')).toBeNull()
      expect(screen.getByRole('button', { name: 'Approve and sign' })).toHaveFocus()
      expect(m.approveLabExperiment).not.toHaveBeenCalled()
    })

    it('"Not now" sends nothing and goes back to the list (R61)', async () => {
      const { router } = await waiting()
      await userEvent.click(screen.getByRole('button', { name: 'Not now' }))
      expect(router.state.location.pathname).toBe('/r/widgets/lab')
      expect(m.approveLabExperiment).not.toHaveBeenCalled()
      expect(m.submitLabExperiment).not.toHaveBeenCalled()
    })

    it('says "Starts by itself" when no experiment is running', async () => {
      m.getLabExperiments.mockResolvedValue({ ...MANY, items: MANY.items.filter((e) => e.state !== 'running') })
      await waiting()
      await userEvent.click(screen.getByRole('button', { name: 'Approve and sign' }))
      expect(screen.getByTestId('lab-confirm')).toHaveTextContent('It starts by itself when no ticket needs Claude.')
    })

    it('shows the server\'s words in the box when an approval is refused and the experiment still waits', async () => {
      m.approveLabExperiment.mockRejectedValue(new HttpError(409, 'error: mifal cannot run this experiment. next: mifal doctor'))
      await waiting()
      await userEvent.click(screen.getByRole('button', { name: 'Approve and sign' }))
      await userEvent.click(screen.getByRole('button', { name: 'Approve up to $26.00' }))
      expect(await within(screen.getByTestId('lab-confirm')).findByRole('alert')).toHaveTextContent('error: mifal cannot run this experiment. next: mifal doctor')
      expect(screen.getByRole('button', { name: 'Approve up to $26.00' })).toBeEnabled()
    })

    it('shows the server\'s words under the title when the approval fails after the experiment moved on', async () => {
      m.approveLabExperiment.mockRejectedValue(new HttpError(409, 'error: the runner could not start. next: mifal doctor'))
      await waiting()
      await userEvent.click(screen.getByRole('button', { name: 'Approve and sign' }))
      m.getLabExperiment.mockResolvedValue(labDetail({ id: 67, state: 'stopped', locked_at: '2026-12-24T10:00:00+00:00', stop_reason: 'the runner could not start' }))
      await userEvent.click(screen.getByRole('button', { name: 'Approve up to $26.00' }))
      expect(await screen.findByTestId('lab-moved-error')).toHaveTextContent('error: the runner could not start. next: mifal doctor')
    })

    it('a draft has Plan open and "Move to approval" and "Edit draft" under Approval (R6, R79, R83)', async () => {
      m.submitLabExperiment.mockResolvedValue(labDetail({ id: 68 }))
      await open(68, { state: 'draft', replicates: null, budget_usd: 20 })
      expect(Array.from(document.querySelectorAll('[data-step]')).map((li) => li.getAttribute('data-kind'))).toEqual(['done', 'current', 'next', 'next', 'next'])
      expect(screen.queryByRole('link', { name: /Repeats experiment/ })).toBeNull()
      expect(screen.getByRole('link', { name: 'Edit draft' })).toHaveAttribute('href', '/r/widgets/lab/new?edit=68')
      await userEvent.click(screen.getByRole('button', { name: 'Move to approval' }))
      expect(m.submitLabExperiment).toHaveBeenCalledWith('widgets', 68)
      expect(await screen.findByTestId('lab-notice')).toHaveTextContent('Moved to approval. Nothing is spent until you sign.')
      expect(await screen.findByTestId('lab-review')).toBeInTheDocument()
    })

    it('a complete draft shows what the owner should know before approval, in one box above "Move to approval" (#1462)', async () => {
      const before = labBefore()
      await open(68, { state: 'draft', replicates: null, budget_usd: 20, before })
      const box = screen.getByTestId('lab-before')
      expect(within(box).getByRole('heading', { name: 'Before you send it for approval' })).toBeInTheDocument()
      expect(screen.getByTestId('before-cost')).toHaveTextContent('About $19.92 and 3.5 hours. It may spend at most $26.00.')
      expect(screen.getByTestId('before-power')).toHaveTextContent(before.power_text)
      expect(screen.getByTestId('before-trials')).toHaveTextContent(before.trials_text)
      expect(screen.getByTestId('before-earlier')).toHaveTextContent('Experiment #65 tested the same blocks and ended with a clear difference.')
      expect(within(screen.getByTestId('before-earlier')).getByRole('link', { name: 'Open experiment 65' })).toHaveAttribute('href', '/r/widgets/lab/65')
      expect(box.compareDocumentPosition(screen.getByRole('button', { name: 'Move to approval' })) & Node.DOCUMENT_POSITION_FOLLOWING).toBeTruthy()
    })

    it('says so when no earlier experiment has the same blocks, and shows no box for a draft without the facts', async () => {
      await open(68, { state: 'draft', replicates: null, before: labBefore({ earlier: null, power: null, power_text: 'Not known: no smallest difference was chosen.' }) })
      expect(screen.getByTestId('before-earlier')).toHaveTextContent('No earlier experiment has the same blocks.')
      expect(screen.getByTestId('before-power')).toHaveTextContent('Not known: no smallest difference was chosen.')
    })

    it('a draft with gaps shows no facts before approval', async () => {
      await open(68, { state: 'draft', change: null, sides: null, estimate: null, tickets: null, looks: [], missing: ['change'], before: null })
      expect(screen.queryByTestId('lab-before')).toBeNull()
    })

    it('a draft with gaps names them and offers only "Finish the draft"', async () => {
      await open(68, { state: 'draft', change: null, sides: null, estimate: null, tickets: null, looks: [], missing: ['change', 'tickets'] })
      expect(screen.getByText(/Still missing: the one change and the number of tickets/)).toBeInTheDocument()
      expect(screen.queryByRole('button', { name: 'Move to approval' })).toBeNull()
      expect(screen.getByRole('link', { name: 'Finish the draft' })).toBeInTheDocument()
      expect(screen.getByText('Comes when the number of tickets and the change are filled in')).toBeInTheDocument()
    })

    it('shows the server\'s words under the title when a move to approval fails after the experiment moved on', async () => {
      m.submitLabExperiment.mockRejectedValue(new HttpError(409, 'error: the draft 68 was already submitted. next: mifal lab show 68'))
      await open(68, { state: 'draft', replicates: null })
      m.getLabExperiment.mockResolvedValue(labDetail({ id: 68, state: 'waiting', replicates: null }))
      await userEvent.click(screen.getByRole('button', { name: 'Move to approval' }))
      expect(await screen.findByTestId('lab-moved-error')).toHaveTextContent('error: the draft 68 was already submitted. next: mifal lab show 68')
    })

    it('shows a refused move to approval inline', async () => {
      m.submitLabExperiment.mockRejectedValue(new HttpError(422, 'error: the trial draft 68 is not complete. next: mifal lab edit 68'))
      await open(68, { state: 'draft', replicates: null })
      await userEvent.click(screen.getByRole('button', { name: 'Move to approval' }))
      expect(await screen.findByTestId('lab-move-error')).toHaveTextContent('error: the trial draft 68 is not complete. next: mifal lab edit 68')
    })

    it('keeps the header and shows the error box with its own hint when the experiment does not load (R9)', async () => {
      m.getLabExperiment.mockRejectedValue(new HttpError(500, 'error: the Lab did not answer within 10 seconds'))
      page('/67')
      const box = await screen.findByTestId('lab-error', undefined, { timeout: 8000 })
      expect(box).toHaveTextContent('This experiment could not be loaded.')
      expect(box).toHaveTextContent('Nothing was approved and nothing was spent. Try again.')
      expect(box).toHaveTextContent('error: the Lab did not answer within 10 seconds')
      const pane = screen.getByTestId('lab-pane')
      expect(within(pane).getByRole('heading', { name: /Does high effort still help/ })).toBeInTheDocument()
      expect(within(pane).getByRole('link', { name: 'Repeats experiment 12' })).toBeInTheDocument()
    }, 12_000)

    it('shows bones in place of the timeline while the experiment loads (R8, R81)', async () => {
      m.getLabExperiment.mockReturnValue(new Promise(() => {}))
      page('/67')
      const bones = await screen.findByTestId('lab-timeline-loading')
      expect(bones.querySelectorAll('[data-slot="skeleton"]')).toHaveLength(10)
      expect(within(screen.getByTestId('lab-pane')).getByRole('heading', { name: /Does high effort still help/ })).toBeInTheDocument()
    })

    it('a running experiment has Approval done with its date and plan hash, and Run current', async () => {
      await open(66, { state: 'running', locked_at: '2026-12-21T09:30:00+00:00', plan_hash: 'deadbeef', progress: { tickets: 20, counted: 7, left_out: 0, to_come: 13 }, estimate: null, replicates: null })
      expect(Array.from(document.querySelectorAll('[data-step]')).map((li) => li.getAttribute('data-kind'))).toEqual(['done', 'done', 'done', 'current', 'next'])
      expect(screen.getByTestId('lab-summary-approval')).toHaveTextContent('Signed by you, up to $26.00')
      expect(screen.getByTestId('lab-pane')).toHaveTextContent('7 of 20 tickets done')
      expect(screen.getByTestId('lab-pane')).toHaveTextContent('Stop experiment')
    })

    it('stops a running experiment with a reason, stores the answer and says there is no verdict (R50)', async () => {
      const live = { state: 'running' as const, locked_at: '2026-12-21T09:30:00+00:00', replicates: null, estimate: null, progress: { tickets: 20, counted: 7, left_out: 0, to_come: 13 } }
      await open(66, live)
      m.stopLabExperiment.mockResolvedValue(labDetail({ id: 66, ...live, state: 'stopped', stop_reason: 'the sides were wrong' }))
      await userEvent.click(screen.getByRole('button', { name: 'Stop experiment' }))
      await userEvent.type(screen.getByLabelText('Why do you stop it?'), 'the sides were wrong')
      await userEvent.click(screen.getByRole('button', { name: 'Stop the experiment' }))
      expect(m.stopLabExperiment).toHaveBeenCalledExactlyOnceWith('widgets', 66, 'the sides were wrong')
      expect(await screen.findByTestId('lab-notice')).toHaveTextContent('Experiment stopped. There is no verdict.')
      expect(screen.queryByTestId('lab-stop-box')).toBeNull()
    })

    it('keeps the stop box and shows the refusal when the stop fails while the experiment still runs', async () => {
      await open(66, { state: 'running', locked_at: '2026-12-21T09:30:00+00:00', replicates: null, estimate: null, progress: { tickets: 20, counted: 7, left_out: 0, to_come: 13 } })
      m.stopLabExperiment.mockRejectedValue(new HttpError(500, 'error: the Lab did not answer. next: try again'))
      await userEvent.click(screen.getByRole('button', { name: 'Stop experiment' }))
      await userEvent.type(screen.getByLabelText('Why do you stop it?'), 'enough')
      await userEvent.click(screen.getByRole('button', { name: 'Stop the experiment' }))
      expect(await screen.findByTestId('lab-stop-error')).toHaveTextContent('the Lab did not answer')
      expect(screen.getByLabelText('Why do you stop it?')).toHaveValue('enough')
    })

    it('shows the error view of a running experiment whose read failed: folded steps, the error in Run, no progress and no Stop (R15)', async () => {
      m.getLabExperiment.mockRejectedValue(new HttpError(500, 'error: the Lab did not answer within 10 seconds'))
      page('/66')
      const box = await screen.findByTestId('lab-error')
      expect(box).toHaveTextContent('The progress could not be loaded.')
      expect(box).toHaveTextContent('The experiment itself goes on. Try again to see how far it is.')
      expect(box).toHaveTextContent('error: the Lab did not answer within 10 seconds')
      expect(Array.from(document.querySelectorAll('[data-step]')).map((li) => li.getAttribute('data-kind'))).toEqual(['done', 'done', 'done', 'current', 'next'])
      expect(screen.queryByRole('button', { name: 'Stop experiment' })).toBeNull()
      expect(screen.queryByTestId('lab-run-count')).toBeNull()
      expect(screen.getByTestId('lab-summary-verdict')).toHaveTextContent('Opens when the experiment ends')
      m.getLabExperiment.mockResolvedValue(labDetail({ id: 66, state: 'running', locked_at: '2026-12-21T09:30:00+00:00', replicates: null, estimate: null, progress: { tickets: 20, counted: 7, left_out: 0, to_come: 13 } }))
      await userEvent.click(within(box).getByRole('button', { name: 'Try again' }))
      expect(await screen.findByTestId('lab-run-count')).toHaveTextContent('7 of 20 tickets done')
    })
  })
})

describe('the experiment is read again when the list says it changed', () => {
  it('reads it once more when the list row is newer than the detail', async () => {
    m.getLabExperiment.mockResolvedValue(labDetail({ id: 67, updated: '2026-12-01T00:00:00+00:00' }))
    page('/67')
    await waitFor(() => expect(m.getLabExperiment).toHaveBeenCalledTimes(2))
  })
})

describe('the result of an ended experiment (#1421)', () => {
  const read = (e: ReturnType<typeof labEnded>) => {
    m.getLabExperiment.mockResolvedValue(e)
    page(`/${e.id}`)
    return screen.findByTestId('verdict-result')
  }
  const text = (id: string) => screen.getByTestId(id).textContent

  // R47: each verdict has its own view
  it.each([
    ['clear', 'Clear difference', 'High effort named the right files more often: 9.5 points better on average, and chance alone is an unlikely reason.', "The whole range is on B's side of zero, and the gain is large enough to matter."],
    ['leaning', 'Leaning to B', 'looks better by 5.5 points, but the range still touches zero, so chance could explain it.', 'B looks better, but the range still touches zero. Repeat it before you rely on it.'],
    ['no_difference_seen', 'No difference seen', 'No difference worth having: on average the two sides are less than 5 points apart.', 'Any difference is smaller than the smallest one worth having.'],
    ['worse', 'B is worse', 'named the right files less often: 9.3 points worse on average.', "The whole range is on A's side of zero. The change does harm."],
    ['not_proven', 'Not proven', 'The tickets disagree too much to say which side is better.', 'The range is so wide that B could be better or worse. It needs more tickets.'],
  ] as const)('shows the %s verdict with its name, reason and meaning', async (kind, name, reason, meaning) => {
    await read(labEnded(kind, { id: 13 }))
    expect(text('verdict-name')).toBe(name)
    expect(text('verdict-reason')).toContain(reason)
    expect(text('verdict-meaning')).toContain(meaning)
    expect(screen.getByTestId('verdict-result')).toHaveAttribute('data-verdict', kind)
  })

  it('shows the numbers of the server: counts, range, table, limit and the tickets left out (R37)', async () => {
    await read(labEnded('clear', { id: 13 }))
    expect(text('verdict-counts')).toBe('B was better on 15, equal on 3 and worse on 2 of 20 tickets.')
    expect(text('range-figure')).toContain('B is 9.5 points better on average. The real difference is most likely between +5.7 and +13.3.')
    expect(text('range-figure')).toContain('Grey band: under 5 points, too small to matter.')
    const table = within(screen.getByTestId('side-table'))
    expect(table.getByTestId('side-name-a')).toHaveTextContent('Medium effort')
    expect(table.getByTestId('side-name-b')).toHaveTextContent('High effort')
    const row = (name: string) => within(table.getByRole('row', { name: new RegExp(name) })).getAllByRole('cell').map((c) => c.textContent)
    expect(row('File match, average')).toEqual(['61 %', '70 %'])
    expect(row('Cost of one plan')).toEqual(['$0.12', '$0.36'])
    expect(row('Time for one plan')).toEqual(['1.9 min', '3.6 min'])
    expect(row('Cost of all plans')).toEqual(['$2.40', '$7.20'])
    expect(text('verdict-limit')).toContain('File match only says whether the plan named the right files.')
    expect(text('verdict-tickets')).toContain('20 counted, 2 tickets left out.')
    expect(text('run-facts')).toContain('#229 planning failed twice') // the reason is in the Run step and in the row (#1422)
    expect(within(screen.getByTestId('verdict-tickets')).getByRole('button', { name: /#229/ })).toHaveTextContent('Left out')
  })

  it('shows the self-check with its own words and nothing to decide (R24, R99)', async () => {
    await read(labEnded('self_check', { id: 6 }))
    expect(text('verdict-name')).toBe('Self-check passed')
    expect(text('verdict-reason')).toContain('The Lab works as it should: two equal sides came out equal.')
    expect(text('verdict-counts')).toContain('Second side was better on 4, equal on 5 and worse on 3 of 12 tickets.')
    expect(text('range-figure')).toContain('The two sides are 0.1 points apart on average.')
    expect(text('self-check-note')).toContain('A self-check tests the Lab, not a setting. It is not counted as a Trial.')
  })

  it('shows only the reason and the limit when no ticket was measured on both sides', async () => {
    const result = labResult('not_proven', { n: 0, counts: undefined, mean_difference: undefined, low: undefined, high: undefined, sides: undefined, reason: 'no ticket had both sides measured', left_out: [] })
    await read(labEnded('not_proven', { id: 13, result, ticket_rows: [] }))
    expect(screen.getByTestId('verdict-name')).toHaveTextContent('Not proven')
    expect(screen.queryByTestId('range-figure')).toBeNull()
    expect(screen.queryByTestId('side-table')).toBeNull()
    expect(screen.getByTestId('verdict-limit')).toBeInTheDocument()
    expect(screen.queryByTestId('verdict-tickets')).toBeNull() // no ticket to list
    expect(text('run-facts')).toContain('0 counted, none left out.')
  })

  it('folds the Run step to its counts and dates it, and the Verdict step is open (R100)', async () => {
    const user = userEvent.setup()
    await read(labEnded('clear', { id: 13 }))
    expect(screen.getByTestId('lab-summary-run')).toHaveTextContent('20 tickets counted, $9.84 spent')
    const steps = Array.from(document.querySelectorAll('[data-step]'))
    expect(steps.map((li) => li.getAttribute('data-kind'))).toEqual(['done', 'done', 'done', 'done', 'current'])
    expect(steps[3]).toHaveTextContent('22 Nov 2026')
    expect(steps[2]).toHaveTextContent('18 Nov 2026')
    const run = within(steps[3] as HTMLElement).getByRole('button', { name: /Run/ })
    expect(run).toHaveAttribute('aria-expanded', 'false')
    await user.click(run)
    expect(run).toHaveAttribute('aria-expanded', 'true')
    expect(screen.getByTestId('run-facts')).toHaveTextContent('$9.84 of at most $14.00')
    await user.click(run)
    expect(run).toHaveAttribute('aria-expanded', 'false')
  })

  it('opens the real result of the experiment that "Repeats experiment N" names', async () => {
    const user = userEvent.setup()
    const row12 = MANY.items.find((e) => e.id === 12)!
    m.getLabExperiment.mockImplementation((_repo: string, id: number) => {
      const row = MANY.items.find((e) => e.id === id)!
      const over = { id, question: row.question, updated: row.updated }
      return Promise.resolve(id === 12 ? labEnded('worse', { ...over, state: 'decided' }) : labDetail(over))
    })
    expect(row12.verdict).toBe('worse')
    page('/67')
    await user.click(await screen.findByRole('link', { name: 'Repeats experiment 12' }))
    expect(await screen.findByTestId('verdict-name')).toHaveTextContent('B is worse')
    expect(screen.queryByTestId('lab-error')).toBeNull()
  })

  // R25
  it('shows its own error view with Try again when the result cannot be read, and recovers', async () => {
    const user = userEvent.setup()
    m.getLabExperiment.mockRejectedValue(new HttpError(500, 'error: the result file could not be read'))
    page('/13')
    const box = await screen.findByTestId('lab-error', undefined, { timeout: 8000 })
    expect(box).toHaveTextContent('The result could not be loaded.')
    expect(box).toHaveTextContent('The result is kept on disk. Try again in a moment.')
    expect(box).toHaveTextContent('error: the result file could not be read')
    expect(screen.queryByTestId('lab-timeline')).toBeNull()
    expect(within(screen.getByTestId('lab-pane')).getByRole('heading', { name: /who names the right files/ })).toBeInTheDocument()
    m.getLabExperiment.mockResolvedValue(labEnded('clear', { id: 13 }))
    await user.click(screen.getByRole('button', { name: 'Try again' }))
    expect(await screen.findByTestId('verdict-result')).toBeInTheDocument()
  }, 12_000)

  it('keeps a loaded result on screen when a later read of it fails', async () => {
    m.getLabExperiment.mockResolvedValue(labEnded('clear', { id: 13 }))
    const { qc } = page('/13')
    expect(await screen.findByTestId('verdict-result')).toBeInTheDocument()
    m.getLabExperiment.mockRejectedValue(new HttpError(500, 'error: the result file could not be read'))
    await qc.invalidateQueries({ queryKey: qk.labExperiment('widgets', 13) })
    await waitFor(() => expect(qc.getQueryState(qk.labExperiment('widgets', 13))?.status).toBe('error'))
    expect(screen.getByTestId('verdict-result')).toBeInTheDocument()
    expect(screen.queryByTestId('lab-error')).toBeNull()
  }, 15_000)

  it('shows the same error view when an ended experiment has no result', async () => {
    m.getLabExperiment.mockResolvedValue(labEnded('clear', { id: 13, verdict: null, result: null }))
    page('/13')
    const box = await screen.findByTestId('lab-error')
    expect(box).toHaveTextContent('The result could not be loaded.')
    expect(box).toHaveTextContent('error: the server sent no result')
  })
})


describe('the decision, the stopped view and the ticket plans (#1422)', () => {
  const read = async (e: ReturnType<typeof labEnded>) => {
    m.getLabExperiment.mockResolvedValue(e)
    page(`/${e.id}`)
    await screen.findByTestId('verdict-result')
  }
  const choices = () => screen.queryAllByRole('radio')

  it('a counted Trial offers three choices with nothing chosen, an optional note and the hint that a decision is final (R101)', async () => {
    await read(labEnded('leaning', { id: 13 }))
    const block = within(screen.getByTestId('decision-block'))
    expect(choices().map((r) => (r.closest('label') as HTMLElement).textContent)).toEqual([
      expect.stringContaining('Use high effort'), expect.stringContaining('Keep medium effort'), expect.stringContaining('Test it again before deciding'),
    ])
    expect(choices().some((r) => (r as HTMLInputElement).checked)).toBe(false)
    expect(block.getByLabelText('Note (optional)')).toBeInTheDocument()
    expect(block.getByRole('button', { name: 'Save decision' })).toBeInTheDocument()
    expect(block.getByRole('link', { name: 'Repeat on other tickets' })).toHaveAttribute('href', '/r/widgets/lab/new?repeat=13')
    expect(block.getByText(/A saved decision cannot be changed later\. It only writes your decision down and does not change the settings of the Planner\./)).toBeInTheDocument()
  })

  it('saving without a choice shows an error, sends nothing and puts the focus on the first choice', async () => {
    const u = userEvent.setup()
    await read(labEnded('leaning', { id: 13 }))
    await u.click(screen.getByRole('button', { name: 'Save decision' }))
    expect(screen.getByText('Choose one of the three.')).toBeInTheDocument()
    expect(choices()[0]).toHaveFocus()
    expect(choices()[0]).toHaveAccessibleDescription('Choose one of the three.')
    expect(m.decideLabExperiment).not.toHaveBeenCalled()
    await u.click(choices()[1])
    expect(screen.queryByText('Choose one of the three.')).toBeNull()
  })

  it('Save decision sends the choice and the note once, then the view is decided with no choices (R106)', async () => {
    const u = userEvent.setup()
    await read(labEnded('leaning', { id: 13 }))
    m.decideLabExperiment.mockResolvedValue({ ...labDecided('leaning', 'new_experiment', 'Promising, but not enough.', { id: 13 }), warnings: ['This result is not confirmed by a replication. It is adopted anyway: the decision is yours.'] })
    await u.click(choices()[2])
    await u.type(screen.getByLabelText('Note (optional)'), '  Promising, but not enough.  ')
    await u.click(screen.getByRole('button', { name: 'Save decision' }))
    await waitFor(() => expect(m.decideLabExperiment).toHaveBeenCalledWith('widgets', 13, { decision: 'new_experiment', note: 'Promising, but not enough.' }))
    const block = await screen.findByTestId('decision-block')
    await waitFor(() => expect(block).toHaveAttribute('data-decision', 'new_experiment'))
    expect(choices()).toHaveLength(0)
    expect(screen.queryByRole('button', { name: 'Save decision' })).toBeNull()
    expect(screen.getByTestId('decision-choice')).toHaveTextContent('Test it again before deciding')
    expect(screen.getByTestId('decision-note')).toHaveTextContent('Promising, but not enough.')
    expect(block).toHaveTextContent('Written down on 22 Dec 2026.')
    expect(screen.getByTestId('lab-notice')).toHaveTextContent('Decision saved. This result is not confirmed by a replication.')
  })

  it('saves without a note', async () => {
    const u = userEvent.setup()
    await read(labEnded('leaning', { id: 13 }))
    m.decideLabExperiment.mockResolvedValue({ ...labDecided('leaning', 'adopted', '', { id: 13 }), warnings: [] })
    await u.click(choices()[0])
    await u.click(screen.getByRole('button', { name: 'Save decision' }))
    await waitFor(() => expect(m.decideLabExperiment).toHaveBeenCalledWith('widgets', 13, { decision: 'adopted', note: '' }))
    expect(await screen.findByTestId('decision-choice')).toHaveTextContent('Use high effort')
    expect(screen.queryByTestId('decision-note')).toBeNull()
  })

  it('a second press while the save runs sends nothing, and both controls are off', async () => {
    const u = userEvent.setup()
    await read(labEnded('leaning', { id: 13 }))
    m.decideLabExperiment.mockReturnValue(new Promise(() => {}))
    await u.click(choices()[1])
    await u.click(screen.getByRole('button', { name: 'Save decision' }))
    const saving = await screen.findByRole('button', { name: 'Saving decision' })
    expect(saving).toBeDisabled()
    expect(screen.getByRole('link', { name: 'Repeat on other tickets' })).toHaveAttribute('aria-disabled', 'true')
    await u.click(saving)
    fireEvent.submit(screen.getByTestId('decision-form'))
    expect(m.decideLabExperiment).toHaveBeenCalledTimes(1)
  })

  it('a failed save keeps the choice and the note and shows the server\'s words', async () => {
    const u = userEvent.setup()
    await read(labEnded('leaning', { id: 13 }))
    m.decideLabExperiment.mockRejectedValue(new HttpError(500, 'error: the Lab did not answer. next: try again'))
    await u.click(choices()[1])
    await u.type(screen.getByLabelText('Note (optional)'), 'Keep it.')
    await u.click(screen.getByRole('button', { name: 'Save decision' }))
    const box = await screen.findByTestId('lab-error')
    expect(box).toHaveTextContent('The decision was not saved.')
    expect(box).toHaveTextContent('error: the Lab did not answer. next: try again')
    expect(choices()[1]).toBeChecked()
    expect(screen.getByLabelText('Note (optional)')).toHaveValue('Keep it.')
    expect(screen.getByRole('button', { name: 'Save decision' })).toBeEnabled()
  })

  it('a refusal after the experiment moved on shows under the title', async () => {
    const u = userEvent.setup()
    await read(labEnded('leaning', { id: 13 }))
    m.decideLabExperiment.mockImplementation(() => {
      m.getLabExperiment.mockResolvedValue(labDecided('leaning', 'adopted', '', { id: 13 })) // decided in another tab meanwhile
      return Promise.reject(new HttpError(409, 'error: experiment 13 is decided, not counted. next: mifal lab show 13'))
    })
    await u.click(choices()[0])
    await u.click(screen.getByRole('button', { name: 'Save decision' }))
    expect(await screen.findByTestId('lab-moved-error')).toHaveTextContent('experiment 13 is decided')
    await waitFor(() => expect(screen.getByTestId('decision-block')).toHaveAttribute('data-decision', 'adopted'))
  })

  it('a decided experiment shows the saved decision and no editable choice, and still offers Repeat', async () => {
    await read(labDecided('leaning', 'rejected', 'Not now.', { id: 13 }))
    expect(choices()).toHaveLength(0)
    expect(screen.getByTestId('decision-choice')).toHaveTextContent('Keep medium effort')
    expect(screen.getByTestId('decision-note')).toHaveTextContent('Not now.')
    expect(screen.getByRole('link', { name: 'Repeat on other tickets' })).toHaveAttribute('href', '/r/widgets/lab/new?repeat=13')
    expect(screen.getByText('Repeat opens a new form with this plan filled in. Nothing is saved or spent yet.')).toBeInTheDocument()
  })

  it('an ended Explore has no verdict and says to read its report with the command, not that its result failed to load (#1464)', async () => {
    m.getLabExperiment.mockResolvedValue(labDetail({ id: 70, mode: 'explore', state: 'counted', verdict: null, result: { report: 'This is exploration. Nothing here is proven.' } as never, locked_at: '2026-12-21T09:30:00+00:00', replicates: null }))
    page('/70')
    expect((await screen.findAllByText(/mifal lab show 70/)).length).toBeGreaterThan(0)
    expect(screen.queryByText('The result could not be loaded.')).toBeNull()
    expect(choices()).toHaveLength(0)
  })

  it('a self-check says there is nothing to decide and still offers Repeat', async () => {
    await read(labEnded('self_check', { id: 6 }))
    expect(screen.getByTestId('self-check-note')).toHaveTextContent('Nothing to decide')
    expect(choices()).toHaveLength(0)
    expect(screen.queryByRole('button', { name: 'Save decision' })).toBeNull()
    expect(screen.getByRole('link', { name: 'Repeat on other tickets' })).toHaveAttribute('href', '/r/widgets/lab/new?repeat=6')
  })

  it('a stopped experiment says No verdict and why, with its own averages and only Repeat (R18, R104)', async () => {
    m.getLabExperiment.mockResolvedValue(labStopped({ id: 63 }))
    page('/63')
    await screen.findByTestId('verdict-result')
    expect(screen.getByTestId('verdict-name')).toHaveTextContent('No verdict')
    expect(screen.getByTestId('verdict-reason')).toHaveTextContent('You stopped it after 6 of 20 tickets (5 counted, 1 left out), so there is no verdict.')
    expect(screen.getByTestId('stop-reason')).toHaveTextContent('Why you stopped it')
    expect(screen.getByTestId('stop-reason')).toHaveTextContent('It costs more per ticket than I want to pay for plans.')
    const table = within(screen.getByTestId('side-table'))
    expect(within(table.getByRole('row', { name: /File match, average/ })).getAllByRole('cell').map((c) => c.textContent)).toEqual(['59 %', '63 %'])
    expect(screen.queryByTestId('range-figure')).toBeNull()
    expect(screen.queryByTestId('verdict-counts')).toBeNull()
    expect(choices()).toHaveLength(0)
    expect(screen.queryByRole('button', { name: 'Save decision' })).toBeNull()
    expect(screen.getByRole('link', { name: 'Repeat on other tickets' })).toHaveAttribute('href', '/r/widgets/lab/new?repeat=63')
    const steps = Array.from(document.querySelectorAll('[data-step]'))
    expect(steps.map((li) => li.getAttribute('data-kind'))).toEqual(['done', 'done', 'done', 'done', 'current'])
    expect(screen.getByTestId('lab-summary-run')).toHaveTextContent('5 tickets counted, $7.17 spent')
    expect(screen.getByTestId('lab-summary-question')).toHaveTextContent('Asked by you')
    expect(steps[3]).toHaveTextContent('11 Dec 2026')
  })

  it('says who stopped it and that it never started', async () => {
    m.getLabExperiment.mockResolvedValue(labStopped({ id: 63, events: [{ at: '2026-12-11T10:00:00+00:00', kind: 'state', from_state: 'running', to_state: 'stopped', who: 'lab', note: '' }] }))
    page('/63')
    await screen.findByTestId('verdict-result')
    expect(screen.getByTestId('verdict-reason')).toHaveTextContent('The Lab stopped it after 6 of 20 tickets')
    expect(screen.getByTestId('stop-reason')).toHaveTextContent('Why it stopped')
  })

  it('a Trial stopped before it started has no table and no ticket rows', async () => {
    m.getLabExperiment.mockResolvedValue(labStopped({ id: 63, locked_at: null, ticket_rows: [], stopped_sides: null, budget: null }))
    page('/63')
    await screen.findByTestId('verdict-result')
    expect(screen.getByTestId('verdict-reason')).toHaveTextContent('You stopped it before it started, so there is no verdict.')
    expect(screen.queryByTestId('side-table')).toBeNull()
    expect(screen.queryByTestId('verdict-tickets')).toBeNull()
    expect(screen.getByRole('link', { name: 'Repeat on other tickets' })).toBeInTheDocument()
  })

  describe('the ticket rows', () => {
    it('list the counted tickets with the numbers and the outcome, and the left-out ones last (R102, R103)', async () => {
      await read(labDecided('leaning', 'adopted', '', { id: 13 }))
      const list = screen.getByTestId('verdict-tickets')
      expect(list).toHaveTextContent('Tickets and their plans')
      expect(list).toHaveTextContent('12 counted, 2 tickets left out. Open a ticket to compare both plans.')
      const rows = within(list).getAllByTestId('ticket-row')
      expect(rows).toHaveLength(14)
      expect(rows.slice(-2).map((r) => r.getAttribute('data-ticket'))).toEqual(['229', '250'])
      expect(rows.slice(-2).every((r) => r.textContent?.includes('Left out'))).toBe(true)
      expect(rows[0]).toHaveTextContent('#212 Show the delivery date in the order list')
      const words = within(list).getAllByTestId('ticket-outcome').map((o) => o.textContent)
      expect(new Set(words)).toEqual(new Set(['B better', 'Equal', 'B worse']))
    })

    it('ask for no plan until a row is opened, ask once, and keep the answer when it is closed and opened again (R38, R105)', async () => {
      const u = userEvent.setup()
      await read(labEnded('leaning', { id: 13 }))
      m.getLabTicketPlans.mockResolvedValue(labTicketPlans(212))
      expect(m.getLabTicketPlans).not.toHaveBeenCalled()
      const row = screen.getByRole('button', { name: /#212/ })
      expect(row).toHaveAttribute('aria-expanded', 'false')
      await u.click(row)
      expect(row).toHaveAttribute('aria-expanded', 'true')
      const a = await screen.findByTestId('ticket-plan-a')
      const b = screen.getByTestId('ticket-plan-b')
      expect(m.getLabTicketPlans).toHaveBeenCalledWith('widgets', 13, 212)
      expect(screen.getByText('Side A was planned first.')).toBeInTheDocument()
      expect(a).toHaveTextContent('Medium effort')
      expect(b).toHaveTextContent('High effort')
      expect(a).toHaveTextContent('File match 50 %')
      expect(within(a).getByText('server/dates.py').parentElement).toHaveTextContent('not merged')
      expect(within(a).getByText('server/orders.py').parentElement).toHaveTextContent('merged')
      expect(within(a).getByText('Merged files it missed')).toBeInTheDocument()
      expect(within(a).getByText('web/OrderList.tsx')).toBeInTheDocument()
      expect(within(b).queryByText('Merged files it missed')).toBeNull()
      await u.click(row)
      expect(row).toHaveAttribute('aria-expanded', 'false')
      expect(screen.queryByTestId('ticket-plan-a')).toBeNull()
      await u.click(row)
      expect(await screen.findByTestId('ticket-plan-a')).toBeInTheDocument()
      expect(m.getLabTicketPlans).toHaveBeenCalledTimes(1)
    })

    it('say when a side has no plan, show its error and a left-out reason', async () => {
      const u = userEvent.setup()
      await read(labEnded('leaning', { id: 13 }))
      const plans = labTicketPlans(229, { left_out: 'side B failed twice: timeout', b: null })
      plans.a = { ...plans.a!, plan_md: '', files: [], hit: [], error: 'the agent crashed' }
      m.getLabTicketPlans.mockResolvedValue(plans)
      await u.click(screen.getByRole('button', { name: /#229/ }))
      expect(await screen.findByText('Left out: side B failed twice: timeout')).toBeInTheDocument()
      expect(screen.getByTestId('ticket-plan-a')).toHaveTextContent('Planning failed: the agent crashed')
      expect(screen.getByTestId('ticket-plan-b')).toHaveTextContent('There is no plan for this side.')
    })

    it('show an error with Try again inside the row, and recover', async () => {
      const u = userEvent.setup()
      await read(labEnded('leaning', { id: 13 }))
      m.getLabTicketPlans.mockRejectedValue(new HttpError(500, 'error: the plans are unreadable'))
      await u.click(screen.getByRole('button', { name: /#215/ }))
      const box = await screen.findByTestId('lab-error', undefined, { timeout: 8000 })
      expect(box).toHaveTextContent('The plans could not be loaded.')
      expect(box).toHaveTextContent('error: the plans are unreadable')
      m.getLabTicketPlans.mockResolvedValue(labTicketPlans(215))
      await u.click(within(box).getByRole('button', { name: 'Try again' }))
      expect(await screen.findByTestId('ticket-plan-b')).toBeInTheDocument()
    }, 12_000)
  })
})

describe('LabPage: Export to PDF (#1446)', () => {
  const STATES: [string, () => ReturnType<typeof labDetail>][] = [
    ['a draft', () => labDetail({ id: 301, state: 'draft', replicates: null })],
    ['waiting', () => labDetail({ id: 302 })],
    ['running', () => labDetail({ id: 303, state: 'running', replicates: null, locked_at: '2026-12-10T10:00:00+00:00', budget: { limit_usd: 26, spent_usd: 1, held_usd: 0, left_usd: 25 }, progress: { tickets: 20, counted: 7, left_out: 1, to_come: 12 } })],
    ['paused', () => labDetail({ id: 304, state: 'paused', replicates: null, pause_code: 'ticket', pause_reason: 'ticket #12 is running', locked_at: '2026-12-10T10:00:00+00:00', budget: { limit_usd: 26, spent_usd: 1, held_usd: 0, left_usd: 25 } })],
    ['counted', () => labEnded('clear', { id: 305 })],
    ['decided', () => labDecided('leaning', 'adopted', 'Worth it.', { id: 306 })],
    ['stopped', () => labStopped({ id: 307 })],
  ]
  it.each(STATES)('has the button beside the number and the state when the experiment is %s', async (_name, make) => {
    const e = make()
    m.getLabExperiment.mockResolvedValue(e)
    page(`/${e.id}`)
    const button = await screen.findByRole('button', { name: 'Export to PDF' })
    const row = button.parentElement as HTMLElement
    expect(row).toHaveTextContent(`Experiment ${e.id}`)
    expect(row.firstElementChild).toHaveTextContent(`Experiment ${e.id}`)
    expect(button).toBeEnabled()
  })

  it('asks the server for this experiment, says it works and cannot be pressed again, then saves the file', async () => {
    const e = labEnded('clear', { id: 305 })
    m.getLabExperiment.mockResolvedValue(e)
    let finish: (v: { blob: Blob; name: string }) => void = () => {}
    m.labExperimentPdf.mockReturnValue(new Promise((resolve) => { finish = resolve }))
    page('/305')
    const u = userEvent.setup()
    await u.click(await screen.findByRole('button', { name: 'Export to PDF' }))
    const busy = await screen.findByRole('button', { name: 'Making the PDF' })
    expect(busy).toBeDisabled()
    expect(busy).toHaveAttribute('aria-busy', 'true')
    await u.click(busy)
    expect(m.labExperimentPdf).toHaveBeenCalledTimes(1)
    expect(m.labExperimentPdf).toHaveBeenCalledWith('widgets', 305)
    const blob = new Blob(['%PDF'], { type: 'application/pdf' })
    finish({ blob, name: 'experiment-305.pdf' })
    await waitFor(() => expect(saveBlob).toHaveBeenCalledWith(blob, 'experiment-305.pdf'))
    expect(await screen.findByRole('button', { name: 'Export to PDF' })).toBeEnabled()
    expect(screen.queryByTestId('lab-error')).toBeNull()
  })

  it('shows the server\'s words with Try again when the PDF cannot be made, and a second try saves it', async () => {
    const e = labEnded('clear', { id: 305 })
    m.getLabExperiment.mockResolvedValue(e)
    const words = 'error: Chromium is not installed. next: install the browser with `python -m playwright install chromium`'
    m.labExperimentPdf.mockRejectedValueOnce(new HttpError(503, words, { reason: 'chromium_missing' }))
    page('/305')
    const u = userEvent.setup()
    await u.click(await screen.findByRole('button', { name: 'Export to PDF' }))
    const box = await screen.findByTestId('lab-error')
    expect(box).toHaveTextContent('The PDF could not be made.')
    expect(box).toHaveTextContent(words)
    expect(saveBlob).not.toHaveBeenCalled()
    const blob = new Blob(['%PDF'])
    m.labExperimentPdf.mockResolvedValueOnce({ blob, name: 'experiment-305.pdf' })
    await u.click(within(box).getByRole('button', { name: 'Try again' }))
    await waitFor(() => expect(saveBlob).toHaveBeenCalledWith(blob, 'experiment-305.pdf'))
    await waitFor(() => expect(screen.queryByTestId('lab-error')).toBeNull())
  })

  it('has no button when there is no such experiment', async () => {
    m.getLabExperiment.mockRejectedValue(new HttpError(404, 'error: no experiment 77. next: mifal lab list'))
    page('/77')
    expect(await screen.findByText('There is no experiment 77')).toBeInTheDocument()
    expect(screen.queryByRole('button', { name: /Export to PDF/ })).toBeNull()
  })

  it('has no button on the list and the guide', async () => {
    page()
    expect(await screen.findByTestId('lab-chance')).toBeInTheDocument()
    expect(screen.queryByRole('button', { name: /Export to PDF/ })).toBeNull()
  })
})

describe('a bring-your-own test (#1465)', () => {
  const OWN = {
    commit: 'c0ffee0123456789c0ffee0123456789c0ffee01', cases: { repeat: 20 } as { repeat: number }, unit: 'seconds', better: 'lower' as const, time_limit_s: 60, checked: [] as string[],
    score: '#!/bin/sh\n# the time, in seconds\ncat "$OUT/seconds.txt"\n',
  }
  const A = 'for i in $(seq 1 2000); do\n  expr $i + 1 >/dev/null\ndone\n'
  const B = 'for i in $(seq 1 2000); do : $((i+1)); done\n'
  const own = (over: Parameters<typeof labDetail>[0]) => labDetail({
    replicates: null, step: 'own', main_measure: 'score', own: OWN, tickets: 20, looks: [20], min_difference: 0.5, budget_usd: 0, budget: { limit_usd: 0, spent_usd: 0, held_usd: 0, left_usd: 0 },
    question: 'Is shell arithmetic faster than expr?', change: { field: 'own_command', a: A, b: B }, sides: null, estimate: null,
    measure: { id: 'score', name: 'Score', unit: 'seconds', direction: 'lower' }, limit_note: 'only what the script counts', ...over,
  })

  it('shows both commands and the score script in full at the approval, with their lines kept', async () => {
    m.getLabExperiment.mockResolvedValue(own({ id: 91 }))
    page('/91')
    const review = await screen.findByTestId('lab-review')
    const plan = within(review).getByTestId('own-plan')
    expect(within(plan).getByTestId('own-command-a').querySelector('pre')?.textContent).toBe(A)
    expect(within(plan).getByTestId('own-command-b').querySelector('pre')?.textContent).toBe(B)
    expect(within(plan).getByTestId('own-score').querySelector('pre')?.textContent).toBe(OWN.score)
    expect(plan).toHaveTextContent('20 runs of each command')
    expect(plan).toHaveTextContent('seconds, lower is better')
    expect(plan).toHaveTextContent('60 seconds for each command')
    expect(plan).toHaveTextContent('c0ffee012345')
    expect(review).toHaveTextContent('Cases')
    expect(review.querySelector('[data-side="A"]')).toBeNull() // no card of a model: the commands are the change
    expect(within(review).queryByText('Estimate')).toBeNull()
  })

  it('says why a test waits for Docker and that it goes on by itself', async () => {
    m.getLabExperiment.mockResolvedValue(own({ id: 92, state: 'paused', locked_at: '2026-12-10T10:00:00+00:00', pause_code: 'docker', pause_reason: 'Docker is not ready (no daemon). start Docker', progress: null }))
    page('/92')
    const box = await screen.findByTestId('lab-pause')
    expect(box).toHaveAttribute('data-code', 'docker')
    expect(box).toHaveTextContent('Waiting for Docker')
    expect(box).toHaveTextContent('goes on by itself')
    expect(box).toHaveTextContent('You do not have to do anything.')
  })

  it('shows an ended test with cases, scores in its unit and the commands of a case, and no file match or cost', async () => {
    const result = labResult('clear', {
      mean_difference: -3.9, low: -4.1, high: -3.7, counts: { n: 20, b_better: 20, a_better: 0, equal: 0, text: 'better on 20, worse on 0, equal on 0 of 20' }, leans: null,
      sides: { a: { tickets: 20, mean_measure: 4.1, mean_seconds: 4.1, failed_tries: 0 }, b: { tickets: 20, mean_measure: 0.2, mean_seconds: 0.2, failed_tries: 0 } }, left_out: [],
    })
    m.getLabExperiment.mockResolvedValue(own({
      id: 93, state: 'counted', verdict: 'clear', result, locked_at: '2026-12-10T10:00:00+00:00', plan_hash: 'a'.repeat(64),
      ticket_rows: [{ ticket: 1, title: '1', a: 4.1, b: 0.2, outcome: 'better', left_out: null }, { ticket: 2, title: '2', a: null, b: null, outcome: null, left_out: 'command A failed twice: x' }],
    }))
    m.getLabTicketPlans.mockResolvedValue({
      ticket: 1, case: '1', first: 'b', left_out: null, merged_files: [],
      a: { exit_code: 0, score: 4.1, error: '', stdout: 'hello\n', stderr: '', seconds: 4.1, files: ['stdout.txt'] }, b: { exit_code: 1, score: null, error: 'the command exited with code 1', stdout: '', stderr: 'oops', seconds: 0.2, files: [] },
    })
    page('/93')
    const table = await screen.findByTestId('side-table')
    expect(table).toHaveTextContent('Score, average (seconds)')
    expect(table).toHaveTextContent('4.1 seconds')
    expect(table).toHaveTextContent('Time of one command')
    expect(table).not.toHaveTextContent('File match')
    expect(table).not.toHaveTextContent('Cost of one plan')
    const reason = screen.getByTestId('verdict-reason')
    expect(reason).toHaveTextContent('Command B')
    expect(reason.textContent).not.toContain(B)
    expect(screen.getByTestId('verdict-counts')).toHaveTextContent('of 20 cases.')
    expect(screen.getAllByRole('radio').map((r) => (r.closest('label') as HTMLElement).textContent)).toEqual([
      expect.stringContaining('Use Command B'), expect.stringContaining('Keep Command A'), expect.stringContaining('Test it again before deciding'),
    ])
    expect(screen.queryByRole('link', { name: /Repeat on other tickets/ })).toBeNull()
    expect(screen.getByTestId('decision-block')).not.toHaveTextContent('Planner')
    const rows = await screen.findByTestId('verdict-tickets')
    expect(rows).toHaveTextContent('Cases and their commands')
    expect(within(rows).getAllByTestId('ticket-row')).toHaveLength(2)
    expect(within(rows).getByTestId('ticket-left-out')).toBeInTheDocument()
    await userEvent.click(within(rows).getAllByRole('button')[0])
    const a = await screen.findByTestId('ticket-plan-a')
    expect(a).toHaveTextContent('Score 4.1 · exit 0')
    expect(a).toHaveTextContent('hello')
    expect(screen.getByTestId('ticket-plan-b')).toHaveTextContent('the command exited with code 1')
    expect(screen.getByTestId('ticket-plan-b')).toHaveTextContent('oops')
    expect(m.getLabTicketPlans).toHaveBeenCalledWith('widgets', 93, 1)
  })
})
