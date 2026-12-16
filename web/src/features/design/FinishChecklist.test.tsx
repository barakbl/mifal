import { render, screen } from '@testing-library/react'
import { MemoryRouter } from 'react-router'
import { describe, expect, it } from 'vitest'
import { FinishChecklist } from './FinishChecklist'
import { checklistItems, type StudioInput } from './studioSteps'

const ready: StudioInput = {
  briefApproved: true, openQuestions: 0, planned: true, built: 1, hasOption: true, busy: false, screensDone: 2, screensTotal: 2, noShot: 0, openChanges: 0,
}
const show = (i: StudioInput) => render(
  <MemoryRouter><FinishChecklist items={checklistItems(i)} hrefFor={(it) => `?step=${it.step}`} /></MemoryRouter>,
)

describe('FinishChecklist', () => {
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
