import { render, screen, waitFor } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { beforeEach, describe, expect, it, vi } from 'vitest'
import { renderApp, stubMatchMedia } from '@/features/repos/testUtils'
import { api } from '@/lib/api/client'
import { toast } from 'sonner'
import { makeIdea } from './fixtures'
import { QuickAddButton } from './QuickAddDialog'

const custom = vi.hoisted(() => vi.fn())
vi.mock('sonner', () => ({ toast: { custom, success: vi.fn(), error: vi.fn() } }))
vi.mock('@/lib/api/client', async (orig) => {
  const mod = await orig<typeof import('@/lib/api/client')>()
  return { ...mod, api: { listRepos: vi.fn(), createIdea: vi.fn(), patchIdea: vi.fn() } }
})
const m = api as unknown as Record<string, ReturnType<typeof vi.fn>>

const renderButton = () => renderApp(<QuickAddButton />, { path: '/r/widgets/board', route: '/r/:repo/board' })

beforeEach(() => {
  vi.clearAllMocks()
  stubMatchMedia(false)
})

describe('QuickAddButton', () => {
  it('opens a modal with one field, saves with source header and toasts the suggested tags', async () => {
    m.createIdea.mockResolvedValue({ idea: makeIdea(3, { tags: ['ui'] }), suggested_tags: ['ui'] })
    renderButton()
    await userEvent.click(screen.getByRole('button', { name: 'Quick add idea' }))
    await userEvent.type(await screen.findByLabelText('New idea'), 'Dark mode')
    await userEvent.click(screen.getByRole('button', { name: 'Save' }))
    await waitFor(() => expect(m.createIdea).toHaveBeenCalledWith('widgets', { text: 'Dark mode', source_kind: 'header' }))
    await waitFor(() => expect(custom).toHaveBeenCalledTimes(1))
    await waitFor(() => expect(screen.queryByLabelText('New idea')).toBeNull())
  })

  it('shows a failure under the field and keeps the text', async () => {
    m.createIdea.mockRejectedValue(new Error('server is down'))
    renderButton()
    await userEvent.click(screen.getByRole('button', { name: 'Quick add idea' }))
    const field = await screen.findByLabelText('New idea')
    await userEvent.type(field, 'Dark mode')
    await userEvent.click(screen.getByRole('button', { name: 'Save' }))
    expect(await screen.findByRole('alert')).toHaveTextContent('server is down')
    expect(field).toHaveValue('Dark mode')
    expect(custom).not.toHaveBeenCalled()
  })

  it('Cancel closes it without saving', async () => {
    renderButton()
    await userEvent.click(screen.getByRole('button', { name: 'Quick add idea' }))
    await userEvent.click(await screen.findByRole('button', { name: 'Cancel' }))
    await waitFor(() => expect(screen.queryByLabelText('New idea')).toBeNull())
    expect(m.createIdea).not.toHaveBeenCalled()
  })

  it('on desktop Enter saves and Shift+Enter adds a line', async () => {
    m.createIdea.mockResolvedValue({ idea: makeIdea(3), suggested_tags: [] })
    renderButton()
    await userEvent.click(screen.getByRole('button', { name: 'Quick add idea' }))
    const field = await screen.findByLabelText('New idea')
    await userEvent.type(field, 'One{Shift>}{Enter}{/Shift}Two')
    expect(m.createIdea).not.toHaveBeenCalled()
    expect(field).toHaveValue('One\nTwo')
    await userEvent.type(field, '{Enter}')
    await waitFor(() => expect(m.createIdea).toHaveBeenCalledWith('widgets', { text: 'One\nTwo', source_kind: 'header' }))
  })

  it('on a phone Enter adds a line and only the Save button saves', async () => {
    stubMatchMedia(true)
    m.createIdea.mockResolvedValue({ idea: makeIdea(3), suggested_tags: [] })
    renderButton()
    await userEvent.click(screen.getByRole('button', { name: 'Quick add idea' }))
    const field = await screen.findByLabelText('New idea')
    await userEvent.type(field, 'One{Enter}Two')
    expect(m.createIdea).not.toHaveBeenCalled()
    expect(field).toHaveValue('One\nTwo')
    await userEvent.click(screen.getByRole('button', { name: 'Save' }))
    await waitFor(() => expect(m.createIdea).toHaveBeenCalledWith('widgets', { text: 'One\nTwo', source_kind: 'header' }))
  })

  it('a failed tag save shows an error toast that says the tags were not saved', async () => {
    const errSpy = vi.spyOn(console, 'error').mockImplementation(() => undefined)
    m.createIdea.mockResolvedValue({ idea: makeIdea(3, { tags: [] }), suggested_tags: ['ui'] })
    m.patchIdea.mockRejectedValue(new Error('offline'))
    renderButton()
    await userEvent.click(screen.getByRole('button', { name: 'Quick add idea' }))
    await userEvent.type(await screen.findByLabelText('New idea'), 'Dark mode{Enter}')
    await waitFor(() => expect(custom).toHaveBeenCalledTimes(1))
    render((custom.mock.calls[0][0] as () => React.ReactElement)())
    await userEvent.click(screen.getByRole('button', { name: '#ui' }))
    await waitFor(() => expect(toast.error).toHaveBeenCalledWith(expect.stringMatching(/tags were not saved/i)))
    errSpy.mockRestore()
  })
})
