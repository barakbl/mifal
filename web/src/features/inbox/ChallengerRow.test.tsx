import { screen, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { beforeEach, describe, expect, it, vi } from 'vitest'
import { inboxFactCheck, inboxOwner, inboxRetired, inboxYourCall } from '@/features/challenger/screensFixtures'
import { renderWithProviders } from '@/features/runs/testUtils'
import { api, HttpError } from '@/lib/api/client'
import { InboxRow } from './InboxRow'

vi.mock('@/lib/api/client', async (orig) => {
  const mod = await orig<typeof import('@/lib/api/client')>()
  return { ...mod, api: { undoChallengeAction: vi.fn(), dismissChallenge: vi.fn(), undoChallenge: vi.fn() } }
})
const undoAction = api.undoChallengeAction as unknown as ReturnType<typeof vi.fn>
const dismiss = api.dismissChallenge as unknown as ReturnType<typeof vi.fn>

const NOW = Date.parse('2026-12-20T12:00:00Z')
const row = (item: Parameters<typeof InboxRow>[0]['item']) => renderWithProviders(<ul><InboxRow item={item} now={NOW} onRun={vi.fn()} /></ul>)

beforeEach(() => vi.resetAllMocks())

describe('Challenger items of the Inbox', () => {
  it('a look that asks: the count, and the action opens the page of the card', () => {
    const base = inboxYourCall(NOW)
    row({ ...base, id: 'r145', link: '/r/alpha/challenger/145', challenger: { ...base.challenger!, look: 'requests', request_count: 2 } })
    const r = screen.getByTestId('inbox-row')
    expect(r).toHaveAttribute('data-look', 'requests')
    expect(within(r).getByTestId('inbox-kind')).toHaveTextContent('The Challenger asks')
    expect(within(r).getByTestId('inbox-requests')).toHaveTextContent('2 requests wait')
    expect(within(r).getByTestId('inbox-action')).toHaveAttribute('href', '/r/alpha/challenger/145')
    expect(within(r).getByTestId('inbox-action')).toHaveTextContent('Open the card')
  })

  it('a fact check that waits: the sentence, and Read the script opens the card page', () => {
    row(inboxFactCheck(NOW))
    const r = screen.getByTestId('inbox-row')
    expect(r).toHaveAttribute('data-look', 'fact_check_approval')
    expect(within(r).getByTestId('inbox-kind')).toHaveTextContent('Fact check to allow')
    expect(within(r).getByTestId('inbox-summary')).toHaveTextContent('The merge check timeout is still 1200 seconds.')
    expect(within(r).getByTestId('inbox-action')).toHaveTextContent('Read the script')
    expect(within(r).getByTestId('inbox-action')).toHaveAttribute('href', '/r/alpha/challenger/145')
    expect(within(r).queryByTestId('challenger-dismiss')).toBeNull()
  })

  it('your call: the question, the claim, the chips, and Read and decide opens the card', () => {
    row(inboxYourCall(NOW))
    const r = screen.getByTestId('inbox-row')
    expect(r).toHaveAttribute('data-look', 'your_call')
    expect(within(r).getByTestId('inbox-kind')).toHaveTextContent('Your call')
    expect(within(r).getByTestId('inbox-number')).toHaveTextContent('ch-0145')
    expect(within(r).getByTestId('inbox-title')).toHaveTextContent('Do web tickets need a second code round')
    expect(within(r).getByTestId('inbox-summary')).toHaveTextContent('Planner names the matching type file')
    expect(within(r).getByTestId('chip-evidence')).toHaveTextContent('Data')
    expect(within(r).getByTestId('chip-cost')).toHaveTextContent('$38.40 a week')
    expect(within(r).getByTestId('inbox-waiting')).toHaveTextContent('waiting 4 d')
    expect(within(r).getByTestId('inbox-action')).toHaveTextContent('Read and decide')
    expect(within(r).getByTestId('inbox-action')).toHaveAttribute('href', '/r/alpha/challenger?open=145')
  })

  it('Dismiss… needs a reason, sends it, and shows a refusal on the row', async () => {
    dismiss.mockRejectedValueOnce(new HttpError(422, 'error: a dismissal needs a reason. next: say why', {})).mockResolvedValue({})
    row(inboxYourCall(NOW))
    await userEvent.click(screen.getByTestId('challenger-dismiss'))
    const submit = screen.getByRole('button', { name: 'Dismiss' })
    expect(submit).toBeDisabled() // empty reason
    await userEvent.type(screen.getByTestId('challenger-dismiss-reason'), 'already decided')
    await userEvent.click(submit)
    expect(await screen.findByTestId('inbox-error')).toHaveTextContent('error: a dismissal needs a reason')
    await userEvent.click(screen.getByRole('button', { name: 'Dismiss' }))
    expect(dismiss).toHaveBeenLastCalledWith('alpha', 145, 'already decided')
  })

  it('owner card: the case chips, the count, the ruling hint and See the cases', () => {
    row(inboxOwner(NOW))
    const r = screen.getByTestId('inbox-row')
    expect(within(r).getByTestId('inbox-kind')).toHaveTextContent('About you')
    expect(within(r).getByTestId('owner-cases')).toHaveTextContent('#1102')
    expect(within(r).getByTestId('owner-cases')).toHaveTextContent('4 cases in 30 days')
    expect(r).toHaveTextContent('Dismiss with a reason and it becomes a ruling.')
    expect(within(r).getByTestId('inbox-action')).toHaveTextContent('See the cases')
    expect(within(r).getByTestId('inbox-action')).toHaveAttribute('href', '/r/alpha/challenger?open=141')
    expect(within(r).getByTestId('challenger-dismiss')).toBeInTheDocument()
  })

  it('retired note: the quoted title, the reason, Undo with its date; Undo puts the note back', async () => {
    undoAction.mockResolvedValue({ undone: true, event: 9, action: 'retire_note', note: 'n' })
    row(inboxRetired(NOW))
    const r = screen.getByTestId('inbox-row')
    expect(within(r).getByTestId('inbox-kind')).toHaveTextContent('Note retired by the Challenger')
    expect(within(r).getByTestId('inbox-title')).toHaveTextContent('“eifo deploys need the VM restarted”')
    expect(within(r).getByTestId('inbox-summary')).toHaveTextContent('Its fact check flipped')
    expect(within(r).getByTestId('inbox-until')).toHaveTextContent('until 24 Dec')
    await userEvent.click(within(r).getByTestId('inbox-undo'))
    expect(undoAction).toHaveBeenCalledWith('alpha', 9)
    expect(await within(r).findByTestId('inbox-result')).toHaveTextContent('Undone. The note “eifo deploys need the VM restarted” is back.')
  })

  it('retired note: a 409 shows its reason and keeps Undo', async () => {
    undoAction.mockRejectedValue(new HttpError(409, 'error: the note changed on 19 Dec. next: nothing to do', {}))
    row(inboxRetired(NOW))
    await userEvent.click(screen.getByTestId('inbox-undo'))
    expect(await screen.findByTestId('inbox-error')).toHaveTextContent('the note changed on 19 Dec')
    expect(screen.getByTestId('inbox-undo')).toBeEnabled()
  })
})
