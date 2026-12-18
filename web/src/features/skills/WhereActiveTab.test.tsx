import { screen, waitFor, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { beforeEach, describe, expect, it, vi } from 'vitest'
import { makeList, makeRepo, renderApp, stubMatchMedia } from '@/features/repos/testUtils'
import { api } from '@/lib/api/client'
import type { Skill, SkillDetail, SkillRuleEntry } from '@/lib/api/types'
import SkillsPage from './SkillsPage'

vi.mock('sonner', () => ({ toast: { success: vi.fn(), error: vi.fn() } }))
vi.mock('@/components/site-header', () => ({ SiteHeader: () => null }))
vi.mock('@/lib/api/client', async (orig) => {
  const mod = await orig<typeof import('@/lib/api/client')>()
  return {
    ...mod,
    api: {
      listRepos: vi.fn(), listSkills: vi.fn(), getSkill: vi.fn(), listSkillRules: vi.fn(), putSkillRules: vi.fn(), approveSkill: vi.fn(),
      updateSkill: vi.fn(),
    },
  }
})
const m = api as unknown as Record<string, ReturnType<typeof vi.fn>>

const GRILL: Skill = {
  id: 'grill-me', name: 'grill-me', source_kind: 'builtin', source: {}, label: 'Grill me', icon: 'flame',
  purpose: 'Interviews you.', when_to_use: '', does: ['asks questions'], risks: [],
  model: null, effort: null, budget_usd: 0.5, allowed_tools: [], priority: 1, builtin: true, current_version: 0, pin: null,
  active: true, approved_at: '2026-01-01T00:00:00Z', approved_version: 0, created_at: '2026-01-01T00:00:00Z', updated_at: '2026-01-01T00:00:00Z',
}
const TIDY: Skill = {
  ...GRILL, id: 'tidy', name: 'Tidy', source_kind: 'github', label: 'Tidy notes', purpose: 'Tidies your notes.', risks: ['runs run.sh'],
  builtin: false, current_version: 1, priority: 0, active: false, approved_at: null, approved_version: null,
}
const TIDY_DETAIL: SkillDetail = { ...TIDY, files: [{ path: 'SKILL.md', size: 10 }, { path: 'run.sh', size: 5 }], skill_md: '', versions: [] }
const GLOBAL_ON: SkillRuleEntry = { skill_id: 'grill-me', scope: 'global', repo: null, chat_type: null, state: 'on' }
const REPO_OFF: SkillRuleEntry = { skill_id: 'grill-me', scope: 'repo', repo: 'widgets', chat_type: null, state: 'off' }

function renderTab(path = '/skills?repo=widgets') {
  return renderApp(<SkillsPage />, { path, route: '/skills' })
}
const cell = (skill: string, place: string) => screen.getByRole('radiogroup', { name: `${skill}: ${place}` }).closest('[data-testid="rule-cell"]') as HTMLElement

beforeEach(() => {
  vi.resetAllMocks()
  stubMatchMedia()
  m.listRepos.mockResolvedValue(makeList([makeRepo(), makeRepo({ id: 'gadgets', name: 'Gadgets' })]))
  m.listSkills.mockResolvedValue([GRILL, TIDY])
  m.getSkill.mockResolvedValue(TIDY_DETAIL)
  m.listSkillRules.mockResolvedValue([GLOBAL_ON, REPO_OFF])
  m.putSkillRules.mockResolvedValue([])
  m.updateSkill.mockResolvedValue(TIDY)
})

describe('Where active tab', () => {
  it('opens on ?repo=, filters to that repo and shows the resulting state with the deciding rule', async () => {
    renderTab()
    expect(await screen.findByTestId('skill-matrix')).toBeInTheDocument()
    expect(screen.getByRole('tab', { name: 'Where active' })).toHaveAttribute('aria-selected', 'true')
    expect(screen.getByTestId('filter-repo')).toHaveTextContent('Widgets')
    expect(screen.queryByRole('columnheader', { name: /Gadgets/ })).not.toBeInTheDocument()
    // the ?repo= repo starts expanded: its five chat types are columns
    expect(screen.getAllByRole('columnheader').map((h) => h.textContent)).toEqual(['Skill', 'Global', 'Widgets', 'Run', 'Ticket', 'Workflow', 'Telegram', 'Follow-ups'])
    const global = cell('Grill me', 'Everywhere')
    expect(within(global).getByTestId('rule-result')).toHaveTextContent('On')
    expect(within(global).getByTestId('rule-result').closest('[data-hint]')).toHaveAccessibleDescription('On: set globally')
    const repo = cell('Grill me', 'Repo Widgets')
    expect(within(repo).getByTestId('rule-result')).toHaveTextContent('Off')
    expect(within(repo).getByTestId('rule-result').closest('[data-hint]')).toHaveAccessibleDescription('Off: set for repo widgets')
    expect(within(repo).getByTestId('rule-off')).toHaveAttribute('aria-checked', 'true')
    const chat = cell('Grill me', 'Run chats in Widgets')
    expect(within(chat).getByTestId('rule-result').closest('[data-hint]')).toHaveAccessibleDescription('Off: set for repo widgets') // inherited from the repo rule
    expect(within(chat).getByTestId('rule-inherit')).toHaveAttribute('aria-checked', 'true')
    expect(within(cell('Tidy notes', 'Everywhere')).getByTestId('rule-result').closest('[data-hint]')).toHaveAccessibleDescription('Off: no rule anywhere')
  })

  it('changing a cell PUTs the whole rule list of that skill', async () => {
    renderTab()
    await screen.findByTestId('skill-matrix')
    await userEvent.click(within(cell('Grill me', 'Run chats in Widgets')).getByTestId('rule-on'))
    await waitFor(() => expect(m.putSkillRules).toHaveBeenCalledTimes(1))
    expect(m.putSkillRules).toHaveBeenCalledWith('grill-me', [
      { scope: 'global', repo: null, chat_type: null, state: 'on' },
      { scope: 'repo', repo: 'widgets', chat_type: null, state: 'off' },
      { scope: 'chat', repo: 'widgets', chat_type: 'run', state: 'on' },
    ])
  })

  it('Inherit removes the rule', async () => {
    renderTab()
    await screen.findByTestId('skill-matrix')
    await userEvent.click(within(cell('Grill me', 'Repo Widgets')).getByTestId('rule-inherit'))
    await waitFor(() => expect(m.putSkillRules).toHaveBeenCalledWith('grill-me', [{ scope: 'global', repo: null, chat_type: null, state: 'on' }]))
  })

  it('turning on an unreviewed skill opens the review and saves the approval before the rule', async () => {
    m.approveSkill.mockResolvedValue({ ...TIDY, approved_at: 'now', approved_version: 1 })
    renderTab()
    await screen.findByTestId('skill-matrix')
    await userEvent.click(within(cell('Tidy notes', 'Everywhere')).getByTestId('rule-on'))
    const review = await screen.findByTestId('enable-review')
    expect(m.putSkillRules).not.toHaveBeenCalled()
    expect(within(review).getByText('Tidies your notes.')).toBeInTheDocument()
    expect(within(review).getByTestId('skill-risk')).toHaveTextContent('runs run.sh')
    expect(await within(review).findByText('run.sh')).toBeInTheDocument()
    expect(within(review).getAllByRole('checkbox').map((c) => c.getAttribute('data-testid'))).toEqual(['tool-WebSearch', 'tool-WebFetch', 'tool-ReadRepo', 'tool-ReadBrain'])
    await userEvent.click(within(review).getByTestId('tool-WebFetch'))
    await userEvent.click(within(review).getByTestId('review-approve'))
    await waitFor(() => expect(m.approveSkill).toHaveBeenCalledWith('tidy', { allowed_tools: ['WebFetch'], version: 1 }))
    await waitFor(() => expect(m.putSkillRules).toHaveBeenCalledWith('tidy', [{ scope: 'global', repo: null, chat_type: null, state: 'on' }]))
  })

  it('Cancel in the review changes nothing', async () => {
    renderTab()
    await screen.findByTestId('skill-matrix')
    await userEvent.click(within(cell('Tidy notes', 'Everywhere')).getByTestId('rule-on'))
    await userEvent.click(await screen.findByRole('button', { name: 'Cancel' }))
    expect(m.approveSkill).not.toHaveBeenCalled()
    expect(m.putSkillRules).not.toHaveBeenCalled()
  })

  it('Off needs no review', async () => {
    renderTab()
    await screen.findByTestId('skill-matrix')
    await userEvent.click(within(cell('Tidy notes', 'Everywhere')).getByTestId('rule-off'))
    await waitFor(() => expect(m.putSkillRules).toHaveBeenCalled())
    expect(screen.queryByTestId('enable-review')).not.toBeInTheDocument()
  })

  it('the up and down buttons change the priority', async () => {
    renderTab()
    await screen.findByTestId('skill-matrix')
    const rows = screen.getAllByTestId('skill-rule-row')
    expect(rows[0]).toHaveTextContent('Grill me')
    await userEvent.click(within(rows[1]).getByTestId('skill-up'))
    await waitFor(() => expect(m.updateSkill).toHaveBeenCalledWith('tidy', { priority: 2 }))
    expect(m.updateSkill).toHaveBeenCalledTimes(1) // Grill me keeps 1: only the changed skills are patched
  })

  it('is a list per skill on mobile', async () => {
    window.matchMedia = ((q: string) => ({
      matches: q.includes('max-width: 767px'), media: q, addEventListener() {}, removeEventListener() {}, addListener() {}, removeListener() {},
    })) as unknown as typeof window.matchMedia
    renderTab()
    expect(await screen.findByTestId('skill-rule-list')).toBeInTheDocument()
    expect(screen.queryByTestId('skill-matrix')).not.toBeInTheDocument()
    const cards = screen.getAllByTestId('skill-rule-card')
    expect(cards).toHaveLength(2)
    expect(within(cards[0]).getByText('Grill me')).toBeInTheDocument()
    expect(within(cards[0]).getAllByTestId('rule-cell').length).toBeGreaterThanOrEqual(3)
    await userEvent.click(within(cards[0]).getAllByTestId('rule-on')[0])
    expect(m.putSkillRules).not.toHaveBeenCalled() // the global rule is already on
    await userEvent.click(within(cards[0]).getAllByTestId('rule-off')[0])
    await waitFor(() => expect(m.putSkillRules).toHaveBeenCalled())
  })

  it('without ?repo= the library tab is first', async () => {
    renderTab('/skills')
    expect(await screen.findByRole('tab', { name: 'Library' })).toHaveAttribute('aria-selected', 'true')
  })
})
