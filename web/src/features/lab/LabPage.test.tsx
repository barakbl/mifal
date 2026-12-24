import { screen, waitFor, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { beforeEach, describe, expect, it, vi } from 'vitest'
import { renderApp, stubMatchMedia } from '@/features/repos/testUtils'
import { featuresOn } from '@/test/features'
import { api, HttpError, qk } from '@/lib/api/client'
import { EMPTY, labDetail, MANY } from './fixtures'
import LabPage from './LabPage'

vi.mock('@/components/site-header', () => ({ SiteHeader: () => null }))
vi.mock('@/lib/api/client', async (orig) => {
  const mod = await orig<typeof import('@/lib/api/client')>()
  return { ...mod, api: { listRepos: vi.fn(), getFeatures: vi.fn(), getLabExperiments: vi.fn(), getLabExperiment: vi.fn(), submitLabExperiment: vi.fn(), approveLabExperiment: vi.fn(), stopLabExperiment: vi.fn() } }
})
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
