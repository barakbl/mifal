import { screen, waitFor } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { beforeEach, describe, expect, it, vi } from 'vitest'
import { renderApp, stubMatchMedia } from '@/features/repos/testUtils'
import { api } from '@/lib/api/client'
import type { DeployMergedView } from '@/lib/api/types'
import { DeployMerged } from './DeployMerged'

vi.mock('@/lib/api/client', async (orig) => {
  const mod = await orig<typeof import('@/lib/api/client')>()
  return { ...mod, api: { getDeployMerged: vi.fn(), deployMerged: vi.fn(), decideDeployMerged: vi.fn(), listRepos: vi.fn(), getAttention: vi.fn() } }
})
const m = api as unknown as Record<string, ReturnType<typeof vi.fn>>

const ticket = (number: number, risk: 'low' | 'medium' | 'high' = 'low') => ({
  number, title: `Ticket ${number}`, seq: 1, workflow: 'default', sha: `${number}`.repeat(40).slice(0, 40), risk, wait_for: 'approval' as const,
})
const view = (over: Partial<DeployMergedView> = {}): DeployMergedView => ({
  state: 'waiting', configured: true, paused: false, expect: 'abc123', base: 'main',
  live: { known: true, sha: '1'.repeat(40), release: 'r1', at: '', reason: '' },
  target: { sha: '2'.repeat(40), subject: 'Add the export (#18)', at: '', is_revert: false }, relation: 'newer', needs_yes: false, risk: 'medium',
  tickets: [ticket(14), ticket(15), ticket(18, 'medium')], other_commits: 1, lost: [], blocked: null, running: null, next: [], failed: null, ...over,
})

beforeEach(() => {
  vi.resetAllMocks()
  stubMatchMedia()
  m.listRepos.mockResolvedValue({ repos: [] })
  m.getAttention.mockResolvedValue({ items: [], counts: { total: 0, by_kind: {}, by_repo: {} } })
})

const open = () => renderApp(<DeployMerged />, { path: '/r/test/deploy', route: '/r/:repo/deploy' })

describe('DeployMerged', () => {
  it('says what the one button does and sends the list the person saw', async () => {
    m.getDeployMerged.mockResolvedValue(view())
    m.deployMerged.mockResolvedValue({ id: '18-1', sha: '2'.repeat(40), tickets: [14, 15, 18] })
    open()
    expect(await screen.findByTestId('deploy-merged-title')).toHaveTextContent('3 merged tickets go live: #14, #15, #18')
    expect(screen.getByTestId('deploy-merged-facts')).toHaveTextContent('r1 · 1111111')
    expect(screen.getByTestId('deploy-merged-risk')).toHaveTextContent('medium')
    await userEvent.click(screen.getByTestId('deploy-merged-button'))
    await waitFor(() => expect(m.deployMerged).toHaveBeenCalledWith('test', 'abc123', ''))
  })

  it('an unknown live version needs a typed yes before anything is sent', async () => {
    m.getDeployMerged.mockResolvedValue(view({ needs_yes: true, relation: 'diverged', live: { known: true, sha: '9'.repeat(40), release: 'r9', at: '', reason: '' }, lost: [{ sha: '9'.repeat(40), subject: 'A live fix' }] }))
    m.deployMerged.mockResolvedValue({ id: '18-1', sha: '2'.repeat(40), tickets: [14, 15, 18] })
    open()
    await userEvent.click(await screen.findByTestId('deploy-merged-button'))
    expect(m.deployMerged).not.toHaveBeenCalled()
    expect(await screen.findByTestId('deploy-merged-compare')).toHaveTextContent('A live fix')
    await userEvent.type(screen.getByTestId('deploy-merged-yes'), 'yes')
    await userEvent.click(screen.getByTestId('deploy-merged-confirm'))
    await waitFor(() => expect(m.deployMerged).toHaveBeenCalledWith('test', 'abc123', 'yes'))
  })

  it('a running deploy lists the tickets that merged after the press', async () => {
    m.getDeployMerged.mockResolvedValue(view({
      state: 'running', tickets: [ticket(19)], next: [19],
      running: { id: '18-1', source: 'button', sha: '2'.repeat(40), tickets: [14, 18], step: 'smoke', started_at: '', link: '' },
    }))
    open()
    expect(await screen.findByTestId('deploy-merged-running')).toHaveTextContent('Deploying #14, #18')
    expect(screen.getByTestId('deploy-merged-next')).toHaveTextContent('Merged after you pressed: #19 goes live with the next deploy')
    expect(screen.queryByTestId('deploy-merged-button')).toBeNull()
  })

  it('a paused repo shows why and disables the button', async () => {
    m.getDeployMerged.mockResolvedValue(view({ blocked: { reason: 'paused', text: 'All deploys are paused' } }))
    open()
    expect(await screen.findByTestId('deploy-merged-blocked')).toHaveTextContent('All deploys are paused')
    expect(screen.getByTestId('deploy-merged-button')).toBeDisabled()
  })

  it('a failed deploy offers the choices and preselects the ticket with the highest risk', async () => {
    m.getDeployMerged.mockResolvedValue(view({
      state: 'failed', tickets: [],
      failed: { id: '18-1', sha: '2'.repeat(40), release: '', tickets: [14, 18], error: 'The smoke tests failed', link: '', rollback_to: 'r1', toggle: null, suggested_fix: 18, rolled_back: false, fix_ticket: null },
    }))
    m.decideDeployMerged.mockResolvedValue({})
    vi.spyOn(window, 'confirm').mockReturnValue(true)
    open()
    expect(await screen.findByTestId('deploy-merged-error')).toHaveTextContent('The smoke tests failed')
    expect(screen.getByTestId('deploy-merged-fix')).toHaveValue('18')
    expect(screen.queryByTestId('deploy-merged-toggle')).toBeNull() // no toggle on this deploy
    await userEvent.click(screen.getByTestId('deploy-merged-rollback'))
    await waitFor(() => expect(m.decideDeployMerged).toHaveBeenCalledWith('test', '18-1', 'rollback', 18))
  })

  it('shows nothing when no ticket waits', async () => {
    m.getDeployMerged.mockResolvedValue(view({ state: 'empty', tickets: [] }))
    const { container } = open()
    await waitFor(() => expect(m.getDeployMerged).toHaveBeenCalled())
    expect(container.querySelector('[data-testid="deploy-merged"]')).toBeNull()
  })

  it('a failed deploy shows next to the tickets that wait, with the rolled-back note', async () => {
    const failed = { id: '9-2', sha: '3'.repeat(40), release: 'r3', tickets: [9], error: 'The smoke tests failed', link: '/runs/9/2', rollback_to: 'r1', toggle: null, suggested_fix: 9, rolled_back: false, fix_ticket: null }
    m.getDeployMerged.mockResolvedValue(view({ failed, tickets: [{ ...ticket(14), wait_for: 'rolled_back' as const }, ticket(15)] }))
    open()
    expect(await screen.findByTestId('deploy-merged-error')).toHaveTextContent('The smoke tests failed')
    expect(screen.getByTestId('deploy-merged-button')).toBeEnabled()
    expect(screen.getByTestId('deploy-merged-title')).toHaveTextContent('#14, #15')
    expect(screen.getByTestId('deploy-merged-notes')).toHaveTextContent('#14: Was live and was rolled back')
  })
})
