import { cleanup, render, screen } from '@testing-library/react'
import { afterEach, describe, expect, it } from 'vitest'
import { card } from './fixtures'
import { MergeQueueStrip } from './MergeQueueStrip'
import { MergeStep } from './MergeStep'

const ago = (m: number) => new Date(Date.now() - m * 60_000).toISOString()
afterEach(cleanup)

describe('the card stage line of a tests_in: ci board (#852)', () => {
  it('says In line #2 (after #849) for a waiting card', () => {
    render(<MergeStep card={card(7, 'done', { merge_step: 'queued', merge_line_pos: 2, merge_line_after: 849 })} prodVerify={false} ciMerge />)
    expect(screen.getByTestId('merge-line-7')).toHaveTextContent('In line #2 (after #849)')
  })
  it('says CI running 3m and the steps row has no Tests entry', () => {
    render(<MergeStep card={card(7, 'done', { merge_step: 'ci', merge_line_pos: 1, merge_state: 'merging', merge_step_started_at: ago(3) })} prodVerify={false} ciMerge />)
    expect(screen.getByTestId('merge-step-text-7')).toHaveTextContent('CI running 3m')
    const steps = screen.getByTestId('merge-steps-7')
    expect(steps).not.toHaveTextContent('Tests')
    expect(steps.querySelector('[data-step="ci"]')).toHaveAttribute('data-status', 'current')
  })
  it('says CI red: back to the Coder and keeps the place in a Fix round', () => {
    render(<MergeStep card={card(7, 'done', { merge_step: 'fix', merge_line_pos: 2, merge_state: 'merging' })} prodVerify={false} ciMerge />)
    expect(screen.getByTestId('merge-line-7')).toHaveTextContent('CI red: back to the Coder (keeps place #2)')
  })
  it('a local board keeps its wording and Tests entry', () => {
    render(<MergeStep card={card(7, 'done', { merge_step: 'tests', merge_line_pos: 1, merge_state: 'merging', merge_step_started_at: ago(1) })} prodVerify={false} />)
    expect(screen.getByTestId('merge-step-text-7')).toHaveTextContent('Tests near the change · 1m')
    expect(screen.getByTestId('merge-steps-7')).toHaveTextContent('Tests')
  })
  it.each([false, true])('the queue strip uses the same wording (mobile=%s)', (mobile) => {
    render(<MergeQueueStrip mobile={mobile} ciMerge cards={[card(330, 'done', { merge_state: 'merging', merge_step: 'ci', merge_line_pos: 1, merge_step_started_at: ago(3) })]} />)
    if (!mobile) expect(screen.getByTestId('merge-queue-step')).toHaveTextContent('CI running 3m')
    else expect(screen.getByTestId('merge-queue-summary')).toBeInTheDocument()
  })
})
