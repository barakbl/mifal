import { screen, waitFor, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { beforeEach, describe, expect, it, vi } from 'vitest'
import { renderWithProviders } from '@/features/runs/testUtils'
import { api, HttpError } from '@/lib/api/client'
import type { StepDetail, StepReview } from '@/lib/api/types'
import { ReviewPanel } from './ReviewPanel'
import { installMemoryStorage } from './testStorage'

vi.mock('@/lib/api/client', async (orig) => {
  const mod = await orig<typeof import('@/lib/api/client')>()
  return { ...mod, api: { getRun: vi.fn(), getStep: vi.fn(), answerReview: vi.fn(), closeReview: vi.fn(), moveIssue: vi.fn() } }
})
const m = api as unknown as Record<string, ReturnType<typeof vi.fn>>

const review = (over: Partial<StepReview> = {}): StepReview => ({
  kind: 'questions', questions: ['**Which** format?', 'Timezone?'], source_step: null, instructions: null, comment_id: 1, comment_at: null,
  answers: [], note: '', answered_at: null, answered_by: null, answer_source: null, closed: false, comment_url: null, ...over,
})
const detail = (r: StepReview, output: string | null = null) => ({ step: {}, output, trace_lines: 0, diff_files: null, verdict: null, result: null, review: r }) as unknown as StepDetail

function open(r: StepReview = review(), output: string | null = null, props: Partial<React.ComponentProps<typeof ReviewPanel>> = {}, entry?: string) {
  m.getStep.mockResolvedValue(detail(r, output))
  const onOpenChange = vi.fn()
  renderWithProviders(
    <ReviewPanel open onOpenChange={onOpenChange} number={7} ticket="7" seq={2} stepId="05-ask" title="Pick a format" {...props} />,
    entry,
  )
  return { onOpenChange }
}

beforeEach(() => {
  vi.resetAllMocks()
  installMemoryStorage()
})

describe('ReviewPanel', () => {
  it('questions: one textarea each, Send disabled until typed, sends trimmed answers and closes', async () => {
    m.answerReview.mockResolvedValue({})
    const { onOpenChange } = open()
    const panel = await screen.findByTestId('review-panel')
    expect(within(panel).getByText('Pick a format', { exact: false })).toBeInTheDocument()
    expect(await within(panel).findByTestId('answer-1')).toBeInTheDocument()
    expect(within(panel).getAllByRole('textbox', { name: /format|Timezone/ })).toHaveLength(2)
    const send = within(panel).getByTestId('review-send')
    expect(send).toBeDisabled()
    await userEvent.type(within(panel).getByTestId('answer-1'), '  UTC ')
    expect(send).toBeEnabled()
    await userEvent.click(send)
    await waitFor(() => expect(m.answerReview).toHaveBeenCalledWith('test', 7, { answers: ['', 'UTC'], note: '' }))
    await waitFor(() => expect(onOpenChange).toHaveBeenCalledWith(false))
  })

  it('"Write my own" from the inbox: ?draft starts the first answer, a saved draft wins', async () => {
    open(review(), null, {}, '/r/test?draft=Use%20Postgres')
    expect(await screen.findByTestId('answer-0')).toHaveValue('Use Postgres')
    expect(screen.getByTestId('answer-1')).toHaveValue('')
  })

  it('sends with Ctrl+Enter', async () => {
    m.answerReview.mockResolvedValue({})
    open()
    await userEvent.type(await screen.findByTestId('answer-0'), 'ISO{Control>}{Enter}{/Control}')
    await waitFor(() => expect(m.answerReview).toHaveBeenCalledTimes(1))
  })

  it('verify: shows the report and a single note', async () => {
    m.answerReview.mockResolvedValue({})
    open(review({ kind: 'verify', questions: [] }), '# Coder report\n\nNothing to change.')
    expect(await screen.findByTestId('review-output')).toHaveTextContent('Nothing to change.')
    expect(screen.queryByTestId('answer-0')).not.toBeInTheDocument()
    await userEvent.type(screen.getByLabelText('Note'), 'Please look at the cache layer')
    await userEvent.click(screen.getByTestId('review-send'))
    await waitFor(() => expect(m.answerReview).toHaveBeenCalledWith('test', 7, { answers: [], note: 'Please look at the cache layer' }))
  })

  it('Close: nothing to do needs a second, in-panel confirmation', async () => {
    m.closeReview.mockResolvedValue({})
    const { onOpenChange } = open()
    await userEvent.click(await screen.findByTestId('review-close'))
    expect(m.closeReview).not.toHaveBeenCalled()
    expect(screen.getByTestId('review-confirm')).toHaveTextContent('Close #7 with nothing to do?')
    // Back returns to the form
    await userEvent.click(screen.getByTestId('confirm-back'))
    expect(screen.queryByTestId('review-confirm')).not.toBeInTheDocument()
    await userEvent.click(screen.getByTestId('review-close'))
    await userEvent.type(screen.getByTestId('close-note'), 'Already fixed')
    await userEvent.click(screen.getByTestId('confirm-close'))
    await waitFor(() => expect(m.closeReview).toHaveBeenCalledWith('test', 7, { note: 'Already fixed' }))
    await waitFor(() => expect(onOpenChange).toHaveBeenCalledWith(false))
  })

  it('Back to Triage confirms, then moves the issue', async () => {
    m.moveIssue.mockResolvedValue({})
    open()
    await userEvent.click(await screen.findByTestId('review-backlog'))
    expect(m.moveIssue).not.toHaveBeenCalled()
    await userEvent.click(screen.getByTestId('confirm-backlog'))
    await waitFor(() => expect(m.moveIssue).toHaveBeenCalledWith('test', 7, { to: 'triage' }))
  })

  it('409 not_waiting: says "Already answered", refreshes and keeps the panel open', async () => {
    m.answerReview.mockRejectedValue(new HttpError(409, 'conflict', { reason: 'not_waiting' }))
    const { onOpenChange } = open()
    await userEvent.type(await screen.findByTestId('answer-0'), 'ISO')
    const calls = m.getStep.mock.calls.length
    await userEvent.click(screen.getByTestId('review-send'))
    expect(await screen.findByTestId('review-stale')).toHaveTextContent('Already answered')
    expect(screen.getByTestId('review-send')).toBeDisabled()
    expect(onOpenChange).not.toHaveBeenCalled()
    await waitFor(() => expect(m.getStep.mock.calls.length).toBeGreaterThan(calls))
  })

  it('keeps unsent drafts per step in localStorage and restores them', async () => {
    open()
    await userEvent.type(await screen.findByTestId('answer-0'), 'half a thought')
    expect(window.localStorage.getItem('mifal:review-draft:test:7/2/05-ask')).toContain('half a thought')
  })

  it('restores a saved draft', async () => {
    window.localStorage.setItem('mifal:review-draft:test:7/2/05-ask', JSON.stringify({ answers: ['saved', ''], note: '' }))
    open()
    expect(await screen.findByTestId('answer-0')).toHaveValue('saved')
    expect(screen.getByTestId('review-send')).toBeEnabled()
  })

  it('shows "Reply on GitHub instead" only with a comment url', async () => {
    open(review(), null, { commentUrl: 'https://github.com/a/b/issues/7#issuecomment-9' })
    expect(await screen.findByTestId('review-github')).toHaveAttribute('href', 'https://github.com/a/b/issues/7#issuecomment-9')
  })

  it('takes the GitHub link from the step detail when the opener has none (issue sheet, run page)', async () => {
    open(review({ comment_url: 'https://github.com/a/b/issues/7#issuecomment-12' }))
    expect(await screen.findByTestId('review-github')).toHaveAttribute('href', 'https://github.com/a/b/issues/7#issuecomment-12')
  })

  it('has no GitHub link without a review comment', async () => {
    open()
    await screen.findByTestId('answer-0')
    expect(screen.queryByTestId('review-github')).not.toBeInTheDocument()
  })

  it('an already answered step shows the answers read-only', async () => {
    open(review({ answers: ['ISO', 'UTC'], answered_at: new Date().toISOString(), answered_by: 'octocat', answer_source: 'github' }))
    expect(await screen.findByTestId('review-answered-by')).toHaveTextContent('Answered by @octocat on GitHub')
    expect(screen.queryByTestId('review-send')).not.toBeInTheDocument()
    expect(screen.getByText('UTC')).toBeInTheDocument()
  })

  it('an answer by an autonomous umbrella says mifal answered it', async () => {
    open(review({ answers: ['ISO', 'UTC'], answered_at: new Date().toISOString(), answer_source: 'autonomous' }))
    expect(await screen.findByTestId('review-answered-by')).toHaveTextContent('Answered by mifal (autonomous umbrella)')
  })

  it('shows an error with retry when the step cannot be loaded', async () => {
    m.getStep.mockRejectedValue(new Error('boom'))
    renderWithProviders(<ReviewPanel open onOpenChange={() => {}} number={7} ticket="7" seq={2} stepId="05-ask" />)
    expect(await screen.findByTestId('review-error')).toHaveTextContent('boom')
  })
})

describe('environment review', () => {
  const env = (over: Partial<StepReview> = {}) => review({
    kind: 'environment', questions: [], target: 'tests', diagnosis_md: 'The **pytest** binary is missing.', env_needed: ['DATABASE_URL', 'API_KEY'], ...over,
  })
  const openEnv = (r = env()) => {
    m.getRun.mockResolvedValue({ record: { steps: [{ node_id: 'tests', node_type: 'check', node_name: 'Run tests' }] } })
    return open(r)
  }

  it('titles the panel with the check name and shows the diagnosis and env names', async () => {
    openEnv()
    expect(await screen.findByTestId('review-diagnosis')).toHaveTextContent('The pytest binary is missing.')
    await waitFor(() => expect(screen.getByTestId('review-title')).toHaveTextContent('Environment problem: Run tests'))
    expect(screen.getByTestId('review-env-needed')).toHaveTextContent('DATABASE_URL')
    expect(screen.getByTestId('review-env-needed')).toHaveTextContent('API_KEY')
    expect(screen.getByTestId('review-env-settings')).toHaveAttribute('href', '/r/test/settings')
  })

  it('titles a setup problem', async () => {
    openEnv(env({ target: '__setup__' }))
    await waitFor(() => expect(screen.getByTestId('review-title')).toHaveTextContent('Environment problem: setup'))
  })

  it('Retry check answers with no answers and the note, with nothing typed', async () => {
    m.answerReview.mockResolvedValue({})
    const { onOpenChange } = openEnv()
    const retry = await screen.findByTestId('review-send')
    expect(retry).toHaveTextContent('Retry check')
    expect(retry).toBeEnabled()
    await userEvent.type(screen.getByTestId('review-note'), '  set the secrets ')
    await userEvent.click(retry)
    await waitFor(() => expect(m.answerReview).toHaveBeenCalledWith('test', 7, { answers: [], note: 'set the secrets' }))
    await waitFor(() => expect(onOpenChange).toHaveBeenCalledWith(false))
  })

  it('keeps Close and Return to backlog', async () => {
    openEnv(env({ env_needed: [] }))
    expect(await screen.findByTestId('review-close')).toBeInTheDocument()
    expect(screen.getByTestId('review-backlog')).toBeInTheDocument()
    expect(screen.queryByTestId('review-env-needed')).toBeNull()
  })
})

describe('ticket changed review', () => {
  const changed = (over: Partial<StepReview> = {}) => review({
    kind: 'ticket_changed', questions: [], change_md: 'The description changed: **it is fast**', ...over,
  })

  it('shows what changed and sends the chosen option once one is picked', async () => {
    m.answerReview.mockResolvedValue({})
    const { onOpenChange } = open(changed())
    expect(await screen.findByTestId('review-change')).toHaveTextContent('it is fast')
    const send = screen.getByTestId('review-send')
    expect(send).toBeDisabled()
    expect(screen.getAllByRole('radio')).toHaveLength(3)
    await userEvent.click(screen.getByTestId('choice-replan'))
    expect(send).toBeEnabled()
    await userEvent.click(send)
    await waitFor(() => expect(m.answerReview).toHaveBeenCalledWith('test', 7, { answers: ['replan'], note: '' }))
    await waitFor(() => expect(onOpenChange).toHaveBeenCalledWith(false))
  })

  it('shows the chosen option once answered', async () => {
    open(changed({ answers: ['ignore'], answered_at: '2026-11-30T10:00:00Z' }))
    expect(await screen.findByTestId('review-ticket-changed-answer')).toHaveTextContent('Choice: Ignore')
  })
})

describe('overlap review', () => {
  const overlap = (over: Partial<StepReview> = {}) => review({
    kind: 'overlap', questions: [], overlaps: [{ ticket: 199, files: ['engine.py'], kind: 'same_change', note: 'the Ready-move guard' }], ...over,
  })

  it('offers Drop it, Wait and Go ahead and sends the chosen one', async () => {
    m.answerReview.mockResolvedValue({})
    const { onOpenChange } = open(overlap())
    expect(await screen.findByTestId('review-overlaps')).toHaveTextContent('#199 already does the Ready-move guard')
    const send = screen.getByTestId('review-send')
    expect(send).toBeDisabled()
    expect(screen.getAllByRole('radio').map((r) => r.getAttribute('value'))).toEqual(['drop', 'wait', 'go'])
    await userEvent.click(screen.getByTestId('choice-wait'))
    expect(send).toBeEnabled()
    await userEvent.click(send)
    await waitFor(() => expect(m.answerReview).toHaveBeenCalledWith('test', 7, { answers: ['wait'], note: '' }))
    await waitFor(() => expect(onOpenChange).toHaveBeenCalledWith(false))
  })

  it('shows the chosen option once answered', async () => {
    open(overlap({ answers: ['drop'], answered_at: '2026-11-30T10:00:00Z' }))
    expect(await screen.findByTestId('review-overlap-answer')).toHaveTextContent('Choice: Drop it')
  })
})

describe('not done review', () => {
  const notDone = (over: Partial<StepReview> = {}) => review({
    kind: 'not_done', questions: [], reasons: ['Criterion 2 doesn\'t apply', 'The Coder\'s handoff lists a deviation: skipped the probe'], ...over,
  })

  it('lists the reasons, offers the five choices and sends the chosen one with the note', async () => {
    m.answerReview.mockResolvedValue({})
    const { onOpenChange } = open(notDone())
    expect(await screen.findByTestId('review-reasons')).toHaveTextContent("Criterion 2 doesn't apply")
    const send = screen.getByTestId('review-send')
    expect(send).toBeDisabled()
    expect(screen.getAllByRole('radio').map((r) => r.getAttribute('value'))).toEqual(['merge', 'coder', 'planner', 'wontfix', 'backlog'])
    await userEvent.click(screen.getByTestId('choice-wontfix'))
    await userEvent.type(screen.getByTestId('review-note'), 'The site is gone')
    await userEvent.click(send)
    await waitFor(() => expect(m.answerReview).toHaveBeenCalledWith('test', 7, { answers: ['wontfix'], note: 'The site is gone' }))
    await waitFor(() => expect(onOpenChange).toHaveBeenCalledWith(false))
  })

  it('names the reason in the headline: some of the ask may be missing', async () => {
    open(notDone())
    expect(await screen.findByTestId('review-not-done-headline')).toHaveTextContent('Some of the ask may be missing')
  })

  it('says nothing was fixed when signal 3 or 4 fired', async () => {
    open(notDone({ nothing_fixed: true }))
    expect(await screen.findByTestId('review-not-done-headline')).toHaveTextContent('It looks like nothing was fixed')
  })

  it('shows the reasons and the chosen option once answered', async () => {
    open(notDone({ answers: ['merge'], answered_at: '2026-11-30T10:00:00Z' }))
    const answer = await screen.findByTestId('review-not-done-answer')
    expect(answer).toHaveTextContent('Choice: Merge anyway')
    expect(answer).toHaveTextContent("Criterion 2 doesn't apply")
  })
})
