// The tester review chat (#1095): the warning, the unresolved marks, and Approve / Decline / Refine per proposed change.
import { render, screen, waitFor, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { describe, expect, it, vi } from 'vitest'
import type { Pin, ReviewComment, ReviewImport } from '@/lib/api/types'
import { FeedbackChat } from './FeedbackChat'

const comment = (id: string, over: Partial<ReviewComment> = {}): ReviewComment => ({
  id, screen: 'Board', state: 'empty', viewport: { w: 1280, h: 800 }, selector: '#main', rx: 0.4, ry: 0.2, label: 'the list', text: `text of ${id}`, at: '', ...over,
})
const imp = (over: Partial<ReviewImport> = {}): ReviewImport => ({
  id: 'r1', option: 'a', version: 'v4', reviewed: 'v2', rating: 4, summary: 'Overall fine', created_at: '',
  warnings: ['This review is of v2; the demo is now at v4. Some comments may point at things that changed.'],
  unresolved: ['c2'], comments: [comment('c1'), comment('c2', { selector: '#gone' }), comment('c3', { selector: null })],
  message: 'Testers liked the layout.', changes: ['p1', 'p2'], job: 'j5', paused: false, ...over,
})
const pin = (id: string, over: Partial<Pin> = {}): Pin => ({
  id, selector: '#main', rx: 0.4, ry: 0.2, text: `change ${id}`, status: 'proposed', reason: '', created_at: '', source: 'tester', screen: 'Board', notes: ['c1'], ...over,
})

function setup(over: { imp?: Partial<ReviewImport>; pins?: Pin[]; editable?: boolean } = {}) {
  const on = { onApprove: vi.fn(), onDecline: vi.fn(), onRefine: vi.fn(), onShow: vi.fn(), onClose: vi.fn() }
  render(
    <FeedbackChat
      imp={imp(over.imp)} pins={over.pins ?? [pin('p1'), pin('p2', { notes: ['c2', 'c3'] })]} editable={over.editable ?? true} busy={false} refiningId={null} {...on}
    />,
  )
  return on
}

function setupAsync(over: { onDecline?: () => Promise<void>; onRefine?: () => Promise<void> }) {
  const on = { onApprove: vi.fn(), onDecline: vi.fn(over.onDecline ?? (() => Promise.resolve())), onRefine: vi.fn(over.onRefine ?? (() => Promise.resolve())), onShow: vi.fn(), onClose: vi.fn() }
  render(<FeedbackChat imp={imp()} pins={[pin('p1')]} editable busy={false} refiningId={null} {...on} />)
  return on
}

describe('FeedbackChat', () => {
  it('a failed Decline keeps the form open with the reason; a later success closes it', async () => {
    const on = setupAsync({})
    on.onDecline.mockRejectedValueOnce(new Error('server is down'))
    await userEvent.click(screen.getByTestId('fb-decline-p1'))
    await userEvent.type(screen.getByTestId('fb-reason-p1'), 'not now')
    await userEvent.click(screen.getByTestId('fb-decline-confirm-p1'))
    expect(await screen.findByTestId('fb-error-p1')).toHaveTextContent('server is down')
    expect(screen.getByTestId('fb-reason-p1')).toHaveValue('not now')
    await userEvent.click(screen.getByTestId('fb-decline-confirm-p1'))
    await waitFor(() => expect(screen.queryByTestId('fb-reason-p1')).toBeNull())
    expect(on.onDecline).toHaveBeenCalledTimes(2)
  })

  it('a failed Refine keeps the form open with the reply; a later success closes it', async () => {
    const on = setupAsync({})
    on.onRefine.mockRejectedValueOnce(new Error('agent busy'))
    await userEvent.click(screen.getByTestId('fb-refine-p1'))
    await userEvent.type(screen.getByTestId('fb-reply-p1'), 'make it a tab bar')
    await userEvent.click(screen.getByTestId('fb-refine-send-p1'))
    expect(await screen.findByTestId('fb-error-p1')).toHaveTextContent('agent busy')
    expect(screen.getByTestId('fb-reply-p1')).toHaveValue('make it a tab bar')
    await userEvent.click(screen.getByTestId('fb-refine-send-p1'))
    await waitFor(() => expect(screen.queryByTestId('fb-reply-p1')).toBeNull())
  })

  it('shows the agent message, the older-version warning and the unresolved comments with a mark', async () => {
    setup()
    expect(screen.getByTestId('feedback-message')).toHaveTextContent('Testers liked the layout.')
    expect(screen.getByTestId('feedback-warning')).toHaveTextContent('This review is of v2; the demo is now at v4. Some comments may point at things that changed.')
    expect(screen.getByTestId('feedback-unresolved')).toHaveTextContent('1 comment points at something that is not in v4')
    await userEvent.click(within(screen.getByTestId('fb-comments-p2')).getByText(/The 2 comments behind it/))
    expect(screen.getByTestId('fb-unresolved-c2')).toHaveTextContent('Not found in this version')
    expect(within(screen.getByTestId('fb-comment-c3')).queryByTestId('fb-unresolved-c3')).toBeNull()
    expect(screen.getByTestId('fb-comment-c3')).toHaveTextContent('text of c3')
  })

  it('has no warning when there is none, and says so when nothing was proposed', () => {
    setup({ imp: { warnings: [], changes: [] } })
    expect(screen.queryByTestId('feedback-warning')).toBeNull()
    expect(screen.getByTestId('feedback-none')).toBeInTheDocument()
  })

  it('shows a tester comment as text, never as markup', () => {
    setup({ imp: { comments: [comment('c1', { text: '<img src=x onerror=alert(1)>' })], unresolved: [] }, pins: [pin('p1')] })
    expect(document.querySelector('img')).toBeNull()
    expect(screen.getByTestId('fb-comment-c1')).toHaveTextContent('<img src=x onerror=alert(1)>')
  })

  it('approves a change', async () => {
    const on = setup()
    await userEvent.click(screen.getByTestId('fb-approve-p1'))
    expect(on.onApprove).toHaveBeenCalledWith(expect.objectContaining({ id: 'p1' }))
  })

  it('declines only with a one-line reason', async () => {
    const on = setup()
    await userEvent.click(screen.getByTestId('fb-decline-p1'))
    const confirm = screen.getByTestId('fb-decline-confirm-p1')
    expect(confirm).toBeDisabled()
    await userEvent.type(screen.getByTestId('fb-reason-p1'), '   ')
    expect(confirm).toBeDisabled()
    await userEvent.type(screen.getByTestId('fb-reason-p1'), 'not for this round')
    await userEvent.click(confirm)
    expect(on.onDecline).toHaveBeenCalledWith(expect.objectContaining({ id: 'p1' }), 'not for this round')
  })

  it('refines a change with a reply', async () => {
    const on = setup()
    await userEvent.click(screen.getByTestId('fb-refine-p2'))
    expect(screen.getByTestId('fb-refine-send-p2')).toBeDisabled()
    await userEvent.type(screen.getByTestId('fb-reply-p2'), 'make it a tab bar')
    await userEvent.click(screen.getByTestId('fb-refine-send-p2'))
    expect(on.onRefine).toHaveBeenCalledWith(expect.objectContaining({ id: 'p2' }), 'make it a tab bar')
  })

  it('shows a decided change without actions, and Show in the demo jumps to it', async () => {
    const on = setup({ pins: [pin('p1', { status: 'approved' }), pin('p2', { status: 'rejected', reason: 'later' })] })
    expect(screen.queryByTestId('fb-approve-p1')).toBeNull()
    expect(screen.getByTestId('fb-status-p1')).toHaveTextContent('Approved')
    expect(screen.getByTestId('fb-status-p2')).toHaveTextContent('Rejected')
    await userEvent.click(screen.getByTestId('fb-show-p2'))
    expect(on.onShow).toHaveBeenCalledWith(expect.objectContaining({ id: 'p2' }))
  })

  it('offers no decision when the step cannot be changed', () => {
    setup({ editable: false })
    expect(screen.queryByTestId('fb-approve-p1')).toBeNull()
  })

  it('is a full-screen sheet on a phone with 44 px controls', async () => {
    setup()
    const sheet = screen.getByTestId('feedback-chat')
    expect(sheet.className).toContain('w-full')
    expect(screen.getByTestId('feedback-chat-root').className).toContain('fixed inset-0')
    expect(screen.getByTestId('feedback-close').className).toContain('size-11')
    for (const id of ['fb-approve-p1', 'fb-decline-p1', 'fb-refine-p1', 'fb-show-p1']) expect(screen.getByTestId(id).className).toContain('max-md:h-11')
    await userEvent.click(screen.getByTestId('fb-decline-p1'))
    expect(screen.getByTestId('fb-reason-p1').className).toContain('max-md:h-11')
    expect(screen.getByTestId('fb-decline-confirm-p1').className).toContain('max-md:h-11')
  })

  it('closes with Escape', async () => {
    const on = setup()
    await userEvent.keyboard('{Escape}')
    expect(on.onClose).toHaveBeenCalled()
  })

  it('moves focus into the dialog, keeps Tab inside, and gives focus back on close', async () => {
    const opener = document.createElement('button')
    document.body.appendChild(opener)
    opener.focus()
    const { unmount } = render(
      <FeedbackChat imp={imp()} pins={[pin('p1')]} editable busy={false} refiningId={null} onApprove={vi.fn()} onDecline={vi.fn()} onRefine={vi.fn()} onShow={vi.fn()} onClose={vi.fn()} />,
    )
    expect(screen.getByTestId('feedback-close')).toHaveFocus()
    await userEvent.tab({ shift: true })
    expect(screen.getByTestId('feedback-chat')).toContainElement(document.activeElement as HTMLElement)
    expect(document.body.style.overflow).toBe('hidden')
    unmount()
    expect(opener).toHaveFocus()
    expect(document.body.style.overflow).toBe('')
    opener.remove()
  })
})
