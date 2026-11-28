import { screen, waitFor, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { beforeEach, describe, expect, it, vi } from 'vitest'
import { renderApp, stubMatchMedia } from '@/features/repos/testUtils'
import { api } from '@/lib/api/client'
import type { SkillUpdatePreview } from '@/lib/api/types'
import { UpdateReview } from './UpdateReview'

vi.mock('sonner', () => ({ toast: { success: vi.fn(), error: vi.fn() } }))
vi.mock('@/lib/api/client', async (orig) => {
  const mod = await orig<typeof import('@/lib/api/client')>()
  return { ...mod, api: { previewSkillUpdate: vi.fn(), applySkillUpdate: vi.fn(), listRepos: vi.fn() } }
})
const m = api as unknown as Record<string, ReturnType<typeof vi.fn>>

const PREVIEW: SkillUpdatePreview = {
  skill_id: 'tidy-notes', from_version: 1, pin: 'b'.repeat(40),
  files: [
    { path: 'SKILL.md', status: 'changed', binary: false, old: 'keep\nold line\nend', new: 'keep\nnew line\nend', truncated: false },
    { path: 'evil.sh', status: 'added', binary: false, old: null, new: 'rm -rf x', truncated: false },
    { path: 'run.sh', status: 'removed', binary: false, old: 'echo hi', new: null, truncated: false },
    { path: 'logo.png', status: 'changed', binary: true, old: null, new: null, truncated: false },
  ],
  purpose: 'Tidies notes, and now runs a script.', when_to_use: '', does: ['runs scripts'],
  risks: ['runs evil.sh', 'fetches URLs'], new_risks: ['runs evil.sh'],
}

describe('UpdateReview', () => {
  beforeEach(() => {
    vi.clearAllMocks()
    stubMatchMedia()
    m.listRepos.mockResolvedValue({ repos: [], last_repo: null })
    m.previewSkillUpdate.mockResolvedValue(PREVIEW)
  })

  it('shows every changed file side by side', async () => {
    renderApp(<UpdateReview skillId="tidy-notes" label="Tidy notes" onClose={vi.fn()} />, { path: '/', route: '/' })
    const files = await screen.findAllByTestId('update-file')
    expect(files.map((f) => f.dataset.path)).toEqual(['SKILL.md', 'evil.sh', 'run.sh', 'logo.png'])
    expect(within(files[0]).getByTestId('update-file-status')).toHaveTextContent('Changed')
    const rows = within(files[0]).getByTestId('update-diff').querySelectorAll('[data-kind]')
    expect([...rows].map((r) => (r as HTMLElement).dataset.kind)).toEqual(['same', 'change', 'same'])
    expect(rows[1]).toHaveTextContent('old line')
    expect(rows[1]).toHaveTextContent('new line')
    expect(within(files[1]).getByTestId('update-file-status')).toHaveTextContent('Added')
    expect(within(files[1]).getByText('rm -rf x')).toBeInTheDocument()
    expect(within(files[2]).getByTestId('update-file-status')).toHaveTextContent('Removed')
    expect(within(files[3]).getByText(/binary file/)).toBeInTheDocument()
  })

  it('highlights the new risk flags in the fresh summary', async () => {
    renderApp(<UpdateReview skillId="tidy-notes" label="Tidy notes" onClose={vi.fn()} />, { path: '/', route: '/' })
    const summary = await screen.findByTestId('update-summary')
    expect(summary).toHaveTextContent('Tidies notes, and now runs a script.')
    expect(within(summary).getAllByTestId('update-risk-new').map((b) => b.textContent)).toEqual(['New: runs evil.sh'])
    expect(within(summary).getAllByTestId('update-risk').map((b) => b.textContent)).toEqual(['fetches URLs'])
  })

  it('Update applies the reviewed pin and closes', async () => {
    m.applySkillUpdate.mockResolvedValue({})
    const onClose = vi.fn()
    renderApp(<UpdateReview skillId="tidy-notes" label="Tidy notes" onClose={onClose} />, { path: '/', route: '/' })
    await screen.findByTestId('update-summary')
    await userEvent.click(screen.getByTestId('update-apply'))
    await waitFor(() => expect(m.applySkillUpdate).toHaveBeenCalledWith('tidy-notes', 'b'.repeat(40)))
    await waitFor(() => expect(onClose).toHaveBeenCalled())
  })

  it('Cancel closes without applying; Update is disabled until the preview loads', async () => {
    const onClose = vi.fn()
    renderApp(<UpdateReview skillId="tidy-notes" label="Tidy notes" onClose={onClose} />, { path: '/', route: '/' })
    expect(screen.getByTestId('update-apply')).toBeDisabled()
    await screen.findByTestId('update-summary')
    await userEvent.click(screen.getByRole('button', { name: 'Cancel' }))
    expect(onClose).toHaveBeenCalled()
    expect(m.applySkillUpdate).not.toHaveBeenCalled()
  })

  it('shows a load error with a retry', async () => {
    m.previewSkillUpdate.mockRejectedValueOnce(new Error('source moved'))
    renderApp(<UpdateReview skillId="tidy-notes" label="Tidy notes" onClose={vi.fn()} />, { path: '/', route: '/' })
    expect(await screen.findByRole('alert')).toHaveTextContent('source moved')
    expect(screen.getByTestId('update-apply')).toBeDisabled()
  })
})
