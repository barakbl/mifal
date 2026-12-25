import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { act, render, screen, waitFor, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { MemoryRouter, Route, Routes, useLocation } from 'react-router'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { api, HttpError } from '@/lib/api/client'
import type { BriefState, ChatState, DesignOptionState, DesignVersion, OptionsPlan, Pin, StudioJob, StudioState } from '@/lib/api/types'
import { hasOwnMobileChrome, isFocusView } from '@/components/mobile-tab-bar'
import FocusViewPage from './FocusViewPage'

vi.mock('@/lib/api/client', async (orig) => {
  const mod = await orig<typeof import('@/lib/api/client')>()
  return {
    ...mod,
    api: {
      getDesign: vi.fn(), getBrief: vi.fn(), getDesignOption: vi.fn(), applyDesignChanges: vi.fn(), getDesignShots: vi.fn(),
      listPins: vi.fn(), addPin: vi.fn(), patchPin: vi.fn(), getDesignChat: vi.fn(), sendDesignChat: vi.fn(), listRepos: vi.fn(),
      getOptionsPlan: vi.fn(), decideFinding: vi.fn(),
    },
  }
})
vi.mock('sonner', () => ({ toast: { success: vi.fn(), error: vi.fn(), info: vi.fn() } }))
const m = api as unknown as Record<string, ReturnType<typeof vi.fn>>

const studio = (versions: string[], over: Partial<StudioState> = {}): StudioState => ({
  ticket: '9', seq: 1, status: 'waiting', stage: 'Design studio', budget_usd: 10, spent_usd: 1, remaining_usd: 9, paused: false,
  jobs: [], options: [{ id: 'a', versions }], ...over,
})
const version = (id: string): DesignVersion => ({ id, kind: 'build', from_version: null, job: 'j1', cost_usd: 1, summary: '', unreached: [], shots_checked: false, created_at: '' })
const option = (versions: string[], over: Partial<DesignOptionState> = {}): DesignOptionState => ({
  id: 'a', versions: versions.map(version), building: null, failed: null, brief_changed: false, pending_messages: 0, approved: 0, ...over,
})
const brief = (): BriefState => ({
  markdown: '# T\n\n## Screens\n- **Main**: list\n  - Empty\n  - Error\n- **Detail**: one\n', has_ui: true, approved: true, comment_url: null, demos_exist: true,
})
const pin = (id: string, over: Partial<Pin> = {}): Pin => ({
  id, selector: '#main', rx: 0.5, ry: 0.5, text: `change ${id}`, status: 'approved', reason: '', created_at: '', source: 'you', ...over,
})
const chat = (over: Partial<ChatState> = {}): ChatState => ({ messages: [], paused: false, ...over })
const plan = (): OptionsPlan => ({
  rounds: [{ n: 1, brief_sha: 'x', options: [{ id: 'a', name: '', direction: '', round: 1 }] }], current: 1, picked: 'a', brief_changed: false, build_cap_usd: 5,
})
const job = (over: Partial<StudioJob> = {}): StudioJob => ({
  id: 'j3', kind: 'apply', status: 'running', model: 'm', started_at: '', ended_at: null, duration_ms: null, cost_usd: 0, cap_usd: 2, num_turns: null,
  prompt_file: null, output_file: null, error: null, option: 'a', version: 'v3', ...over,
})

let where = ''
function Where() {
  const l = useLocation()
  where = l.pathname + l.search
  return null
}

function renderPage(url = '/r/test/design/9/view?option=a&version=v2') {
  render(
    <QueryClientProvider client={new QueryClient({ defaultOptions: { queries: { retry: false }, mutations: { retry: false } } })}>
      <MemoryRouter initialEntries={[url]}>
        <Where />
        <Routes><Route path="/r/:repo/design/:issue/view" element={<FocusViewPage />} /></Routes>
      </MemoryRouter>
    </QueryClientProvider>,
  )
}

/** The demo frame posts a message to the page: the source must be the frame's own window. */
function fromFrame(data: unknown) {
  const frame = screen.getByTestId('demo-frame') as HTMLIFrameElement
  act(() => { window.dispatchEvent(new MessageEvent('message', { data, source: frame.contentWindow })) })
}
const elementClick = {
  source: 'mifal-pin', type: 'pin', selector: '#main > p', rx: 0.4, ry: 0.6, label: 'Hello', text: 'Hello world',
  box: { x: 20, y: 40, w: 100, h: 30, vw: 360, vh: 640 },
}

beforeEach(() => {
  vi.resetAllMocks()
  m.getDesign.mockResolvedValue(studio(['v1', 'v2']))
  m.getDesignOption.mockResolvedValue(option(['v1', 'v2']))
  m.getOptionsPlan.mockResolvedValue(plan())
  m.getBrief.mockResolvedValue(brief())
  m.listPins.mockResolvedValue([])
  m.getDesignChat.mockResolvedValue(chat())
  m.getDesignShots.mockResolvedValue({ status: 'ok', error: '', shots: [], made_at: '', unreached: [{ screen: 'Main', state: 'Error' }] })
})
afterEach(() => { Reflect.deleteProperty(window, 'matchMedia') })

describe('the frame', () => {
  it('shows the version from the URL in the same sandbox as the studio page: scripts only, no origin token', async () => {
    renderPage('/r/test/design/9/view?option=a&version=v1')
    const frame = await screen.findByTestId('demo-frame')
    expect(frame).toHaveAttribute('src', expect.stringContaining('/a/v1/index.html'))
    expect(frame.getAttribute('sandbox')).toBe('allow-scripts allow-forms')
    expect(frame.getAttribute('sandbox')).not.toContain('allow-same-origin')
    expect(frame).toHaveAttribute('referrerpolicy', 'no-referrer')
  })

  it('opens on the latest version without one in the URL, in phone view and the light theme', async () => {
    renderPage('/r/test/design/9/view')
    expect(await screen.findByTestId('demo-frame')).toHaveAttribute('src', expect.stringContaining('/a/v2/index.html'))
    expect(screen.getByTestId('focus-area')).toHaveAttribute('data-view', 'phone')
    expect(screen.getByTestId('view-phone')).toHaveAttribute('aria-pressed', 'true')
    expect(screen.getByTestId('theme-light')).toHaveAttribute('aria-pressed', 'true')
  })
})

describe('the toolbar', () => {
  it('toggles phone / desktop and light / dark, in the URL, and tells the demo the theme', async () => {
    renderPage()
    const frame = (await screen.findByTestId('demo-frame')) as HTMLIFrameElement
    const post = vi.spyOn(frame.contentWindow!, 'postMessage')
    await userEvent.click(screen.getByTestId('view-desktop'))
    expect(screen.getByTestId('focus-area')).toHaveAttribute('data-view', 'desktop')
    expect(where).toContain('view=desktop')
    await userEvent.click(screen.getByTestId('theme-dark'))
    expect(where).toContain('theme=dark')
    expect(where).toContain('version=v2')
    await waitFor(() => expect(post).toHaveBeenCalledWith({ source: 'mifal-studio', type: 'theme', theme: 'dark' }, '*'))
    await userEvent.click(screen.getByTestId('view-phone'))
    expect(where).not.toContain('view=')
  })

  it('offers the four sizes, each in the URL', async () => {
    renderPage()
    await screen.findByTestId('demo-frame')
    const group = screen.getByRole('group', { name: 'View' })
    expect(within(group).getAllByRole('button').map((b) => b.getAttribute('aria-label'))).toEqual(['Phone', 'iPhone closed', 'iPhone open', 'Desktop'])
    for (const [view, width] of [['iphone-closed', '466px'], ['iphone-open', '951px']] as const) {
      await userEvent.click(screen.getByTestId(`view-${view}`))
      expect(screen.getByTestId('focus-area')).toHaveAttribute('data-view', view)
      expect(screen.getByTestId(`view-${view}`)).toHaveAttribute('aria-pressed', 'true')
      expect(screen.getByTestId('demo-frame').style.width).toBe(width)
      expect(where).toContain(`view=${view}`)
    }
  })

  it('reopens the same view from a link', async () => {
    renderPage('/r/test/design/9/view?option=a&version=v1&view=desktop&theme=dark&screen=Main&state=Empty')
    const frame = await screen.findByTestId('demo-frame')
    expect(screen.getByTestId('view-desktop')).toHaveAttribute('aria-pressed', 'true')
    expect(screen.getByTestId('theme-dark')).toHaveAttribute('aria-pressed', 'true')
    expect(frame).toHaveAttribute('src', expect.stringMatching(/\/a\/v1\/index\.html#screen=main&state=empty$/))
    expect(await screen.findByTestId('screen-picker')).toHaveValue('0')
  })

  it('jumps to a screen and state without reloading the page, and marks the ones not reached', async () => {
    renderPage()
    const picker = await screen.findByTestId('screen-picker')
    await waitFor(() => expect(within(picker).getAllByRole('option').map((o) => o.textContent)).toEqual([
      'Screen and state…', 'Main · Empty', 'Main · Error (not reached)', 'Detail',
    ]))
    await userEvent.selectOptions(picker, '1')
    expect(screen.getByTestId('demo-frame')).toHaveAttribute('src', expect.stringMatching(/#screen=main&state=error$/))
    expect(where).toContain('screen=Main')
    expect(where).toContain('state=Error')
  })

  it('switches the version', async () => {
    renderPage()
    await userEvent.selectOptions(await screen.findByTestId('focus-version'), 'v1')
    expect(screen.getByTestId('demo-frame')).toHaveAttribute('src', expect.stringContaining('/a/v1/index.html'))
    expect(where).toContain('version=v1')
    expect(screen.getByTestId('inspect-toggle')).toBeDisabled() // only the latest can be changed
  })
})

describe('the inspector', () => {
  it('ignores a click until it is on, and then Ask sends a chat message with the element', async () => {
    m.sendDesignChat.mockResolvedValue(chat())
    renderPage()
    await screen.findByTestId('demo-frame')
    fromFrame(elementClick)
    expect(screen.queryByTestId('inspector-box')).not.toBeInTheDocument()
    await userEvent.click(screen.getByTestId('inspect-toggle'))
    fromFrame({ ...elementClick, selector: 'a[onclick]' }) // outside the subset: dropped
    expect(screen.queryByTestId('inspector-box')).not.toBeInTheDocument()
    fromFrame(elementClick)
    expect(await screen.findByTestId('inspector-box')).toBeInTheDocument()
    expect(screen.getByTestId('inspector-ask')).toBeDisabled() // nothing typed
    await userEvent.type(screen.getByTestId('inspector-text'), 'Why this colour?')
    await userEvent.click(screen.getByTestId('inspector-ask'))
    await waitFor(() => expect(m.sendDesignChat).toHaveBeenCalledWith('test', 9, 'a', 'v2', 'Why this colour?', undefined, {
      selector: '#main > p', text: 'Hello world', label: 'Hello', screen: '', state: '', viewport: '360', theme: 'light',
    }))
    expect(screen.queryByTestId('inspector-box')).not.toBeInTheDocument()
    expect(screen.getByTestId('panel-tab-chat')).toHaveAttribute('aria-selected', 'true')
  })

  it('sends the screen, state, viewport and theme of the view with the element', async () => {
    m.sendDesignChat.mockResolvedValue(chat())
    renderPage('/r/test/design/9/view?option=a&version=v2&view=desktop&theme=dark&screen=Main&state=Empty')
    await screen.findByTestId('demo-frame')
    await userEvent.click(screen.getByTestId('inspect-toggle'))
    fromFrame(elementClick)
    await userEvent.type(await screen.findByTestId('inspector-text'), 'Bigger?')
    await userEvent.click(screen.getByTestId('inspector-ask'))
    await waitFor(() => expect(m.sendDesignChat).toHaveBeenCalledWith('test', 9, 'a', 'v2', 'Bigger?', undefined, expect.objectContaining({
      screen: 'Main', state: 'Empty', viewport: 'desktop', theme: 'dark',
    })))
  })

  it('a change made at iPhone open keeps that size, and the list and the chat name it', async () => {
    const made = pin('p1', { viewport: 'iphone-open', screen: 'Main', state: 'Empty' })
    m.addPin.mockResolvedValue(made)
    m.listPins.mockResolvedValue([made])
    renderPage('/r/test/design/9/view?option=a&version=v2&view=iphone-open&screen=Main&state=Empty')
    await screen.findByTestId('demo-frame')
    expect(screen.getByTestId('view-iphone-open')).toHaveAttribute('aria-pressed', 'true')
    expect(screen.getByTestId('focus-area')).toHaveAttribute('data-view', 'iphone-open')
    expect(screen.getByTestId('demo-frame').style.width).toBe('951px')
    await userEvent.click(screen.getByTestId('inspect-toggle'))
    fromFrame(elementClick)
    await userEvent.type(await screen.findByTestId('inspector-text'), 'Keep the menu on the screen')
    await userEvent.click(screen.getByTestId('inspector-request'))
    await waitFor(() => expect(m.addPin).toHaveBeenCalledWith('test', 9, 'a', 'v2', expect.objectContaining({ viewport: 'iphone-open' })))
    expect(await screen.findByTestId('pin-where-p1')).toHaveTextContent('Main · Empty · iPhone open')
  })

  it('Request change adds an item at that element and opens the changes list', async () => {
    m.addPin.mockResolvedValue(pin('p1'))
    renderPage('/r/test/design/9/view?option=a&version=v2&screen=Main&state=Empty')
    await screen.findByTestId('demo-frame')
    await userEvent.click(screen.getByTestId('inspect-toggle'))
    fromFrame(elementClick)
    await userEvent.type(await screen.findByTestId('inspector-text'), 'Make it bigger')
    await userEvent.click(screen.getByTestId('inspector-request'))
    await waitFor(() => expect(m.addPin).toHaveBeenCalledWith('test', 9, 'a', 'v2', {
      selector: '#main > p', rx: 0.4, ry: 0.6, text: 'Make it bigger', screen: 'Main', state: 'Empty', viewport: '360',
    }))
    await waitFor(() => expect(screen.getByTestId('panel-tab-changes')).toHaveAttribute('aria-selected', 'true'))
    expect(screen.queryByTestId('inspector-box')).not.toBeInTheDocument()
  })

  it('Esc closes the box', async () => {
    renderPage()
    await screen.findByTestId('demo-frame')
    await userEvent.click(screen.getByTestId('inspect-toggle'))
    fromFrame(elementClick)
    await screen.findByTestId('inspector-box')
    await userEvent.keyboard('{Escape}')
    expect(screen.queryByTestId('inspector-box')).not.toBeInTheDocument()
  })
})

describe('the chat', () => {
  const withSuggestion = (added: string | null = null) => chat({
    messages: [
      { id: 'm1', role: 'user', text: 'The heading?', at: '', applied_in: null, element: { selector: 'h1', text: 'Title', label: 'Title', screen: 'Main', state: 'Empty', viewport: '360', theme: 'dark' } },
      { id: 'm2', role: 'assistant', text: 'It is small.', at: '', applied_in: null, suggestions: [{ text: 'Make the heading larger', screen: 'Main', state: 'Empty', selector: 'h1', added }] },
    ],
  })

  it('shows the element on a message, and a suggestion as an editable line with Add to changes', async () => {
    m.getDesignChat.mockResolvedValue(withSuggestion())
    m.addPin.mockResolvedValue(pin('p1', { source: 'chat', status: 'proposed' }))
    renderPage()
    expect(await screen.findByTestId('chat-element-m1')).toHaveTextContent('Title · Main · Empty · phone · dark')
    const line = await screen.findByTestId('suggestion-text-m2-0')
    expect(m.addPin).not.toHaveBeenCalled() // nothing is added without the click
    await userEvent.clear(line)
    await userEvent.type(line, 'Make the heading much larger')
    await userEvent.click(screen.getByTestId('suggestion-add-m2-0'))
    await waitFor(() => expect(m.addPin).toHaveBeenCalledWith('test', 9, 'a', 'v2', {
      selector: 'h1', rx: 0.5, ry: 0.5, text: 'Make the heading much larger', source: 'chat', screen: 'Main', state: 'Empty', viewport: '360',
      from_suggestion: { message: 'm2', index: 0 },
    }))
  })

  it('an added suggestion cannot be added again', async () => {
    m.getDesignChat.mockResolvedValue(withSuggestion('p3'))
    renderPage()
    expect(await screen.findByTestId('suggestion-add-m2-0')).toHaveTextContent('Added')
    expect(screen.getByTestId('suggestion-add-m2-0')).toBeDisabled()
  })

  it('sends a plain message with no element', async () => {
    m.sendDesignChat.mockResolvedValue(chat())
    renderPage()
    await userEvent.type(await screen.findByTestId('chat-input'), 'Why blue?')
    await userEvent.click(screen.getByTestId('chat-send'))
    await waitFor(() => expect(m.sendDesignChat).toHaveBeenCalledWith('test', 9, 'a', 'v2', 'Why blue?', undefined, undefined))
  })
})

describe('the changes list and Apply', () => {
  it('counts the approved changes only and sends the version in view', async () => {
    m.listPins.mockResolvedValue([pin('p1'), pin('p2', { status: 'proposed' }), pin('p3', { source: 'chat', status: 'proposed' })])
    m.applyDesignChanges.mockResolvedValue(job())
    renderPage()
    await userEvent.click(await screen.findByTestId('panel-tab-changes'))
    const btn = await screen.findByTestId('apply-changes')
    await waitFor(() => expect(btn).toHaveTextContent('Apply changes (1 approved)'))
    expect(screen.getByTestId('apply-hint')).toHaveTextContent('Up to $2.00')
    await userEvent.click(btn)
    await waitFor(() => expect(m.applyDesignChanges).toHaveBeenCalledWith('test', 9, 'a', { version: 'v2' }))
  })

  it('asks to reopen the approved screens before it applies, and Cancel starts nothing', async () => {
    m.listPins.mockResolvedValue([pin('p1')])
    m.applyDesignChanges.mockRejectedValue(new HttpError(409, 'frozen', { reason: 'screen_frozen', screens: ['Main screen', 'Detail'] }))
    renderPage()
    await userEvent.click(await screen.findByTestId('panel-tab-changes'))
    const btn = await screen.findByTestId('apply-changes')
    await waitFor(() => expect(btn).toBeEnabled())
    await userEvent.click(btn)
    expect(await screen.findByTestId('reopen-apply')).toHaveTextContent('These changes are about 2 approved screens. Reopen them and apply?')
    expect(screen.getByTestId('reopen-apply-confirm')).toHaveTextContent('Reopen and apply')
    await userEvent.click(screen.getByTestId('reopen-apply-cancel'))
    await waitFor(() => expect(screen.queryByTestId('reopen-apply')).toBeNull())
    expect(m.applyDesignChanges).toHaveBeenCalledTimes(1)
  })

  it('is off with nothing approved, and while a job runs', async () => {
    renderPage()
    await userEvent.click(await screen.findByTestId('panel-tab-changes'))
    expect(await screen.findByTestId('apply-changes')).toBeDisabled()
    expect(screen.getByTestId('apply-hint')).toHaveTextContent('Approve changes')
  })

  it('shows the running apply job', async () => {
    m.getDesignOption.mockResolvedValue(option(['v1', 'v2'], { building: job() }))
    m.listPins.mockResolvedValue([pin('p1')])
    renderPage()
    expect(await screen.findByTestId('design-working')).toHaveTextContent('Applying changes into v3')
    await userEvent.click(screen.getByTestId('panel-tab-changes'))
    expect(screen.getByTestId('apply-changes')).toBeDisabled()
    expect(screen.getByTestId('inspect-toggle')).toBeDisabled()
  })

  it('moves the frame to the new version after Apply', async () => {
    m.listPins.mockResolvedValue([pin('p1')])
    m.applyDesignChanges.mockImplementation(async () => {
      m.getDesign.mockResolvedValue(studio(['v1', 'v2', 'v3']))
      m.getDesignOption.mockResolvedValue(option(['v1', 'v2', 'v3']))
      return job()
    })
    renderPage()
    await userEvent.click(await screen.findByTestId('panel-tab-changes'))
    const btn = await screen.findByTestId('apply-changes')
    await waitFor(() => expect(btn).toBeEnabled())
    await userEvent.click(btn)
    await waitFor(() => expect(screen.getByTestId('demo-frame')).toHaveAttribute('src', expect.stringContaining('/a/v3/index.html')))
    expect(where).toContain('version=v3')
  })
})

describe('on a phone', () => {
  const phone = () => {
    window.matchMedia = ((q: string) => ({
      matches: q.includes('max-width: 767px'), media: q, addEventListener: () => undefined, removeEventListener: () => undefined,
    })) as unknown as typeof window.matchMedia
  }

  it('keeps the panel in a bottom sheet with a 44 px handle, and the toolbar in an overflow menu', async () => {
    phone()
    renderPage()
    await screen.findByTestId('demo-frame')
    expect(screen.queryByTestId('focus-side')).not.toBeInTheDocument()
    const handle = screen.getByTestId('sheet-handle')
    expect(handle.className).toContain('h-12')
    expect(screen.getByTestId('focus-sheet')).toHaveAttribute('data-open', 'false')
    await userEvent.click(handle)
    expect(screen.getByTestId('focus-sheet')).toHaveAttribute('data-open', 'true')
    expect(await screen.findByTestId('chat-panel')).toBeInTheDocument()
    expect(screen.getByTestId('focus-more-actions')).toBeInTheDocument()
    expect(screen.getByTestId('screen-picker').className).toContain('max-md:h-11')
  })

  it('shows a running apply on the handle while the sheet is closed', async () => {
    phone()
    m.getDesignOption.mockResolvedValue(option(['v1', 'v2'], { building: job() }))
    renderPage()
    await screen.findByTestId('demo-frame')
    // the handle keeps one name; the progress is read from a separate status region
    await waitFor(() => expect(screen.getByTestId('sheet-status')).toHaveTextContent('Applying changes'))
    expect(screen.getByTestId('sheet-handle')).toHaveTextContent('Chat and changes')
    expect(screen.getByTestId('sheet-handle')).not.toHaveTextContent('Applying')
    expect(screen.getByTestId('sheet-handle').querySelector('[aria-live]')).toBeNull()
    await userEvent.click(screen.getByTestId('sheet-handle'))
    expect(screen.getByTestId('sheet-status')).toBeEmptyDOMElement()
  })

  it('renders Desktop at 1280 px and scales it to fit', async () => {
    phone()
    const size = (key: 'clientWidth' | 'clientHeight', v: number) => Object.defineProperty(HTMLElement.prototype, key, { configurable: true, get: () => v })
    size('clientWidth', 360)
    size('clientHeight', 700)
    try {
      renderPage('/r/test/design/9/view?option=a&version=v2&view=desktop')
      const frame = await screen.findByTestId('demo-frame')
      await waitFor(() => expect(frame.style.width).toBe('1280px'))
      expect(frame.style.transform).toBe(`scale(${360 / 1280})`)
    } finally {
      Reflect.deleteProperty(HTMLElement.prototype, 'clientWidth')
      Reflect.deleteProperty(HTMLElement.prototype, 'clientHeight')
    }
  })

  it('docks the inspector box on a phone and keeps its buttons 44 px', async () => {
    phone()
    renderPage()
    await screen.findByTestId('demo-frame')
    await userEvent.click(screen.getByTestId('inspect-toggle'))
    fromFrame(elementClick)
    const box = await screen.findByTestId('inspector-box')
    expect(box.className).toContain('bottom-14')
    expect(screen.getByTestId('inspector-ask').className).toContain('max-md:h-11')
    expect(screen.getByTestId('inspector-request').className).toContain('max-md:h-11')
  })
})

describe('the page chrome', () => {
  it('the focus view is full screen: no tab bar, no update banner; the studio page keeps them', () => {
    expect(isFocusView('/r/test/design/9/view')).toBe(true)
    expect(hasOwnMobileChrome('/r/test/design/9/view')).toBe(true)
    expect(hasOwnMobileChrome('/connect')).toBe(true) // the connect page shows no tab bar
    expect(isFocusView('/r/test/design/9')).toBe(false)
    expect(hasOwnMobileChrome('/r/test/design/9')).toBe(false)
  })
})
