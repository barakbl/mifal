import { render, screen } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { describe, expect, it, vi } from 'vitest'
import type { SkillRuleEntry } from '@/lib/api/types'
import { RuleControl } from './RuleControl'

const OFF: SkillRuleEntry = { skill_id: 's', scope: 'global', repo: null, chat_type: null, state: 'off' }

function setup(rules: SkillRuleEntry[] = [OFF], disabled = false) {
  const onChange = vi.fn()
  render(<RuleControl skillId="s" place={{ repo: null, chat: null }} rules={rules} label="Everywhere" disabled={disabled} onChange={onChange} />)
  return onChange
}

describe('RuleControl keyboard', () => {
  it('has one tab stop: the selected radio', () => {
    setup()
    expect(screen.getByTestId('rule-off')).toHaveAttribute('tabindex', '0')
    expect(screen.getByTestId('rule-on')).toHaveAttribute('tabindex', '-1')
    expect(screen.getByTestId('rule-inherit')).toHaveAttribute('tabindex', '-1')
  })

  it('arrow keys move focus and select, wrapping at the ends', async () => {
    const onChange = setup()
    screen.getByTestId('rule-off').focus()
    await userEvent.keyboard('{ArrowRight}')
    expect(onChange).toHaveBeenLastCalledWith('inherit')
    expect(screen.getByTestId('rule-inherit')).toHaveFocus()
    await userEvent.keyboard('{ArrowLeft}')
    expect(onChange).toHaveBeenLastCalledWith('on')
    expect(screen.getByTestId('rule-on')).toHaveFocus()
  })

  it('Home and End jump to the first and last option', async () => {
    const onChange = setup()
    screen.getByTestId('rule-off').focus()
    await userEvent.keyboard('{End}')
    expect(onChange).toHaveBeenLastCalledWith('inherit')
    await userEvent.keyboard('{Home}')
    expect(onChange).toHaveBeenLastCalledWith('on')
  })

  it('does nothing when disabled', async () => {
    const onChange = setup([OFF], true)
    screen.getByTestId('rule-off').focus()
    await userEvent.keyboard('{ArrowRight}')
    expect(onChange).not.toHaveBeenCalled()
  })
})
