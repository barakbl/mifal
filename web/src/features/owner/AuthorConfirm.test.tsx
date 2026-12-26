import { render, screen, waitFor } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { act } from 'react'
import { afterEach, describe, expect, it, vi } from 'vitest'
import { HttpError } from '@/lib/api/client'
import { withAuthorConfirm } from '@/lib/api/client/author'
import { answerAuthorConfirm } from '@/lib/author-confirm'
import { stubMatchMedia } from '@/features/repos/testUtils'
import { AuthorConfirm } from './AuthorConfirm'
import { AuthorNote } from './AuthorNote'

const ticket = { number: 12, title: 'Add a dark theme', author: 'octocat', bot: false, text_sha: 'abc123', excerpt: '<b>The page</b> is too bright.' }
const needsOk = () => new HttpError(409, 'Written by @octocat, not you.', { reason: 'author_confirm', tickets: [ticket] })

afterEach(() => answerAuthorConfirm(false))

describe('AuthorNote', () => {
  it('says who wrote it, and names a bot as a bot', () => {
    const { rerender } = render(<AuthorNote writtenBy={{ login: 'octocat', bot: false }} />)
    expect(screen.getByTestId('author-note')).toHaveTextContent('Written by @octocat, not you')
    rerender(<AuthorNote writtenBy={{ login: 'dependabot[bot]', bot: true }} />)
    expect(screen.getByTestId('author-note')).toHaveTextContent('Written by the bot @dependabot[bot], not you')
  })

  it('shows nothing for the owner', () => {
    render(<AuthorNote writtenBy={null} />)
    expect(screen.queryByTestId('author-note')).toBeNull()
  })
})

describe('withAuthorConfirm', () => {
  it('asks once, shows the text as plain text, and repeats the call with the shown hash', async () => {
    stubMatchMedia()
    render(<AuthorConfirm />)
    const send = vi.fn().mockRejectedValueOnce(needsOk()).mockResolvedValueOnce('moved')
    let result: unknown
    act(() => { void withAuthorConfirm({ to: 'ready' } as { to: string; ok_texts?: Record<string, string> }, send).then((r) => { result = r }) })
    const dialog = await screen.findByTestId('author-confirm')
    expect(dialog).toHaveTextContent('Written by @octocat, not you')
    expect(dialog).toHaveTextContent('<b>The page</b> is too bright.') // not rendered as markup
    expect(send).toHaveBeenCalledTimes(1)
    await userEvent.click(screen.getByTestId('author-confirm-yes'))
    await waitFor(() => expect(result).toBe('moved'))
    expect(send).toHaveBeenLastCalledWith({ to: 'ready', ok_texts: { '12': 'abc123' } })
  })

  it('does not repeat the call when the person says not now', async () => {
    stubMatchMedia()
    render(<AuthorConfirm />)
    const send = vi.fn().mockRejectedValue(needsOk())
    const failed = vi.fn()
    act(() => { void withAuthorConfirm({}, send).catch(failed) })
    await userEvent.click(await screen.findByTestId('author-confirm-no'))
    await waitFor(() => expect(failed).toHaveBeenCalled())
    expect(send).toHaveBeenCalledTimes(1)
  })

  it('passes other errors through', async () => {
    const other = new HttpError(409, 'run is active', { reason: 'run_active' })
    await expect(withAuthorConfirm({}, vi.fn().mockRejectedValue(other))).rejects.toBe(other)
  })
})
