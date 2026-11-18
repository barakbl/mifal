import { describe, expect, it } from 'vitest'
import { navKeyOf, repoNavItems, tabBarItems } from './app-nav'

describe('navKeyOf', () => {
  it('maps repo pages to their section; runs count as Board, the editor as Factories', () => {
    expect(navKeyOf('/')).toBe('overview')
    expect(navKeyOf('/settings')).toBe('settings')
    expect(navKeyOf('/r/web')).toBe('board')
    expect(navKeyOf('/r/web/runs/42/1')).toBe('board')
    expect(navKeyOf('/r/web/factories')).toBe('factories')
    expect(navKeyOf('/r/web/f/default')).toBe('factories')
    expect(navKeyOf('/r/web/settings')).toBe('settings')
    expect(navKeyOf('/nope')).toBeNull()
  })
})

describe('nav items', () => {
  it('desktop: repo pages inside a repo, repos + global settings outside', () => {
    expect(repoNavItems('web').map((i) => i.to)).toEqual(['/r/web', '/r/web/factories', '/r/web/settings'])
    expect(repoNavItems(null).map((i) => i.to)).toEqual(['/', '/settings'])
  })

  it('mobile: targets the current repo, else the last repo, else only Repos + Settings', () => {
    expect(tabBarItems('web', 'api').map((i) => i.to)).toEqual(['/', '/r/web', '/r/web/factories', '/r/web/settings'])
    // outside a repo the last repo is used for Board/Factories; Settings is the global one (where we are)
    expect(tabBarItems(null, 'api').map((i) => i.to)).toEqual(['/', '/r/api', '/r/api/factories', '/settings'])
    expect(tabBarItems(null, null).map((i) => i.to)).toEqual(['/', '/settings'])
  })
})
