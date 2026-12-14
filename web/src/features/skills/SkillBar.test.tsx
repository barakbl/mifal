import { render, screen, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { afterEach, describe, expect, it, vi } from 'vitest'
import { SkillBanner } from './SkillBanner'
import { SkillBar } from './SkillBar'
import { QuestionCards, answersText } from './QuestionCards'
import { activeSkill } from './testSkills'

function mobile(on: boolean) {
  vi.stubGlobal('matchMedia', (q: string) => ({
    matches: on && q.includes('max-width'), media: q, addEventListener: () => {}, removeEventListener: () => {},
  }))
}
afterEach(() => vi.unstubAllGlobals())

const five = ['a', 'b', 'c', 'd', 'e'].map((id) => activeSkill(id, `Skill ${id.toUpperCase()}`))

describe('SkillBar', () => {
  it('shows nothing without skills', () => {
    mobile(false)
    const { container } = render(<SkillBar skills={[]} onStart={vi.fn()} />)
    expect(container).toBeEmptyDOMElement()
  })

  it('says "Skills unavailable" with a retry when the skills failed to load', async () => {
    mobile(false)
    const onRetry = vi.fn()
    render(<SkillBar skills={[]} onStart={vi.fn()} error onRetry={onRetry} />)
    expect(screen.getByTestId('skill-bar-error')).toHaveTextContent('Skills unavailable')
    await userEvent.click(screen.getByRole('button', { name: 'Retry' }))
    expect(onRetry).toHaveBeenCalled()
  })

  it('shows up to three inline buttons in order and puts the rest in a searchable menu', async () => {
    mobile(false)
    const onStart = vi.fn()
    render(<SkillBar skills={five} onStart={onStart} />)
    expect(screen.getByRole('button', { name: 'Skill A' })).toBeInTheDocument()
    expect(screen.getByRole('button', { name: 'Skill C' })).toBeInTheDocument()
    expect(screen.queryByRole('button', { name: 'Skill D' })).toBeNull()
    await userEvent.click(screen.getByTestId('skill-menu'))
    const list = await screen.findByTestId('skill-menu-list')
    expect(within(list).getByText('Skill D')).toBeInTheDocument()
    expect(within(list).queryByText('Skill A')).toBeNull()
    await userEvent.type(within(list).getByLabelText('Search skills'), 'zzz')
    expect(within(list).getByText('No skill matches.')).toBeInTheDocument()
    await userEvent.clear(within(list).getByLabelText('Search skills'))
    await userEvent.type(within(list).getByLabelText('Search skills'), 'skill e')
    expect(within(list).queryByText('Skill D')).toBeNull()
    await userEvent.click(within(list).getByText('Skill E'))
    expect(onStart).toHaveBeenCalledWith(five[4].skill, '')
  })

  it('on mobile everything is in the menu', async () => {
    mobile(true)
    render(<SkillBar skills={five.slice(0, 2)} onStart={vi.fn()} />)
    expect(screen.queryByRole('button', { name: 'Skill A' })).toBeNull()
    await userEvent.click(screen.getByTestId('skill-menu'))
    expect(within(await screen.findByTestId('skill-menu-list')).getByText('Skill A')).toBeInTheDocument()
  })

  it('"with notes" opens a box and starts the skill with its text', async () => {
    mobile(false)
    const onStart = vi.fn()
    render(<SkillBar skills={five.slice(0, 1)} onStart={onStart} />)
    await userEvent.click(screen.getByRole('button', { name: 'Skill A with notes' }))
    expect(onStart).not.toHaveBeenCalled()
    await userEvent.type(screen.getByLabelText('Notes for Skill A'), '  be brief ')
    await userEvent.click(screen.getByRole('button', { name: 'Run Skill A' }))
    expect(onStart).toHaveBeenCalledWith(five[0].skill, 'be brief')
    expect(screen.queryByTestId('skill-notes')).toBeNull()
  })

  it('a plain press starts with no notes, and is disabled while a turn is pending', async () => {
    mobile(false)
    const onStart = vi.fn()
    const { rerender } = render(<SkillBar skills={five.slice(0, 1)} onStart={onStart} />)
    await userEvent.click(screen.getByRole('button', { name: 'Skill A' }))
    expect(onStart).toHaveBeenCalledWith(five[0].skill, '')
    rerender(<SkillBar skills={five.slice(0, 1)} onStart={onStart} disabled />)
    expect(screen.getByRole('button', { name: 'Skill A' })).toBeDisabled()
  })
})

describe('SkillBanner', () => {
  it('reads "label · End" and ends', async () => {
    const onEnd = vi.fn()
    render(<SkillBanner label="Grill me" onEnd={onEnd} />)
    expect(screen.getByTestId('skill-banner')).toHaveTextContent('Grill me· End')
    await userEvent.click(screen.getByTestId('skill-end'))
    expect(onEnd).toHaveBeenCalled()
  })
})

describe('QuestionCards', () => {
  const qs = [
    { id: 'q1', question: 'Which scope?', options: [{ id: 'a', label: 'Small' }, { id: 'b', label: 'Large' }] },
    { id: 'q2', question: 'Tests?', options: [{ id: 'y', label: 'Yes' }] },
  ]
  it('sends the picks as one message', async () => {
    const onSend = vi.fn()
    render(<QuestionCards questions={qs} onSend={onSend} />)
    expect(screen.getByTestId('question-send')).toBeDisabled()
    await userEvent.click(screen.getByRole('button', { name: 'Large' }))
    await userEvent.click(screen.getByRole('button', { name: 'Yes' }))
    expect(screen.getByRole('button', { name: 'Large' })).toHaveAttribute('aria-pressed', 'true')
    await userEvent.click(screen.getByTestId('question-send'))
    expect(onSend).toHaveBeenCalledWith('Which scope? Large\nTests? Yes')
    expect(screen.getByTestId('question-send')).toBeEnabled() // locked only while the chat is busy, so a failed send can be retried
  })
  it('only includes answered questions', () => {
    expect(answersText(qs, { q1: 'a' })).toBe('Which scope? Small')
  })
})
