import { describe, expect, it } from 'vitest'
import { headerNav, isNavActive, moreSections, navKeyOf, paletteNav, tabBarNav } from './app-nav'

const ids = (items: { id: string }[]) => items.map((i) => i.id)

describe('navKeyOf', () => {
  it('maps repo pages to their section; runs count as Board, the editor as Workflows', () => {
    expect(navKeyOf('/')).toBe('overview')
    expect(navKeyOf('/dashboard')).toBe('dashboard')
    expect(navKeyOf('/toggles')).toBe('toggles')
    expect(navKeyOf('/skills')).toBe('skills')
    expect(navKeyOf('/settings')).toBe('settings')
    expect(navKeyOf('/r/web')).toBe('board')
    expect(navKeyOf('/r/web/runs/42/1')).toBe('board')
    expect(navKeyOf('/r/web/w/default')).toBe('board')
    expect(navKeyOf('/r/web/workflows')).toBe('workflows')
    expect(navKeyOf('/r/web/workflows/default')).toBe('workflows')
    expect(navKeyOf('/r/web/knowledge')).toBe('knowledge')
    expect(navKeyOf('/r/web/logs')).toBe('logs')
    expect(navKeyOf('/r/web/follow-ups')).toBe('followups')
    expect(navKeyOf('/r/web/settings')).toBe('settings')
    expect(navKeyOf('/nope')).toBeNull()
  })
})

describe('headerNav', () => {
  it('in a repo: four primary links, the rest in More with Toggles, Skills and Global settings under "All repos"', () => {
    const { primary, more } = headerNav('web')
    expect(primary.map((i) => i.to)).toEqual(['/r/web', '/dashboard?repo=web', '/r/web/knowledge', '/r/web/follow-ups'])
    expect(more.map((i) => [i.label, i.to])).toEqual([
      ['Workflows', '/r/web/workflows'], ['Logs', '/r/web/logs'], ['Repo settings', '/r/web/settings'],
      ['Toggles', '/toggles'], ['Skills', '/skills'], ['Global settings', '/settings'],
    ])
    expect(moreSections(more).map((s) => [s.label, ids(s.items)])).toEqual([
      [null, ['workflows', 'logs', 'settings']],
      ['All repos', ['toggles', 'skills', 'global-settings']],
    ])
  })

  it('outside a repo: Repos and Dashboard, global items in More (no heading), the way back first', () => {
    const { primary, more } = headerNav(null)
    expect(primary.map((i) => i.to)).toEqual(['/', '/dashboard'])
    expect(more.map((i) => i.to)).toEqual(['/toggles', '/skills', '/settings'])
    expect(moreSections(more).map((s) => s.label)).toEqual([null])
    const back = headerNav(null, 0, { id: 'api', name: 'API' }).more
    expect(back[0]).toMatchObject({ id: 'back', label: 'Back to API', to: '/r/api' })
    expect(moreSections(back).map((s) => [s.label, ids(s.items)])).toEqual([[null, ['back']], ['All repos', ['toggles', 'skills', 'global-settings']]])
  })

  it('carries the pending knowledge count on the Knowledge item only', () => {
    const { primary, more } = headerNav('web', 3)
    expect([...primary, ...more].filter((i) => i.badge).map((i) => [i.id, i.badge])).toEqual([['knowledge', 3]])
  })
})

describe('tabBarNav', () => {
  it('in a repo: five tabs (Repos, Board, Dashboard, Knowledge, More) and a sheet with the rest plus Follow-ups', () => {
    const { tabs, sheet } = tabBarNav('web', { id: 'api', name: 'API' }, 2)
    expect(tabs.map((i) => i.to)).toEqual(['/', '/r/web', '/dashboard?repo=web', '/r/web/knowledge'])
    expect(tabs.find((i) => i.id === 'knowledge')?.badge).toBe(2)
    expect(tabs.length + 1).toBe(5)
    expect(ids(sheet!)).toEqual(['followups', 'workflows', 'logs', 'settings', 'toggles', 'skills', 'global-settings'])
    // same order as the desktop More menu, plus Follow-ups
    expect(ids(sheet!).slice(1)).toEqual(ids(headerNav('web').more))
  })

  it('outside a repo: the global destinations, at most five', () => {
    const none = tabBarNav(null, null)
    expect(none.sheet).toBeNull()
    expect(none.tabs.map((i) => i.to)).toEqual(['/', '/dashboard', '/toggles', '/skills', '/settings'])
    expect(none.tabs[4]).toMatchObject({ label: 'Settings', title: 'Global settings' })
    const withLast = tabBarNav(null, { id: 'api', name: 'API' })
    expect(withLast.tabs.length + 1).toBe(5)
    expect(ids(withLast.sheet!)).toEqual(['back', 'global-settings'])
  })
})

describe('paletteNav', () => {
  it('lists every destination in a repo', () => {
    const inRepo = paletteNav('web')
    expect(inRepo.map((c) => c.id).sort()).toEqual(
      ['nav.board', 'nav.dashboard', 'nav.followups', 'nav.global-settings', 'nav.knowledge', 'nav.logs', 'nav.settings', 'nav.skills', 'nav.toggles', 'nav.workflows'],
    )
    // every destination of the header menu and the sheet is a palette command
    const dests = [...headerNav('web').primary, ...headerNav('web').more, ...tabBarNav('web').sheet!]
    for (const d of dests) expect(inRepo.find((c) => c.to === d.to), d.id).toBeTruthy()
    expect(inRepo.find((c) => c.id === 'nav.settings')).toMatchObject({ title: 'Go to Repo settings', to: '/r/web/settings', scope: 'repo' })
    expect(inRepo.find((c) => c.id === 'nav.global-settings')).toMatchObject({ title: 'Global settings', to: '/settings', scope: 'global' })
  })

  it('outside a repo: the global destinations', () => {
    expect(paletteNav(null).map((c) => c.id)).toEqual(['nav.dashboard', 'nav.toggles', 'nav.skills', 'nav.global-settings'])
  })
})

describe('isNavActive', () => {
  it('tells repo settings from global settings, and highlights nothing for the way back', () => {
    const [repoSettings, globalSettings] = [headerNav('web').more[2], headerNav('web').more[5]]
    expect(isNavActive(repoSettings, '/r/web/settings')).toBe(true)
    expect(isNavActive(globalSettings, '/r/web/settings')).toBe(false)
    expect(isNavActive(globalSettings, '/settings')).toBe(true)
    expect(isNavActive(repoSettings, '/settings')).toBe(false)
    expect(isNavActive(headerNav(null, 0, { id: 'api', name: 'API' }).more[0], '/')).toBe(false)
    expect(isNavActive(headerNav('web').primary[0], '/r/web/runs/3/1')).toBe(true)
  })
})
