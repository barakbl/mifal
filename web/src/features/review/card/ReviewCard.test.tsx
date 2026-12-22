import { screen, waitFor, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { beforeEach, describe, expect, it, vi } from 'vitest'
import { makeItem } from '@/features/inbox/fixtures'
import { renderWithProviders } from '@/features/runs/testUtils'
import { api, HttpError } from '@/lib/api/client'
import type { AttentionItem, CoderModelPreset } from '@/lib/api/types'
import { ReviewCard } from './ReviewCard'

vi.mock('@/lib/api/client', async (orig) => {
  const mod = await orig<typeof import('@/lib/api/client')>()
  return { ...mod, api: { getCoderModelPreset: vi.fn(), getModelEstimate: vi.fn() } }
})
const m = api as unknown as Record<string, ReturnType<typeof vi.fn>>

const history = { from_usd: 0.72, to_usd: 3.14, basis: 'history' as const, from_samples: 30, to_samples: 30, cheaper: false }
const preset = (over: Partial<CoderModelPreset> = {}): CoderModelPreset => ({
  preset: { model: 'opus', effort: 'high' }, why: 'The same finding came back twice on Sonnet.', current: { model: 'sonnet', effort: 'medium' }, estimate: history, ...over,
})
const item = (over: Partial<AttentionItem> = {}): AttentionItem => makeItem({
  id: 'mg', kind: 'manager', action: 'manager_apply', issue_number: 7, problem_key: 'k1', summary: 'The Coder fixed half of it.', cause: 'skill',
  usual_choice: 'You picked Merge anyway in 3 of the last 4', forecast: 'Expect within 20 min: the PR is updated',
  options: [
    { index: 0, label: 'Merge anyway', why: 'Ship it as it is.', action: 'merge', recommended: false },
    { index: 1, label: 'Send back to the Coder', why: 'One more round.', action: 'send_back', recommended: true, note: 'Handle the empty list.', bad: ['Costs a round'] },
  ],
  ...over,
})
const setup = (it: AttentionItem, onOption = vi.fn(), onSend = vi.fn().mockResolvedValue(undefined)) => {
  renderWithProviders(<ReviewCard item={it} onOption={onOption} onSend={onSend} />)
  return { onOption, onSend }
}

beforeEach(() => {
  vi.resetAllMocks()
  m.getCoderModelPreset.mockResolvedValue(preset())
  m.getModelEstimate.mockResolvedValue({ ...history, from_usd: 0.72, to_usd: 0.9 })
})

describe('ReviewCard', () => {
  it('shows what happened, why it is stuck, the options and the usual choice, in that order', async () => {
    setup(item())
    const card = screen.getByTestId('review-card')
    const order = ['review-card-summary', 'review-card-cause', 'manager-options', 'review-card-usual'].map((id) => within(card).getByTestId(id))
    for (let i = 1; i < order.length; i++) expect(order[i - 1].compareDocumentPosition(order[i]) & Node.DOCUMENT_POSITION_FOLLOWING).toBeTruthy()
    expect(order[1]).toHaveTextContent('Needs a stronger Coder')
    expect(order[3]).toHaveTextContent('You picked Merge anyway in 3 of the last 4')
    expect(within(card).getAllByTestId('manager-option')[1]).toHaveAttribute('data-recommended', 'true')
    expect(within(card).getByTestId('manager-forecast')).toHaveTextContent('Expect within 20 min')
    for (const b of within(card).getAllByTestId('manager-option')) expect(b.className).toContain('min-h-11')
  })

  it('shows no hint without usual_choice and no chip for an unknown cause', () => {
    setup(item({ usual_choice: null, cause: 'other' }))
    expect(screen.queryByTestId('review-card-usual')).toBeNull()
    expect(screen.queryByTestId('review-card-cause')).toBeNull()
  })

  it('clamps a long analysis and More opens it', async () => {
    setup(item({ summary: 'x'.repeat(400) }))
    const text = screen.getByTestId('review-card-summary')
    expect(text.className).toContain('line-clamp-3')
    await userEvent.click(screen.getByRole('button', { name: 'More' }))
    expect(text.className).not.toContain('line-clamp-3')
    expect(screen.getByRole('button', { name: 'Less' })).toHaveAttribute('aria-expanded', 'true')
  })

  it('has no More for a short analysis', () => {
    setup(item())
    expect(screen.queryByTestId('review-card-more')).toBeNull()
  })

  it('an option without the send-back part calls onOption with its index', async () => {
    const { onOption } = setup(item())
    await userEvent.click(screen.getByRole('button', { name: 'Merge anyway for #7' }))
    expect(onOption).toHaveBeenCalledWith(0)
  })

  it('applies the send_back option as before when no "not done" review waits (409)', async () => {
    m.getCoderModelPreset.mockRejectedValue(new HttpError(409, 'not waiting'))
    const { onOption } = setup(item())
    await waitFor(() => expect(m.getCoderModelPreset).toHaveBeenCalled())
    await userEvent.click(screen.getByRole('button', { name: 'Send back to the Coder for #7' }))
    expect(onOption).toHaveBeenCalledWith(1)
    expect(screen.queryByTestId('review-card-send')).toBeNull()
  })
})

describe('Send back before the preset is known', () => {
  it('while the preset loads the option is disabled, says so, and sends nothing', async () => {
    m.getCoderModelPreset.mockReturnValue(new Promise(() => undefined))
    const { onOption } = setup(item())
    const btn = screen.getByRole('button', { name: 'Send back to the Coder for #7' })
    expect(btn).toBeDisabled()
    expect(screen.getByTestId('manager-option-loading')).toHaveTextContent(/loading/i)
    await userEvent.click(btn)
    expect(onOption).not.toHaveBeenCalled()
  })

  it('after a failure other than 409 the click opens the panel with its error and Retry, and sends nothing', async () => {
    m.getCoderModelPreset.mockRejectedValue(new HttpError(500, 'boom'))
    const { onOption } = setup(item())
    await waitFor(() => expect(screen.queryByTestId('manager-option-loading')).toBeNull())
    await userEvent.click(screen.getByRole('button', { name: 'Send back to the Coder for #7' }))
    expect(await screen.findByTestId('review-card-send-error')).toBeInTheDocument()
    expect(screen.getByRole('button', { name: /retry/i })).toBeInTheDocument()
    expect(onOption).not.toHaveBeenCalled()
  })
})

describe('Send back to the Coder', () => {
  const open = async (it = item()) => {
    const ctl = setup(it)
    await userEvent.click(await screen.findByRole('button', { name: 'Send back to the Coder for #7', expanded: false }))
    await screen.findByTestId('review-card-send')
    return ctl
  }

  it('is preset from the API: note, model, effort, why and the estimate', async () => {
    await open()
    expect(screen.getByTestId('review-card-note')).toHaveValue('Handle the empty list.')
    expect(screen.getByTestId('review-card-model-opus')).toBeChecked()
    expect(screen.getByTestId('review-card-effort')).toHaveValue('high')
    expect(screen.getByTestId('review-card-why')).toHaveTextContent('The same finding came back twice')
    expect(screen.getByTestId('review-card-estimate')).toHaveTextContent('About $0.7 a round now; about $3.1 with Opus, High (from your last 30 Coder steps)')
    expect(m.getModelEstimate).not.toHaveBeenCalled()
  })

  it('changing the model asks for a new estimate and shows it', async () => {
    await open()
    await userEvent.click(screen.getByTestId('review-card-model-sonnet'))
    await waitFor(() => expect(m.getModelEstimate).toHaveBeenCalledWith('widgets', 7, 'sonnet', 'high'))
    await waitFor(() => expect(screen.getByTestId('review-card-estimate')).toHaveTextContent('about $0.9 with Sonnet, High'))
  })

  it('says "rough: price ratio" with few samples', async () => {
    m.getCoderModelPreset.mockResolvedValue(preset({ estimate: { ...history, basis: 'price_ratio', from_samples: 2 } }))
    await open()
    expect(screen.getByTestId('review-card-estimate')).toHaveTextContent('rough: price ratio')
  })

  it('Send answers coder with the edited note, the model and the effort', async () => {
    const { onSend } = await open()
    const note = screen.getByTestId('review-card-note')
    await userEvent.clear(note)
    await userEvent.type(note, 'Also handle null')
    await userEvent.selectOptions(screen.getByTestId('review-card-effort'), 'xhigh')
    await userEvent.click(screen.getByTestId('review-card-send-button'))
    expect(onSend).toHaveBeenCalledWith({ answers: ['coder'], note: 'Also handle null', model: 'opus', effort: 'xhigh' })
  })

  it('shows the error when Send fails and keeps the form', async () => {
    const onSend = vi.fn().mockRejectedValue(new Error('The run moved on.'))
    setup(item(), vi.fn(), onSend)
    await userEvent.click(await screen.findByRole('button', { name: 'Send back to the Coder for #7' }))
    await userEvent.click(await screen.findByTestId('review-card-send-button'))
    expect(await screen.findByTestId('review-card-send-failed')).toHaveTextContent('The run moved on.')
    expect(screen.getByTestId('review-card-send')).toBeInTheDocument()
  })
})
