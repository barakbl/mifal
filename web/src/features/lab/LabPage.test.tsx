import { screen, waitFor, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { beforeEach, describe, expect, it, vi } from 'vitest'
import { renderApp, stubMatchMedia } from '@/features/repos/testUtils'
import { featuresOn } from '@/test/features'
import { api, HttpError, qk } from '@/lib/api/client'
import { EMPTY, MANY } from './fixtures'
import LabPage from './LabPage'

vi.mock('@/components/site-header', () => ({ SiteHeader: () => null }))
vi.mock('@/lib/api/client', async (orig) => {
  const mod = await orig<typeof import('@/lib/api/client')>()
  return { ...mod, api: { listRepos: vi.fn(), getFeatures: vi.fn(), getLabExperiments: vi.fn() } }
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
    expect(pane).toHaveTextContent('7 of 20 tickets done')
    expect(pane).toHaveTextContent('mifal lab show 66')
    expect(document.getElementById('experiment-66')).toHaveAttribute('aria-current', 'page')
    expect(m.getLabExperiments).toHaveBeenCalledTimes(1)
  })

  it('says there is no such experiment for an unknown number', async () => {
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
})
