import { describe, expect, it } from 'vitest'
import { newTask, taskLabel } from './ticket-template'

describe('taskLabel index prefix', () => {
  it('prefixes a titled tab with its number and keeps Task N for an untitled one', () => {
    const t = newTask()
    expect(taskLabel(t, 1)).toBe('Task 2')
    expect(taskLabel({ ...t, draft: { ...t.draft, title: ' Fix it ' } }, 1)).toBe('2. Fix it')
  })
})
