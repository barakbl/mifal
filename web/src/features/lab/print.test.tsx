import { fireEvent, screen, waitFor, within } from '@testing-library/react'
import { beforeEach, describe, expect, it, vi } from 'vitest'
import { renderApp, stubMatchMedia } from '@/features/repos/testUtils'
import { featuresOn } from '@/test/features'
import { api, HttpError } from '@/lib/api/client'
import type { LabExperimentDetail } from '@/lib/api/types'
import { EMPTY, labDecided, labDetail, labEnded, labStopped } from './fixtures'
import LabPage from './LabPage'
import { isPrintView } from './print'

vi.mock('@/components/site-header', () => ({ SiteHeader: () => null }))
vi.mock('@/lib/api/client', async (orig) => {
  const mod = await orig<typeof import('@/lib/api/client')>()
  return { ...mod, api: { listRepos: vi.fn(), getFeatures: vi.fn(), getLabExperiments: vi.fn(), getLabExperiment: vi.fn(), getLabTicketPlans: vi.fn(), labExperimentPdf: vi.fn() } }
})
const m = api as unknown as Record<string, ReturnType<typeof vi.fn>>

const RUNNING = { locked_at: '2026-12-10T10:00:00+00:00', budget: { limit_usd: 26, spent_usd: 10.72, held_usd: 0, left_usd: 15.28 }, progress: { tickets: 20, counted: 7, left_out: 1, to_come: 12 } }

/** One experiment of every state the page shows. */
const CASES: [string, LabExperimentDetail][] = [
  ['a draft that is complete', labDetail({ id: 101, state: 'draft', replicates: null })],
  ['a draft that still lacks a field', labDetail({ id: 102, state: 'draft', replicates: null, missing: ['h1', 'tickets'], h1: '' })],
  ['an experiment that waits for approval', labDetail({ id: 103 })],
  ['a running one', labDetail({ id: 104, state: 'running', replicates: null, ...RUNNING })],
  ['one paused for its budget', labDetail({ id: 105, state: 'paused', replicates: null, pause_code: 'budget', pause_reason: 'The budget is not enough', ...RUNNING })],
  ['one paused for a ticket', labDetail({ id: 106, state: 'paused', replicates: null, pause_code: 'ticket', pause_reason: 'ticket #12 is running', ...RUNNING })],
  ['a counted Trial', labEnded('clear', { id: 107 })],
  ['a decided Trial', labDecided('leaning', 'adopted', 'Worth the cost.', { id: 108 })],
  ['a stopped one', labStopped({ id: 109 })],
  ['a self-check', labEnded('self_check', { id: 110 })],
]

/** The sentences that only explain an action. They leave the PDF with the action (the person's answer, #1446), and each one is named here, so
 *  nothing else can slip out. */
const SCREEN_ONLY = [
  'Not now leaves it waiting for you. Nothing is spent.',
  'Open a ticket to compare both plans.',
  'Repeat opens a new form with this plan filled in. Nothing is saved or spent yet.',
  'It saves a draft and spends nothing. This experiment stays paused.',
]

const norm = (s: string | null) => (s ?? '').replace(/\s+/g, ' ').trim()

/** The text of each stage, without what acts: forms, links and the buttons of an action. A stage's own fold button and a ticket row's keep their text. */
function stages(): Record<string, string> {
  const out: Record<string, string> = {}
  document.querySelectorAll<HTMLElement>('li[data-step]').forEach((li) => {
    const clone = li.cloneNode(true) as HTMLElement
    clone.querySelectorAll('form, a, [hidden]').forEach((n) => n.remove())
    clone.querySelectorAll('button').forEach((b) => { if (!b.closest('h3') && !b.closest('[data-testid="ticket-row"]')) b.remove() })
    out[li.dataset.step ?? ''] = norm(clone.textContent)
  })
  return out
}

/** Text with the left-out sentences taken away and no space at all, so the place where a sentence was does not count. */
const withoutScreenOnly = (text: string) => SCREEN_ONLY.reduce((t, s) => t.replace(s, ''), text).replace(/\s+/g, '')
const compact = (text: string) => text.replace(/\s+/g, '')

function open(e: LabExperimentDetail, print: boolean) {
  stubMatchMedia(false)
  m.getLabExperiment.mockResolvedValue(e)
  return renderApp(<LabPage />, { path: `/r/widgets/lab/${e.id}${print ? '?print=1' : ''}`, route: '/r/:repo/lab/:id?' })
}

