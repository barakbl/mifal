import { screen, waitFor } from '@testing-library/react'
import { beforeEach, describe, expect, it, vi } from 'vitest'
import { renderApp } from '@/features/repos/testUtils'
import { api } from '@/lib/api/client'
import type { SkillRuleEntry } from '@/lib/api/types'
import { TldrChip } from './TldrChip'

vi.mock('@/lib/api/client', async (orig) => {
  const mod = await orig<typeof import('@/lib/api/client')>()
  return { ...mod, api: { listSkillRules: vi.fn(), listRepos: vi.fn() } }
})
const m = api as unknown as Record<string, ReturnType<typeof vi.fn>>
const rule = (over: Partial<SkillRuleEntry>): SkillRuleEntry => ({ skill_id: 'tldr', scope: 'global', repo: null, chat_type: null, state: 'on', ...over })

describe('TldrChip', () => {
  beforeEach(() => {
    vi.clearAllMocks()
    m.listRepos.mockResolvedValue({ repos: [], last_repo: null })
  })

  it('shows "TL;DR on" linking to the skills page when the skill is on for the chat', async () => {
    m.listSkillRules.mockResolvedValue([rule({})])
    renderApp(<TldrChip repo="acme/app" chat="run" />, { path: '/', route: '/' })
    const chip = await screen.findByTestId('tldr-chip')
    expect(chip).toHaveTextContent('TL;DR on')
    expect(chip).toHaveAttribute('href', '/skills?repo=acme%2Fapp')
  })

  it('opens Skills in a new tab, so a draft on the page is not lost, and says so', async () => {
    m.listSkillRules.mockResolvedValue([rule({})])
    renderApp(<TldrChip repo="acme/app" chat="run" />, { path: '/', route: '/' })
    const chip = await screen.findByTestId('tldr-chip')
    expect(chip).toHaveAttribute('target', '_blank')
    expect(chip.getAttribute('rel')).toContain('noopener')
    expect(chip.getAttribute('aria-label')).toMatch(/new tab/)
  })

  it('shows nothing when a more specific rule turns it off', async () => {
    m.listSkillRules.mockResolvedValue([rule({}), rule({ scope: 'chat', repo: 'acme/app', chat_type: 'run', state: 'off' })])
    renderApp(<TldrChip repo="acme/app" chat="run" />, { path: '/', route: '/' })
    await waitFor(() => expect(m.listSkillRules).toHaveBeenCalled())
    expect(screen.queryByTestId('tldr-chip')).toBeNull()
  })

  it('shows nothing when the rules fail to load', async () => {
    m.listSkillRules.mockRejectedValue(new Error('nope'))
    renderApp(<TldrChip repo="acme/app" chat="run" />, { path: '/', route: '/' })
    await waitFor(() => expect(m.listSkillRules).toHaveBeenCalled())
    expect(screen.queryByTestId('tldr-chip')).toBeNull()
  })
})
