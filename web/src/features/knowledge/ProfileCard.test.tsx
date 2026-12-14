import { screen, waitFor, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { beforeEach, describe, expect, it, vi } from 'vitest'
import { renderApp, stubMatchMedia } from '@/features/repos/testUtils'
import { api } from '@/lib/api/client'
import { ProfileCard } from './ProfileCard'
import { cmd, profile, profileView } from './testData'

vi.mock('sonner', () => ({ toast: { success: vi.fn(), error: vi.fn(), info: vi.fn() } }))
vi.mock('@/lib/api/client', async (orig) => {
  const mod = await orig<typeof import('@/lib/api/client')>()
  return { ...mod, api: { getProfile: vi.fn(), listEnvCandidates: vi.fn(), explore: vi.fn(), acceptCheckUpdate: vi.fn(), dismissCheckUpdate: vi.fn(), dismissCoverageNotice: vi.fn() } }
})
const m = api as unknown as Record<string, ReturnType<typeof vi.fn>>

const env = (name: string, allowed: boolean) => ({ name, in_dotenv: true, in_environ: false, allowed, suggested: false, purpose: '', secret: false })

function renderCard() {
  return renderApp(<ProfileCard />, { path: '/r/widgets/knowledge', route: '/r/:repo/knowledge' })
}

beforeEach(() => {
  vi.resetAllMocks()
  stubMatchMedia()
  m.getProfile.mockResolvedValue(profileView())
  m.listEnvCandidates.mockResolvedValue([env('DATABASE_URL', true)])
})

describe('ProfileCard', () => {
  it('shows status, base sha, command rows with durations and the failing output', async () => {
    renderCard()
    expect(await screen.findByTestId('profile-status')).toHaveTextContent('Verified')
    expect(screen.getByTestId('profile-card')).toHaveTextContent('abcdef1')
    expect(within(screen.getByTestId('cmd-install')).getByText('uv sync')).toBeInTheDocument()
    expect(screen.getByTestId('cmd-test')).toHaveTextContent('4s')
    expect(screen.getByTestId('cmd-test')).toHaveTextContent('test.sh')
    const lint = screen.getByTestId('cmd-lint')
    expect(lint).toHaveAttribute('data-status', 'fail')
    expect(lint).toHaveTextContent('E501 line too long')
    expect(screen.getByTestId('cmd-build')).toHaveTextContent('Not detected')
    expect(screen.queryByTestId('profile-stale')).not.toBeInTheDocument()
  })

  it('env names show allowed status and link to settings', async () => {
    renderCard()
    const db = await screen.findByTestId('env-DATABASE_URL')
    await waitFor(() => expect(db).toHaveAttribute('data-allowed', 'true'))
    expect(db).toHaveTextContent('Allowed')
    expect(db).toHaveAttribute('href', '/r/widgets/settings#env')
    expect(screen.getByTestId('env-DEBUG')).toHaveTextContent('Not allowed')
  })

  it('shows the stale notice', async () => {
    m.getProfile.mockResolvedValue(profileView({ stale: true }))
    renderCard()
    expect(await screen.findByTestId('profile-stale')).toHaveTextContent('Stale: setup files changed on main')
  })

  it('Re-verify and Explore again call explore with the mode', async () => {
    m.explore.mockResolvedValue({ ticket: 'explore', seq: 5 })
    renderCard()
    await userEvent.click(await screen.findByTestId('profile-reverify'))
    await waitFor(() => expect(m.explore).toHaveBeenCalledWith('widgets', { mode: 'verify' }))
    await waitFor(() => expect(screen.getByTestId('profile-reverify')).toBeEnabled())
    await userEvent.click(screen.getByTestId('profile-explore'))
    await waitFor(() => expect(m.explore).toHaveBeenLastCalledWith('widgets', { mode: 'full' }))
  })

  it('a setup change that needed no re-verify shows its note', async () => {
    m.getProfile.mockResolvedValue(profileView({ profile: profile({ setup_note: 'Setup changed (CI flags only): no re-verify needed' }) }))
    renderCard()
    expect(await screen.findByTestId('profile-setup-note')).toHaveTextContent('Setup changed (CI flags only): no re-verify needed')
  })
  it('shows when the setup note was written, without a live-region role, and wraps a long command on the phone', async () => {
    const at = new Date(Date.now() - 3 * 86_400_000).toISOString()
    m.getProfile.mockResolvedValue(profileView({ profile: profile({ setup_note: 'Setup changed', setup_note_at: at }) }))
    renderCard()
    const note = await screen.findByTestId('profile-setup-note')
    expect(note).not.toHaveAttribute('role')
    expect(within(note).getByTestId('profile-setup-note-at')).toHaveTextContent('changed 3d ago')
    expect(within(note).getByTestId('profile-setup-note-at')).toHaveAttribute('datetime', at)
    const code = within(screen.getByTestId('cmd-install')).getByText('uv sync')
    expect(code.className).toMatch(/break-words/)
    expect(code.className).not.toMatch(/break-all/)
    expect(code.className).toMatch(/max-sm:whitespace-pre-wrap/)
  })

  it('verifying: a Checking… badge linking to the explore run, actions disabled', async () => {
    m.getProfile.mockResolvedValue(profileView({ verifying: true, explore_run: { ticket: 'explore', seq: 7, from_step: null } }))
    renderCard()
    const badge = await screen.findByTestId('profile-status')
    expect(badge).toHaveTextContent('Checking…')
    expect(badge).toHaveAttribute('href', '/r/widgets/runs/explore/7')
    expect(screen.getByTestId('profile-reverify')).toBeDisabled()
    expect(screen.getByTestId('profile-explore')).toBeDisabled()
  })

  it('no profile: explains and offers Verify', async () => {
    m.getProfile.mockResolvedValue(profileView({ profile: null }))
    renderCard()
    expect(await screen.findByTestId('profile-empty')).toHaveTextContent('hasn’t verified how to run this repo yet')
    expect(screen.getByTestId('profile-status')).toHaveTextContent('Not verified')
    expect(screen.getByTestId('profile-reverify')).toHaveTextContent('Verify')
  })

  it('partial profile with a low-confidence command and a note', async () => {
    m.getProfile.mockResolvedValue(profileView({ profile: profile({ status: 'partial', commands: { build: cmd('build', { confidence: 'low', note: 'Guessed from package.json' }) } }) }))
    renderCard()
    expect(await screen.findByTestId('profile-status')).toHaveTextContent('Partial')
    expect(screen.getByTestId('cmd-build')).toHaveTextContent('Low confidence')
    expect(screen.getByTestId('cmd-build')).toHaveTextContent('Guessed from package.json')
  })

  it('loading and error states', async () => {
    m.getProfile.mockRejectedValueOnce(new Error('nope')).mockResolvedValue(profileView())
    renderCard()
    expect(screen.getByLabelText('Loading how this repo runs')).toBeInTheDocument()
    const err = await screen.findByTestId('profile-error')
    expect(err).toHaveTextContent('nope')
    await userEvent.click(within(err).getByRole('button', { name: 'Retry' }))
    expect(await screen.findByTestId('profile-status')).toHaveTextContent('Verified')
  })

  describe('per-part coverage', () => {
    const row = (part: string, language: string, kind: 'lint' | 'typecheck' | 'test', source: 'repo' | 'baseline' | 'none') =>
      ({ part, language, kind, command: source === 'none' ? '' : 'x', confidence: 'medium' as const, source, note: '' })
    const parts = [
      row('web', 'TypeScript', 'lint', 'repo'), row('web', 'TypeScript', 'typecheck', 'repo'), row('web', 'TypeScript', 'test', 'repo'),
      row('server', 'Python', 'lint', 'baseline'), row('server', 'Python', 'typecheck', 'none'), row('server', 'Python', 'test', 'repo'),
    ]

    it('shows the part by kind table with the source of each command', async () => {
      m.getProfile.mockResolvedValue(profileView({ profile: profile({ parts }) }))
      renderCard()
      expect(await screen.findByTestId('profile-coverage')).toBeInTheDocument()
      expect(screen.getByTestId('coverage-server-Python-lint')).toHaveAttribute('data-source', 'baseline')
      expect(screen.getByTestId('coverage-server-Python-typecheck')).toHaveAttribute('data-source', 'none')
      expect(screen.getByTestId('coverage-web-TypeScript-lint')).toHaveTextContent('repo')
    })

    it('shows no table for a profile from before parts existed', async () => {
      renderCard()
      await screen.findByTestId('profile-status')
      expect(screen.queryByTestId('profile-coverage')).not.toBeInTheDocument()
    })

    it('shows the notice once and dismisses it', async () => {
      const user = userEvent.setup()
      m.getProfile.mockResolvedValue(profileView({ profile: profile({
        parts, coverage_notice: { id: 'c1', dismissed: false, notes: ['server/ (Python) has no linter configured: the Lint step uses ruff’s pyflakes rules'] },
      }) }))
      m.dismissCoverageNotice.mockResolvedValue(profileView())
      renderCard()
      expect(await screen.findByTestId('coverage-notice')).toHaveTextContent('server/ (Python) has no linter configured')
      await user.click(screen.getByRole('button', { name: 'Got it' }))
      await waitFor(() => expect(m.dismissCoverageNotice).toHaveBeenCalled())
    })

    it('offers the new version of an edited script: accept or keep mine', async () => {
      const user = userEvent.setup()
      const update = { id: 'w-lint.sh', path: 'w-lint.sh', kind: 'lint', new_text_path: '.mifal/context/check-updates/w-lint.sh', diff: '+uvx ruff check' }
      m.getProfile.mockResolvedValue(profileView({ profile: profile({ pending_check_updates: [update] }) }))
      m.acceptCheckUpdate.mockResolvedValue(profileView())
      m.dismissCheckUpdate.mockResolvedValue(profileView())
      renderCard()
      const box = await screen.findByTestId('check-update-w-lint.sh')
      expect(box).toHaveTextContent('You edited w-lint.sh')
      expect(box).toHaveTextContent('+uvx ruff check')
      await user.click(screen.getByTestId('check-update-accept-w-lint.sh'))
      await waitFor(() => expect(m.acceptCheckUpdate).toHaveBeenCalledWith('widgets', 'w-lint.sh'))
      await user.click(screen.getByTestId('check-update-keep-w-lint.sh'))
      await waitFor(() => expect(m.dismissCheckUpdate).toHaveBeenCalledWith('widgets', 'w-lint.sh'))
    })
  })
})
