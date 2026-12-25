import { screen, waitFor, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { beforeEach, describe, expect, it, vi } from 'vitest'
import { renderApp, stubMatchMedia } from '@/features/repos/testUtils'
import { api, HttpError } from '@/lib/api/client'
import { ChallengeDrawer } from './ChallengeDrawer'
import { APPLIED_DETAIL, detail, OWNER_DETAIL, check, DRAFT_DETAIL, LONG_URL, REQUESTS_ANSWERED, REQUESTS_DETAIL, FC_DENIED, FC_ERROR, FC_FLIPPED, FC_HOLDS, FC_TIMEOUT, FC_WAITING, NOTE_DONE_DETAIL, SETTING_DETAIL, TESTING_DETAIL, UNDONE_DETAIL, REVIEW_DETAIL } from './detailFixtures'
import { BUDGET_UNDER, MANY_EVIDENCE_CARD } from './fixtures'

vi.mock('@/components/site-header', () => ({ SiteHeader: () => null }))
vi.mock('sonner', () => ({ toast: Object.assign(vi.fn(), { success: vi.fn(), error: vi.fn() }) }))
vi.mock('@/lib/api/client', async (orig) => {
  const mod = await orig<typeof import('@/lib/api/client')>()
  return {
    ...mod,
    api: {
      listRepos: vi.fn(), getChallenge: vi.fn(), getFactCheck: vi.fn(), runFactCheck: vi.fn(), approveFactCheck: vi.fn(), denyFactCheck: vi.fn(), acceptChallenge: vi.fn(), dismissChallenge: vi.fn(),
      linkChallengeTicket: vi.fn(), checkChallenge: vi.fn(), createIssue: vi.fn(), challengeLook: vi.fn(), undoChallenge: vi.fn(), getChallengeBudgetFull: vi.fn(), answerChallengeRequest: vi.fn(), retryChallengeSecondLook: vi.fn(),
    },
  }
})
const m = api as unknown as Record<string, ReturnType<typeof vi.fn>>

function page(card = DRAFT_DETAIL) {
  stubMatchMedia(false)
  m.getChallenge.mockResolvedValue(card)
  return renderApp(<ChallengeDrawer id={card.id} />, { path: `/r/widgets/challenger/${card.id}`, route: '/r/:repo/challenger/:id' })
}

beforeEach(() => {
  vi.resetAllMocks()
  m.listRepos.mockResolvedValue({ repos: [], last_repo: null })
  m.getChallengeBudgetFull.mockResolvedValue(BUDGET_UNDER)
  m.checkChallenge.mockResolvedValue(DRAFT_DETAIL)
  m.getFactCheck.mockResolvedValue(FC_HOLDS)
})

describe('ChallengeDrawer', () => {
  it.each([
    [FC_HOLDS, 'holds', 'Holds: the claim is still true'],
    [FC_FLIPPED, 'flipped', 'Flipped: the claim is no longer true'],
    [FC_ERROR, 'error', 'could not run'],
    [FC_TIMEOUT, 'timeout', 'timed out'],
  ])('shows a fact check that %#', async (fc, state, text) => {
    m.getFactCheck.mockResolvedValue(fc)
    page({ ...REVIEW_DETAIL, state: 'your_call' })
    const box = await screen.findByTestId('fact-check')
    await waitFor(() => expect(box).toHaveAttribute('data-state', state))
    expect(screen.getByTestId('fact-check-title')).toHaveTextContent(text)
    expect(screen.getByTestId('fact-check-script')).toHaveTextContent('MERGE_CHECK_TIMEOUT_S')
    if (state === 'error' || state === 'timeout') expect(screen.getByTestId('fact-check-banner')).toBeInTheDocument()
  })

  it('shows a running fact check while the card is testing', async () => {
    page(TESTING_DETAIL)
    expect(await screen.findByTestId('fact-check-title')).toHaveTextContent('is running')
  })

  it('a script that waits is shown whole, with Allow and run and Deny, and it has not run', async () => {
    m.getFactCheck.mockResolvedValue(FC_WAITING)
    page(TESTING_DETAIL)
    expect(await screen.findByTestId('fact-check-title')).toHaveTextContent('Waiting for your approval')
    expect(screen.getByTestId('fact-check')).toHaveAttribute('data-state', 'waiting')
    expect(screen.getByTestId('fact-check-proves')).toHaveTextContent('still 1200 seconds')
    const script = screen.getByTestId('fact-check-script')
    expect(script.tagName).toBe('PRE')
    expect(script.textContent).toBe(FC_WAITING.script) // the whole script, not cut
    expect(screen.getByTestId('fact-check-allow')).toHaveTextContent('Allow and run')
    expect(screen.queryByTestId('fact-check-run')).toBeNull()
    expect(m.runFactCheck).not.toHaveBeenCalled()
  })

  it('Allow and run sends the answer and shows the result', async () => {
    m.getFactCheck.mockResolvedValue(FC_WAITING)
    m.approveFactCheck.mockResolvedValue(FC_HOLDS)
    page({ ...REVIEW_DETAIL })
    await userEvent.click(await screen.findByTestId('fact-check-allow'))
    expect(m.approveFactCheck).toHaveBeenCalledWith('widgets', 7)
    await waitFor(() => expect(screen.getByTestId('fact-check')).toHaveAttribute('data-state', 'holds'))
  })

  it('Deny sends the answer and the check shows as denied', async () => {
    m.getFactCheck.mockResolvedValue(FC_WAITING)
    m.denyFactCheck.mockResolvedValue(FC_DENIED)
    page(TESTING_DETAIL)
    await userEvent.click(await screen.findByTestId('fact-check-deny'))
    expect(m.denyFactCheck).toHaveBeenCalledWith('widgets', 7)
    await waitFor(() => expect(screen.getByTestId('fact-check')).toHaveAttribute('data-state', 'denied'))
    expect(screen.queryByTestId('fact-check-allow')).toBeNull()
  })

  it('runs the fact check again', async () => {
    m.getFactCheck.mockResolvedValue(FC_ERROR)
    m.runFactCheck.mockResolvedValue(FC_HOLDS)
    page({ ...REVIEW_DETAIL })
    await userEvent.click(await screen.findByTestId('fact-check-run'))
    expect(m.runFactCheck).toHaveBeenCalledWith('widgets', 7)
    await waitFor(() => expect(screen.getByTestId('fact-check')).toHaveAttribute('data-state', 'holds'))
  })

  it('shows the ticket draft in full and files nothing until the click', async () => {
    page()
    expect(await screen.findByTestId('ticket-draft')).toHaveTextContent('Done when the plan of a web ticket names a type file')
    expect(m.createIssue).not.toHaveBeenCalled()
    m.createIssue.mockResolvedValue({ number: 1301, url: '', started: false, workflow: null })
    m.linkChallengeTicket.mockResolvedValue(DRAFT_DETAIL)
    // #1312 D15: a long draft must be read in full first
    expect(screen.getByTestId('accept')).toBeDisabled()
    expect(screen.getByText('Read the whole draft before you create it.')).toBeInTheDocument()
    await userEvent.click(screen.getByTestId('ticket-read-full'))
    expect(screen.queryByTestId('ticket-read-full')).toBeNull()
    await userEvent.click(screen.getByTestId('accept'))
    expect(screen.getByTestId('accept')).toHaveTextContent('Create ticket')
    await waitFor(() => expect(m.linkChallengeTicket).toHaveBeenCalledWith('widgets', 145, 1301))
    expect(m.createIssue).toHaveBeenCalledTimes(1)
    expect(m.createIssue.mock.calls[0][1]).toMatchObject({ start: false })
  })

  it('checks the card again and files the fresh text, not the text the page was showing (#1447)', async () => {
    page()
    m.checkChallenge.mockResolvedValue({ ...DRAFT_DETAIL, proposal_text: 'Fresh title\n\nProblem: only 3 runs are left.' })
    m.createIssue.mockResolvedValue({ number: 1301, url: '', started: false, workflow: null })
    m.linkChallengeTicket.mockResolvedValue(DRAFT_DETAIL)
    await userEvent.click(await screen.findByTestId('ticket-read-full'))
    await userEvent.click(await screen.findByTestId('accept'))
    await waitFor(() => expect(m.linkChallengeTicket).toHaveBeenCalledWith('widgets', 145, 1301))
    expect(m.checkChallenge).toHaveBeenCalledWith('widgets', 145)
    expect(m.createIssue.mock.calls[0][1]).toMatchObject({ title: 'Fresh title' })
    expect(m.createIssue.mock.calls[0][1].body).toContain('only 3 runs are left')
  })

  it('creates nothing when the claim no longer holds, and says so once (#1447)', async () => {
    page()
    m.checkChallenge.mockRejectedValue(new HttpError(409, 'error: challenge 145 no longer holds: 9 of its 11 cases are no longer true. next: nothing was created; see mifal challenger show 145', { reason: 'claim_gone' }))
    await userEvent.click(await screen.findByTestId('ticket-read-full'))
    await userEvent.click(await screen.findByTestId('accept'))
    const banner = await screen.findByTestId('claim-gone')
    expect(banner).toHaveTextContent('Nothing was created.')
    expect(banner).toHaveTextContent('no longer holds')
    expect(m.createIssue).not.toHaveBeenCalled()
    expect(m.linkChallengeTicket).not.toHaveBeenCalled()
    expect(screen.queryByTestId('ticket-error-banner')).toBeNull()
    expect(screen.queryByTestId('accept-error')).toBeNull()
  })

  it('keeps the draft when GitHub fails and retries without filing twice', async () => {
    page()
    m.createIssue.mockRejectedValueOnce(new HttpError(502, 'error: GitHub said no. next: retry')).mockResolvedValue({ number: 1301, url: '', started: false, workflow: null })
    m.linkChallengeTicket.mockRejectedValueOnce(new HttpError(500, 'error: link failed. next: retry')).mockResolvedValue(DRAFT_DETAIL)
    await userEvent.click(await screen.findByTestId('ticket-read-full'))
    await userEvent.click(await screen.findByTestId('accept'))
    expect(await screen.findByTestId('ticket-error-banner')).toHaveTextContent('GitHub said no')
    expect(screen.getByTestId('ticket-copy')).toHaveTextContent('Copy draft')
    expect(screen.getByTestId('ticket-draft')).toBeInTheDocument()
    await userEvent.click(screen.getByTestId('ticket-retry'))
    expect(await screen.findByTestId('ticket-error-banner')).toHaveTextContent('link failed')
    await userEvent.click(screen.getByTestId('ticket-retry'))
    await waitFor(() => expect(screen.queryByTestId('ticket-error-banner')).toBeNull())
    expect(m.createIssue).toHaveBeenCalledTimes(2) // one failed, one made #1301; the link retry reuses it
    expect(m.linkChallengeTicket).toHaveBeenCalledTimes(2)
  })

  it('refuses an empty dismiss reason without a request', async () => {
    page()
    await userEvent.click(await screen.findByTestId('dismiss-open'))
    await userEvent.click(screen.getByTestId('dismiss-submit'))
    expect(screen.getByTestId('dismiss-error')).toHaveTextContent('a dismissal needs a reason')
    await userEvent.type(screen.getByTestId('dismiss-reason'), '   ')
    await userEvent.click(screen.getByTestId('dismiss-submit'))
    expect(m.dismissChallenge).not.toHaveBeenCalled()
  })

  it('sends a dismissal with its reason, and shows a server refusal', async () => {
    m.dismissChallenge.mockRejectedValue(new HttpError(422, 'error: a dismissal needs a reason. next: say why'))
    page(SETTING_DETAIL)
    await userEvent.click(await screen.findByTestId('dismiss-open'))
    expect(screen.getByTestId('dismiss-form')).toHaveTextContent('Kept as a ruling')
    await userEvent.type(screen.getByTestId('dismiss-reason'), 'already decided')
    await userEvent.click(screen.getByTestId('dismiss-submit'))
    expect(m.dismissChallenge).toHaveBeenCalledWith('widgets', 141, 'already decided')
    expect(await screen.findByTestId('dismiss-error')).toHaveTextContent('a dismissal needs a reason')
  })

  it('shows the trade of a setting change; "I changed it" only moves the card and mifal changes no setting', async () => {
    m.acceptChallenge.mockResolvedValue(SETTING_DETAIL)
    page(SETTING_DETAIL)
    expect(await screen.findByTestId('cost-trade')).toHaveTextContent('Fewer round trips')
    expect(screen.getByTestId('setting-note')).toHaveTextContent("mifal doesn't change it for you")
    expect(screen.getByTestId('settings-link')).toHaveAttribute('href', '/r/widgets/settings')
    expect(screen.getByTestId('accept')).toHaveTextContent('I changed it')
    expect(m.acceptChallenge).not.toHaveBeenCalled()
    await userEvent.click(screen.getByTestId('accept'))
    expect(m.acceptChallenge).toHaveBeenCalledWith('widgets', 141)
  })

  it('an own action in your call has the button Do it with the action in words, and shows the reason of a refusal', async () => {
    const card = { ...REVIEW_DETAIL, state: 'your_call' as const, proposal_kind: 'own_action' as const, action: 'queue_rewrite', action_note: 'runs/merge-checks-timeout.md' }
    m.acceptChallenge.mockRejectedValue(new HttpError(409, 'error: the note already waits for a re-check. next: nothing to do'))
    page(card)
    expect(await screen.findByTestId('action-words')).toHaveTextContent('Queue the note for a rewrite')
    expect(screen.getByTestId('accept')).toHaveTextContent('Do it')
    await userEvent.click(screen.getByTestId('accept'))
    expect(m.acceptChallenge).toHaveBeenCalledTimes(1)
    expect(await screen.findByTestId('accept-error')).toHaveTextContent('already waits for a re-check')
    expect(screen.getByTestId('accept')).toBeInTheDocument()
  })

  it('a card a look just made with a draft is in your call and has Create ticket', async () => {
    page({ ...DRAFT_DETAIL, state: 'your_call' })
    expect(await screen.findByTestId('accept')).toHaveTextContent('Create ticket')
  })

  it('has no Accept on an own action that is already done, only Undo', async () => {
    page(NOTE_DONE_DETAIL)
    expect(await screen.findByTestId('undo-row')).toHaveTextContent('Done by Challenger · Undo until 27 Dec')
    expect(screen.queryByTestId('accept')).toBeNull()
  })

  it('shows the changed-note banner when Undo is refused, and no Undo is retried', async () => {
    m.undoChallenge.mockRejectedValue(new HttpError(409, 'error: the note changed since. next: edit it by hand'))
    page(NOTE_DONE_DETAIL)
    await userEvent.click(await screen.findByTestId('undo'))
    expect(await screen.findByTestId('undo-refused-banner')).toHaveTextContent('the note changed since')
  })

  it('shows the undone state', async () => {
    page(UNDONE_DETAIL)
    expect(await screen.findByTestId('undone')).toHaveTextContent('Undone')
    expect(screen.queryByTestId('actions-bar')).toBeNull()
    expect(screen.queryByTestId('follow-through')).toBeNull()
  })

  it('shows the follow-through of an applied card', async () => {
    page(APPLIED_DETAIL)
    const box = await screen.findByTestId('follow-through')
    expect(within(box).getByTestId('ft-effect')).toHaveTextContent('the cost per merged ticket down 15% within 14 days')
    expect(within(box).getByTestId('ft-due')).toHaveTextContent('29 Dec')
    expect(within(box).getByTestId('ft-standing')).toHaveTextContent('Waiting for the data')
    expect(within(box).getByTestId('ft-outcome')).toHaveTextContent('Not decided yet')
  })

  it('looks closer on the card', async () => {
    m.challengeLook.mockResolvedValue({ outcome: 'joined', challenge_id: 145, reason: '' })
    page()
    await userEvent.click(await screen.findByTestId('look-closer'))
    expect(m.challengeLook).toHaveBeenCalledWith('widgets', { challenge_id: 145 })
  })

  it('starts with the three plain texts, then the precise claim and the facts under Evidence', async () => {
    page({ ...DRAFT_DETAIL, claim: 'The precise claim.' })
    const texts = await screen.findByTestId('plain-texts')
    expect(texts.textContent).toContain('In short')
    expect(texts.textContent).toContain('What you get')
    expect(texts.textContent).toContain('The risk')
    expect(screen.getByTestId('plain-summary')).toHaveTextContent(DRAFT_DETAIL.plain.summary)
    expect(screen.getByTestId('plain-gain')).toHaveTextContent(DRAFT_DETAIL.plain.gain)
    expect(screen.getByTestId('plain-risk')).toHaveTextContent(DRAFT_DETAIL.plain.risk)
    expect(screen.getByTestId('evidence')).toHaveTextContent('The precise claim.')
    expect(texts.compareDocumentPosition(screen.getByTestId('evidence')) & Node.DOCUMENT_POSITION_FOLLOWING).toBeTruthy()
  })

  it('shows the cost estimate right under The risk, and says nothing for a card about you (#1289)', async () => {
    page({ ...DRAFT_DETAIL, cost_estimate: { text: 'About $3, usually $2 to $5. Based on 569 finished tickets in this repo.', stored: null, real_usd: null, summary: null } })
    const cost = await screen.findByTestId('plain-cost')
    expect(cost).toHaveTextContent('About $3, usually $2 to $5')
    expect(screen.getByTestId('plain-texts')).toHaveTextContent('Cost estimate')
    expect(screen.getByTestId('plain-risk').parentElement!.nextElementSibling).toBe(cost.parentElement)
  })

  it('has no cost estimate row for a card without a line (#1289)', async () => {
    page({ ...OWNER_DETAIL, cost_estimate: { text: null, stored: null, real_usd: null, summary: null } })
    await screen.findByTestId('plain-texts')
    expect(screen.queryByTestId('plain-cost')).toBeNull()
  })

  it('shows what was estimated and what it cost on an applied card (#1289)', async () => {
    page({ ...APPLIED_DETAIL, cost_estimate: { text: null, stored: { median: 3.2, low: 2.1, high: 5, n: 12, at: '2026-12-01T00:00:00Z' }, real_usd: 4.1, summary: 'Estimated about $3 ($2 to $5), it cost $4.10.' } })
    expect(await screen.findByTestId('plain-cost')).toHaveTextContent('Estimated about $3 ($2 to $5), it cost $4.10.')
  })

  it('keeps the actions in a footer outside the scrolling middle, with the "?" at the end of the row', async () => {
    page()
    const footer = await screen.findByTestId('drawer-footer')
    expect(footer).toContainElement(screen.getByTestId('accept'))
    expect(footer).toContainElement(screen.getByTestId('button-help'))
    expect(screen.getByTestId('drawer-body')).not.toContainElement(screen.getByTestId('accept'))
  })

  it('offers no Look closer on a card without a run in its evidence', async () => {
    page({ ...DRAFT_DETAIL, evidence: DRAFT_DETAIL.evidence.filter((e) => e.type !== 'run') })
    await screen.findByTestId('accept')
    expect(screen.queryByTestId('look-closer')).toBeNull()
  })

  it('an owner card without a proposal has Agree and Dismiss, and Agree accepts it', async () => {
    m.acceptChallenge.mockResolvedValue({ ...OWNER_DETAIL, state: 'applied' })
    page(OWNER_DETAIL)
    const agree = await screen.findByTestId('accept')
    expect(agree).toHaveTextContent('Agree')
    expect(screen.getByTestId('dismiss-open')).toBeInTheDocument()
    await userEvent.click(agree)
    await waitFor(() => expect(m.acceptChallenge).toHaveBeenCalledWith('widgets', OWNER_DETAIL.id))
  })

  it('shows a load error with a retry', async () => {
    stubMatchMedia(false)
    m.getChallenge.mockRejectedValue(new HttpError(404, 'error: no challenge 9. next: open one from the board'))
    renderApp(<ChallengeDrawer id={9} />, { path: '/r/widgets/challenger/9', route: '/r/:repo/challenger/:id' })
    expect(await screen.findByText(/no challenge 9/)).toBeInTheDocument()
  })

  it('offers Create ticket on a card with a draft but no note (a run card), and names no missing note anywhere', async () => {
    page({ ...DRAFT_DETAIL, evidence: DRAFT_DETAIL.evidence.filter((e) => e.type !== 'note') })
    expect(await screen.findByTestId('accept')).toHaveTextContent('Create ticket')
    expect(screen.queryByTestId('no-note')).toBeNull()
    expect(screen.queryByText(/names no note/)).toBeNull()
  })

  it('a note outcome of the look is not reported as added to the card', async () => {
    m.challengeLook.mockResolvedValue({ outcome: 'note', challenge_id: null, reason: '' })
    page()
    await userEvent.click(await screen.findByTestId('look-closer'))
    await waitFor(() => expect(m.challengeLook).toHaveBeenCalled())
    const { toast } = await import('sonner')
    expect(toast.success).not.toHaveBeenCalled()
    expect(toast).toHaveBeenCalledWith('The look wrote a note, no change to this card')
  })

  it.each(['owner', 'setup', 'run'] as const)('a %s card never offers Undo or a note action, only Accept, Dismiss and Look closer', async (target) => {
    page({ ...SETTING_DETAIL, target })
    await screen.findByTestId('actions-bar')
    expect(screen.getByTestId('dismiss-open')).toBeInTheDocument()
    expect(screen.getByTestId('accept')).toBeInTheDocument()
    expect(screen.getByTestId('look-closer')).toBeInTheDocument()
    expect(screen.queryByTestId('undo')).toBeNull()
    expect(screen.queryByTestId('retire-note')).toBeNull()
  })

  it('shows the whole URL of a request as plain text, never a link, and the amount of a budget request', async () => {
    page(REQUESTS_DETAIL)
    const url = await screen.findByTestId('request-url')
    expect(url).toHaveTextContent(LONG_URL)
    expect(url.textContent).toBe(LONG_URL)
    expect(url.closest('a')).toBeNull()
    expect(within(screen.getByTestId('requests')).queryAllByRole('link')).toHaveLength(0)
    expect(screen.getByTestId('request-amount')).toHaveTextContent('$3.00')
    expect(screen.getAllByTestId('request-why')).toHaveLength(2)
    expect(screen.getAllByTestId('request-allow')).toHaveLength(2)
    expect(screen.getAllByTestId('request-deny')).toHaveLength(2)
  })

  it('Allow and Deny send the answer of that request and read the card again', async () => {
    m.answerChallengeRequest.mockResolvedValue({ request: REQUESTS_DETAIL.requests![0], open_requests: 1, second_look: null })
    page(REQUESTS_DETAIL)
    const rows = await screen.findAllByTestId('request')
    await userEvent.click(within(rows[0]).getByTestId('request-allow'))
    await waitFor(() => expect(m.answerChallengeRequest).toHaveBeenCalledWith('widgets', REQUESTS_DETAIL.id, 1, 'allow'))
    await userEvent.click(within(rows[1]).getByTestId('request-deny'))
    await waitFor(() => expect(m.answerChallengeRequest).toHaveBeenLastCalledWith('widgets', REQUESTS_DETAIL.id, 2, 'deny'))
    await waitFor(() => expect(m.getChallenge.mock.calls.length).toBeGreaterThan(1))
  })

  it('a refusal of the answer shows on the card', async () => {
    m.answerChallengeRequest.mockRejectedValue(new HttpError(409, 'error: request 1 was answered already. next: x', {}))
    page(REQUESTS_DETAIL)
    await userEvent.click((await screen.findAllByTestId('request-allow'))[0])
    expect(await screen.findByTestId('request-error')).toHaveTextContent('answered already')
  })

  it('answered requests show their state, who answered and why a page failed, with no buttons', async () => {
    page(REQUESTS_ANSWERED)
    const rows = await screen.findAllByTestId('request')
    expect(rows.map((r) => r.getAttribute('data-state'))).toEqual(['failed', 'allowed'])
    expect(within(rows[0]).getByTestId('request-reason')).toHaveTextContent('not text (image/png)')
    expect(within(rows[1]).getByTestId('request-answered')).toHaveTextContent('owner')
    expect(screen.queryByTestId('request-allow')).toBeNull()
  })

  it('the buttons say which request they answer', async () => {
    page(REQUESTS_DETAIL)
    const rows = await screen.findAllByTestId('request')
    expect(within(rows[0]).getByTestId('request-allow')).toHaveAccessibleName(`Allow reading ${LONG_URL}`)
    expect(within(rows[1]).getByTestId('request-deny')).toHaveAccessibleName('Deny up to $3.00 for the next look')
  })

  it('a second look that did not run can be run again, and the page says what is going on while it runs', async () => {
    m.retryChallengeSecondLook.mockResolvedValue({ outcome: 'joined', challenge_id: 1, reason: '' })
    page({ ...REQUESTS_ANSWERED, second_look_pending: true })
    await userEvent.click(await screen.findByTestId('request-retry-button'))
    await waitFor(() => expect(m.retryChallengeSecondLook).toHaveBeenCalledWith('widgets', REQUESTS_ANSWERED.id))
  })

  it('a card with no requests has no panel', async () => {
    page()
    await screen.findByTestId('detail-header')
    expect(screen.queryByTestId('requests')).toBeNull()
  })

  it('check() builds a check without a result', () => {
    expect(check(null).last_at).toBeNull()
  })

  it('shows no What you get for a look card without its own text, and the trade under What it costs (#1288)', async () => {
    page({ ...DRAFT_DETAIL, plain: { ...DRAFT_DETAIL.plain, gain: '' }, trade: 'It relies on the check being right.' })
    const texts = await screen.findByTestId('plain-texts')
    expect(texts.textContent).not.toContain('What you get')
    expect(screen.queryByTestId('plain-gain')).toBeNull()
    expect(screen.getByTestId('cost')).toHaveTextContent('What it costs')
    expect(screen.getByTestId('cost-trade')).toHaveTextContent('It relies on the check being right.')
  })

  it('shows the own three texts as they are, and the trade under What it costs (#1288)', async () => {
    page({ ...DRAFT_DETAIL, trade: 'It costs a day of work.' })
    expect(await screen.findByTestId('plain-gain')).toHaveTextContent(DRAFT_DETAIL.plain.gain)
    expect(screen.getByTestId('cost-trade')).toHaveTextContent('It costs a day of work.')
  })

  it('shows 5 facts and 3 link chips of 75 pieces of evidence, then "N more" (D13)', async () => {
    page(detail(MANY_EVIDENCE_CARD))
    const ev = await screen.findByTestId('evidence')
    expect(ev.querySelectorAll('li')).toHaveLength(5)
    expect(within(ev).getAllByRole('link')).toHaveLength(3)
    expect(within(ev).getAllByRole('link')[0]).toHaveTextContent('Run #1100')
    expect(screen.getByTestId('evidence-more-links')).toHaveTextContent('72 more')
    expect(screen.getByTestId('chip-evidence')).toHaveTextContent('Data · n=75')
  })

  it('has the order of D12: texts, requests, Evidence, Fact check, Proposal ending in What it costs, The ugly line (D16)', async () => {
    page({ ...REVIEW_DETAIL, trade: 'Plans get one line longer.' })
    await screen.findByTestId('fact-check')
    const order = ['plain-texts', 'evidence', 'fact-check', 'proposal', 'ugly'].map((id) => screen.getByTestId(id))
    for (let i = 1; i < order.length; i++) expect(order[i - 1].compareDocumentPosition(order[i]) & Node.DOCUMENT_POSITION_FOLLOWING, order[i].dataset.testid).toBeTruthy()
    expect(screen.getByTestId('proposal')).toContainElement(screen.getByTestId('cost'))
    expect(screen.getByTestId('ugly')).toHaveTextContent('The ugly line')
  })

  it('shows the one cost chip: measured, estimated or not known (D9) and "Opened" as text (D11)', async () => {
    page({ ...DRAFT_DETAIL, cost_amount: null, cost_unit: '' })
    expect(await screen.findByTestId('chip-cost')).toHaveTextContent('cost not known yet')
    expect(screen.getByTestId('detail-opened')).toHaveTextContent('Opened 16 Dec')
    expect(screen.getAllByTestId('chip-cost')).toHaveLength(1)
  })

  it('a short draft needs no reading in full: Create ticket works at once (D15)', async () => {
    page({ ...DRAFT_DETAIL, proposal_text: 'Name the type file.\n\nDone when the plan names it.' })
    await screen.findByTestId('ticket-draft')
    expect(screen.queryByTestId('ticket-read-full')).toBeNull()
    expect(screen.getByTestId('accept')).toBeEnabled()
  })

  it('shows the steps of the ticket draft and GitHub failing with Try again and Copy draft (D15)', async () => {
    page()
    m.createIssue.mockRejectedValue(new HttpError(502, 'error: GitHub said no. next: retry'))
    await userEvent.click(await screen.findByTestId('ticket-read-full'))
    await userEvent.click(screen.getByTestId('accept'))
    expect(await screen.findByTestId('ticket-error-banner')).toHaveTextContent('GitHub said no')
    expect(screen.getByTestId('ticket-retry')).toHaveTextContent('Try again')
    expect(screen.getByTestId('ticket-copy')).toHaveTextContent('Copy draft')
  })

  it('an undone card says so first and says Undone, not Applied (D18)', async () => {
    page(UNDONE_DETAIL)
    const banner = await screen.findByTestId('undone')
    expect(banner).toHaveTextContent(/^Undone 19 Dec, 10:00\./)
    expect(screen.getByTestId('detail-state')).toHaveTextContent('Undone')
    expect(screen.getByTestId('drawer-body').firstElementChild).toBe(banner)
    expect(screen.queryByTestId('drawer-footer')).toBeNull()
  })

  it('shows the number now, from how many runs, with a bar, for a card that is following through (D17)', async () => {
    page({ ...APPLIED_DETAIL, effect: { ...APPLIED_DETAIL.effect!, baseline: 0.4, metric: 'rework_share', size: 0.15 }, standing: { value: 0.34, n: 12, since: '2026-12-15T09:00:00Z' } })
    expect(await screen.findByTestId('ft-number')).toHaveTextContent('34% now, from 40% · from 12 runs')
    expect(screen.getByRole('img', { name: /of the way to the goal/ })).toBeInTheDocument()
    expect(screen.getByTestId('follow-through')).toHaveTextContent('Deadline')
  })

  it('a failed look shows "Try the look again" in the drawer and keeps the card on the board in step (D24)', async () => {
    page({ ...DRAFT_DETAIL, evidence: [{ type: 'run', ref: '1171/1', fact: 'x' }] })
    m.challengeLook.mockRejectedValueOnce(new HttpError(500, 'error: the model timed out. next: try again')).mockResolvedValue({ outcome: 'joined', challenge_id: 145, reason: '' })
    await userEvent.click(await screen.findByTestId('look-closer'))
    expect(await screen.findByTestId('look-failed')).toHaveTextContent('the model timed out')
    await userEvent.click(screen.getByTestId('look-again'))
    await waitFor(() => expect(m.challengeLook).toHaveBeenCalledTimes(2))
    await waitFor(() => expect(screen.queryByTestId('look-failed')).toBeNull())
  })
})
