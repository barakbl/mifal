import { act, screen } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { useState } from 'react'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { renderApp } from '@/features/repos/testUtils'
import { api } from '@/lib/api/client'
import { WithFollowUpsChat } from './FollowUpsChat'

vi.mock('sonner', () => ({ toast: { success: vi.fn(), error: vi.fn() } }))
vi.mock('@/lib/api/client', async (orig) => {
  const mod = await orig<typeof import('@/lib/api/client')>()
  return { ...mod, api: { listRepos: vi.fn(), getFeatures: vi.fn(), listWorkflows: vi.fn(), listFollowUps: vi.fn(), activeSkills: vi.fn(), followUpsChat: vi.fn() } }
})
const m = api as unknown as Record<string, ReturnType<typeof vi.fn>>

/** A matchMedia whose width can change: the returned setter fires the change listeners like crossing 1024 px. */
function fakeViewport(narrow: boolean) {
  let isNarrow = narrow
  const listeners = new Set<() => void>()
  window.matchMedia = ((q: string) => ({
    get matches() { return q === '(max-width: 1023px)' || q === '(max-width: 767px)' ? isNarrow : false },
    media: q,
    addEventListener: (_: string, cb: () => void) => listeners.add(cb),
    removeEventListener: (_: string, cb: () => void) => listeners.delete(cb),
    addListener() {}, removeListener() {},
  })) as unknown as typeof window.matchMedia
  return (v: boolean) => act(() => { isNarrow = v; listeners.forEach((cb) => cb()) })
}

function Page() {
  const [picked, setPicked] = useState(false)
  return <button data-testid="page-child" aria-pressed={picked} onClick={() => setPicked(true)}>child</button>
}

const mount = () => renderApp(<WithFollowUpsChat><Page /></WithFollowUpsChat>, { path: '/r/widgets/follow-ups', route: '/r/:repo/follow-ups' })

describe('WithFollowUpsChat', () => {
  beforeEach(() => {
    vi.clearAllMocks()
    const store = new Map<string, string>()
    vi.stubGlobal('localStorage', {
      getItem: (k: string) => store.get(k) ?? null, setItem: (k: string, v: string) => void store.set(k, v), removeItem: (k: string) => void store.delete(k),
    })
    m.listRepos.mockResolvedValue({ repos: [], last_repo: null })
    m.getFeatures.mockResolvedValue({})
    m.listWorkflows.mockResolvedValue([])
    m.listFollowUps.mockResolvedValue([])
    m.activeSkills.mockResolvedValue([])
  })

  afterEach(() => vi.unstubAllGlobals())

  it('keeps the page child (its DOM node and state) when the viewport crosses 1024 px', async () => {
    const setNarrow = fakeViewport(false)
    mount()
    const child = await screen.findByTestId('page-child')
    await userEvent.click(child)
    expect(child).toHaveAttribute('aria-pressed', 'true')
    expect(screen.getByTestId('followups-chat-panel')).toBeInTheDocument()
    await setNarrow(true)
    expect(screen.getByTestId('page-child')).toBe(child)
    expect(child).toHaveAttribute('aria-pressed', 'true')
    expect(screen.getByTestId('followups-chat-open')).toBeInTheDocument()
    await setNarrow(false)
    expect(screen.getByTestId('page-child')).toBe(child)
    expect(child).toHaveAttribute('aria-pressed', 'true')
  })

  it('collapses the desktop panel, remembers it, and reopens it from the Ask button', async () => {
    fakeViewport(false)
    const { unmount } = mount()
    await userEvent.click(await screen.findByTestId('followups-chat-collapse'))
    expect(screen.queryByTestId('followups-chat-panel')).toBeNull()
    expect(window.localStorage.getItem('mifal.followups-chat.collapsed')).toBe('1')
    unmount()
    mount()
    expect(await screen.findByTestId('page-child')).toBeInTheDocument()
    expect(screen.queryByTestId('followups-chat-panel')).toBeNull()
    await userEvent.click(screen.getByTestId('followups-chat-reopen'))
    expect(screen.getByTestId('followups-chat-panel')).toBeInTheDocument()
    expect(window.localStorage.getItem('mifal.followups-chat.collapsed')).toBe('0')
  })
})
