import { describe, expect, it } from 'vitest'
import { RUNTIME } from '@/features/board/fixtures'
import { formatEvery, pillModel } from './runtime-pill'

describe('pillModel', () => {
  it('maps runtime states', () => {
    expect(pillModel({ ...RUNTIME, running: 2 })).toMatchObject({ kind: 'running', label: 'Running · 2 active' })
    expect(pillModel({ ...RUNTIME, running: 0 })).toMatchObject({ kind: 'idle', label: 'Running' })
    expect(pillModel({ ...RUNTIME, state: 'paused' })).toMatchObject({ kind: 'paused', label: 'Paused' })
    expect(pillModel({ ...RUNTIME, state: 'external' })).toMatchObject({ kind: 'external', label: 'Runtime in another process' })
    expect(pillModel({ ...RUNTIME, needs_setup: ['gh_auth'] })).toMatchObject({ kind: 'setup', label: 'Setup needed' })
  })
  it('says that an idle repo syncs at a slower pace', () => {
    const idle = { ...RUNTIME, running: 0, idle: true, poll_every_s: 180 }
    expect(pillModel(idle)).toMatchObject({ kind: 'idle', label: 'Idle: syncing every 3 min', short: 'Idle' })
    expect(pillModel({ ...idle, poll_every_s: 90 }).label).toBe('Idle: syncing every 90 s')
    expect(formatEvery(180)).toBe('3 min')
    expect(pillModel({ ...idle, idle: false, poll_every_s: 30 })).toMatchObject({ label: 'Running' })
    expect(pillModel({ ...idle, state: 'paused' }).label).toBe('Paused')
  })
  it('setup wins over other states', () => {
    expect(pillModel({ ...RUNTIME, state: 'paused', needs_setup: ['no_active_workflow'] }).kind).toBe('setup')
  })
})
