import { fireEvent, screen, waitFor } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { beforeEach, describe, expect, it, vi } from 'vitest'
import { renderApp, stubMatchMedia } from '@/features/repos/testUtils'
import { api } from '@/lib/api/client'
import { makeIdea } from '../fixtures'
import { FilesSection } from './FilesSection'
import { MAX_FILE_BYTES } from './touch'

vi.mock('@/lib/api/client', async (orig) => {
  const mod = await orig<typeof import('@/lib/api/client')>()
  return { ...mod, api: { listRepos: vi.fn(), uploadIdeaFile: vi.fn(), deleteIdeaFile: vi.fn(), ideaFileUrl: (r: string, i: number, f: number) => `/f/${r}/${i}/${f}` } }
})
const m = api as unknown as Record<string, ReturnType<typeof vi.fn>>

const files = [
  { id: 1, name: 'shot.png', mime: 'image/png', size: 2048, is_image: true, created_at: '2026-12-01T10:00:00Z' },
  { id: 2, name: 'notes.pdf', mime: 'application/pdf', size: 3 * 1024 * 1024, is_image: false, created_at: '2026-12-01T10:00:00Z' },
]
const render = (list = files) => renderApp(<FilesSection idea={makeIdea(7, { files: list })} />, { path: '/r/widgets/x', route: '/r/:repo/x' })

beforeEach(() => {
  vi.clearAllMocks()
  stubMatchMedia(false)
  m.listRepos.mockResolvedValue({ repos: [], last_repo: null })
})

describe('FilesSection', () => {
  it('lists files, previews an image and downloads the rest', async () => {
    render()
    expect(screen.getByRole('link', { name: 'notes.pdf' })).toHaveAttribute('download', 'notes.pdf')
    await userEvent.click(screen.getByRole('button', { name: 'Preview shot.png' }))
    expect(await screen.findByTestId('image-lightbox')).toBeInTheDocument()
  })

  it('refuses a file over the limit with the reason and sends nothing', async () => {
    render([])
    const big = new File(['x'], 'huge.zip')
    Object.defineProperty(big, 'size', { value: MAX_FILE_BYTES + 1 })
    fireEvent.change(screen.getByTestId('file-input'), { target: { files: [big] } })
    expect(await screen.findByTestId('upload-error')).toHaveTextContent('huge.zip: file is 10 MB; the limit is 10 MB. next: pick a smaller file')
    expect(m.uploadIdeaFile).not.toHaveBeenCalled()
  })

  it('shows the server reason when it answers 413', async () => {
    const { HttpError } = await vi.importActual<typeof import('@/lib/api/client')>('@/lib/api/client')
    m.uploadIdeaFile.mockRejectedValue(new HttpError(413, 'file is 12 MB; the limit is 10 MB. next: pick a smaller file or link to it instead'))
    render([])
    fireEvent.change(screen.getByTestId('file-input'), { target: { files: [new File(['x'], 'a.bin')] } })
    await waitFor(() => expect(screen.getByTestId('upload-error')).toHaveTextContent('a.bin: file is 12 MB'))
  })

  it('uploads a small file', async () => {
    m.uploadIdeaFile.mockResolvedValue(files[0])
    render([])
    const f = new File(['hello'], 'a.txt')
    fireEvent.change(screen.getByTestId('file-input'), { target: { files: [f] } })
    await waitFor(() => expect(m.uploadIdeaFile).toHaveBeenCalledWith(expect.any(String), 7, f))
    expect(screen.queryByTestId('upload-error')).toBeNull()
  })
})
