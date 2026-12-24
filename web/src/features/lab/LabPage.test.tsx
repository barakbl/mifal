import { screen, waitFor, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { beforeEach, describe, expect, it, vi } from 'vitest'
import { renderApp, stubMatchMedia } from '@/features/repos/testUtils'
import { featuresOn } from '@/test/features'
import { api, HttpError, qk } from '@/lib/api/client'
import { EMPTY, labDetail, labEnded, labResult, MANY } from './fixtures'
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
    expect(text('verdict-tickets')).toContain('#229 planning failed twice')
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
    await read(labEnded('not_proven', { id: 13, result }))
    expect(screen.getByTestId('verdict-name')).toHaveTextContent('Not proven')
    expect(screen.queryByTestId('range-figure')).toBeNull()
    expect(screen.queryByTestId('side-table')).toBeNull()
    expect(screen.getByTestId('verdict-limit')).toBeInTheDocument()
    expect(text('verdict-tickets')).toContain('0 counted, none left out.')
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
