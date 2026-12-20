import { screen, waitFor } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { toast } from 'sonner'
import { beforeEach, describe, expect, it, vi } from 'vitest'
import { api } from '@/lib/api/client'
import { renderWithProviders } from '@/features/runs/testUtils'
import { makeIdea } from './fixtures'
import { ideaText, MAX_IDEA_TEXT, SaveAsIdeaButton } from './SaveAsIdeaButton'

vi.mock('@/lib/api/client', async (orig) => {
  const mod = await orig<typeof import('@/lib/api/client')>()
  return { ...mod, api: { createIdea: vi.fn() } }
})
vi.mock('sonner', () => ({ toast: { success: vi.fn(), error: vi.fn() } }))

const m = api as unknown as Record<string, ReturnType<typeof vi.fn>>

beforeEach(() => vi.clearAllMocks())

describe('SaveAsIdeaButton', () => {
  it('saves with the run source, toasts with an Open action and becomes a link', async () => {
    m.createIdea.mockResolvedValue({ idea: makeIdea(9), suggested_tags: [] })
    renderWithProviders(<SaveAsIdeaButton text="Add a retry" detail="run #118 · follow-up" />)
    await userEvent.click(screen.getByTestId('save-as-idea'))
    await waitFor(() => expect(m.createIdea).toHaveBeenCalledWith('test', { text: 'Add a retry', source_kind: 'run', source_detail: 'run #118 · follow-up' }))
    expect(await screen.findByTestId('saved-idea')).toHaveAttribute('href', '/r/test/ideas/9')
    expect(screen.queryByTestId('save-as-idea')).toBeNull() // no second save
    expect(vi.mocked(toast.success).mock.calls[0][0]).toBe('Saved as idea #9')
    expect(vi.mocked(toast.success).mock.calls[0][1]).toMatchObject({ action: { label: 'Open' } })
  })

  it('toasts the error and stays clickable', async () => {
    m.createIdea.mockRejectedValue(new Error('server down'))
    renderWithProviders(<SaveAsIdeaButton text="x" detail="chat" />)
    await userEvent.click(screen.getByTestId('save-as-idea'))
    await waitFor(() => expect(toast.error).toHaveBeenCalledWith('Could not save the idea: server down'))
    expect(screen.getByTestId('save-as-idea')).toBeEnabled()
  })

  it('renders nothing for blank text and caps long text with an ellipsis', () => {
    const { container } = renderWithProviders(<SaveAsIdeaButton text="  " detail="chat" />)
    expect(container).toBeEmptyDOMElement()
    const cut = ideaText('a'.repeat(MAX_IDEA_TEXT + 50))
    expect(cut).toHaveLength(MAX_IDEA_TEXT)
    expect(cut.endsWith('…')).toBe(true)
  })
})
