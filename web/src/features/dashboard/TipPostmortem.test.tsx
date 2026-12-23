import { screen, waitFor, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { beforeEach, describe, expect, it, vi } from 'vitest'
import { renderWithProviders } from '@/features/runs/testUtils'
import { api } from '@/lib/api/client'
import { TipPostmortem } from './TipPostmortem'
import { makePostmortem, makeTipReport, makeTipRow } from './tipFixtures'
import { effectText } from './tipLib'

vi.mock('@/lib/api/client', async (orig) => {
  const mod = await orig<typeof import('@/lib/api/client')>()
  return {
    ...mod,
    api: {
      getTipReport: vi.fn(), setTipCorrection: vi.fn(), takeBackTipCorrection: vi.fn(), writePostmortem: vi.fn(),
      decideTipRule: vi.fn(), removeTipRule: vi.fn(),
    },
  }
})
const m = (f: unknown) => f as ReturnType<typeof vi.fn>

const show = () => renderWithProviders(<TipPostmortem repo="test" from="2026-12-01T00:00:00Z" to="2026-12-22T00:00:00Z" tz="UTC" />)

beforeEach(() => vi.resetAllMocks())

describe('TipPostmortem: the verdicts', () => {
  it('shows the tip and why, what ran, each round with its cause, and the verdict with its reason', async () => {
    m(api.getTipReport).mockResolvedValue(makeTipReport())
    show()
    const row = await screen.findByTestId('tip-row')
    expect(within(row).getByTestId('tip-tip')).toHaveTextContent('Tip: sonnet · medium — local change in one file')
    expect(within(row).getByTestId('tip-ran')).toHaveTextContent('Ran: sonnet · medium · 2 rounds count')
    const rounds = within(row).getAllByTestId('tip-round')
    expect(rounds[1]).toHaveTextContent('Round 2: Run tests: the test check failed')
    expect(rounds[2]).toHaveTextContent('(does not count)')
    expect(within(row).getByTestId('tip-verdict')).toHaveTextContent('Right')
    expect(within(row).getByTestId('tip-reason')).toHaveTextContent('needed 2 rounds')
    expect(screen.getByTestId('tip-count-right')).toHaveTextContent('1')
  })

  it('says there is nothing to judge yet', async () => {
    m(api.getTipReport).mockResolvedValue(makeTipReport({ rows: [], counts: { too_low: 0, too_high: 0, right: 0, cant_tell: 0 } }))
    show()
    expect(await screen.findByTestId('tip-empty')).toHaveTextContent('No finished run with a Planner tip')
    expect(screen.getByTestId('pm-write-button')).toBeDisabled()
  })

  it('shows a failed read with a retry', async () => {
    const user = userEvent.setup()
    m(api.getTipReport).mockRejectedValueOnce(new Error('boom')).mockResolvedValue(makeTipReport())
    show()
    expect(await screen.findByTestId('tip-error')).toHaveTextContent('boom')
    await user.click(screen.getByRole('button', { name: /try again/i }))
    expect(await screen.findByTestId('tip-row')).toBeInTheDocument()
  })

  it('keeps the newest ten and shows the rest on request', async () => {
    const user = userEvent.setup()
    const rows = Array.from({ length: 12 }, (_, i) => makeTipRow({ ref: `${i + 1}/1`, ticket: String(i + 1) }))
    m(api.getTipReport).mockResolvedValue(makeTipReport({ rows }))
    show()
    expect(await screen.findAllByTestId('tip-row')).toHaveLength(10)
    await user.click(screen.getByTestId('tip-show-all'))
    expect(screen.getAllByTestId('tip-row')).toHaveLength(12)
  })
})

describe('TipPostmortem: the owner corrects a verdict', () => {
  it('saves a verdict and a note, shows it over the rule, and takes it back', async () => {
    const user = userEvent.setup()
    m(api.getTipReport).mockResolvedValue(makeTipReport({ rows: [makeTipRow({ rule_verdict: 'too_low', verdict: 'too_low' })] }))
    m(api.setTipCorrection).mockResolvedValue({ verdict: 'right', note: 'unclear', at: 't' })
    show()
    await user.click(await screen.findByTestId('tip-correct'))
    await user.selectOptions(screen.getByTestId('tip-correction-verdict'), 'right')
    await user.type(screen.getByTestId('tip-correction-note'), 'the ticket was unclear, not hard')
    m(api.getTipReport).mockResolvedValue(makeTipReport({ rows: [makeTipRow({ rule_verdict: 'too_low', verdict: 'right', correction: { verdict: 'right', note: 'the ticket was unclear, not hard', at: 't' } })] }))
    await user.click(screen.getByTestId('tip-correction-save'))
    expect(api.setTipCorrection).toHaveBeenCalledWith('test', '12', 1, 'right', 'the ticket was unclear, not hard')
    expect(await screen.findByTestId('tip-corrected')).toHaveTextContent('You corrected it to Right. The rule said Too low.')
    expect(screen.getByTestId('tip-verdict')).toHaveTextContent('Right')

    m(api.takeBackTipCorrection).mockResolvedValue(undefined)
    m(api.getTipReport).mockResolvedValue(makeTipReport({ rows: [makeTipRow({ rule_verdict: 'too_low', verdict: 'too_low' })] }))
    await user.click(screen.getByTestId('tip-take-back'))
    expect(api.takeBackTipCorrection).toHaveBeenCalledWith('test', '12', 1)
    await waitFor(() => expect(screen.queryByTestId('tip-corrected')).toBeNull())
    expect(screen.getByTestId('tip-verdict')).toHaveTextContent('Too low')
  })

  it('shows a failure to save', async () => {
    const user = userEvent.setup()
    m(api.getTipReport).mockResolvedValue(makeTipReport())
    m(api.setTipCorrection).mockRejectedValue(new Error('nope'))
    show()
    await user.click(await screen.findByTestId('tip-correct'))
    await user.click(screen.getByTestId('tip-correction-save'))
    expect(await screen.findByTestId('tip-correction-error')).toHaveTextContent('nope')
  })
})

describe('TipPostmortem: writing', () => {
  it('shows the cost before, can not be pressed twice while it writes, and shows the real cost after', async () => {
    const user = userEvent.setup()
    m(api.getTipReport).mockResolvedValue(makeTipReport())
    let finish: (v: unknown) => void = () => {}
    m(api.writePostmortem).mockReturnValue(new Promise((res) => { finish = res }))
    show()
    const button = await screen.findByTestId('pm-write-button')
    expect(button).toHaveTextContent('Write post-mortem (about $0.12)')
    await user.click(button)
    await user.click(button)
    expect(api.writePostmortem).toHaveBeenCalledTimes(1)
    expect(api.writePostmortem).toHaveBeenCalledWith('test', { from: '2026-12-01T00:00:00Z', to: '2026-12-22T00:00:00Z', tz: 'UTC' })
    expect(button).toBeDisabled()
    expect(button).toHaveTextContent('Writing the post-mortem…')
    const pm = makePostmortem()
    m(api.getTipReport).mockResolvedValue(makeTipReport({ postmortems: [pm] }))
    finish(pm)
    expect(await screen.findByTestId('postmortem')).toBeInTheDocument()
    expect(screen.getByTestId('pm-cost-line')).toHaveTextContent('It cost $0.07; the estimate was $0.12.')
    await waitFor(() => expect(button).toBeEnabled())
  })

  it('shows a failure with a retry', async () => {
    const user = userEvent.setup()
    m(api.getTipReport).mockResolvedValue(makeTipReport())
    m(api.writePostmortem).mockRejectedValueOnce(new Error('error: the agent failed. next: press the button again')).mockResolvedValue(makePostmortem())
    show()
    await user.click(await screen.findByTestId('pm-write-button'))
    expect(await screen.findByTestId('pm-failed')).toHaveTextContent('the agent failed')
    const retry = screen.getByTestId('pm-write-button')
    expect(retry).toHaveTextContent('Try again (about $0.12)')
    await user.click(retry)
    await waitFor(() => expect(api.writePostmortem).toHaveBeenCalledTimes(2))
    await waitFor(() => expect(screen.queryByTestId('pm-failed')).toBeNull())
  })

  it('is disabled while the server says one is writing', async () => {
    m(api.getTipReport).mockResolvedValue(makeTipReport({ running: true }))
    show()
    expect(await screen.findByTestId('pm-write-button')).toBeDisabled()
  })

  it('shows the four answers, the dropped patterns and a rule with its numbers', async () => {
    m(api.getTipReport).mockResolvedValue(makeTipReport({ postmortems: [makePostmortem()] }))
    show()
    expect(await screen.findByTestId('pm-answer-1')).toHaveTextContent('Not enough runs yet')
    expect(screen.getByTestId('pm-pattern')).toHaveTextContent('Easy tips with failing checks (Too low: 1/1, 2/1, 3/1)')
    expect(screen.getByTestId('pm-dropped')).toHaveTextContent('2 patterns were dropped')
    expect(screen.getByTestId('pm-dropped-rules')).toHaveTextContent('1 proposed rule was dropped')
    expect(screen.getByTestId('pm-rule-numbers')).toHaveTextContent('Covers 2 of the 5 wrong tips')
    expect(screen.getByTestId('pm-rule-numbers')).toHaveTextContent('1 right tip has the same trait and would now be called wrong (5/1)')
    expect(screen.getByTestId('pm-next')).toHaveTextContent('Compare for longer')
    expect(screen.getByTestId('pm-meta')).toHaveTextContent('cost $0.07 (estimated $0.12)')
  })

  it('opens an earlier post-mortem again', async () => {
    const user = userEvent.setup()
    const newer = makePostmortem({ id: 'aaaaaaaaaa', answer_1: 'NEWER' })
    const older = makePostmortem({ id: 'bbbbbbbbbb', answer_1: 'OLDER', created_at: '2026-12-10T09:00:00+00:00' })
    m(api.getTipReport).mockResolvedValue(makeTipReport({ postmortems: [newer, older] }))
    show()
    expect(await screen.findByTestId('pm-answer-1')).toHaveTextContent('NEWER')
    await user.selectOptions(screen.getByTestId('pm-open'), 'bbbbbbbbbb')
    expect(screen.getByTestId('pm-answer-1')).toHaveTextContent('OLDER')
  })
})

describe('TipPostmortem: the rules', () => {
  it('accepts a rule with the owner’s edit, rejects another, and nothing is accepted before', async () => {
    const user = userEvent.setup()
    const pm = makePostmortem({ rules: [
      { ...makePostmortem().rules[0] },
      { ...makePostmortem().rules[0], text: 'Second rule' },
    ] })
    m(api.getTipReport).mockResolvedValue(makeTipReport({ postmortems: [pm] }))
    m(api.decideTipRule).mockResolvedValue(pm)
    show()
    const [first, second] = await screen.findAllByTestId('pm-rule')
    expect(api.decideTipRule).not.toHaveBeenCalled()
    await user.click(within(first).getByTestId('pm-rule-edit'))
    const text = within(first).getByTestId('pm-rule-text')
    await user.clear(text)
    await user.type(text, 'Call it hard when two checks fail')
    await user.click(within(first).getByTestId('pm-rule-accept'))
    expect(api.decideTipRule).toHaveBeenCalledWith('test', 'abcdef0123', 0, 'accept', 'Call it hard when two checks fail')
    await user.click(within(second).getByTestId('pm-rule-reject'))
    expect(api.decideTipRule).toHaveBeenCalledWith('test', 'abcdef0123', 1, 'reject', undefined)
  })

  it('shows the stored state after a 409 (the rule was decided already)', async () => {
    const user = userEvent.setup()
    const open = makePostmortem()
    const decided = makePostmortem({ rules: [{ ...open.rules[0], state: 'accepted' }] })
    m(api.getTipReport).mockResolvedValueOnce(makeTipReport({ postmortems: [open] })).mockResolvedValue(makeTipReport({ postmortems: [decided] }))
    m(api.decideTipRule).mockRejectedValue(new Error('error: this rule was already accepted. next: reload the page'))
    show()
    await user.click(await screen.findByTestId('pm-rule-accept'))
    expect(await screen.findByTestId('pm-rule-state')).toHaveTextContent('Accepted')
  })

  it('does not offer Accept as a decided rule, and blocks Accept at ten rules', async () => {
    const rules = Array.from({ length: 10 }, (_, i) => ({ id: `0000000${i}`.slice(-8), text: `Rule ${i}`, pattern: '', accepted_at: 't', postmortem: null }))
    m(api.getTipReport).mockResolvedValue(makeTipReport({ postmortems: [makePostmortem()], rules }))
    show()
    expect(await screen.findByTestId('pm-rule-accept')).toBeDisabled()
    expect(screen.getByTestId('pm-rule-full')).toHaveTextContent('10 rules')
    expect(screen.getByTestId('tip-rules')).toHaveTextContent('10 of 10')
  })

  it('lists the accepted rules with what they did, and removes one', async () => {
    const user = userEvent.setup()
    const rules = [
      { id: 'aaaaaaa1', text: 'Rule that helped', pattern: 'p', accepted_at: 't', postmortem: null },
      { id: 'aaaaaaa2', text: 'Rule that did not', pattern: '', accepted_at: 't', postmortem: null },
    ]
    const effects = [
      { rule_id: 'aaaaaaa1', status: 'helped' as const, before_runs: 6, after_runs: 7, before_share: 0.5, after_share: 0.86 },
      { rule_id: 'aaaaaaa2', status: 'did_not_help' as const, before_runs: 6, after_runs: 6, before_share: 0.5, after_share: 0.33 },
    ]
    m(api.getTipReport).mockResolvedValue(makeTipReport({ rules, rule_effects: effects }))
    m(api.removeTipRule).mockResolvedValue(undefined)
    show()
    const items = await screen.findAllByTestId('tip-rule')
    expect(within(items[0]).getByTestId('tip-rule-effect')).toHaveTextContent('It helped: right tips: 50% before (6 runs), 86% after (7 runs).')
    expect(within(items[1]).getByTestId('tip-rule-effect')).toHaveTextContent('It did not help')
    await user.click(within(items[1]).getByTestId('tip-rule-remove'))
    expect(api.removeTipRule).toHaveBeenCalledWith('test', 'aaaaaaa2')
  })

  it('says when there are too few runs to judge a rule', () => {
    expect(effectText(undefined)).toMatch(/Not enough runs yet/)
    expect(effectText({ rule_id: 'x', status: 'not_enough', before_runs: 2, after_runs: 1, before_share: null, after_share: null })).toContain('2 before, 1 after')
  })
})
