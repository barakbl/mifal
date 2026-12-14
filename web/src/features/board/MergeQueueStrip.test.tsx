import { cleanup, render, screen } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { describe, expect, it, vi } from 'vitest'
import { card } from './fixtures'
import { MergeQueueStrip } from './MergeQueueStrip'

const started = () => new Date(Date.now() - 4 * 60_000).toISOString()
const line = [
  card(331, 'done', { title: 'Second', merge_step: 'queued', merge_line_pos: 2, merge_line_after: 330 }),
  card(330, 'done', { title: 'First', merge_state: 'merging', merge_step: 'ci', merge_line_pos: 1, merge_step_started_at: started(), merge_detail: 'Waiting for CI: test · 4m' }),
  card(332, 'done', { title: 'Third', merge_step: 'queued', merge_line_pos: 3, merge_line_after: 331 }),
  card(1, 'done', { title: 'Not in line' }),
]

describe('MergeQueueStrip', () => {
  it('lists the line in order with the current step and the ETA', () => {
    render(<MergeQueueStrip cards={line} turnSeconds={[600, 600, 600]} mobile={false} />)
    const items = screen.getAllByTestId(/^merge-queue-item-/)
    expect(items.map((i) => i.getAttribute('data-testid'))).toEqual(['merge-queue-item-330', 'merge-queue-item-331', 'merge-queue-item-332'])
    expect(screen.getByTestId('merge-queue-step')).toHaveTextContent('CI: test · 4m of ~10m')
    expect(items[1]).toHaveTextContent('~16m')
    expect(screen.queryByText('Not in line')).not.toBeInTheDocument()
  })
  it('summarises a head that holds the turn as in progress and a waiting head as queued', () => {
    render(<MergeQueueStrip cards={[card(330, 'done', { merge_state: 'merging', merge_step: 'rebase', merge_line_pos: 1 })]} mobile />)
    expect(screen.getByTestId('merge-queue-summary')).toHaveTextContent('#330 rebasing')
    cleanup()
    render(<MergeQueueStrip cards={[card(330, 'done', { merge_state: 'merging', merge_step: 'queued', merge_line_pos: 1 })]} mobile />)
    expect(screen.getByTestId('merge-queue-summary')).toHaveTextContent('#330 queued')
  })
  it('has no ETA before 3 turns of history', () => {
    render(<MergeQueueStrip cards={line} turnSeconds={[600]} mobile={false} />)
    expect(screen.getByTestId('merge-queue-item-331')).not.toHaveTextContent('~')
    expect(screen.queryByTestId('merge-queue-eta')).not.toBeInTheDocument()
  })
  it('is hidden when the line is empty', () => {
    const { container } = render(<MergeQueueStrip cards={[card(1, 'done', {})]} mobile={false} />)
    expect(container).toBeEmptyDOMElement()
  })
  it('tapping a PR scrolls to its card', async () => {
    const scrollIntoView = vi.fn()
    const el = document.createElement('div')
    el.dataset.cardNumber = '331'
    el.scrollIntoView = scrollIntoView
    document.body.appendChild(el)
    render(<MergeQueueStrip cards={line} mobile={false} />)
    await userEvent.click(screen.getByTestId('merge-queue-item-331'))
    expect(scrollIntoView).toHaveBeenCalled()
    el.remove()
  })
  it('collapses to one line on mobile and expands on tap', async () => {
    render(<MergeQueueStrip cards={line} mobile />)
    expect(screen.getByTestId('merge-queue-summary')).toHaveTextContent('Merge queue: 3 · #330 in CI 4m')
    expect(screen.queryByTestId('merge-queue-list')).not.toBeInTheDocument()
    await userEvent.click(screen.getByTestId('merge-queue-toggle'))
    expect(screen.getByTestId('merge-queue-list')).toBeInTheDocument()
  })
})

describe('MergeQueueStrip accessibility', () => {
  it('announces the head step politely', () => {
    render(<MergeQueueStrip cards={line} mobile={false} />)
    expect(screen.getByTestId('merge-queue-step')).toHaveAttribute('aria-live', 'polite')
  })
  it('announces the summary on mobile', () => {
    render(<MergeQueueStrip cards={line} mobile />)
    expect(screen.getByTestId('merge-queue-summary')).toHaveAttribute('aria-live', 'polite')
  })
})
