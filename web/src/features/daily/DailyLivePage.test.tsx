import { act, screen, waitFor, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { renderApp, stubMatchMedia } from '@/features/repos/testUtils'
import { api, HttpError } from '@/lib/api/client'
import type { DailyEntry } from '@/lib/api/types'
import DailyLivePage from './DailyLivePage'
import { entry, view } from './testData'
import { PAGE } from './Transcript'

vi.mock('@/components/site-header', () => ({ SiteHeader: () => null }))
vi.mock('@/lib/api/client', async (orig) => {
  const mod = await orig<typeof import('@/lib/api/client')>()
  return { ...mod, api: { listRepos: vi.fn(), getAttention: vi.fn(), getDaily: vi.fn(), joinDaily: vi.fn(), leaveDaily: vi.fn(), endDaily: vi.fn(), postDailyMessage: vi.fn() } }
})
const store = new Map<string, string>()
const m = api as unknown as Record<string, ReturnType<typeof vi.fn>>

class FakeSource {
  static all: FakeSource[] = []
  onopen: (() => void) | null = null
  onmessage: ((m: { data: string }) => void) | null = null
  onerror: (() => void) | null = null
  closed = false
  url: string
  constructor(url: string) { this.url = url; FakeSource.all.push(this) }
  close() { this.closed = true }
  send(frame: unknown) { this.onmessage?.({ data: JSON.stringify(frame) }) }
}
const src = () => FakeSource.all[FakeSource.all.length - 1]

function renderPage() {
  return renderApp(<DailyLivePage />, { path: '/r/widgets/daily/7', route: '/r/:repo/daily/:id' })
}
async function opened() {
  await waitFor(() => expect(FakeSource.all.length).toBeGreaterThan(0))
}

describe('DailyLivePage', () => {
  beforeEach(() => {
    vi.clearAllMocks()
    vi.stubGlobal('EventSource', FakeSource)
    FakeSource.all = []
    stubMatchMedia()
    vi.stubGlobal('localStorage', { getItem: (k: string) => store.get(k) ?? null, setItem: (k: string, v: string) => void store.set(k, v) })
    store.clear()
    m.listRepos.mockResolvedValue({ repos: [], last_repo: null })
    m.getAttention.mockResolvedValue({ items: [] })
    m.getDaily.mockResolvedValue(view())
    m.joinDaily.mockResolvedValue({})
    m.leaveDaily.mockResolvedValue({})
    m.endDaily.mockResolvedValue({})
    m.postDailyMessage.mockResolvedValue({})
  })
  afterEach(() => vi.unstubAllGlobals())

  it('starting: says so, with the composer ready', async () => {
    m.getDaily.mockResolvedValue(view({ state: { status: 'starting', speaking: null, waiting_for: [], present: 1 } }))
    renderPage()
    expect(await screen.findByTestId('daily-starting')).toBeInTheDocument()
    expect(screen.getByTestId('daily-live-pill')).toHaveTextContent('Starting')
    expect(screen.getByTestId('daily-composer')).toBeEnabled()
  })

  it('joins on open', async () => {
    renderPage()
    await opened()
    await waitFor(() => expect(m.joinDaily).toHaveBeenCalledWith('widgets', 7, expect.objectContaining({ user_id: expect.any(String) })))
  })

  it('shows who speaks, what the others wait for, and the entries as they arrive', async () => {
    renderPage()
    await opened()
    act(() => {
      src().send({ type: 'entry', entry: entry(1, { text: 'Coder, go ahead.' }) })
      src().send({ type: 'state', status: 'running', speaking: 'Coder', waiting_for: ['Coder', 'Reviewer'], present: 1 })
    })
    expect(await screen.findByText('Coder, go ahead.')).toBeInTheDocument()
    expect(screen.getByTestId('daily-typing')).toHaveTextContent('Coder is speaking')
    expect(screen.getByTestId('daily-agent-a')).toHaveAttribute('data-status', 'speaking')
    act(() => { src().send({ type: 'state', status: 'running', speaking: null, waiting_for: ['Reviewer'], present: 1 }) })
    expect(screen.queryByTestId('daily-typing')).toBeNull()
    expect(screen.getByTestId('daily-waiting')).toHaveTextContent('Waiting for Reviewer')
  })

  it('a report, the scrum master and a person are told apart, and a failed agent is shown inline', async () => {
    m.getDaily.mockResolvedValue(view({
      entries: [
        entry(1, { kind: 'agent_report', speaker: 'Coder', ticket: 12, text: 'Tests written', in_progress: true }),
        entry(2, { kind: 'agent_failed', speaker: 'Reviewer', ticket: 13, text: 'Reviewer could not report: timed out', data: { timed_out: true } }),
        entry(3, { kind: 'user', speaker: 'Dana', text: 'Thanks' }),
      ],
    }))
    renderPage()
    const failed = await screen.findByTestId('daily-failed')
    expect(failed).toHaveTextContent('Timed out')
    expect(failed).toHaveTextContent('could not report')
    expect(screen.getByText('in progress')).toBeInTheDocument()
    expect(screen.getByText('Thanks')).toBeInTheDocument()
    expect(screen.getByTestId('daily-agent-b')).toHaveAttribute('data-status', 'failed')
  })

  it('own messages are told by user id, not by name', async () => {
    store.set('mifal:daily-user', JSON.stringify({ user_id: 'me-1', name: 'Dana' }))
    m.getDaily.mockResolvedValue(view({
      entries: [
        entry(1, { kind: 'user', speaker: 'Dana', text: 'mine', data: { user_id: 'me-1' } }),
        entry(2, { kind: 'user', speaker: 'Dana', text: 'theirs', data: { user_id: 'other' } }),
      ],
    }))
    renderPage()
    const mine = (await screen.findByText('mine')).closest('li')!
    expect(mine.className).toContain('flex-row-reverse')
    expect(screen.getByText('theirs').closest('li')!.className).not.toContain('flex-row-reverse')
  })

  it('a broken stream shows the reconnecting banner and it goes away when it is back', async () => {
    vi.useFakeTimers({ shouldAdvanceTime: true })
    try {
      renderPage()
      await opened()
      act(() => { src().onopen?.() })
      expect(screen.queryByTestId('daily-banner-reconnecting')).toBeNull()
      act(() => { src().onerror?.() })
      expect(screen.getByTestId('daily-banner-reconnecting')).toHaveTextContent('Reconnecting')
      act(() => { vi.advanceTimersByTime(1000) })
      expect(FakeSource.all).toHaveLength(2)
      act(() => { src().onopen?.() })
      expect(screen.queryByTestId('daily-banner-reconnecting')).toBeNull()
    } finally {
      vi.useRealTimers()
    }
  })

  it('posts a message with Enter, clears the box, and keeps Shift+Enter for a new line', async () => {
    renderPage()
    const box = await screen.findByTestId('daily-composer')
    await userEvent.type(box, 'Any news?{Shift>}{Enter}{/Shift}more')
    expect(m.postDailyMessage).not.toHaveBeenCalled()
    await userEvent.type(box, '{Enter}')
    await waitFor(() => expect(m.postDailyMessage).toHaveBeenCalledWith('widgets', 7, expect.objectContaining({ name: 'You' }), 'Any news?\nmore'))
    await waitFor(() => expect(box).toHaveValue(''))
  })

  it('a failed post keeps the text and says so', async () => {
    m.postDailyMessage.mockRejectedValue(new Error('daily is over'))
    renderPage()
    const box = await screen.findByTestId('daily-composer')
    await userEvent.type(box, 'hello{Enter}')
    expect(await screen.findByTestId('daily-send-error')).toHaveTextContent('daily is over')
    expect(box).toHaveValue('hello')
  })

  it('@ suggests the participants and inserts the mention', async () => {
    renderPage()
    const box = await screen.findByTestId('daily-composer')
    await userEvent.type(box, 'hi @Rev')
    await userEvent.click(within(await screen.findByTestId('daily-mentions')).getByRole('button', { name: /Reviewer #13/ }))
    expect(box).toHaveValue('hi @Reviewer #13 ')
  })

  it('arrow keys and Enter choose a mention instead of sending', async () => {
    renderPage()
    const box = await screen.findByTestId('daily-composer')
    await userEvent.type(box, 'hi @')
    expect(box).toHaveAttribute('aria-expanded', 'true')
    const first = box.getAttribute('aria-activedescendant')
    expect(first).toBeTruthy()
    await userEvent.keyboard('{ArrowDown}')
    expect(box.getAttribute('aria-activedescendant')).not.toBe(first)
    await userEvent.keyboard('{Enter}')
    expect(m.postDailyMessage).not.toHaveBeenCalled()
    expect((box as HTMLTextAreaElement).value).toMatch(/^hi @\w.* #\d+ $/)
    expect(screen.queryByTestId('daily-mentions')).toBeNull()
  })

  it('Escape closes the mention list and keeps the text', async () => {
    renderPage()
    const box = await screen.findByTestId('daily-composer')
    await userEvent.type(box, 'hi @Rev')
    await userEvent.keyboard('{Escape}')
    expect(screen.queryByTestId('daily-mentions')).toBeNull()
    expect(box).toHaveValue('hi @Rev')
  })

  it('the composer grows with its text, up to 160 px', async () => {
    renderPage()
    const box = await screen.findByTestId('daily-composer')
    Object.defineProperty(box, 'scrollHeight', { configurable: true, get: () => 300 })
    await userEvent.type(box, 'a')
    expect((box as HTMLTextAreaElement).style.height).toBe('160px')
  })

  it('says so when joining fails, but not when the daily is over (409)', async () => {
    m.joinDaily.mockRejectedValue(new HttpError(500, 'boom'))
    const { unmount } = renderPage()
    expect(await screen.findByTestId('daily-join-error')).toHaveTextContent('Could not join the daily')
    unmount()
    m.joinDaily.mockReset().mockRejectedValue(new HttpError(409, 'not_running'))
    renderPage()
    await waitFor(() => expect(m.joinDaily).toHaveBeenCalled())
    expect(screen.queryByTestId('daily-join-error')).toBeNull()
  })

  it('hides the join note once the daily has ended', async () => {
    m.joinDaily.mockRejectedValue(new HttpError(500, 'boom'))
    renderPage()
    expect(await screen.findByTestId('daily-join-error')).toBeInTheDocument()
    await opened()
    act(() => { src().send({ type: 'state', status: 'done', speaking: null, waiting_for: [], present: 0 }) })
    await waitFor(() => expect(screen.queryByTestId('daily-join-error')).toBeNull())
  })

  it('stays on the page when leaving fails, and leaves anyway when the daily has ended (409)', async () => {
    m.leaveDaily.mockRejectedValue(new HttpError(500, 'boom'))
    const { router } = renderPage()
    await userEvent.click(await screen.findByTestId('daily-leave'))
    expect(await screen.findByTestId('daily-leave-error')).toBeInTheDocument()
    expect(router.state.location.pathname).toBe('/r/widgets/daily/7')
    m.leaveDaily.mockReset().mockRejectedValue(new HttpError(409, 'not_running'))
    await userEvent.click(screen.getByTestId('daily-leave'))
    await waitFor(() => expect(router.state.location.pathname).toBe('/r/widgets/daily'))
  })

  it('End daily asks first, then ends it', async () => {
    renderPage()
    await userEvent.click(await screen.findByTestId('daily-end'))
    expect(m.endDaily).not.toHaveBeenCalled()
    await userEvent.click(await screen.findByTestId('daily-end-confirm').then((d) => within(d).getByRole('button', { name: 'End daily' })))
    await waitFor(() => expect(m.endDaily).toHaveBeenCalledWith('widgets', 7, expect.any(Object)))
  })

  it('Leave leaves and goes back to the start panel', async () => {
    const { router } = renderPage()
    await userEvent.click(await screen.findByTestId('daily-leave'))
    await waitFor(() => expect(router.state.location.pathname).toBe('/r/widgets/daily'))
    expect(m.leaveDaily).toHaveBeenCalled()
  })

  it('a finished daily is read-only, says so, does not join and opens no stream', async () => {
    m.getDaily.mockResolvedValue(view({ status: 'done', state: { status: 'done', speaking: null, waiting_for: [], present: 0 }, entries: [entry(1, { text: 'Bye' })] }))
    renderPage()
    expect(await screen.findByText('Bye')).toBeInTheDocument()
    expect(screen.getByTestId('daily-banner-ended')).toBeInTheDocument()
    expect(screen.getByTestId('daily-composer-off')).toBeInTheDocument()
    expect(screen.queryByTestId('daily-end')).toBeNull()
    expect(m.joinDaily).not.toHaveBeenCalled()
    expect(FakeSource.all).toHaveLength(0)
  })

  describe('a long transcript', () => {
    const many = (n: number): DailyEntry[] => Array.from({ length: n }, (_, i) => entry(i + 1, { kind: 'user', speaker: 'Dana', text: `line ${i + 1}` }))

    it('renders the last page only and "Show earlier messages" prepends one and keeps the reading position', async () => {
      // jsdom has no layout: scrollHeight grows with the rows (40 px each) so the anchor maths can be checked
      const proto = HTMLElement.prototype
      const h = Object.getOwnPropertyDescriptor(proto, 'scrollHeight')
      Object.defineProperty(proto, 'scrollHeight', { configurable: true, get() { return this.querySelectorAll?.('[data-entry]').length * 40 } })
      try {
        m.getDaily.mockResolvedValue(view({ entries: many(1000) }))
        renderPage()
        const box = await screen.findByTestId('daily-transcript')
        await waitFor(() => expect(box.querySelectorAll('[data-entry]')).toHaveLength(PAGE))
        expect(screen.getByText('line 1000')).toBeInTheDocument()
        expect(screen.queryByText('line 1')).toBeNull()
        box.scrollTop = 120
        await userEvent.click(screen.getByTestId('daily-earlier'))
        await waitFor(() => expect(box.querySelectorAll('[data-entry]')).toHaveLength(PAGE * 2))
        expect(box.scrollTop).toBe(120 + PAGE * 40)
      } finally {
        if (h) Object.defineProperty(proto, 'scrollHeight', h)
        else delete (proto as unknown as Record<string, unknown>).scrollHeight
      }
    })

    it('an entry arriving while you read older ones shows a pill instead of jumping', async () => {
      m.getDaily.mockResolvedValue(view({ entries: many(20) }))
      renderPage()
      const box = await screen.findByTestId('daily-transcript')
      await opened()
      // far from the bottom: jsdom reports 0 for every size, so fake the geometry
      Object.defineProperty(box, 'scrollHeight', { configurable: true, value: 5000 })
      Object.defineProperty(box, 'clientHeight', { configurable: true, value: 500 })
      box.scrollTop = 100
      act(() => { box.dispatchEvent(new Event('scroll')) })
      act(() => { src().send({ type: 'entry', entry: entry(21, { kind: 'user', speaker: 'Dana', text: 'late news' }) }) })
      const pill = await screen.findByTestId('daily-new-pill')
      expect(box.scrollTop).toBe(100)
      await userEvent.click(pill)
      expect(box.scrollTop).toBe(5000)
      expect(screen.queryByTestId('daily-new-pill')).toBeNull()
    })
  })
})
