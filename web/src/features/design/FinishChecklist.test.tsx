import { render, screen } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { MemoryRouter } from 'react-router'
import { describe, expect, it, vi } from 'vitest'
import { FinishChecklist } from './FinishChecklist'
import { checklistItems, type StudioInput } from './studioSteps'

const ready: StudioInput = {
  briefApproved: true, openQuestions: 0, planned: true, built: 1, hasOption: true, busy: false, screensDone: 2, screensTotal: 2, noShot: 0, openChanges: 0,
}
const onGo = vi.fn()
const show = (i: StudioInput) => render(
  <MemoryRouter><FinishChecklist items={checklistItems(i)} hrefFor={(t) => `?step=${t.step}`} onGo={onGo} /></MemoryRouter>,
)

describe('FinishChecklist', () => {
  it('a click goes to the item\'s target; a done item is not a link', async () => {
    onGo.mockClear()
    show({ ...ready, openChanges: 2 })
    await userEvent.click(screen.getByTestId('cl-changes'))
    expect(onGo).toHaveBeenCalledWith({ step: 'refine', anchor: 'changes-panel', filter: 'open' })
    expect(screen.getByTestId('cl-changes')).toHaveTextContent('Fix ›')
    const done = screen.getByTestId('cl-brief')
    expect(done.tagName).not.toBe('A')
    expect(done).not.toHaveTextContent('Fix')
  })
  it('says everything is ready when nothing is missing', () => {
    show(ready)
    expect(screen.getByTestId('checklist-ready')).toHaveTextContent('Everything is ready to finish')
    expect(screen.queryByTestId('checklist-count')).toBeNull()
  })
  it('counts what is missing and links each item to its step', () => {
    show({ ...ready, openQuestions: 2, screensDone: 1 })
    expect(screen.getByTestId('checklist-count')).toHaveTextContent('2')
    const q = screen.getByTestId('cl-questions')
    expect(q).toHaveAttribute('href', expect.stringContaining('step=brief'))
    expect(q).toHaveAttribute('data-action', 'nav')
    expect(q).toHaveClass('cl-item')
    expect(screen.getByTestId('cl-screens')).toHaveTextContent('Screens approved 1/2')
  })
  it('shows screens and screenshots as pending, not 0/0 or done, before any screens exist', () => {
    show({ ...ready, screensDone: 0, screensTotal: 0, hasOption: false })
    for (const id of ['cl-screens', 'cl-shots']) {
      const el = screen.getByTestId(id)
      expect(el).toHaveAttribute('data-pending', 'true')
      expect(el).toHaveAttribute('data-done', 'false')
      expect(el).not.toHaveTextContent('0/0')
      expect(el).not.toHaveTextContent('Fix')
    }
    expect(screen.getByTestId('cl-screens')).toHaveTextContent('Screens: after you pick an option')
  })
})
