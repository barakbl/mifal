import { describe, expect, it } from 'vitest'
import { RUNTIME } from '@/features/board/fixtures'
import { pillModel } from './runtime-pill'

describe('pillModel', () => {
  it('maps runtime states', () => {
    expect(pillModel({ ...RUNTIME, running: 2 })).toMatchObject({ kind: 'running', label: 'Running · 2 active' })
    expect(pillModel({ ...RUNTIME, running: 0 })).toMatchObject({ kind: 'idle', label: 'Running' })
    expect(pillModel({ ...RUNTIME, state: 'paused' })).toMatchObject({ kind: 'paused', label: 'Paused' })
    expect(pillModel({ ...RUNTIME, state: 'external' })).toMatchObject({ kind: 'external', label: 'Runtime in another process' })
    expect(pillModel({ ...RUNTIME, needs_setup: ['gh_auth'] })).toMatchObject({ kind: 'setup', label: 'Setup needed' })
  })
  it('setup wins over other states', () => {
    expect(pillModel({ ...RUNTIME, state: 'paused', needs_setup: ['no_active_workflow'] }).kind).toBe('setup')
  })
})
