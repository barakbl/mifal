import { act, fireEvent, render, screen } from '@testing-library/react'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { stubMatchMedia } from '@/features/repos/testUtils'
import { useCommandStore, type Command } from './commands'
import { CommandPalette, orderCommands } from './CommandPalette'

const cmd = (id: string, title: string, group: string, extra: Partial<Command> = {}): Command => ({
  id, title, group, run: vi.fn(), ...extra,
})

describe('command palette', () => {
  let commands: Command[]
  beforeEach(() => {
    vi.useFakeTimers({ shouldAdvanceTime: true })
    stubMatchMedia()
    globalThis.ResizeObserver ??= class { observe() {} unobserve() {} disconnect() {} } as unknown as typeof ResizeObserver
    Element.prototype.scrollIntoView ??= function () {}
    commands = [
      cmd('workflow.new', 'New workflow', 'Workflow'),
      cmd('workflow.deactivate.layout-x', 'Deactivate workflow: layout-x', 'Workflow', { keywords: ['stop', 'drain', 'layout-x'] }),
      cmd('nav.workflows', 'Go to Workflows', 'Navigate', { keywords: ['list'] }),
    ]
    act(() => {
      useCommandStore.setState({ commands: {}, open: false })
      useCommandStore.getState().register(commands)
    })
  })
  afterEach(() => vi.useRealTimers())

  it('orders groups and commands by match, so the best match comes first', () => {
    const groups: [string, Command[]][] = [['Workflow', commands.slice(0, 2)], ['Navigate', commands.slice(2)]]
    expect(orderCommands(groups, 'Go to Workflows').map(([g]) => g)).toEqual(['Navigate', 'Workflow'])
    expect(orderCommands(groups, 'deact')[0][1][0].id).toBe('workflow.deactivate.layout-x')
    expect(orderCommands(groups, '  ')).toBe(groups) // no search: the fixed group order
  })

  it('typing a command name lists (and highlights) it first, and Enter runs it', () => {
    render(<CommandPalette />)
    act(() => useCommandStore.getState().setOpen(true))
    const input = screen.getByTestId('command-input')
    act(() => { fireEvent.change(input, { target: { value: 'Go to Workflows' } }) })
    const items = [...document.querySelectorAll('[cmdk-item]')].map((e) => e.getAttribute('data-value'))
    expect(items[0]).toBe('nav.workflows') // above the fuzzy "Deactivate workflow: layout-x" of an earlier group
    act(() => { fireEvent.change(input, { target: { value: '' } }) })
    // fill + Enter in the same tick, before cmdk's own re-sort effect (what Playwright's fill() + press does)
    act(() => {
      fireEvent.change(input, { target: { value: 'Go to Workflows' } })
      fireEvent.keyDown(input, { key: 'Enter' })
    })
    act(() => { vi.runAllTimers() })
    expect(commands[2].run).toHaveBeenCalledTimes(1)
    expect(commands[1].run).not.toHaveBeenCalled()
  })
})
