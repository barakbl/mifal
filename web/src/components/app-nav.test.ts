import { describe, expect, it } from 'vitest'
import { navKeyOf, repoNavItems, tabBarItems } from './app-nav'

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

describe('nav items', () => {
  it('desktop: repo pages inside a repo, repos + global settings outside', () => {
    expect(repoNavItems('web').map((i) => i.to)).toEqual(['/r/web', '/dashboard?repo=web', '/r/web/workflows', '/r/web/knowledge', '/r/web/follow-ups', '/r/web/logs', '/toggles', '/skills', '/r/web/settings'])
    expect(repoNavItems(null).map((i) => i.to)).toEqual(['/', '/dashboard', '/toggles', '/skills', '/settings'])
  })

  it('carries the pending knowledge count on the Knowledge item only', () => {
    expect(repoNavItems('web', 3).map((i) => [i.key, i.badge])).toEqual([['board', undefined], ['dashboard', undefined], ['workflows', undefined], ['knowledge', 3], ['followups', undefined], ['logs', undefined], ['toggles', undefined], ['skills', undefined], ['settings', undefined]])
    expect(tabBarItems('web', null, 2).find((i) => i.key === 'knowledge')?.badge).toBe(2)
  })

  it('mobile: targets the current repo, else the last repo, else only Repos + Settings', () => {
    expect(tabBarItems('web', 'api').map((i) => i.to)).toEqual(['/', '/r/web', '/dashboard?repo=web', '/r/web/workflows', '/r/web/knowledge', '/r/web/follow-ups', '/r/web/logs', '/toggles', '/skills', '/r/web/settings'])
    // outside a repo the last repo is used for Board/Workflows; Settings is the global one (where we are)
    expect(tabBarItems(null, 'api').map((i) => i.to)).toEqual(['/', '/r/api', '/dashboard', '/r/api/workflows', '/r/api/knowledge', '/r/api/follow-ups', '/r/api/logs', '/toggles', '/skills', '/settings'])
    expect(tabBarItems(null, null).map((i) => i.to)).toEqual(['/', '/dashboard', '/toggles', '/skills', '/settings'])
  })
})
