import { render, screen, waitFor } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { describe, expect, it, vi } from 'vitest'
import type { ReplaceFacts } from '@/lib/api/types/issues'
import { ReplaceDialog } from './ReplaceDialog'

const full: ReplaceFacts = {
  pr: 463, head_sha: 'f0e31e0aaaa', typecheck: true, tests: true, ci: 'pending',
  run: { seq: 4, status: 'failed', failed_step: 'GitHub CI' }, estimate: { duration_ms: 3600000, cost_usd: 4.5 },
  recommend: 'continue', recommend_why: 'The last run got past the Coder.',
}

function show(facts: ReplaceFacts | null) {
  const h = { onContinue: vi.fn(), onStartOver: vi.fn(), onCancel: vi.fn() }
  render(<ReplaceDialog facts={facts} issue={454} {...h} />)
  return h
}

describe('ReplaceDialog', () => {
  it('shows the facts it gets', async () => {
    show(full)
    const d = await screen.findByTestId('replace-dialog')
    expect(d).toHaveTextContent('Retry #454: PR #463 already has this ticket')
    expect(screen.getByTestId('replace-facts')).toHaveTextContent('head f0e31e0 · typecheck ✓ tests ✓ · CI running · last run failed in GitHub CI')
    expect(d).toHaveTextContent('~1 h')
    expect(d).toHaveTextContent('~$4.50')
  })

  it('leaves out the facts it does not get', async () => {
    show({ pr: 5 })
    const d = await screen.findByTestId('replace-dialog')
    expect(screen.getByTestId('replace-facts')).not.toHaveTextContent(/head|typecheck|tests|CI|last run/)
    expect(d).not.toHaveTextContent('~$')
    expect(screen.queryByText('Recommended')).not.toBeInTheDocument()
  })

  it('recommends what the server says, with the why', async () => {
    show(full)
    await screen.findByTestId('replace-dialog')
    expect(screen.getByTestId('replace-recommended-continue')).toBeInTheDocument()
    expect(screen.queryByTestId('replace-recommended-start_over')).not.toBeInTheDocument()
    expect(screen.getByTestId('replace-why-continue')).toHaveTextContent('got past the Coder')
  })

  it('hides the badge from the button name and links each help text to its button', async () => {
    show(full)
    const cont = await screen.findByTestId('replace-continue')
    expect(screen.getByTestId('replace-recommended-continue')).toHaveAttribute('aria-hidden', 'true')
    expect(cont).toHaveAccessibleName('Continue on PR #463')
    expect(cont).toHaveAccessibleDescription(/got past the Coder/)
    expect(screen.getByTestId('replace-confirm')).toHaveAccessibleDescription(/Rebuilds from the base branch/)
  })

  it('words Continue by how the last run ended', async () => {
    const { unmount } = render(<ReplaceDialog facts={{ pr: 5, run: { seq: 3, status: 'succeeded' } }} issue={1} onContinue={vi.fn()} onStartOver={vi.fn()} onCancel={vi.fn()} />)
    const help = await screen.findByText(/Same branch, keeps the PR/)
    expect(help).not.toHaveTextContent('Picks up where run')
    unmount()
    show(full)
    expect(await screen.findByText(/Picks up where run 4 stopped/)).toBeInTheDocument()
  })

  it('recommends Start over when the server does', async () => {
    show({ pr: 5, recommend: 'start_over', recommend_why: 'The tests on the PR are red.' })
    await screen.findByTestId('replace-dialog')
    expect(screen.getByTestId('replace-recommended-start_over')).toBeInTheDocument()
    expect(screen.queryByTestId('replace-recommended-continue')).not.toBeInTheDocument()
  })

  it('focuses Continue first and styles only Start over as destructive', async () => {
    show(full)
    const cont = await screen.findByTestId('replace-continue')
    await waitFor(() => expect(cont).toHaveFocus())
    expect(screen.getByTestId('replace-confirm').className).toMatch(/bg-destructive/)
    expect(cont.className).not.toMatch(/(^| )bg-destructive/)
    expect(screen.getByTestId('replace-cancel').className).not.toMatch(/(^| )bg-destructive/)
  })

  it('each button calls its own callback', async () => {
    const h = show(full)
    await userEvent.click(await screen.findByTestId('replace-continue'))
    await userEvent.click(screen.getByTestId('replace-confirm'))
    await userEvent.click(screen.getByTestId('replace-cancel'))
    expect([h.onContinue, h.onStartOver, h.onCancel].map((f) => f.mock.calls.length)).toEqual([1, 1, 1])
  })
})
