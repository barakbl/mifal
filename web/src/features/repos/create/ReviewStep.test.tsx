import { screen, waitFor } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { beforeEach, describe, expect, it, vi } from 'vitest'
import { api } from '@/lib/api/client'
import type { ReviewFile, ReviewResult } from '@/lib/api/types'
import { renderApp } from '../testUtils'
import type { RepoDraft } from './NewRepoForm'
import { ReviewStep } from './ReviewStep'

vi.mock('@/lib/api/client', async (orig) => {
  const mod = await orig<typeof import('@/lib/api/client')>()
  return { ...mod, api: { reviewFolder: vi.fn(), addToGitignore: vi.fn() } }
})
vi.mock('sonner', () => ({ toast: { success: vi.fn(), error: vi.fn() } }))
const m = api as unknown as Record<string, ReturnType<typeof vi.fn>>

const PATH = '/Users/orenk/dev/recipes-site'
const file = (path: string, over: Partial<ReviewFile> = {}): ReviewFile => ({ path, size: 1200, secret: false, reason: null, big: false, ...over })
const SECRET = file('.env', { size: 214, secret: true, reason: 'STRIPE_SECRET_KEY=sk_live_… looks like a live API key' })
const BIG = file('intro.mov', { size: 224395264, big: true, reason: '214 MB: GitHub refuses files over 100 MB' })
const result = (files: ReviewFile[]): ReviewResult => ({
  folder: PATH, visibility: 'private', files, secret_count: files.filter((f) => f.secret).length, big_count: files.filter((f) => f.big).length,
  warning: files.some((f) => f.secret || f.big) ? 'normal' : 'none', total: files.length, truncated: false,
})
const draft = (over: Partial<RepoDraft> = {}): RepoDraft => ({
  owner: 'orenk', name: 'recipes-site', visibility: 'private', description: '', starter: { readme: true, gitignore: 'None', license: 'None' }, ...over,
})

function setup(files: ReviewFile[], d: RepoDraft = draft(), after?: ReviewFile[]) {
  // `after`: what the review lists once the flagged files are in .gitignore
  if (after) m.reviewFolder.mockResolvedValueOnce(result(files)).mockResolvedValue(result(after))
  else m.reviewFolder.mockResolvedValue(result(files))
  const onPush = vi.fn()
  renderApp(<ReviewStep path={PATH} draft={d} onBack={vi.fn()} onPush={onPush} />)
  return { onPush }
}

beforeEach(() => vi.resetAllMocks())

describe('ReviewStep', () => {
  it('clean: nothing flagged; Push waits for the confirmation (R22)', async () => {
    const { onPush } = setup([file('README.md'), file('src/a.ts')])
    expect(await screen.findByTestId('review-clean')).toBeInTheDocument()
    expect(screen.getByText(/^2 files to commit · /)).toBeInTheDocument()
    const push = screen.getByTestId('push-btn')
    expect(push).toBeDisabled()
    await userEvent.click(screen.getByTestId('review-confirm'))
    expect(push).toBeEnabled()
    await userEvent.click(push)
    expect(onPush).toHaveBeenCalledOnce()
  })

  it('flagged: lists the secret and adds it to .gitignore, then the note changes (R23, R25)', async () => {
    setup([file('README.md'), SECRET], draft(), [file('README.md')])
    m.addToGitignore.mockResolvedValue({ added: ['.env'], already: [] })
    expect(await screen.findByTestId('review-flags')).toHaveTextContent('1 file looks like a secret')
    expect(screen.queryByTestId('public-strong')).not.toBeInTheDocument()
    await userEvent.click(screen.getByTestId('ignore-all'))
    expect(m.addToGitignore).toHaveBeenCalledWith(PATH, ['.env'])
    expect(m.reviewFolder).toHaveBeenLastCalledWith(PATH, 'private')
    expect(await screen.findByTestId('review-ignored')).toHaveTextContent('1 file added to .gitignore')
    expect(screen.getByText(/^1 file to commit · /)).toBeInTheDocument()
  })

  it('adding to .gitignore clears a confirmation already ticked', async () => {
    setup([file('README.md'), SECRET], draft(), [file('README.md')])
    m.addToGitignore.mockResolvedValue({ added: ['.env'], already: [] })
    await userEvent.click(await screen.findByTestId('review-confirm'))
    await userEvent.click(screen.getByTestId('ignore-one'))
    await waitFor(() => expect(screen.getByTestId('review-confirm')).not.toBeChecked())
    expect(screen.getByTestId('push-btn')).toBeDisabled()
  })

  it('a cut list says how many files there really are', async () => {
    m.reviewFolder.mockResolvedValue({ ...result([file('README.md')]), total: 5000, truncated: true })
    renderApp(<ReviewStep path={PATH} draft={draft()} onBack={vi.fn()} onPush={vi.fn()} />)
    expect(await screen.findByText('5000 files to commit (showing 1)')).toBeInTheDocument()
  })

  it('big file: the push stays blocked until it is ignored (R24)', async () => {
    setup([file('README.md'), BIG])
    expect(await screen.findByTestId('review-flags')).toHaveTextContent('over 100 MB')
    await userEvent.click(screen.getByTestId('review-confirm'))
    expect(screen.getByTestId('push-btn')).toBeDisabled()
  })

  it('public with a flagged file: the stronger warning and the stronger confirmation (R26)', async () => {
    setup([file('README.md'), SECRET], draft({ visibility: 'public' }))
    expect(await screen.findByTestId('public-strong')).toHaveTextContent('orenk/recipes-site will be public.')
    expect(screen.getByTestId('confirm-row')).toHaveTextContent('fine for anyone to read')
    expect(screen.getByTestId('push-btn')).toHaveTextContent('Commit and push publicly')
  })

  it('shows a plain error when the files cannot be listed', async () => {
    m.reviewFolder.mockRejectedValue(new Error('boom /Users/orenk/x'))
    renderApp(<ReviewStep path={PATH} draft={draft()} onBack={vi.fn()} onPush={vi.fn()} />)
    expect(await screen.findByTestId('review-failed')).not.toHaveTextContent('/Users')
    expect(screen.getByTestId('push-btn')).toBeDisabled()
  })
})