beforeEach(() => {
  vi.resetAllMocks()
  window.scrollTo = vi.fn()
  m.listRepos.mockResolvedValue({ repos: [], last_repo: null })
  m.getFeatures.mockResolvedValue(featuresOn('mifal-1384-lab'))
  m.getLabExperiments.mockResolvedValue(EMPTY)
})

describe('isPrintView', () => {
  it('is true only for the page of one experiment with print=1', () => {
    expect(isPrintView('/r/widgets/lab/14', '?print=1')).toBe(true)
    expect(isPrintView('/r/widgets/lab/14/', '?print=1')).toBe(true)
    expect(isPrintView('/r/widgets/lab/14', '')).toBe(false)
    expect(isPrintView('/r/widgets/lab/14', '?print=0')).toBe(false)
    expect(isPrintView('/r/widgets/lab', '?print=1')).toBe(false)
    expect(isPrintView('/r/widgets/lab/new', '?print=1')).toBe(false)
    expect(isPrintView('/r/widgets/board', '?print=1')).toBe(false)
  })
})

describe('the print view of an experiment', () => {
  it.each(CASES)('has the text of the five stages of the page when they are open, for %s', async (_name, e) => {
    // the page, every stage opened
    const screenView = open(e, false)
    await screen.findByTestId('lab-timeline')
    document.querySelectorAll('li[data-step] h3 button[aria-expanded="false"]').forEach((b) => fireEvent.click(b))
    await waitFor(() => expect(document.querySelectorAll('li[data-step] h3 button[aria-expanded="false"]')).toHaveLength(0))
    const onScreen = stages()
    const headTexts = norm(screen.getByTestId('lab-pane').querySelector('h2')?.textContent ?? '')
    screenView.unmount()

    const printView = open(e, true)
    await waitFor(() => expect(document.querySelector('[data-print-root]')).toHaveAttribute('data-print-state', 'ready'))
    const inPrint = stages()
    expect(Object.keys(inPrint)).toEqual(['question', 'plan', 'approval', 'run', 'verdict'])
    for (const id of Object.keys(onScreen)) expect(compact(inPrint[id]), `the stage ${id}`).toBe(withoutScreenOnly(onScreen[id]))
    expect(norm(screen.getByTestId('lab-pane').querySelector('h2')?.textContent ?? '')).toBe(headTexts)
    // the number and the state stay
    expect(screen.getByTestId('lab-pane')).toHaveTextContent(`Experiment ${e.id}`)
    expect(screen.getByTestId('lab-pane')).toHaveTextContent(norm(e.question))
    printView.unmount()
  })

  it.each(CASES)('has no button, form, field, link or navigation, for %s', async (_name, e) => {
    open(e, true)
    await waitFor(() => expect(document.querySelector('[data-print-root]')).toHaveAttribute('data-print-state', 'ready'))
    expect(document.querySelectorAll('button, form, input, textarea, select, a, nav, [role="navigation"], [role="tablist"]')).toHaveLength(0)
    expect(document.querySelectorAll('[aria-expanded], [aria-controls]')).toHaveLength(0) // no fold arrow either
    for (const s of ['Export to PDF', 'All experiments', 'Back to the list', 'Approve and sign', 'Not now', 'Stop experiment', 'Save decision', 'Repeat on other tickets', 'Move to approval', 'Edit draft']) {
      expect(screen.queryByText(s)).toBeNull()
    }
    expect(screen.queryByTestId('lab-list-pane')).toBeNull()
    for (const s of SCREEN_ONLY) expect(document.body).not.toHaveTextContent(s)
  })

  it('opens no list, no events and asks only for the toggles and the experiment', async () => {
    open(CASES[6][1], true)
    await waitFor(() => expect(document.querySelector('[data-print-root]')).toHaveAttribute('data-print-state', 'ready'))
    expect(m.getLabExperiments).not.toHaveBeenCalled()
    expect(m.getLabTicketPlans).not.toHaveBeenCalled()
    expect(m.getLabExperiment).toHaveBeenCalledTimes(1)
  })

  it('goes from loading to ready only when the experiment is read and drawn', async () => {
    let answer: (e: LabExperimentDetail) => void = () => {}
    stubMatchMedia(false)
    m.getLabExperiment.mockReturnValue(new Promise<LabExperimentDetail>((resolve) => { answer = resolve }))
    renderApp(<LabPage />, { path: '/r/widgets/lab/107?print=1', route: '/r/:repo/lab/:id?' })
    const root = () => document.querySelector<HTMLElement>('[data-print-root]')
    await waitFor(() => expect(root()).toHaveAttribute('data-print-state', 'loading'))
    await waitFor(() => expect(m.getLabExperiment).toHaveBeenCalled())
    expect(root()).toHaveAttribute('data-print-state', 'loading')
    answer(labEnded('clear', { id: 107 }))
    await waitFor(() => expect(root()).toHaveAttribute('data-print-state', 'ready'))
    expect(within(root() as HTMLElement).getByTestId('verdict-result')).toBeInTheDocument()
  })

  it('shows the plans of the tickets closed and the table of tickets open', async () => {
    open(labEnded('clear', { id: 107 }), true)
    await waitFor(() => expect(document.querySelector('[data-print-root]')).toHaveAttribute('data-print-state', 'ready'))
    expect(screen.getAllByTestId('ticket-row').length).toBeGreaterThan(5)
    expect(screen.queryByTestId('ticket-plan-a')).toBeNull()
    expect(screen.getByTestId('verdict-tickets')).toHaveTextContent('Tickets and their plans')
  })

  it('keeps what was decided and why, as text', async () => {
    open(labDecided('leaning', 'adopted', 'Worth the cost.', { id: 108 }), true)
    await waitFor(() => expect(document.querySelector('[data-print-root]')).toHaveAttribute('data-print-state', 'ready'))
    expect(screen.getByTestId('decision-note')).toHaveTextContent('Worth the cost.')
    expect(screen.getByTestId('decision-choice')).toBeInTheDocument()
    expect(screen.getByTestId('decision-block')).toHaveTextContent('Written down on')
  })

  it('keeps the heading and the two sentences of a self-check, and nothing to press', async () => {
    open(labEnded('self_check', { id: 110 }), true)
    await waitFor(() => expect(document.querySelector('[data-print-root]')).toHaveAttribute('data-print-state', 'ready'))
    const note = screen.getByTestId('self-check-note')
    expect(note).toHaveTextContent('Nothing to decide')
    expect(note).toHaveTextContent('A self-check tests the Lab, not a setting. It is not counted as a Trial.')
  })

  it('has no block of a decision for a counted Trial that is not decided yet', async () => {
    open(labEnded('clear', { id: 107 }), true)
    await waitFor(() => expect(document.querySelector('[data-print-root]')).toHaveAttribute('data-print-state', 'ready'))
    expect(screen.queryByTestId('decision-block')).toBeNull()
    expect(screen.queryByTestId('decision-form')).toBeNull()
  })

  it('says "Repeats experiment N" as plain text', async () => {
    open(CASES[2][1], true)
    await waitFor(() => expect(document.querySelector('[data-print-root]')).toHaveAttribute('data-print-state', 'ready'))
    expect(screen.getByText('Repeats experiment 12').closest('a')).toBeNull()
  })

  it('is in the error state, with the server\'s words, when the experiment cannot be read', async () => {
    stubMatchMedia(false)
    m.getLabExperiment.mockRejectedValue(new HttpError(404, 'error: no experiment 107. next: mifal lab list'))
    renderApp(<LabPage />, { path: '/r/widgets/lab/107?print=1', route: '/r/:repo/lab/:id?' })
    await waitFor(() => expect(document.querySelector('[data-print-root]')).toHaveAttribute('data-print-state', 'error'))
    expect(document.querySelector('[data-print-root]')).toHaveAttribute('data-print-error', 'error: no experiment 107. next: mifal lab list')
  })

  it('is in the error state when the toggle is off', async () => {
    m.getFeatures.mockResolvedValue(featuresOn())
    open(CASES[6][1], true)
    await waitFor(() => expect(document.querySelector('[data-print-root]')).toHaveAttribute('data-print-state', 'error'))
    expect(document.querySelector('[data-print-root]')?.getAttribute('data-print-error')).toContain('the Lab is off')
    expect(m.getLabExperiment).not.toHaveBeenCalled()
  })

  it('is in the error state, not ready, when an ended experiment has no result', async () => {
    open(labEnded('clear', { id: 107, result: null }), true)
    await waitFor(() => expect(document.querySelector('[data-print-root]')).toHaveAttribute('data-print-state', 'error'))
  })
})
