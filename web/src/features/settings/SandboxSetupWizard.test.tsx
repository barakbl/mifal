import { screen, waitFor, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { beforeEach, describe, expect, it, vi } from 'vitest'
import { renderApp, stubMatchMedia } from '@/features/repos/testUtils'
import { api, HttpError } from '@/lib/api/client'
import type { SandboxDraft, SandboxProofJob, SandboxSetupChatResponse } from '@/lib/api/types'
import { SandboxSetupWizard, type SandboxSetupTarget } from './SandboxSetupWizard'

vi.mock('@/lib/api/client', async (orig) => {
  const mod = await orig<typeof import('@/lib/api/client')>()
  return {
    ...mod,
    api: { sandboxSetupChat: vi.fn(), sandboxSetupProof: vi.fn(), getSandboxSetupProof: vi.fn(), sandboxSetupApply: vi.fn() },
  }
})
const m = api as unknown as Record<string, ReturnType<typeof vi.fn>>

const DRAFT: SandboxDraft = {
  name: 'local', kind: 'local', template: 'process', sandbox_sh: '', url: 'http://127.0.0.1:{port}', ready_timeout_s: 15,
  env: ['DATABASE_URL'], seed_command: '', files: { 'start.cmd': 'npm start\n' },
  reasons: [{ key: 'template', text: 'One web process: the process template.' }],
}
const FIRST: SandboxSetupChatResponse = { reply: 'I drafted a local sandbox.', draft: DRAFT, ready: true }
const job = (over: Partial<SandboxProofJob> = {}): SandboxProofJob => ({
  id: '20261211T100000Z', state: 'running', phase: 'up', summary: '', log_tail: '', smoke: '', draft_hash: 'h', started_at: '', ...over,
})

function renderIt(existing?: SandboxSetupTarget) {
  return renderApp(<SandboxSetupWizard repo="widgets" open onOpenChange={() => {}} existing={existing} />)
}

beforeEach(() => {
  vi.resetAllMocks()
  stubMatchMedia()
})

async function toReview() {
  await userEvent.click(await screen.findByTestId('sandbox-wizard-review'))
  await screen.findByTestId('sandbox-wizard-proof')
}

describe('SandboxSetupWizard', () => {
  it('step 1 asks Local or SSH first; SSH shows the host-details note', async () => {
    renderIt()
    const kind = screen.getByTestId('sandbox-wizard-kind')
    expect(within(kind).getByRole('radio', { name: /Local/ })).toHaveAttribute('aria-checked', 'true')
    await userEvent.click(within(kind).getByRole('radio', { name: /SSH/ }))
    expect(screen.getByTestId('sandbox-ssh-note')).toHaveTextContent('remote-sandbox flow')
    await userEvent.click(within(kind).getByRole('radio', { name: /Local/ }))
    expect(screen.queryByTestId('sandbox-ssh-note')).toBeNull()
    expect(m.sandboxSetupChat).not.toHaveBeenCalled()
  })

  it('explores, shows the reasons, and a bad name blocks the next step', async () => {
    m.sandboxSetupChat.mockResolvedValue(FIRST)
    renderIt()
    await userEvent.clear(screen.getByLabelText('Sandbox name'))
    await userEvent.type(screen.getByLabelText('Sandbox name'), 'Bad Name')
    expect(screen.getByTestId('sandbox-wizard-next')).toBeDisabled()
    await userEvent.clear(screen.getByLabelText('Sandbox name'))
    await userEvent.type(screen.getByLabelText('Sandbox name'), 'staging')
    await userEvent.click(screen.getByTestId('sandbox-wizard-next'))
    expect(await screen.findByText('I drafted a local sandbox.')).toBeInTheDocument()
    expect(m.sandboxSetupChat).toHaveBeenCalledWith('widgets', { messages: [], draft: expect.objectContaining({ name: 'staging', kind: 'local' }), repair: null })
    expect(screen.getByTestId('sandbox-wizard-reason')).toHaveTextContent('One web process')
  })

  it('shows the draft and the proof side by side; Apply waits for a passed proof', async () => {
    m.sandboxSetupChat.mockResolvedValue(FIRST)
    m.sandboxSetupProof.mockResolvedValue(job())
    m.getSandboxSetupProof.mockResolvedValueOnce(job()).mockResolvedValue(job({ state: 'passed', phase: 'done', summary: 'ready in 3s', log_tail: 'listening on 8080' }))
    renderIt({ name: 'local', mode: 'edit' })
    await toReview()
    const grid = screen.getByTestId('sandbox-wizard-proof').parentElement!
    expect(grid.className).toContain('md:grid-cols-2') // side by side from md up, stacked at 360 px
    expect(within(grid).getByTestId('sandbox-wizard-draft')).toHaveTextContent('DATABASE_URL')
    expect(screen.getByTestId('sandbox-wizard-apply')).toBeDisabled()
    await userEvent.click(screen.getByTestId('sandbox-wizard-prove'))
    expect(await screen.findByTestId('sandbox-proof-running')).toBeInTheDocument()
    expect(m.sandboxSetupProof).toHaveBeenCalledWith('widgets', DRAFT)
    const result = await screen.findByTestId('sandbox-proof-result', undefined, { timeout: 4000 }) // polled once a second
    expect(result).toHaveAttribute('data-state', 'passed')
    expect(screen.getByTestId('sandbox-proof-log')).toHaveTextContent('listening on 8080')
    expect(screen.getByTestId('sandbox-wizard-apply')).toBeEnabled()
  })

  it('a failed proof shows the log tail and Apply needs the explicit tick', async () => {
    m.sandboxSetupChat.mockResolvedValue(FIRST)
    m.sandboxSetupProof.mockResolvedValue(job({ state: 'failed', phase: 'done', summary: 'the sandbox did not answer', log_tail: 'Error: EADDRINUSE' }))
    m.getSandboxSetupProof.mockResolvedValue(job({ state: 'failed', phase: 'done', summary: 'the sandbox did not answer', log_tail: 'Error: EADDRINUSE' }))
    renderIt({ name: 'local', mode: 'edit' })
    await toReview()
    await userEvent.click(screen.getByTestId('sandbox-wizard-prove'))
    expect(await screen.findByTestId('sandbox-proof-result')).toHaveAttribute('data-state', 'failed')
    expect(screen.getByTestId('sandbox-proof-log')).toHaveTextContent('EADDRINUSE')
    expect(screen.getByTestId('sandbox-wizard-apply')).toBeDisabled()
    await userEvent.click(screen.getByTestId('sandbox-wizard-anyway'))
    expect(screen.getByTestId('sandbox-wizard-apply')).toBeEnabled()
  })

  it('a correction redrafts and clears the proof', async () => {
    const fixed = { ...FIRST, reply: 'Now on 8080.', draft: { ...DRAFT, url: 'http://127.0.0.1:8080' } }
    m.sandboxSetupChat.mockResolvedValueOnce(FIRST).mockResolvedValueOnce(fixed)
    m.sandboxSetupProof.mockResolvedValue(job({ state: 'passed', phase: 'done', summary: 'ready in 1s' }))
    m.getSandboxSetupProof.mockResolvedValue(job({ state: 'passed', phase: 'done', summary: 'ready in 1s' }))
    renderIt({ name: 'local', mode: 'edit' })
    await toReview()
    await userEvent.click(screen.getByTestId('sandbox-wizard-prove'))
    await screen.findByTestId('sandbox-proof-result')
    await userEvent.type(screen.getByTestId('sandbox-wizard-input'), 'the app listens on 8080')
    await userEvent.click(screen.getByRole('button', { name: 'Send' }))
    await waitFor(() => expect(screen.queryByTestId('sandbox-proof-result')).toBeNull())
    expect(m.sandboxSetupChat).toHaveBeenLastCalledWith('widgets', {
      messages: [{ role: 'assistant', content: 'I drafted a local sandbox.' }, { role: 'user', content: 'the app listens on 8080' }],
      draft: DRAFT, repair: { name: 'local' },
    })
    expect(await within(screen.getByTestId('sandbox-wizard-draft')).findByText('http://127.0.0.1:8080')).toBeInTheDocument()
    expect(screen.getByTestId('sandbox-wizard-apply')).toBeDisabled()
    expect(screen.getByTestId('sandbox-wizard-prove')).toHaveTextContent('Run the proof')
  })

  it('applies after a passed proof and tells which names go in .env', async () => {
    m.sandboxSetupChat.mockResolvedValue(FIRST)
    m.sandboxSetupProof.mockResolvedValue(job({ state: 'passed', phase: 'done', summary: 'ready in 1s' }))
    m.getSandboxSetupProof.mockResolvedValue(job({ state: 'passed', phase: 'done', summary: 'ready in 1s' }))
    m.sandboxSetupApply.mockResolvedValue({ written: ['.mifal/sandbox/local/sandbox.sh'], env_allow: ['DATABASE_URL'], default: true })
    renderIt({ name: 'local', mode: 'edit' })
    await toReview()
    await userEvent.click(screen.getByTestId('sandbox-wizard-prove'))
    await screen.findByTestId('sandbox-proof-result')
    await userEvent.click(screen.getByTestId('sandbox-wizard-apply'))
    expect(m.sandboxSetupApply).toHaveBeenCalledWith('widgets', DRAFT, false)
    const done = await screen.findByTestId('sandbox-wizard-done')
    expect(done).toHaveTextContent('set as the default')
    expect(screen.getByTestId('sandbox-wizard-env-note')).toHaveTextContent('DATABASE_URL')
  })

  it('an existing sandbox asks to confirm the overwrite before it is replaced', async () => {
    m.sandboxSetupChat.mockResolvedValue(FIRST)
    m.sandboxSetupProof.mockResolvedValue(job({ state: 'passed', phase: 'done', summary: 'ok' }))
    m.getSandboxSetupProof.mockResolvedValue(job({ state: 'passed', phase: 'done', summary: 'ok' }))
    m.sandboxSetupApply.mockRejectedValueOnce(new HttpError(409, 'sandbox local already exists', null))
      .mockResolvedValueOnce({ written: [], env_allow: [], default: false })
    renderIt({ name: 'local', mode: 'edit' })
    await toReview()
    await userEvent.click(screen.getByTestId('sandbox-wizard-prove'))
    await screen.findByTestId('sandbox-proof-result')
    await userEvent.click(screen.getByTestId('sandbox-wizard-apply'))
    expect(await screen.findByTestId('sandbox-wizard-apply-error')).toHaveTextContent('Overwrite its files?')
    expect(screen.getByTestId('sandbox-wizard-apply')).toHaveTextContent('Overwrite and apply')
    await userEvent.click(screen.getByTestId('sandbox-wizard-apply'))
    await waitFor(() => expect(m.sandboxSetupApply).toHaveBeenLastCalledWith('widgets', DRAFT, true))
    expect(await screen.findByTestId('sandbox-wizard-done')).toBeInTheDocument()
  })

  it('Repair puts the last failure in the first chat message', async () => {
    m.sandboxSetupChat.mockResolvedValue(FIRST)
    renderIt({ name: 'local', mode: 'repair', failure: 'port in use\nbind: address already in use' })
    expect(await screen.findByText('I drafted a local sandbox.')).toBeInTheDocument()
    expect(m.sandboxSetupChat).toHaveBeenCalledWith('widgets', {
      messages: [{ role: 'user', content: 'Repair this sandbox. Its last failure:\nport in use\nbind: address already in use' }],
      draft: expect.objectContaining({ name: 'local' }), repair: { name: 'local' },
    })
    expect(screen.getByRole('heading', { name: 'Repair sandbox local' })).toBeInTheDocument()
  })

  it('an agent failure is shown with a way to try again', async () => {
    m.sandboxSetupChat.mockRejectedValueOnce(new HttpError(502, 'The wizard could not answer: boom', null)).mockResolvedValueOnce(FIRST)
    renderIt({ name: 'local', mode: 'edit' })
    expect(await screen.findByTestId('sandbox-wizard-error')).toHaveTextContent('boom')
    await userEvent.click(screen.getByRole('button', { name: 'Try again' }))
    expect(await screen.findByText('I drafted a local sandbox.')).toBeInTheDocument()
  })

  it('an SSH draft cannot be proven yet', async () => {
    m.sandboxSetupChat.mockResolvedValue({ ...FIRST, draft: { ...DRAFT, kind: 'ssh' } })
    renderIt({ name: 'remote', mode: 'edit' })
    await toReview()
    expect(screen.getByTestId('sandbox-wizard-prove')).toBeDisabled()
    expect(screen.getByTestId('sandbox-wizard-proof')).toHaveTextContent('not available yet')
  })
})
