import { screen } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { beforeEach, describe, expect, it, vi } from 'vitest'
import { renderApp, stubMatchMedia } from '@/features/repos/testUtils'
import { api } from '@/lib/api/client'
import { RUNTIME } from '@/features/board/fixtures'
import { formatEvery, pillModel, RuntimePill } from './runtime-pill'

vi.mock('@/lib/api/client', async (orig) => {
  const mod = await orig<typeof import('@/lib/api/client')>()
  return { ...mod, api: { getRuntime: vi.fn() } }
})
const m = api as unknown as Record<string, ReturnType<typeof vi.fn>>

async function openPill(over: Record<string, unknown>) {
  m.getRuntime.mockResolvedValue({ ...RUNTIME, ...over })
  renderApp(<RuntimePill />, { path: '/r/widgets', route: '/r/:repo' })
  const pill = await screen.findByTestId('runtime-pill')
  await userEvent.click(pill)
  return pill
}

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

describe('idle look', () => {
  it('is muted, unlike running', () => {
    const idle = pillModel({ ...RUNTIME, running: 0, idle: true, poll_every_s: 180 })
    const running = pillModel({ ...RUNTIME, running: 2 })
    expect(idle.tone).not.toBe(running.tone)
    expect(idle.dot).not.toBe(running.dot)
    expect(pillModel({ ...RUNTIME, running: 0, idle: true, poll_every_s: 0 })).toMatchObject({ kind: 'idle', label: 'Idle', tone: idle.tone })
  })
})

describe('RuntimePill popover', () => {
  beforeEach(() => {
    vi.resetAllMocks()
    stubMatchMedia()
  })

  it('titles the popover Idle, with the idle line and the Last sync row, and the trigger carries the long label', async () => {
    const pill = await openPill({ running: 0, idle: true, poll_every_s: 180 })
    expect(pill).toHaveAttribute('title', 'Idle: syncing every 3 min')
    expect(await screen.findByTestId('runtime-summary')).toHaveTextContent('Idle · idle, syncing every 3 min')
    expect(screen.getByTestId('runtime-last-sync')).toBeInTheDocument()
  })

  it('titles it Running while runs are active', async () => {
    await openPill({ running: 2 })
    expect(await screen.findByTestId('runtime-summary')).toHaveTextContent('Running · 2 of 3 run slots busy')
  })

  it('shows the GitHub API row with its three numbers', async () => {
    await openPill({ github_calls_1h: 120, github_not_modified_pct: 80, github_remaining: 4500 })
    const row = await screen.findByTestId('runtime-github-api')
    expect(row).toHaveTextContent('120 calls/h')
    expect(row).toHaveTextContent('80% not modified')
    expect(row).toHaveTextContent('4500 left')
    expect(row.textContent).not.toContain('·')
  })

  it('shows the free disk space, and the minimum a run needs', async () => {
    await openPill({ disk_free_gb: 42, disk_min_gb: 10 })
    expect(await screen.findByTestId('runtime-disk-free')).toHaveTextContent('42 GB free (runs need 10 GB)')
  })

  it('has no disk row without the number', async () => {
    await openPill({ disk_free_gb: null })
    await screen.findByTestId('runtime-popover')
    expect(screen.queryByTestId('runtime-disk-free')).toBeNull()
  })

  it('hides the row when the calls are null, and the share when there were no calls', async () => {
    await openPill({ github_calls_1h: null })
    await screen.findByTestId('runtime-popover')
    expect(screen.queryByTestId('runtime-github-api')).toBeNull()
  })

  it('leaves out the not-modified share without calls', async () => {
    await openPill({ github_calls_1h: 0, github_not_modified_pct: 0 })
    const row = await screen.findByTestId('runtime-github-api')
    expect(row).toHaveTextContent('0 calls/h')
    expect(row).not.toHaveTextContent('not modified')
  })
})
