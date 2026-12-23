import { act, screen, waitFor, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { useState } from 'react'
import { beforeEach, describe, expect, it, vi } from 'vitest'
import { makeList, makeRepo, renderApp, stubMatchMedia } from '@/features/repos/testUtils'
import { ModelChangeLine } from '@/features/runs/StepSections'
import { api } from '@/lib/api/client'
import type { CoderTip, IssueModel, ModelEstimate } from '@/lib/api/types'
import { CardModelChip, ModelChip } from './ModelChip'
import { ModelEffortSheet } from './ModelEffortSheet'
import { effortStops, modelStops, settingText } from './lib'
import { ModelSlider } from './ModelSlider'

vi.mock('sonner', () => ({ toast: { success: vi.fn(), error: vi.fn() } }))
vi.mock('@/lib/api/client', async (orig) => {
  const mod = await orig<typeof import('@/lib/api/client')>()
  return { ...mod, api: { listRepos: vi.fn(), getIssueModel: vi.fn(), setIssueModel: vi.fn(), getModelEstimate: vi.fn() } }
})
const m = api as unknown as Record<string, ReturnType<typeof vi.fn>>
const at = { path: '/r/widgets', route: '/r/:repo' }

const DEFAULT: IssueModel = { model: null, effort: null, effective_model: 'sonnet', effective_effort: 'medium', default_model: 'sonnet', default_effort: 'medium' }
const HISTORY: ModelEstimate = { from_usd: 0.9, to_usd: 4.5, basis: 'history', from_samples: 30, to_samples: 12, cheaper: false }
const TIP: CoderTip = { model: 'opus', effort: 'high', why: 'Concurrency in six files' }

beforeEach(() => {
  vi.resetAllMocks()
  stubMatchMedia()
  m.listRepos.mockResolvedValue(makeList([makeRepo()]))
  m.getIssueModel.mockResolvedValue(DEFAULT)
  m.getModelEstimate.mockResolvedValue(HISTORY)
})

function Harness({ initial = 0, onChange = () => {} }: { initial?: number; onChange?: (i: number) => void }) {
  const [v, setV] = useState(initial)
  return <ModelSlider label="Effort" testId="effort" stops={effortStops('medium')} value={v} onChange={(i) => { setV(i); onChange(i) }} />
}

describe('labels', () => {
  it('names the stops from simple to smart and shows what Default resolves to', () => {
    expect(modelStops('claude-sonnet-5-5').map((s) => s.label)).toEqual(['Default (Sonnet)', 'Sonnet', 'Opus'])
    expect(effortStops('medium').map((s) => s.label)).toEqual(['Default (Medium)', 'Low', 'Medium', 'High', 'X-high', 'Max'])
    expect(settingText('claude-opus-5-5', 'high')).toBe('Opus · high')
  })
})

describe('ModelSlider', () => {
  it('is a slider with the value text, the label above the thumb and arrow, Home and End keys', async () => {
    const onChange = vi.fn()
    renderApp(<Harness onChange={onChange} />)
    const slider = screen.getByRole('slider', { name: 'Effort' })
    expect(slider).toHaveAttribute('aria-valuemin', '0')
    expect(slider).toHaveAttribute('aria-valuemax', '5')
    expect(slider).toHaveAttribute('aria-valuenow', '0')
    expect(slider).toHaveAttribute('aria-valuetext', 'Default (Medium)')
    expect(screen.getByTestId('effort-value')).toHaveTextContent('Default (Medium)')
    slider.focus()
    await userEvent.keyboard('{ArrowRight}')
    expect(slider).toHaveAttribute('aria-valuetext', 'Low')
    expect(screen.getByTestId('effort-value')).toHaveTextContent('Low')
    await userEvent.keyboard('{End}')
    expect(slider).toHaveAttribute('aria-valuetext', 'Max')
    await userEvent.keyboard('{ArrowRight}') // stays on the last stop
    expect(slider).toHaveAttribute('aria-valuenow', '5')
    await userEvent.keyboard('{ArrowLeft}{ArrowLeft}')
    expect(slider).toHaveAttribute('aria-valuetext', 'High')
    await userEvent.keyboard('{Home}')
    expect(slider).toHaveAttribute('aria-valuenow', '0')
    expect(onChange).toHaveBeenLastCalledWith(0)
  })

  it('does not move when it is disabled', async () => {
    const onChange = vi.fn()
    renderApp(<ModelSlider label="Model" testId="model" stops={modelStops('sonnet')} value={1} onChange={onChange} disabled />)
    await userEvent.type(screen.getByRole('slider'), '{ArrowRight}')
    expect(onChange).not.toHaveBeenCalled()
  })
})

describe('ModelEffortSheet', () => {
  it('opens on the current setting with the two sliders', async () => {
    m.getIssueModel.mockResolvedValue({ ...DEFAULT, model: 'opus', effort: 'high', effective_model: 'opus', effective_effort: 'high' })
    renderApp(<ModelEffortSheet number={7} open onOpenChange={() => {}} />, at)
    const model = await screen.findByRole('slider', { name: 'Model' })
    expect(model).toHaveAttribute('aria-valuetext', 'Opus')
    expect(screen.getByRole('slider', { name: 'Effort' })).toHaveAttribute('aria-valuetext', 'High')
    expect(screen.queryByTestId('model-use-tip')).not.toBeInTheDocument() // no tip, no button
    expect(screen.getByTestId('model-save')).toBeDisabled() // nothing changed
  })

  it('asks to confirm with from, to and the price; Cancel changes nothing', async () => {
    const onOpenChange = vi.fn()
    renderApp(<ModelEffortSheet number={7} open onOpenChange={onOpenChange} />, at)
    const model = await screen.findByRole('slider', { name: 'Model' })
    model.focus()
    await userEvent.keyboard('{End}')
    const effort = screen.getByRole('slider', { name: 'Effort' })
    effort.focus()
    await userEvent.keyboard('{ArrowRight}{ArrowRight}{ArrowRight}') // Default -> Low -> Medium -> High
    await userEvent.click(screen.getByTestId('model-save'))
    expect(m.setIssueModel).not.toHaveBeenCalled() // nothing changes before the confirmation
    expect(await screen.findByTestId('model-confirm-change')).toHaveTextContent('from Sonnet · medium to Opus · high')
    await waitFor(() => expect(screen.getByTestId('model-confirm-estimate')).toHaveTextContent(
      'Coder ≈ $0.90 → ≈ $4.50 per round (average of the last 30 Coder steps on Sonnet · medium vs Opus · high)'))
    expect(m.getModelEstimate).toHaveBeenCalledWith('widgets', 7, 'opus', 'high')
    expect(screen.getByTestId('model-confirm')).toHaveTextContent('the step running now finishes on its model')
    await userEvent.click(screen.getByTestId('model-confirm-back'))
    await userEvent.click(screen.getByTestId('model-cancel'))
    expect(m.setIssueModel).not.toHaveBeenCalled()
    expect(onOpenChange).toHaveBeenCalledWith(false)
  })

  it('saves on Confirm and closes', async () => {
    m.setIssueModel.mockResolvedValue({ ...DEFAULT, model: 'opus', effective_model: 'opus' })
    const onOpenChange = vi.fn()
    renderApp(<ModelEffortSheet number={7} open onOpenChange={onOpenChange} />, at)
    const model = await screen.findByRole('slider', { name: 'Model' })
    model.focus()
    await userEvent.keyboard('{End}')
    await userEvent.click(screen.getByTestId('model-save'))
    await userEvent.click(await screen.findByTestId('model-confirm-ok'))
    await waitFor(() => expect(m.setIssueModel).toHaveBeenCalledWith('widgets', 7, { model: 'opus', effort: null }))
    await waitFor(() => expect(onOpenChange).toHaveBeenCalledWith(false))
  })

  it('keeps Confirm disabled while the price is loading and enabled once it arrives', async () => {
    let resolve: (e: ModelEstimate) => void = () => {}
    m.getModelEstimate.mockReturnValue(new Promise<ModelEstimate>((r) => { resolve = r }))
    renderApp(<ModelEffortSheet number={7} open onOpenChange={() => {}} />, at)
    const model = await screen.findByRole('slider', { name: 'Model' })
    model.focus()
    await userEvent.keyboard('{End}')
    await userEvent.click(screen.getByTestId('model-save'))
    expect(await screen.findByTestId('model-confirm-ok')).toBeDisabled()
    act(() => resolve(HISTORY))
    await waitFor(() => expect(screen.getByTestId('model-confirm-ok')).toBeEnabled())
  })

  it('keeps Confirm enabled when the price fails, with a Retry that asks again', async () => {
    m.getModelEstimate.mockRejectedValue(new Error('boom'))
    renderApp(<ModelEffortSheet number={7} open onOpenChange={() => {}} />, at)
    const model = await screen.findByRole('slider', { name: 'Model' })
    model.focus()
    await userEvent.keyboard('{End}')
    await userEvent.click(screen.getByTestId('model-save'))
    const retry = await screen.findByTestId('model-estimate-retry')
    expect(screen.getByTestId('model-confirm-ok')).toBeEnabled()
    const calls = m.getModelEstimate.mock.calls.length
    m.getModelEstimate.mockResolvedValue(HISTORY)
    await userEvent.click(retry)
    await waitFor(() => expect(m.getModelEstimate.mock.calls.length).toBeGreaterThan(calls))
    await waitFor(() => expect(screen.getByTestId('model-confirm-estimate')).toHaveTextContent('Coder ≈ $0.90'))
  })

  it('says so when the price comes from the price ratio, and when the change is cheaper', async () => {
    m.getIssueModel.mockResolvedValue({ ...DEFAULT, model: 'opus', effective_model: 'opus', effective_effort: 'high', effort: 'high' })
    m.getModelEstimate.mockResolvedValue({ from_usd: 4.5, to_usd: 0.9, basis: 'price_ratio', from_samples: 2, to_samples: 0, cheaper: true })
    renderApp(<ModelEffortSheet number={7} open onOpenChange={() => {}} />, at)
    const model = await screen.findByRole('slider', { name: 'Model' })
    model.focus()
    await userEvent.keyboard('{Home}')
    await userEvent.click(screen.getByTestId('model-save'))
    const est = await screen.findByTestId('model-confirm-estimate')
    await waitFor(() => expect(est).toHaveTextContent('the published price ratio'))
    expect(est).toHaveTextContent('fewer than 5 Coder steps')
    expect(est).toHaveTextContent('This is a cheaper setting.')
  })

  it('says which model each number belongs to (#1349)', async () => {
    m.getIssueModel.mockResolvedValue({ ...DEFAULT, model: 'opus', effective_model: 'opus', effective_effort: 'high', effort: 'high' })
    m.getModelEstimate.mockResolvedValue({
      from_usd: 4.5, to_usd: 0.9, basis: 'history', from_samples: 7, to_samples: 9, cheaper: true,
      from_model: 'claude-opus-5-6', to_model: 'claude-sonnet-5-6',
    })
    renderApp(<ModelEffortSheet number={7} open onOpenChange={() => {}} />, at)
    const model = await screen.findByRole('slider', { name: 'Model' })
    model.focus()
    await userEvent.keyboard('{Home}')
    await userEvent.click(screen.getByTestId('model-save'))
    expect(await screen.findByTestId('model-confirm-estimate')).toHaveTextContent('Based on Opus 5.6 (7 steps) and Sonnet 5.6 (9 steps)')
  })

  it('marks the Planner tip on both sliders with its reason and "Use tip" moves both, still to be confirmed', async () => {
    renderApp(<ModelEffortSheet number={7} open onOpenChange={() => {}} tip={TIP} />, at)
    const modelTip = await screen.findByTestId('model-slider-tip')
    expect(modelTip).toHaveAttribute('aria-label', "Planner's tip: Opus")
    expect(screen.getByTestId('effort-slider-tip')).toHaveAttribute('aria-label', "Planner's tip: High")
    act(() => { (modelTip.closest('[data-hint]') as HTMLElement).focus() }) // the reason opens on focus, hover or a long press
    expect(await screen.findByText("Planner's tip: Opus. Concurrency in six files", { selector: '[data-slot="tooltip-content"]' })).toBeInTheDocument()
    await userEvent.click(screen.getByTestId('model-use-tip'))
    expect(screen.getByRole('slider', { name: 'Model' })).toHaveAttribute('aria-valuetext', 'Opus')
    expect(screen.getByRole('slider', { name: 'Effort' })).toHaveAttribute('aria-valuetext', 'High')
    expect(m.setIssueModel).not.toHaveBeenCalled() // the owner still confirms
    await userEvent.click(screen.getByTestId('model-save'))
    expect(await screen.findByTestId('model-confirm')).toBeInTheDocument()
  })
})

describe('chips', () => {
  it('the card chip shows only a ticket that is not on Default', () => {
    const { container } = renderApp(<CardModelChip model={null} effort={null} />)
    expect(container).toBeEmptyDOMElement()
    renderApp(<CardModelChip model="opus" effort="high" />)
    expect(screen.getByTestId('card-model-chip')).toHaveTextContent('Opus · high')
  })

  it('the run page chip shows what the next Coder step uses and opens the sheet', async () => {
    m.getIssueModel.mockResolvedValue({ ...DEFAULT, model: 'opus', effort: 'high', effective_model: 'opus', effective_effort: 'high' })
    renderApp(<ModelChip number={7} tip={TIP} />, at)
    const chip = await screen.findByTestId('model-chip')
    expect(chip).toHaveTextContent('Coder: Opus · high')
    expect(screen.queryByTestId('model-chip-default')).not.toBeInTheDocument()
    await userEvent.click(chip)
    expect(within(await screen.findByTestId('model-sheet')).getByTestId('model-use-tip')).toBeInTheDocument()
  })

  it('marks a chip that is on Default', async () => {
    renderApp(<ModelChip number={7} />, at)
    expect(await screen.findByTestId('model-chip')).toHaveTextContent('Coder: Sonnet · medium')
    expect(screen.getByTestId('model-chip-default')).toBeInTheDocument()
  })
})

describe('ModelChangeLine (run page)', () => {
  it('marks the step where the change first applied', () => {
    renderApp(<ModelChangeLine change={{ at: 'x', by: 'owner', from: { model: 'sonnet', effort: 'medium' }, to: { model: 'opus', effort: 'high' }, first_step: '04-coder', followed_tip: true }} />)
    expect(screen.getByTestId('model-change-line')).toHaveTextContent('Model changed by you: Sonnet · medium → Opus · high')
    expect(screen.getByTestId('model-change-line')).toHaveTextContent('first applied at this step')
  })
})
