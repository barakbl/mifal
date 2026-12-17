// The chat dock (#949): on every step of the studio, open by default, collapsible to a tab, a bottom sheet on a phone.
import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { render, screen, waitFor } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { MemoryRouter, Route, Routes } from 'react-router'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { api } from '@/lib/api/client'
import type { BriefState, StudioState } from '@/lib/api/types'
import DesignStudioPage from './DesignStudioPage'
import { contextBadges, promptsFor } from './chatContext'

vi.mock('@/lib/api/client', async (orig) => {
  const mod = await orig<typeof import('@/lib/api/client')>()
  return {
    ...mod,
    api: {
      getDesign: vi.fn(), getBrief: vi.fn(), getOptionsPlan: vi.fn(), listRepos: vi.fn(), getScreens: vi.fn(), getFinishGate: vi.fn(),
      listPins: vi.fn(), getDesignChat: vi.fn(), sendDesignChat: vi.fn(),
    },
  }
})
vi.mock('sonner', () => ({ toast: { success: vi.fn(), error: vi.fn(), info: vi.fn() } }))
vi.mock('@/components/site-header', () => ({ SiteHeader: () => <header /> }))
const m = api as unknown as Record<string, ReturnType<typeof vi.fn>>

const studio = (over: Partial<StudioState> = {}): StudioState => ({
  ticket: '9', seq: 1, status: 'waiting', stage: 'Design studio', budget_usd: 10, spent_usd: 1, remaining_usd: 9, paused: false, jobs: [], options: [], ...over,
})
const brief = (over: Partial<BriefState> = {}): BriefState => ({
  markdown: '# T\n\n## Open questions\n- Who may edit?\n', has_ui: true, approved: true, comment_url: null, demos_exist: false, ...over,
})

function renderPage() {
  render(
    <QueryClientProvider client={new QueryClient({ defaultOptions: { queries: { retry: false }, mutations: { retry: false } } })}>
      <MemoryRouter initialEntries={['/r/test/design/9']}>
        <Routes><Route path="/r/:repo/design/:issue" element={<DesignStudioPage />} /></Routes>
      </MemoryRouter>
    </QueryClientProvider>,
  )
}

const store = new Map<string, string>()
const media = (phone: boolean) => {
  window.matchMedia = ((q: string) => ({
    matches: phone && q.includes('max-width: 767px'), media: q, addEventListener: () => undefined, removeEventListener: () => undefined,
  })) as unknown as typeof window.matchMedia
}

beforeEach(() => {
  vi.clearAllMocks()
  store.clear()
  vi.stubGlobal('localStorage', { getItem: (k: string) => store.get(k) ?? null, setItem: (k: string, v: string) => void store.set(k, v), removeItem: (k: string) => void store.delete(k) })
  media(false)
  m.getDesign.mockResolvedValue(studio())
  m.getBrief.mockResolvedValue(brief())
  m.getOptionsPlan.mockResolvedValue({ rounds: [], current: 0, picked: null, brief_changed: false, build_cap_usd: 5 })
  m.getScreens.mockResolvedValue({ screens: [], version: 'v1' })
  m.getFinishGate.mockResolvedValue({ can_finish: false, review_version: 'v1', blockers: [], carried: 0, missing_shots: [], open_questions: 0, unapproved: [] })
  m.listPins.mockResolvedValue([])
  m.getDesignChat.mockResolvedValue({ messages: [], paused: false })
})
afterEach(() => vi.unstubAllGlobals())

describe('chatContext', () => {
  it('has prompts for every step and a badge only for what is known', () => {
    expect(promptsFor('brief').length).toBeGreaterThan(0)
    expect(promptsFor(null)).toEqual(promptsFor('refine'))
    expect(contextBadges({ step: 'refine', screen: 'Board', state: 'empty', element: '#chips' }).map((b) => b.label)).toEqual(['Refine', 'Board · empty', '#chips'])
    expect(contextBadges({ step: 'brief' }).map((b) => b.label)).toEqual(['Brief'])
  })
})

