import { screen, waitFor, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { beforeEach, describe, expect, it, vi } from 'vitest'
import { renderApp, stubMatchMedia } from '@/features/repos/testUtils'
import { api, HttpError } from '@/lib/api/client'
import type { LabExperimentDetail, LabListItem } from '@/lib/api/types'
import { labDetail, labItem } from './fixtures'
import { RunStep } from './RunStep'

vi.mock('@/lib/api/client', async (orig) => {
  const mod = await orig<typeof import('@/lib/api/client')>()
  return { ...mod, api: { createLabExperiment: vi.fn(), newVersionLabExperiment: vi.fn() } }
})
const m = api as unknown as Record<string, ReturnType<typeof vi.fn>>

const running = (over: Partial<LabExperimentDetail> = {}) => labDetail({
  id: 14, state: 'running', replicates: null, locked_at: '2026-12-23T09:30:00+00:00', budget_usd: 36,
  budget: { limit_usd: 36, spent_usd: 10.72, held_usd: 0, left_usd: 25.28 }, progress: { tickets: 20, counted: 7, left_out: 1, to_come: 12 }, ...over,
})

function show(e: LabExperimentDetail, { items, onStop = vi.fn(), error = '' }: { items?: LabListItem[]; onStop?: (r: string) => void; error?: string } = {}) {
  stubMatchMedia(false)
  const view = renderApp(<RunStep repo="widgets" e={e} items={items} onStop={onStop} stopping={false} stopError={error} />, { path: '/r/widgets/lab/14', route: '/r/:repo/lab/:id' })
  return { ...view, onStop }
}

beforeEach(() => { vi.resetAllMocks() })

describe('RunStep: progress and money (R36)', () => {
  it('says how many tickets are done, draws one square each and the legend with the left-out note', () => {
    show(running())
    expect(screen.getByTestId('lab-run-count')).toHaveTextContent('7 of 20 tickets done')
    const squares = screen.getByRole('img', { name: '7 done, 1 left out, 12 still to come' })
    expect(Array.from(squares.querySelectorAll('[data-square]')).map((s) => s.getAttribute('data-square'))).toEqual([...Array(7).fill('done'), 'out', ...Array(12).fill('later')])
    expect(screen.getByText('A ticket is left out when one side gave no plan. It counts for neither side.')).toBeInTheDocument()
    expect(screen.getByText('12 still to come')).toBeInTheDocument()
  })

  it('shows the money spent in bold, "at most", and a bar as wide as the share spent', () => {
    show(running())
    const spend = screen.getByTestId('lab-spend')
    expect(within(spend).getByText('$10.72').tagName).toBe('STRONG')
    expect(spend).toHaveTextContent('at most $36.00')
    const bar = within(spend).getByRole('progressbar')
    expect((bar.firstElementChild as HTMLElement).style.width).toMatch(/^29\.7/)
  })

  it('caps the bar at the whole track', () => {
    show(running({ budget: { limit_usd: 36, spent_usd: 40, held_usd: 0, left_usd: 0 } }))
    expect((within(screen.getByTestId('lab-spend')).getByRole('progressbar').firstElementChild as HTMLElement).style.width).toBe('100%')
  })

  it('has no left-out note and no progress block when nothing is left out or the progress is not known', () => {
    const { unmount } = show(running({ progress: { tickets: 20, counted: 0, left_out: 0, to_come: 20 } }))
    expect(screen.queryByText(/is left out when/)).toBeNull()
    unmount()
    show(running({ progress: null }))
    expect(screen.queryByTestId('lab-run-count')).toBeNull()
    expect(screen.getByTestId('lab-spend')).toBeInTheDocument()
  })

  it('shows no result and no plan of a ticket (R43)', () => {
    show(running())
    expect(screen.getByTestId('lab-run').textContent).not.toMatch(/plan_md|file match|mean difference|verdict/i)
  })
})

describe('RunStep: the stop box (R14, R50, R91, R93, R94, R95)', () => {
  it('replaces the Stop button with the box that says what stays spent and that there is no verdict', async () => {
    show(running())
    await userEvent.click(screen.getByRole('button', { name: 'Stop experiment' }))
    const box = screen.getByTestId('lab-stop-box')
    expect(screen.queryByRole('button', { name: 'Stop experiment' })).toBeNull()
    expect(within(box).getByRole('heading', { name: 'Stop experiment 14?' })).toHaveFocus()
    expect(box).toHaveTextContent('The $10.72 already spent stays spent. There will be no verdict, and it cannot go on later.')
    expect(within(box).getByLabelText('Why do you stop it?')).toBeInTheDocument()
    expect(within(box).getByRole('button', { name: 'Stop the experiment' })).toBeInTheDocument()
    expect(within(box).getByRole('button', { name: 'Keep it running' })).toBeInTheDocument()
  })

  it('refuses an empty or blank reason: sends nothing, shows the error and focuses the field', async () => {
    const { onStop } = show(running())
    await userEvent.click(screen.getByRole('button', { name: 'Stop experiment' }))
    await userEvent.click(screen.getByRole('button', { name: 'Stop the experiment' }))
    const field = screen.getByLabelText('Why do you stop it?')
    expect(screen.getByTestId('lab-stop-reason-error')).toHaveTextContent('Write why you stop it.')
    expect(field).toHaveFocus()
    expect(field).toHaveAttribute('aria-invalid', 'true')
    await userEvent.type(field, '   ')
    await userEvent.click(screen.getByRole('button', { name: 'Stop the experiment' }))
    expect(onStop).not.toHaveBeenCalled()
    expect(screen.getByTestId('lab-stop-reason-error')).toBeInTheDocument()
  })

  it('sends the trimmed reason, and typing clears the error', async () => {
    const { onStop } = show(running())
    await userEvent.click(screen.getByRole('button', { name: 'Stop experiment' }))
    await userEvent.click(screen.getByRole('button', { name: 'Stop the experiment' }))
    await userEvent.type(screen.getByLabelText('Why do you stop it?'), '  the sides were wrong  ')
    expect(screen.queryByTestId('lab-stop-reason-error')).toBeNull()
    await userEvent.click(screen.getByRole('button', { name: 'Stop the experiment' }))
    expect(onStop).toHaveBeenCalledExactlyOnceWith('the sides were wrong')
  })

  it('"Keep it running" and Escape close the box and give the focus back to the Stop button', async () => {
    const { onStop } = show(running())
    await userEvent.click(screen.getByRole('button', { name: 'Stop experiment' }))
    await userEvent.click(screen.getByRole('button', { name: 'Keep it running' }))
    expect(screen.queryByTestId('lab-stop-box')).toBeNull()
    await waitFor(() => expect(screen.getByRole('button', { name: 'Stop experiment' })).toHaveFocus())
    await userEvent.click(screen.getByRole('button', { name: 'Stop experiment' }))
    await userEvent.keyboard('{Escape}')
    expect(screen.queryByTestId('lab-stop-box')).toBeNull()
    await waitFor(() => expect(screen.getByRole('button', { name: 'Stop experiment' })).toHaveFocus())
    expect(onStop).not.toHaveBeenCalled()
  })

  it('says "Keep it paused" for a paused experiment and shows the server\'s refusal in the box', async () => {
    show(running({ state: 'paused', pause_code: 'ticket', pause_reason: 'ticket #12 is running' }), { error: 'error: experiment 14 is stopped. next: mifal lab show 14' })
    await userEvent.click(screen.getByRole('button', { name: 'Stop experiment' }))
    expect(screen.getByRole('button', { name: 'Keep it paused' })).toBeInTheDocument()
    expect(screen.getByTestId('lab-stop-error')).toHaveTextContent('error: experiment 14 is stopped')
  })
})

describe('RunStep: the pause box (R12, R13, R88)', () => {
  it('a waiting experiment says why and that the owner has nothing to do', () => {
    show(running({ state: 'paused', pause_code: 'usage_limit', pause_reason: 'the Claude usage limit is in effect until 17:00' }))
    const box = screen.getByTestId('lab-pause')
    expect(box).toHaveTextContent('Waiting for the usage limit')
    expect(box).toHaveTextContent('The Claude usage limit is in effect until 17:00. The experiment goes on by itself after that.')
    expect(box).toHaveTextContent('You do not have to do anything.')
    expect(within(box).queryByRole('button')).toBeNull()
  })

  it('a missing runner says so and never says the owner has nothing to do', () => {
    show(running({ state: 'paused', pause_code: 'no_runner', pause_reason: 'no runner exists for a trial on the planner step' }))
    const box = screen.getByTestId('lab-pause')
    expect(box).toHaveTextContent('Paused, mifal cannot run this kind of experiment yet')
    expect(box).toHaveTextContent('This version of mifal has no way to run it. Update mifal, or stop the experiment.')
    expect(box).not.toHaveTextContent('do not have to do anything')
    expect(within(box).queryByRole('button')).toBeNull()
  })

  it('a running experiment has no box', () => {
    show(running())
    expect(screen.queryByTestId('lab-pause')).toBeNull()
  })
})

describe('RunStep: a new version with a larger budget (R65)', () => {
  const budgetPause = (over: Partial<LabExperimentDetail> = {}) => running({
    state: 'paused', pause_code: 'budget', pause_reason: 'x', budget: { limit_usd: 36, spent_usd: 30.1, held_usd: 3, left_usd: 2.9 }, ...over,
  })

  it('makes a draft with new-version and opens the form for it, and stops nothing', async () => {
    m.newVersionLabExperiment.mockResolvedValue(labDetail({ id: 15, state: 'draft', previous_id: 14, replicates: null }))
    const { router, onStop } = show(budgetPause())
    const box = screen.getByTestId('lab-pause')
    expect(box).not.toHaveTextContent('do not have to do anything')
    await userEvent.click(within(box).getByRole('button', { name: 'New version with a larger budget' }))
    await waitFor(() => expect(router.state.location.pathname + router.state.location.search).toBe('/r/widgets/lab/new?edit=15'))
    expect(m.newVersionLabExperiment).toHaveBeenCalledExactlyOnceWith('widgets', 14)
    expect(m.createLabExperiment).not.toHaveBeenCalled()
    expect(onStop).not.toHaveBeenCalled()
  })

  it('a replication gets a new replication of the same original with the same budget', async () => {
    m.createLabExperiment.mockResolvedValue(labDetail({ id: 16, state: 'draft', replicates: 3 }))
    const { router } = show(budgetPause({ replicates: 3 }))
    await userEvent.click(screen.getByRole('button', { name: 'New replication with a larger budget' }))
    await waitFor(() => expect(router.state.location.search).toBe('?edit=16'))
    expect(m.createLabExperiment).toHaveBeenCalledExactlyOnceWith('widgets', { replicates: 3, budget_usd: 36 })
    expect(m.newVersionLabExperiment).not.toHaveBeenCalled()
  })

  it('shows the refusal and stays where it is', async () => {
    m.newVersionLabExperiment.mockRejectedValue(new HttpError(409, 'error: experiment 14 already has a newer version. next: mifal lab list'))
    const { router } = show(budgetPause())
    await userEvent.click(screen.getByRole('button', { name: 'New version with a larger budget' }))
    expect(await screen.findByTestId('lab-new-version-error')).toHaveTextContent('already has a newer version')
    expect(router.state.location.pathname).toBe('/r/widgets/lab/14')
  })

  it('links to the draft that is already there instead of making another', () => {
    show(budgetPause(), { items: [labItem({ id: 15, state: 'draft', previous_id: 14 })] })
    expect(screen.queryByRole('button', { name: /larger budget/ })).toBeNull()
    expect(screen.getByRole('link', { name: 'Open the new draft' })).toHaveAttribute('href', '/r/widgets/lab/new?edit=15')
  })

  it('has no button at the largest budget: it can only be stopped', () => {
    show(budgetPause({ budget_usd: 100 }))
    expect(screen.queryByRole('button', { name: /larger budget/ })).toBeNull()
    expect(screen.getByTestId('lab-pause')).toHaveTextContent('so it can only be stopped')
  })
})
