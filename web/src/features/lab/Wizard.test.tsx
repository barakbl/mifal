import { act, screen, waitFor, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { beforeEach, describe, expect, it, vi } from 'vitest'
import { renderApp, stubMatchMedia } from '@/features/repos/testUtils'
import { featuresOn } from '@/test/features'
import { api, HttpError } from '@/lib/api/client'
import { OPUS, SONNET } from '@/lib/models'
import { labBlocks, labDetail, labEnded, labStopped, MANY } from './fixtures'
import LabPage from './LabPage'
import { blank, dropKept, keptKey, writeKept } from './wizardRules'

vi.mock('@/components/site-header', () => ({ SiteHeader: () => null }))
vi.mock('@/lib/api/client', async (orig) => {
  const mod = await orig<typeof import('@/lib/api/client')>()
  return { ...mod, api: { listRepos: vi.fn(), getFeatures: vi.fn(), getLabExperiments: vi.fn(), getLabBlocks: vi.fn(), getLabExperiment: vi.fn(), createLabExperiment: vi.fn(), editLabExperiment: vi.fn() } }
})
const m = api as unknown as Record<string, ReturnType<typeof vi.fn>>

const user = () => userEvent.setup()
function page(path = '/new') {
  stubMatchMedia(false)
  return renderApp(<LabPage />, { path: `/r/widgets/lab${path}`, route: '/r/:repo/lab/:id?' })
}
const stepOf = () => screen.getByTestId('wizard-step-count').textContent
const current = () => document.querySelector('[data-kind="current"]') as HTMLElement
/** Click Next and wait until it has had its effect (the next step, or the error box), so a click never lands on a step change under way. */
async function clickNext(u: ReturnType<typeof user>) {
  const before = stepOf()
  await u.click(screen.getByRole('button', { name: 'Next' }))
  await waitFor(() => expect(stepOf() !== before || screen.queryByRole('alert') !== null).toBe(true))
}

beforeEach(() => {
  vi.resetAllMocks()
  window.scrollTo = vi.fn()
  window.sessionStorage.clear()
  dropKept(keptKey('widgets', null))
  dropKept(keptKey('widgets', 68))
  m.listRepos.mockResolvedValue({ repos: [], last_repo: null })
  m.getFeatures.mockResolvedValue(featuresOn('mifal-1384-lab'))
  m.getLabExperiments.mockResolvedValue(MANY)
  m.getLabBlocks.mockResolvedValue(labBlocks())
})

/** Fill the four steps; the question and the two numbers are the only things the blank form lacks. */
async function fill(u: ReturnType<typeof user>, tickets = '20', budget = '15') {
  await u.type(await screen.findByLabelText('Your question'), 'Does low effort plan well?')
  await clickNext(u)
  await clickNext(u)
  await u.type(await screen.findByLabelText('What do you expect?'), 'Low effort is as good.')
  await clickNext(u)
  await u.type(await screen.findByLabelText('Number of tickets'), tickets)
  await u.type(screen.getByLabelText('Most it may spend'), budget)
}

describe('the wizard', () => {
  it('opens at step 1 with the question first and no Back', async () => {
    page()
    expect(await screen.findByRole('heading', { name: 'New experiment' })).toBeInTheDocument()
    expect(stepOf()).toBe('Step 1 of 4')
    expect(within(current()).getByRole('heading', { name: 'Question' })).toBeInTheDocument()
    expect(screen.queryByRole('button', { name: 'Back' })).toBeNull()
    expect(screen.getByRole('radio', { name: /Two settings of the Planner/ })).toBeChecked()
  })

  it('Next names the problem next to the field and in a box, and puts the focus on the first bad field (R27, R112)', async () => {
    const u = user()
    page()
    const field = await screen.findByLabelText('Your question')
    await clickNext(u)
    expect(screen.getByRole('alert')).toHaveTextContent('One answer needs a change.')
    expect(field).toHaveAttribute('aria-invalid', 'true')
    expect(field).toHaveAccessibleDescription(/Write the question in one sentence\./)
    await waitFor(() => expect(field).toHaveFocus())
    expect(stepOf()).toBe('Step 1 of 4')
  })

  it('Next opens the following step; Back and Change return with the answers kept (R112, R113)', async () => {
    const u = user()
    const { router } = page()
    await u.type(await screen.findByLabelText('Your question'), 'Does low effort plan well?')
    await clickNext(u)
    await waitFor(() => expect(stepOf()).toBe('Step 2 of 4'))
    expect(screen.getByTestId('wizard-summary-kind')).toHaveTextContent('Does low effort plan well?')
    expect(router.state.location.search).toContain('step=2')
    await u.selectOptions(screen.getByLabelText('B, the change'), 'low')
    await clickNext(u)
    await waitFor(() => expect(stepOf()).toBe('Step 3 of 4'))
    await u.click(screen.getByRole('button', { name: 'Back' }))
    await waitFor(() => expect(stepOf()).toBe('Step 2 of 4'))
    expect(screen.getByLabelText('B, the change')).toHaveValue('low')
    await u.click(screen.getByRole('button', { name: 'Change: Question' }))
    await waitFor(() => expect(stepOf()).toBe('Step 1 of 4'))
    expect(screen.getByLabelText('Your question')).toHaveValue('Does low effort plan well?')
  })

  it('browser Back moves one step (R114)', async () => {
    const u = user()
    const { router } = page()
    await u.type(await screen.findByLabelText('Your question'), 'Does low effort plan well?')
    await clickNext(u)
    await clickNext(u)
    await waitFor(() => expect(stepOf()).toBe('Step 3 of 4'))
    await act(async () => { await router.navigate(-1) })
    await waitFor(() => expect(stepOf()).toBe('Step 2 of 4'))
    expect(router.state.location.pathname).toBe('/r/widgets/lab/new')
    await act(async () => { await router.navigate(-1) })
    await waitFor(() => expect(stepOf()).toBe('Step 1 of 4'))
  })

  it('a quick second click on Next, while the first step change is held, opens one step and writes one history entry', async () => {
    const u = user()
    const { router } = page()
    await u.type(await screen.findByLabelText('Your question'), 'Does low effort plan well?')
    const real = router.navigate.bind(router)
    let release = () => {}
    const gate = new Promise<void>((resolve) => { release = resolve })
    const held = vi.fn(async (...args: Parameters<typeof real>) => { await gate; return real(...args) })
    router.navigate = held as unknown as typeof router.navigate
    const next = screen.getByRole('button', { name: 'Next' })
    await u.click(next)
    await u.click(next) // the first step change is still held
    expect(held).toHaveBeenCalledTimes(1)
    await act(async () => { release() })
    await waitFor(() => expect(stepOf()).toBe('Step 2 of 4'))
    router.navigate = real
    await act(async () => { await router.navigate(-1) })
    await waitFor(() => expect(stepOf()).toBe('Step 1 of 4'))
  })

  it('refuses two equal sides on step 2 and says what to do (R109, R110)', async () => {
    const u = user()
    page()
    await u.type(await screen.findByLabelText('Your question'), 'Does low effort plan well?')
    await clickNext(u)
    await u.selectOptions(await screen.findByLabelText('B, the change'), 'medium')
    await clickNext(u)
    const b = screen.getByLabelText('B, the change')
    expect(b).toHaveAttribute('aria-invalid', 'true')
    expect(b).toHaveAccessibleDescription(/A and B are the same/)
    await waitFor(() => expect(b).toHaveFocus())
  })

  it('offers the choices the catalog of blocks gives: the effort and the model, with their labels (#1460)', async () => {
    const u = user()
    page()
    await u.type(await screen.findByLabelText('Your question'), 'Does low effort plan well?')
    await clickNext(u)
    expect(m.getLabBlocks).toHaveBeenCalledWith('widgets')
    expect(screen.getAllByRole('radio').filter((r) => r.getAttribute('name') === 'field').map((r) => r.closest('label')?.textContent)).toEqual(['The effort', 'The model', 'The brain notes', 'The instructions', 'The turn limit'])
    const labels = (name: string) => within(screen.getByLabelText(name)).getAllByRole('option').map((o) => o.textContent)
    expect(labels('A, as it is now')).toEqual(['Low effort', 'Medium effort', 'High effort', 'Extra high effort', 'Max effort'])
    expect(labels('Model on both sides')).toEqual(['Sonnet 5.6', 'Sonnet 5.5', 'Opus 5.6', 'Opus 5.5', 'Haiku 5.5'])
    await u.click(screen.getByRole('radio', { name: 'The model' }))
    expect(labels('A, as it is now')).toEqual(['Sonnet 5.6', 'Sonnet 5.5', 'Opus 5.6', 'Opus 5.5', 'Haiku 5.5'])
    expect(labels('Effort on both sides')).toEqual(['Low effort', 'Medium effort', 'High effort', 'Extra high effort', 'Max effort'])
  })

  it('shows what it reads from the catalog, not a list of its own (#1460)', async () => {
    const u = user()
    m.getLabBlocks.mockResolvedValue(labBlocks({
      changes: labBlocks().changes.map((c) => (c.id === 'planner_effort' ? { ...c, name: 'How hard', values: [{ value: 'low', label: 'Quick' }, { value: 'max', label: 'Thorough' }] } : c)),
    }))
    page()
    await u.type(await screen.findByLabelText('Your question'), 'Does low effort plan well?')
    await clickNext(u)
    expect(await screen.findByRole('radio', { name: 'How hard' })).toBeInTheDocument()
    expect(within(screen.getByLabelText('A, as it is now')).getAllByRole('option').map((o) => o.textContent).slice(0, 2)).toEqual(['Quick', 'Thorough'])
  })

  it('says the choices are loading and keeps Next off until they are here (#1460)', async () => {
    const u = user()
    let release: (v: ReturnType<typeof labBlocks>) => void = () => {}
    m.getLabBlocks.mockReturnValue(new Promise((resolve) => { release = resolve }))
    page()
    await u.type(await screen.findByLabelText('Your question'), 'Does low effort plan well?')
    await clickNext(u)
    expect(await screen.findByTestId('wizard-choices-loading')).toHaveTextContent('Loading the choices')
    expect(screen.getByRole('button', { name: 'Next' })).toBeDisabled()
    expect(stepOf()).toBe('Step 2 of 4')
    await act(async () => { release(labBlocks()) })
    expect(await screen.findByLabelText('A, as it is now')).toBeInTheDocument()
    expect(screen.getByRole('button', { name: 'Next' })).toBeEnabled()
  })

  it('says the choices could not be read, and Try again reads them again (#1460)', async () => {
    const u = user()
    m.getLabBlocks.mockRejectedValue(new HttpError(500, 'error: blocks are not here')) // the query reads it three times before it gives up
    page()
    await u.type(await screen.findByLabelText('Your question'), 'Does low effort plan well?')
    await clickNext(u)
    const box = await screen.findByRole('alert', {}, { timeout: 9000 })
    expect(box).toHaveTextContent('The choices could not be loaded.')
    expect(box).toHaveTextContent('error: blocks are not here')
    expect(screen.getByRole('button', { name: 'Next' })).toBeDisabled()
    m.getLabBlocks.mockResolvedValue(labBlocks())
    await u.click(within(box).getByRole('button', { name: 'Try again' }))
    expect(await screen.findByLabelText('A, as it is now')).toBeInTheDocument()
    expect(m.getLabBlocks).toHaveBeenCalledTimes(4)
  }, 20_000)

  it('saves a draft through the API, spends nothing and opens it (R28)', async () => {
    const u = user()
    const { router } = page()
    m.createLabExperiment.mockResolvedValue(labDetail({ id: 70, state: 'draft', replicates: null }))
    m.getLabExperiment.mockResolvedValue(labDetail({ id: 70, state: 'draft', replicates: null }))
    await fill(u)
    await u.click(screen.getByRole('button', { name: 'Save draft' }))
    await waitFor(() => expect(router.state.location.pathname).toBe('/r/widgets/lab/70'))
    expect(m.createLabExperiment).toHaveBeenCalledTimes(1)
    expect(m.createLabExperiment.mock.calls[0][1]).toMatchObject({
      mode: 'trial', question: 'Does low effort plan well?', tickets: 20, budget_usd: 15, background: 'Nothing known yet.',
      change: { field: 'planner_effort', a: { model: OPUS, effort: 'medium' }, b: { model: OPUS, effort: 'high' } },
    })
  })

  it('a second submit while a save runs sends nothing more', async () => {
    const u = user()
    page()
    let finish: (v: unknown) => void = () => {}
    m.createLabExperiment.mockReturnValue(new Promise((resolve) => { finish = resolve }))
    await fill(u)
    const form = document.getElementById('wizard') as HTMLFormElement
    await u.click(screen.getByRole('button', { name: 'Save draft' }))
    await screen.findByText('Saving draft')
    expect(screen.getByRole('button', { name: /Saving draft/ })).toBeDisabled()
    expect(screen.getByRole('button', { name: 'Back' })).toBeDisabled()
    act(() => { form.requestSubmit() })
    expect(m.createLabExperiment).toHaveBeenCalledTimes(1)
    await act(async () => { finish(labDetail({ id: 71, state: 'draft', replicates: null })) })
  })

  it('a failed save keeps everything typed and says what to do; Try again saves (R29)', async () => {
    const u = user()
    const { router } = page()
    m.createLabExperiment.mockRejectedValueOnce(new HttpError(500, 'error: the database is busy'))
    m.createLabExperiment.mockResolvedValueOnce(labDetail({ id: 72, state: 'draft', replicates: null }))
    m.getLabExperiment.mockResolvedValue(labDetail({ id: 72, state: 'draft', replicates: null }))
    await fill(u)
    await u.click(screen.getByRole('button', { name: 'Save draft' }))
    const box = await screen.findByTestId('lab-error')
    expect(box).toHaveTextContent('The draft was not saved.')
    expect(box).toHaveTextContent('Everything you wrote is still here. Try to save again.')
    expect(box).toHaveTextContent('error: the database is busy')
    expect(screen.getByLabelText('Number of tickets')).toHaveValue('20')
    expect(screen.getByLabelText('Most it may spend')).toHaveValue('15')
    expect(screen.getByTestId('wizard-summary-kind')).toHaveTextContent('Does low effort plan well?')
    await u.click(screen.getByRole('button', { name: 'Try again' }))
    await waitFor(() => expect(router.state.location.pathname).toBe('/r/widgets/lab/72'))
    expect(m.createLabExperiment).toHaveBeenCalledTimes(2)
  })

  it('a corrected value shows no error while saving, and a later bad value after a failed save has its box (R110)', async () => {
    const u = user()
    page()
    let finish: (v: unknown) => void = () => {}
    m.createLabExperiment.mockReturnValueOnce(new Promise((_, reject) => { finish = reject }))
    await fill(u, '20', '15')
    const tickets = screen.getByLabelText('Number of tickets')
    await u.clear(tickets)
    await u.type(tickets, '9')
    await u.click(screen.getByRole('button', { name: 'Save draft' }))
    expect(await screen.findByRole('alert')).toHaveTextContent('One answer needs a change.')
    await u.clear(tickets)
    await u.type(tickets, '20')
    await u.click(screen.getByRole('button', { name: 'Save draft' }))
    await screen.findByText('Saving draft')
    expect(tickets).not.toHaveAttribute('aria-invalid', 'true')
    expect(document.getElementById('form-problem')).toBeNull()
    await act(async () => { finish(new HttpError(500, 'error: the database is busy')) })
    await screen.findByTestId('lab-error')
    await u.clear(tickets)
    await u.type(tickets, '9')
    await u.click(screen.getByRole('button', { name: 'Try again' }))
    expect(await screen.findByRole('alert')).toHaveTextContent('One answer needs a change.')
    expect(screen.queryByTestId('lab-error')).toBeNull()
  })

  it('goes back to the first bad step when the last step is saved with a problem on an earlier one', async () => {
    const u = user()
    page()
    await u.type(await screen.findByLabelText('Your question'), 'Does low effort plan well?')
    await clickNext(u)
    await clickNext(u)
    await u.type(await screen.findByLabelText('What do you expect?'), 'x')
    await clickNext(u)
    await u.type(await screen.findByLabelText('Number of tickets'), '20')
    await u.type(screen.getByLabelText('Most it may spend'), '5')
    // the owner empties an earlier answer through Change, then jumps to the end by keeping a later step
    await u.click(screen.getByRole('button', { name: 'Change: What you expect' }))
    await u.clear(await screen.findByLabelText('What do you expect?'))
    await u.click(screen.getByRole('button', { name: 'Next' }))
    expect(await screen.findByLabelText('What do you expect?')).toHaveAttribute('aria-invalid', 'true')
    expect(m.createLabExperiment).not.toHaveBeenCalled()
  })

  describe('the text kept while the owner is away (R54)', () => {
    it('comes back with a notice, on the step the owner left, and Back still goes step by step', async () => {
      const u = user()
      const { router } = page()
      await u.type(await screen.findByLabelText('Your question'), 'Does low effort plan well?')
      await clickNext(u)
      await waitFor(() => expect(stepOf()).toBe('Step 2 of 4'))
      await act(async () => { await router.navigate('/r/widgets/lab') })
      await screen.findByTestId('verdict-guide')
      await act(async () => { await router.navigate('/r/widgets/lab/new') })
      expect(await screen.findByText('What you typed before is still here.')).toBeInTheDocument()
      await waitFor(() => expect(stepOf()).toBe('Step 2 of 4'))
      expect(screen.getByTestId('wizard-summary-kind')).toHaveTextContent('Does low effort plan well?')
      await act(async () => { await router.navigate(-1) })
      await waitFor(() => expect(stepOf()).toBe('Step 1 of 4'))
      expect(screen.getByLabelText('Your question')).toHaveValue('Does low effort plan well?')
    })

    it('coming back by browser Back to an address with a step still shows the notice and Start over', async () => {
      const u = user()
      const { router } = page()
      await u.type(await screen.findByLabelText('Your question'), 'Does low effort plan well?')
      await clickNext(u)
      await waitFor(() => expect(stepOf()).toBe('Step 2 of 4'))
      await act(async () => { await router.navigate('/r/widgets/lab') })
      await screen.findByTestId('verdict-guide')
      await act(async () => { await router.navigate(-1) })
      expect(await screen.findByText('What you typed before is still here.')).toBeInTheDocument()
      expect(screen.getByRole('button', { name: 'Start over' })).toBeInTheDocument()
    })

    it('a damaged value is ignored: a blank form, no notice', async () => {
      window.sessionStorage.setItem(keptKey('widgets', null), '{nope')
      page()
      expect(await screen.findByLabelText('Your question')).toHaveValue('')
      expect(screen.queryByText('What you typed before is still here.')).toBeNull()
    })

    it('Start over clears the form with an Undo that has the focus; Undo brings the text back (R64)', async () => {
      const u = user()
      const { router } = page()
      await u.type(await screen.findByLabelText('Your question'), 'Does low effort plan well?')
      await clickNext(u)
      await act(async () => { await router.navigate('/r/widgets/lab') })
      await screen.findByTestId('verdict-guide')
      await act(async () => { await router.navigate('/r/widgets/lab/new') })
      await u.click(await screen.findByRole('button', { name: 'Start over' }))
      expect(await screen.findByText('Form cleared.')).toBeInTheDocument()
      await waitFor(() => expect(screen.getByRole('button', { name: 'Undo' })).toHaveFocus())
      expect(screen.getByLabelText('Your question')).toHaveValue('')
      expect(stepOf()).toBe('Step 1 of 4')
      await u.click(screen.getByRole('button', { name: 'Undo' }))
      await waitFor(() => expect(screen.getByTestId('wizard-summary-kind')).toHaveTextContent('Does low effort plan well?'))
      expect(stepOf()).toBe('Step 2 of 4')
      expect(screen.queryByText('Form cleared.')).toBeNull()
    })

    it('a click on Next while Undo is still writing the history entries is ignored, and one Back goes one step back', async () => {
      const u = user()
      const { router } = page()
      await u.type(await screen.findByLabelText('Your question'), 'Does low effort plan well?')
      await clickNext(u)
      await act(async () => { await router.navigate('/r/widgets/lab') })
      await screen.findByTestId('verdict-guide')
      await act(async () => { await router.navigate('/r/widgets/lab/new') })
      await u.click(await screen.findByRole('button', { name: 'Start over' }))
      await screen.findByText('Form cleared.')
      const real = router.navigate.bind(router)
      let release = () => {}
      const gate = new Promise<void>((resolve) => { release = resolve })
      const held = vi.fn(async (...args: Parameters<typeof real>) => { await gate; return real(...args) })
      router.navigate = held as unknown as typeof router.navigate
      await u.click(screen.getByRole('button', { name: 'Undo' }))
      await waitFor(() => expect(stepOf()).toBe('Step 2 of 4')) // shown at once, entries still held
      await u.click(screen.getByRole('button', { name: 'Next' }))
      expect(held).toHaveBeenCalledTimes(1) // only the rebuild's own first navigation
      await act(async () => { release() })
      await waitFor(() => expect(router.state.location.search).toContain('step=2'))
      router.navigate = real
      expect(stepOf()).toBe('Step 2 of 4')
      await act(async () => { await router.navigate(-1) })
      await waitFor(() => expect(stepOf()).toBe('Step 1 of 4'))
    })

    it('the first edit after Start over removes the notice, so Undo cannot replace new text, and the focus stays in the field (R64)', async () => {
      const u = user()
      const { router } = page()
      await u.type(await screen.findByLabelText('Your question'), 'Old question?')
      await act(async () => { await router.navigate('/r/widgets/lab') })
      await screen.findByTestId('verdict-guide')
      await act(async () => { await router.navigate('/r/widgets/lab/new') })
      await u.click(await screen.findByRole('button', { name: 'Start over' }))
      await screen.findByText('Form cleared.')
      const field = screen.getByLabelText('Your question')
      await u.click(field)
      await u.type(field, 'N')
      expect(screen.queryByText('Form cleared.')).toBeNull()
      expect(screen.queryByRole('button', { name: 'Undo' })).toBeNull()
      expect(screen.getByLabelText('Your question')).toBe(field) // the same element: nothing was rebuilt
      expect(field).toHaveFocus()
      await u.type(field, 'ew?')
      expect(field).toHaveValue('New?')
    })
  })

  describe('the draft of an experiment (R58)', () => {
    const open = (over: Parameters<typeof labDetail>[0] extends infer T ? Partial<T> : never = {}) => {
      m.getLabExperiment.mockResolvedValue(labDetail({ id: 68, state: 'draft', replicates: null, ...over }))
      return page('/new?edit=68')
    }

    it('opens prefilled, and a save changes the draft with the fields the form shows', async () => {
      const u = user()
      const { router } = open({
        question: 'Is low effort enough?', change: { field: 'planner_effort', a: 'high', b: 'low' }, tickets: 20, looks: [10, 20], main_measure: 'file_match',
        sides: { a: { model: OPUS, effort: 'high' }, b: { model: OPUS, effort: 'low' } },
      })
      m.editLabExperiment.mockResolvedValue(labDetail({ id: 68, state: 'draft', replicates: null }))
      expect(await screen.findByRole('heading', { name: 'Edit the draft of experiment 68' })).toBeInTheDocument()
      await waitFor(() => expect(stepOf()).toBe('Step 4 of 4'))
      expect(screen.getByTestId('wizard-summary-kind')).toHaveTextContent('Is low effort enough?')
      expect(screen.getByLabelText('Number of tickets')).toHaveValue('20')
      await u.click(screen.getByRole('button', { name: 'Save draft' }))
      await waitFor(() => expect(router.state.location.pathname).toBe('/r/widgets/lab/68'))
      expect(m.editLabExperiment).toHaveBeenCalledWith('widgets', 68, expect.not.objectContaining({ looks: expect.anything() }))
      expect(m.createLabExperiment).not.toHaveBeenCalled()
    })

    it('says the experiment is no longer a draft when the server refuses with a 409', async () => {
      const u = user()
      open({ sides: { a: { model: OPUS, effort: 'high' }, b: { model: OPUS, effort: 'low' } }, change: { field: 'planner_effort', a: 'high', b: 'low' } })
      m.editLabExperiment.mockRejectedValue(new HttpError(409, 'error: experiment 68 is waiting: its plan is fixed. next: mifal lab edit 68 --new-version makes a new draft'))
      await screen.findByLabelText('Number of tickets')
      await u.click(screen.getByRole('button', { name: /Save draft|Try again/ }))
      const box = await screen.findByTestId('lab-error')
      expect(box).toHaveTextContent('This experiment is not a draft any more')
      expect(box).not.toHaveTextContent('Try to save again')
    })

    describe('a copy of the draft kept in the tab (#1572)', () => {
      const kept = () => ({ ...blank(), question: 'The old copy asks this?', tickets: '12', budget_usd: '9', at: 3, max: 3 })
      const newer = { updated: '2026-12-23T10:00:00+00:00', question: 'The newer draft asks this?', tickets: 20, budget_usd: 15 }

      it('a draft that is newer than the copy wins, and a short line says so; the copy is dropped', async () => {
        writeKept(keptKey('widgets', 68), kept(), '2026-12-20T10:00:00+00:00')
        open(newer)
        const line = await screen.findByText('This draft was changed elsewhere, so the text you typed before was not used.')
        expect(line.closest('[role="status"]')).toHaveAttribute('id', 'kept-outdated')
        await waitFor(() => expect(screen.getByTestId('wizard-summary-kind')).toHaveTextContent('The newer draft asks this?'))
        expect(screen.getByLabelText('Number of tickets')).toHaveValue('20')
        expect(screen.queryByText('What you typed before is still here.')).toBeNull()
        await waitFor(() => expect(window.sessionStorage.getItem(keptKey('widgets', 68))).toBeNull())
      })

      it('a copy with no stamp cannot be shown to be current, so the draft wins', async () => {
        writeKept(keptKey('widgets', 68), kept())
        open(newer)
        expect(await screen.findByText('This draft was changed elsewhere, so the text you typed before was not used.')).toBeInTheDocument()
        await waitFor(() => expect(screen.getByTestId('wizard-summary-kind')).toHaveTextContent('The newer draft asks this?'))
      })

      it('a copy typed on this very draft is restored, as before', async () => {
        writeKept(keptKey('widgets', 68), kept(), newer.updated)
        open(newer)
        expect(await screen.findByText('What you typed before is still here.')).toBeInTheDocument()
        await waitFor(() => expect(screen.getByTestId('wizard-summary-kind')).toHaveTextContent('The old copy asks this?'))
        expect(screen.queryByText(/was changed elsewhere/)).toBeNull()
      })

      it('what is typed on the draft is kept with the draft\'s time', async () => {
        const u = user()
        open(newer)
        const tickets = await screen.findByLabelText('Number of tickets')
        await u.clear(tickets)
        await u.type(tickets, '30')
        await waitFor(() => expect(window.sessionStorage.getItem(keptKey('widgets', 68))).toContain(`"draft_updated":"${newer.updated}"`))
      })
    })

    it('a self-check cannot become a Trial: the other card is disabled', async () => {
      open({ self_check: 'same_against_same', sides: { a: { model: SONNET, effort: 'high' }, b: { model: SONNET, effort: 'high' } } })
      await screen.findByRole('heading', { name: 'Edit the draft of experiment 68' })
      await waitFor(() => expect(stepOf()).toBe('Step 3 of 3'))
      expect(screen.getByTestId('wizard-summary-sides')).toHaveTextContent('on both sides')
      await user().click(screen.getByRole('button', { name: 'Change: Question' }))
      await waitFor(() => expect(stepOf()).toBe('Step 1 of 3'))
      expect(screen.getByRole('radio', { name: /The Lab itself/ })).toBeChecked()
      expect(screen.getByRole('radio', { name: /Two settings of the Planner/ })).toBeDisabled()
    })

    it('a replication asks only for the budget, with the reason', async () => {
      const u = user()
      open({ replicates: 12, sides: null })
      m.editLabExperiment.mockResolvedValue(labDetail({ id: 68, state: 'draft', replicates: 12 }))
      expect(await screen.findByText(/This repeats experiment 12/)).toBeInTheDocument()
      expect(screen.queryByLabelText('Number of tickets')).toBeNull()
      expect(screen.queryByRole('button', { name: 'Back' })).toBeNull()
      const budget = screen.getByLabelText('Most it may spend')
      await u.clear(budget)
      await u.type(budget, '40')
      await u.click(screen.getByRole('button', { name: 'Save draft' }))
      await waitFor(() => expect(m.editLabExperiment).toHaveBeenCalledWith('widgets', 68, { budget_usd: 40 }))
    })

    it('a replication builds no history entries on arrival', async () => {
      const { router } = open({ replicates: 12, sides: null })
      await screen.findByText(/This repeats experiment 12/)
      expect(router.state.location.search).not.toContain('step=') // no entries were pushed for steps 1 to 4
      expect(router.state.historyAction).toBe('POP')
    })

    it('an Explore keeps the command-line text', async () => {
      open({ mode: 'explore' })
      expect(await screen.findByText(/cannot show this draft/)).toBeInTheDocument()
      expect(screen.getByText('mifal lab edit 68 --file experiment.yaml')).toBeInTheDocument()
    })

    it('an experiment that is not a draft says so and links to it', async () => {
      open({ state: 'waiting' })
      expect(await screen.findByText(/is not a draft any more/)).toBeInTheDocument()
      expect(screen.getByRole('link', { name: 'Open experiment 68' })).toHaveAttribute('href', '/r/widgets/lab/68')
    })

    it('says there is no such experiment for a 404', async () => {
      m.getLabExperiment.mockRejectedValue(new HttpError(404, 'error: no experiment 68'))
      page('/new?edit=68')
      expect(await screen.findByRole('heading', { name: 'There is no experiment 68' })).toBeInTheDocument()
    })
  })

  it('the blank form is the Planner with the effort changing', () => {
    expect(blank()).toMatchObject({ kind: 'planner', field: 'effort', a: 'medium', b: 'high', model: OPUS })
  })
})

describe('Repeat on other tickets (#1422, R62)', () => {
  const repeat = (source: ReturnType<typeof labEnded>) => {
    m.getLabExperiment.mockResolvedValue(source)
    return page(`/new?repeat=${source.id}`)
  }
  beforeEach(() => {
    for (const id of [63, 65, 70, 58, 99]) dropKept(keptKey('widgets', null, id))
  })

  it('opens the form for a counted Trial filled in from it, with a note, the earlier steps as summaries, and makes nothing (R62)', async () => {
    repeat(labEnded('clear', { id: 65, state: 'counted' }))
    expect(await screen.findByTestId('repeat-note')).toBeInTheDocument()
    expect(screen.getByRole('heading', { name: 'Repeat experiment 65' })).toBeInTheDocument()
    expect(m.getLabExperiment).toHaveBeenCalledWith('widgets', 65)
    expect(screen.getByTestId('repeat-note')).toHaveTextContent('The plan is filled in from experiment 65. The Lab picks tickets that were not used there.')
    expect(screen.getByTestId('repeat-note')).toHaveAttribute('id', 'repeat-note')
    expect(screen.getByTestId('wizard-summary-sides')).toHaveTextContent('A medium effort, B high effort')
    expect(screen.queryByRole('button', { name: /Change:/ })).toBeNull() // the plan is the original's
    expect(screen.queryByLabelText('Number of tickets')).toBeNull()
    expect(screen.getByLabelText('Most it may spend')).toHaveValue('14')
    expect(screen.queryByTestId('wizard-step-count')).toBeNull()
    expect(m.createLabExperiment).not.toHaveBeenCalled()
    expect(m.editLabExperiment).not.toHaveBeenCalled()
  })

  it('a Trial that changes model and effort together opens the budget alone, without summaries of a plan the form cannot show (R62)', async () => {
    const u = user()
    const { router } = repeat(labEnded('clear', { id: 66, state: 'counted', change: { field: 'planner_model_effort', a: {}, b: {} } }))
    m.createLabExperiment.mockResolvedValue(labDetail({ id: 81, state: 'draft', replicates: 66 }))
    const budget = await screen.findByLabelText('Most it may spend')
    expect(screen.getByRole('heading', { name: 'Repeat experiment 66' })).toBeInTheDocument()
    expect(screen.getByTestId('repeat-note')).toHaveTextContent('The plan is filled in from experiment 66.')
    expect(screen.queryByTestId('wizard-summary-sides')).toBeNull()
    expect(screen.queryByTestId('wizard-summary-kind')).toBeNull()
    expect(screen.queryByText(/cannot show the plan/)).toBeNull()
    expect(screen.queryByLabelText('Number of tickets')).toBeNull()
    await u.clear(budget)
    await u.type(budget, '9')
    await u.click(screen.getByRole('button', { name: 'Save draft' }))
    await waitFor(() => expect(router.state.location.pathname).toBe('/r/widgets/lab/81'))
    expect(m.createLabExperiment).toHaveBeenCalledWith('widgets', { replicates: 66, budget_usd: 9 })
  })

  it('saves a replication of the experiment, with the budget only, and only on "Save draft"', async () => {
    const u = user()
    const { router } = repeat(labEnded('clear', { id: 65, state: 'decided' }))
    m.createLabExperiment.mockResolvedValue(labDetail({ id: 80, state: 'draft', replicates: 65 }))
    const budget = await screen.findByLabelText('Most it may spend')
    await u.clear(budget)
    await u.type(budget, '12.5')
    expect(m.createLabExperiment).not.toHaveBeenCalled()
    await u.click(screen.getByRole('button', { name: 'Save draft' }))
    await waitFor(() => expect(router.state.location.pathname).toBe('/r/widgets/lab/80'))
    expect(m.createLabExperiment).toHaveBeenCalledTimes(1)
    expect(m.createLabExperiment).toHaveBeenCalledWith('widgets', { replicates: 65, budget_usd: 12.5 })
  })

  it('a replication, even a stopped one, repeats its original', async () => {
    const u = user()
    repeat(labEnded('clear', { id: 70, state: 'stopped', replicates: 65, verdict: null, result: null }))
    m.createLabExperiment.mockResolvedValue(labDetail({ id: 81, state: 'draft', replicates: 65 }))
    expect(await screen.findByTestId('wizard-summary-sides')).toHaveTextContent('A medium effort, B high effort')
    expect(screen.getByTestId('wizard-summary-sides')).toHaveTextContent('A medium effort, B high effort')
    await u.click(screen.getByRole('button', { name: 'Save draft' }))
    await waitFor(() => expect(m.createLabExperiment).toHaveBeenCalledWith('widgets', { replicates: 65, budget_usd: 14 }))
  })

  it('a stopped Trial fills the whole wizard on its last step and saves a new draft that names the old one', async () => {
    const u = user()
    repeat(labStopped({ id: 63, replicates: null, h1: 'Max effort names more.', min_difference: 0.05 }))
    m.createLabExperiment.mockResolvedValue(labDetail({ id: 82, state: 'draft', replicates: null }))
    await screen.findByRole('heading', { name: 'Repeat experiment 63' })
    await waitFor(() => expect(stepOf()).toBe('Step 4 of 4'))
    expect(screen.getByTestId('repeat-note')).toHaveTextContent('The plan is filled in from experiment 63. The Lab picks the least-used tickets first.')
    expect(screen.getByTestId('wizard-summary-kind')).toHaveTextContent('Is max effort worth its price for the Planner?')
    expect(screen.getByLabelText('Number of tickets')).toHaveValue('20')
    await u.click(screen.getByRole('button', { name: 'Save draft' }))
    await waitFor(() => expect(m.createLabExperiment).toHaveBeenCalledTimes(1))
    expect(m.createLabExperiment.mock.calls[0][1]).toMatchObject({
      mode: 'trial', question: 'Is max effort worth its price for the Planner?', tickets: 20, budget_usd: 32,
      background: 'Repeats experiment 63, which was stopped: It costs more per ticket than I want to pay for plans. I will compare medium and high effort first.',
    })
    expect(m.createLabExperiment.mock.calls[0][1]).not.toHaveProperty('replicates')
  })

  it('a self-check fills the self-check wizard and the kind cannot be switched', async () => {
    const u = user()
    repeat(labEnded('self_check', { id: 58 }))
    m.createLabExperiment.mockResolvedValue(labDetail({ id: 83, state: 'draft', replicates: null }))
    await screen.findByRole('heading', { name: 'Repeat experiment 58' })
    await waitFor(() => expect(stepOf()).toBe('Step 3 of 3'))
    await u.click(screen.getByRole('button', { name: 'Change: Question' }))
    expect(await screen.findByRole('radio', { name: /Two settings of the Planner/ })).toBeDisabled()
    await clickNext(u)
    await waitFor(() => expect(stepOf()).toBe('Step 2 of 3'))
    await clickNext(u)
    await waitFor(() => expect(stepOf()).toBe('Step 3 of 3'))
    await u.click(await screen.findByRole('button', { name: 'Save draft' }))
    await waitFor(() => expect(m.createLabExperiment).toHaveBeenCalledTimes(1))
    expect(m.createLabExperiment.mock.calls[0][1]).toMatchObject({ template: 'same-against-same', model: OPUS, effort: 'medium' })
  })

  it('an unknown experiment says so', async () => {
    m.getLabExperiment.mockRejectedValue(new HttpError(404, 'error: experiment 99 not found'))
    page('/new?repeat=99')
    expect(await screen.findByRole('heading', { name: 'There is no experiment 99' })).toBeInTheDocument()
    expect(screen.queryByRole('button', { name: 'Save draft' })).toBeNull()
  })

  it('an experiment that has not ended has nothing to repeat, and links to it', async () => {
    m.getLabExperiment.mockResolvedValue(labDetail({ id: 66, state: 'running', replicates: null }))
    page('/new?repeat=66')
    expect(await screen.findByText(/Experiment 66 has not ended yet/)).toBeInTheDocument()
    expect(screen.getByRole('link', { name: 'Open experiment 66' })).toHaveAttribute('href', '/r/widgets/lab/66')
    expect(screen.queryByRole('button', { name: 'Save draft' })).toBeNull()
  })

  it('an Explore and a plan the form cannot show name the command-line way', async () => {
    m.getLabExperiment.mockResolvedValue(labEnded('clear', { id: 61, mode: 'explore' }))
    page('/new?repeat=61')
    expect(await screen.findByText('mifal lab edit 61 --new-version')).toBeInTheDocument()
    expect(screen.queryByRole('button', { name: 'Save draft' })).toBeNull()
  })

  it('a refused save of a repeat does not say that the experiment is not a draft any more', async () => {
    const u = user()
    repeat(labEnded('clear', { id: 65, state: 'counted' }))
    m.createLabExperiment.mockRejectedValue(new HttpError(409, 'error: experiment 65 is not a counted Trial (trial, running). next: replicate a Trial that has a result'))
    await u.click(await screen.findByRole('button', { name: 'Save draft' }))
    const box = await screen.findByTestId('lab-error')
    expect(box).toHaveTextContent('error: experiment 65 is not a counted Trial')
    expect(box).not.toHaveTextContent('not a draft any more')
  })

  it('keeps its typed text under its own key: the blank form does not see it, and a repeat does not see the blank form', async () => {
    const u = user()
    const first = repeat(labEnded('clear', { id: 65, state: 'counted' }))
    const budget = await screen.findByLabelText('Most it may spend')
    await u.clear(budget)
    await u.type(budget, '9')
    await waitFor(() => expect(window.sessionStorage.getItem(keptKey('widgets', null, 65))).toContain('"budget_usd":"9"'))
    expect(window.sessionStorage.getItem(keptKey('widgets', null))).toBeNull()
    first.unmount()
    page('/new')
    await screen.findByRole('heading', { name: 'New experiment' })
    expect(screen.queryByText('What you typed before is still here.')).toBeNull()
    expect(screen.getByLabelText('Your question')).toHaveValue('')
  })
})

describe('the Planner blocks of #1461, from the wizard to the request', () => {
  /** Question, the kind of change, its sides (`sides`), what is expected and counted (`expect`), then the size, and save. Returns the body sent. */
  async function save(kind: string, sides: (u: ReturnType<typeof user>) => Promise<void>, expectStep: (u: ReturnType<typeof user>) => Promise<void> = async () => {}) {
    const u = user()
    m.createLabExperiment.mockResolvedValue(labDetail({ id: 70, state: 'draft', replicates: null }))
    m.getLabExperiment.mockResolvedValue(labDetail({ id: 70, state: 'draft', replicates: null }))
    page()
    await u.type(await screen.findByLabelText('Your question'), 'Does it help?')
    await clickNext(u)
    await u.click(await screen.findByRole('radio', { name: kind }))
    await sides(u)
    await clickNext(u)
    await u.type(await screen.findByLabelText('What do you expect?'), 'It helps.')
    await expectStep(u)
    await clickNext(u)
    await u.type(await screen.findByLabelText('Number of tickets'), '20')
    await u.type(screen.getByLabelText('Most it may spend'), '15')
    await u.click(screen.getByRole('button', { name: 'Save draft' }))
    await waitFor(() => expect(m.createLabExperiment).toHaveBeenCalledTimes(1))
    return m.createLabExperiment.mock.calls[0][1] as Record<string, unknown>
  }

  it('brain notes: A with, B without', async () => {
    const body = await save('The brain notes', async () => { expect(screen.getByTestId('brain-sides')).toHaveTextContent('without the section') })
    expect(body).toMatchObject({ change: { field: 'planner_brain_notes', a: true, b: false }, main_measure: 'file_match', min_difference: 0.05 })
  })

  it('turn limit: two numbers, and a bad one is refused on the step', async () => {
    const u = user()
    page()
    await u.type(await screen.findByLabelText('Your question'), 'Does it help?')
    await clickNext(u)
    await u.click(await screen.findByRole('radio', { name: 'The turn limit' }))
    await u.clear(screen.getByLabelText('B, most turns'))
    await u.type(screen.getByLabelText('B, most turns'), '900')
    await clickNext(u)
    expect(screen.getByLabelText('B, most turns')).toHaveAccessibleDescription(/from 1 to 500/)
    expect(stepOf()).toBe('Step 2 of 4')
  })

  it('turn limit: the numbers go in the request', async () => {
    const body = await save('The turn limit', async (u) => {
      await u.clear(screen.getByLabelText('A, most turns'))
      await u.type(screen.getByLabelText('A, most turns'), '10')
    })
    expect(body).toMatchObject({ change: { field: 'planner_turns', a: 10, b: 40 } })
  })

  it('instructions: today against a commit, and a file read in the browser', async () => {
    const commit = await save('The instructions', async (u) => {
      await u.type(await screen.findByLabelText('Commit of B'), 'abc1234')
    })
    expect(commit.change).toEqual({ field: 'planner_instructions', a: 'today', b: 'commit:abc1234' })
    m.createLabExperiment.mockReset()
    window.sessionStorage.clear()
    dropKept(keptKey('widgets', null))
  })

  it('instructions: a chosen file goes as its text and name', async () => {
    const body = await save('The instructions', async (u) => {
      await u.selectOptions(screen.getByLabelText('B, the change'), 'file')
      const file = new File(['You plan well.'], 'v2.md', { type: 'text/markdown' })
      await u.upload(screen.getByLabelText('File of B'), file)
      await screen.findByText('Chosen: v2.md')
    })
    expect(body.change).toEqual({ field: 'planner_instructions', a: 'today', b: { text: 'You plan well.', name: 'v2.md' } })
  })

  it('cost per right file: the measure, its unit and the side measure that is not repeated', async () => {
    const body = await save('The turn limit', async () => {}, async (u) => {
      await u.selectOptions(screen.getByLabelText('What is counted'), 'ratio')
      expect(screen.getByLabelText('Divide')).toHaveValue('cost_usd')
      expect(within(screen.getByLabelText('By')).getAllByRole('option').map((o) => o.textContent)).toEqual(['File match', 'Recall', 'Precision', 'Right files'])
      await u.selectOptions(screen.getByLabelText('By'), 'hits')
      expect(screen.getByTestId('file-match-note')).toHaveTextContent('File match of both sides is shown next to the verdict')
      expect(screen.getByLabelText('What if the change does nothing?')).toHaveValue('Both sides come out the same on this measure. Any difference is chance.')
    })
    expect(body).toMatchObject({ main_measure: 'cost_usd/hits', min_difference: 0.1, side_measures: ['cost_usd'] })
  })

  it('cost: asked in dollars, never repeated as a side measure', async () => {
    const body = await save('The brain notes', async () => {}, async (u) => {
      await u.selectOptions(screen.getByLabelText('What is counted'), 'cost_usd')
      expect(screen.getByLabelText('Smallest difference worth having')).toHaveValue('0.1')
      expect(screen.getByText('dollars')).toBeInTheDocument()
    })
    expect(body).toMatchObject({ main_measure: 'cost_usd', min_difference: 0.1, side_measures: ['file_match'] })
  })

  it('opens a draft of each new change with its sides and its measure', async () => {
    m.getLabExperiment.mockResolvedValue(labDetail({
      id: 90, state: 'draft', replicates: null, change: { field: 'planner_turns', a: 12, b: 30 }, main_measure: 'minutes', min_difference: 2, missing: [], tickets: 20, budget_usd: 15,
    }))
    const u = user()
    page('/new?edit=90')
    await screen.findByRole('heading', { name: 'Edit the draft of experiment 90' })
    expect(await screen.findByTestId('wizard-summary-sides')).toHaveTextContent('A at most 12 turns, B at most 30 turns')
    await u.click(screen.getByRole('button', { name: 'Change: Two sides' }))
    expect(await screen.findByLabelText('A, most turns')).toHaveValue('12')
  })
})
