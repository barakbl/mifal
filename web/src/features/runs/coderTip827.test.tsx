import { screen } from '@testing-library/react'
import { describe, expect, it } from 'vitest'
import { buildRun } from './fixtures'
import { PlannerView, CoderTipLine } from './StepSections'
import { Timeline } from './Timeline'
import { renderWithProviders } from './testUtils'

const tip = { model: 'opus', effort: 'high', why: 'concurrency in 6 files' } as const

describe('Coder tip (#827)', () => {
  it('the tip line names what ran and the reason', () => {
    renderWithProviders(<CoderTipLine tip={tip} ran={{ model: 'claude-sonnet-5-5', effort: 'medium' }} />)
    const line = screen.getByTestId('coder-tip-line')
    expect(line).toHaveTextContent('Tip: opus · high, ran: sonnet · medium')
    expect(line).toHaveTextContent('concurrency in 6 files')
  })

  it('the planner view shows the tip without a ran part', () => {
    renderWithProviders(<PlannerView planner={{ plan_md: '', risk: { level: 'low', note: '' }, next: 'code', research_questions: [], questions: [], coder_tip: tip }} />)
    expect(screen.getByTestId('coder-tip-line')).toHaveTextContent(/^Tip: opus · high · concurrency/)
  })

  it('the Coder step on the run page shows the tip with what ran', () => {
    const detail = buildRun({ coder_tip: tip })
    const coder = detail.record.steps.find((s) => s.role === 'coder')!
    coder.model = 'claude-sonnet-5-5'
    coder.effort = 'medium'
    renderWithProviders(<Timeline detail={detail} expanded={new Set([coder.id])} onToggle={() => {}} />)
    expect(screen.getAllByTestId('coder-tip-line')[0]).toHaveTextContent('Tip: opus · high, ran: sonnet · medium')
  })
})