describe('the chat dock on the studio page', () => {
  it('is open by default, with example prompts, the step it knows, and the input off before an option is built', async () => {
    renderPage()
    expect(await screen.findByTestId('chat-dock')).toBeInTheDocument()
    await waitFor(() => expect(screen.getByTestId('chat-context-step')).toHaveTextContent('Options'))
    expect(screen.getAllByTestId('chat-prompt').length).toBeGreaterThan(1)
    expect(screen.getAllByTestId('chat-prompt')[0]).toBeDisabled()
    expect(screen.getByTestId('chat-blocked')).toHaveTextContent('Chat opens once an option is built.')
    expect(m.getDesignChat).not.toHaveBeenCalled()
  })

  it('collapses to a tab, remembers it, and opens again from the tab', async () => {
    const user = userEvent.setup()
    renderPage()
    await user.click(await screen.findByTestId('chat-collapse'))
    expect(screen.queryByTestId('chat-dock')).toBeNull()
    expect(screen.getByTestId('chat-tab')).toHaveAttribute('aria-expanded', 'false')
    expect(store.get('mifal.design.chatCollapsed')).toBe('1')
    await user.click(screen.getByTestId('chat-tab'))
    expect(await screen.findByTestId('chat-dock')).toBeInTheDocument()
    expect(store.get('mifal.design.chatCollapsed')).toBe('0')
  })

  it('starts collapsed when it was collapsed before', async () => {
    store.set('mifal.design.chatCollapsed', '1')
    renderPage()
    expect(await screen.findByTestId('chat-tab')).toBeInTheDocument()
    expect(screen.queryByTestId('chat-dock')).toBeNull()
  })

  it('sends an example prompt once a version is built', async () => {
    m.getDesign.mockResolvedValue(studio({ options: [{ id: 'a', versions: ['v1'] }] }))
    m.sendDesignChat.mockResolvedValue({ messages: [{ id: 'm1', role: 'user', text: 'x' }], paused: false })
    const user = userEvent.setup()
    renderPage()
    await waitFor(() => expect(screen.getAllByTestId('chat-prompt')[0]).toBeEnabled())
    const first = screen.getAllByTestId('chat-prompt')[0]
    const text = first.textContent
    await user.click(first)
    await waitFor(() => expect(m.sendDesignChat).toHaveBeenCalledWith('test', 9, 'a', 'v1', text, undefined, undefined))
  })

  const threeOptions = (picked: string | null) => ({
    rounds: [{
      n: 1, brief_sha: 's', options: ['a', 'b', 'c'].map((id) => ({ id, name: `Name ${id}`, direction: `Direction ${id}`, round: 1 })),
    }],
    current: 1, picked, brief_changed: false, build_cap_usd: 5,
  })
  const threeBuilt = studio({ options: [{ id: 'a', versions: ['v1'] }, { id: 'b', versions: ['v1'] }, { id: 'c', versions: ['v1'] }] })

  it('brings an idea over from another built option, as the focus view does', async () => {
    m.getDesign.mockResolvedValue(threeBuilt)
    m.getOptionsPlan.mockResolvedValue(threeOptions('a'))
    m.sendDesignChat.mockResolvedValue({ messages: [{ id: 'm1', role: 'user', text: 'x' }], paused: false })
    const user = userEvent.setup()
    renderPage()
    const bring = await screen.findByTestId('bring-select')
    // the picked option is the one the chat is about: only the others can be brought over
    expect([...bring.querySelectorAll('option')].map((o) => o.value).filter(Boolean)).toEqual(['b', 'c'])
    await user.selectOptions(bring, 'c')
    await user.type(screen.getByTestId('chat-input'), 'Show the CLI commands like C')
    await user.click(screen.getByTestId('chat-send'))
    await waitFor(() => expect(m.sendDesignChat).toHaveBeenCalledWith('test', 9, 'a', 'v1', 'Show the CLI commands like C', { option: 'c' }, undefined))
  })

  it('says to pick an option while several are built and none is picked', async () => {
    m.getDesign.mockResolvedValue(threeBuilt)
    m.getOptionsPlan.mockResolvedValue(threeOptions(null))
    renderPage()
    await waitFor(() => expect(screen.getByTestId('chat-blocked')).toHaveTextContent('Pick one of the options to chat'))
    expect(screen.queryByTestId('chat-input')).toBeNull()
    expect(screen.queryByTestId('bring-select')).toBeNull()
  })

  it('shows an answer with a suggested change, "Add to changes" and "Edit first"', async () => {
    m.getDesign.mockResolvedValue(studio({ options: [{ id: 'a', versions: ['v1'] }] }))
    m.getDesignChat.mockResolvedValue({
      paused: false,
      messages: [{ id: 'm2', role: 'assistant', text: 'Yes.', suggestions: [{ text: 'Chips scroll sideways', screen: 'Board', state: 'phone' }] }],
    })
    renderPage()
    expect(await screen.findByTestId('suggestion-m2-0')).toHaveTextContent('Suggested change')
    expect(screen.getByTestId('suggestion-add-m2-0')).toHaveTextContent('Add to changes')
    expect(screen.getByTestId('suggestion-edit-m2-0')).toBeInTheDocument()
  })

  it('is a button and a bottom sheet on a phone', async () => {
    media(true)
    const user = userEvent.setup()
    renderPage()
    await user.click(await screen.findByTestId('chat-fab'))
    expect(screen.getByRole('dialog', { name: 'Chat' })).toBeInTheDocument()
    expect(screen.getByTestId('chat-panel')).toBeInTheDocument()
    await user.click(screen.getByTestId('chat-sheet-close'))
    expect(screen.queryByRole('dialog')).toBeNull()
    expect(screen.getByTestId('chat-fab')).toBeInTheDocument()
  })
})
