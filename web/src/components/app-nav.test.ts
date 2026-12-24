import { describe, expect, it } from 'vitest'
import { headerNav, isNavActive, moreSections, navKeyOf, paletteNav, tabBarNav } from './app-nav'

const ids = (items: { id: string }[]) => items.map((i) => i.id)

describe('navKeyOf', () => {
  it('maps repo pages to their section; runs count as Board, the editor as Workflows', () => {
    expect(navKeyOf('/')).toBe('overview')
    expect(navKeyOf('/inbox')).toBe('inbox')
    expect(navKeyOf('/triage')).toBe('triage')
    expect(navKeyOf('/triage/recent')).toBe('triage')
    expect(navKeyOf('/triage/widgets/12')).toBe('triage')
    expect(navKeyOf('/dashboard')).toBe('dashboard')
    expect(navKeyOf('/toggles')).toBe('toggles')
    expect(navKeyOf('/skills')).toBe('skills')
    expect(navKeyOf('/settings')).toBe('settings')
    expect(navKeyOf('/r/web')).toBe('board')
    expect(navKeyOf('/r/web/runs/42/1')).toBe('board')
    expect(navKeyOf('/r/web/w/default')).toBe('board')
    expect(navKeyOf('/r/web/workflows')).toBe('workflows')
    expect(navKeyOf('/r/web/workflows/default')).toBe('workflows')
    expect(navKeyOf('/r/web/daily')).toBe('daily')
    expect(navKeyOf('/r/web/daily/7')).toBe('daily')
    expect(navKeyOf('/r/web/knowledge')).toBe('knowledge')
    expect(navKeyOf('/r/web/logs')).toBe('logs')
    expect(navKeyOf('/r/web/deploy')).toBe('deploy')
    expect(navKeyOf('/r/web/manager')).toBe('manager')
    expect(navKeyOf('/r/web/follow-ups')).toBe('followups')
    expect(navKeyOf('/r/web/ideas')).toBe('ideas')
    expect(navKeyOf('/r/web/challenger')).toBe('challenger')
    expect(navKeyOf('/r/web/challenger/budget')).toBe('challenger')
    expect(navKeyOf('/r/web/lab')).toBe('lab')
    expect(navKeyOf('/r/web/lab/67')).toBe('lab')
    expect(navKeyOf('/r/web/lab/new')).toBe('lab')
    expect(navKeyOf('/r/web/settings')).toBe('settings')
    expect(navKeyOf('/nope')).toBeNull()
  })
})

describe('headerNav', () => {
  it('in a repo: Inbox and Triage first, then five more primary links, the rest in More with Toggles, Skills and Global settings under "All repos"', () => {
    const { primary, more } = headerNav('web')
    expect(primary.map((i) => i.to)).toEqual(['/inbox', '/triage?repo=web', '/r/web', '/r/web/daily', '/dashboard?repo=web', '/r/web/knowledge', '/r/web/follow-ups', '/r/web/ideas', '/r/web/challenger'])
    expect(more.map((i) => [i.label, i.to])).toEqual([
      ['Workflows', '/r/web/workflows'], ['Logs', '/r/web/logs'], ['Manager', '/r/web/manager'], ['Deploy', '/r/web/deploy'], ['Repo settings', '/r/web/settings'],
      ['Toggles', '/toggles'], ['Skills', '/skills'], ['Global settings', '/settings'],
    ])
    expect(moreSections(more).map((s) => [s.label, ids(s.items)])).toEqual([
      [null, ['workflows', 'logs', 'manager', 'deploy', 'settings']],
      ['All repos', ['toggles', 'skills', 'global-settings']],
    ])
  })

  it('outside a repo: Inbox, Triage, Repos and Dashboard, global items in More (no heading), the way back first', () => {
    const { primary, more } = headerNav(null)
    expect(primary.map((i) => i.to)).toEqual(['/inbox', '/triage', '/', '/dashboard'])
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

  it('carries the untriaged count on Triage, in and out of a repo, and no badge at 0', () => {
    for (const repo of ['web', null]) {
      expect(headerNav(repo, 0, null, 0, 6).primary[1]).toMatchObject({ id: 'triage', to: repo ? '/triage?repo=web' : '/triage', badge: 6 })
      expect(headerNav(repo, 0, null, 0, 0).primary[1].badge).toBeUndefined()
    }
  })

  it('carries the inbox count on Inbox, in and out of a repo, and no badge at 0', () => {
    for (const repo of ['web', null]) {
      expect(headerNav(repo, 0, null, 4).primary[0]).toMatchObject({ id: 'inbox', to: '/inbox', badge: 4 })
      expect(headerNav(repo, 0, null, 0).primary[0].badge).toBeUndefined()
    }
  })
})

describe('tabBarNav', () => {
  it('in a repo: five tabs (Inbox, Triage, Board, Dashboard, More) and a sheet with Repos, Knowledge, Follow-ups and the rest', () => {
    const { tabs, sheet } = tabBarNav('web', { id: 'api', name: 'API' }, 2, 7, 5)
    expect(tabs.map((i) => i.to)).toEqual(['/inbox', '/triage?repo=web', '/r/web', '/dashboard?repo=web'])
    expect(tabs[0].badge).toBe(7)
    // Triage is one tap away, with its untriaged count
    expect(tabs[1]).toMatchObject({ id: 'triage', badge: 5 })
    expect(tabs.length + 1).toBe(5)
    expect(ids(sheet!)).toEqual(['repos', 'daily', 'knowledge', 'followups', 'ideas', 'challenger', 'workflows', 'logs', 'manager', 'deploy', 'settings', 'toggles', 'skills', 'global-settings'])
    expect(sheet!.find((i) => i.id === 'knowledge')?.badge).toBe(2)
    // same order as the desktop More menu, plus Repos, Daily, Knowledge and Follow-ups
    expect(ids(sheet!).slice(6)).toEqual(ids(headerNav('web').more))
  })

  it('outside a repo: Inbox, Repos, Triage, Dashboard and a More sheet (the way back, Toggles, Skills, Global settings)', () => {
    const none = tabBarNav(null, null, 0, 3, 4)
    expect(none.tabs.map((i) => i.to)).toEqual(['/inbox', '/', '/triage', '/dashboard'])
    expect(none.tabs[2].badge).toBe(4)
    expect(none.tabs[0].badge).toBe(3)
    expect(ids(none.sheet!)).toEqual(['toggles', 'skills', 'global-settings'])
    const withLast = tabBarNav(null, { id: 'api', name: 'API' })
    expect(withLast.tabs.length + 1).toBe(5)
    expect(ids(withLast.sheet!)).toEqual(['back', 'toggles', 'skills', 'global-settings'])
    expect(withLast.tabs[0].badge).toBeUndefined()
  })
})

describe('paletteNav', () => {
  it('lists every destination in a repo', () => {
    const inRepo = paletteNav('web')
    expect(inRepo.map((c) => c.id).sort()).toEqual(
      ['nav.board', 'nav.challenger', 'nav.daily', 'nav.dashboard', 'nav.deploy', 'nav.followups', 'nav.global-settings', 'nav.ideas', 'nav.inbox', 'nav.knowledge', 'nav.logs', 'nav.manager', 'nav.settings', 'nav.skills', 'nav.toggles', 'nav.triage', 'nav.workflows'],
    )
    // every destination of the header menu and the sheet is a palette command
    const dests = [...headerNav('web').primary, ...headerNav('web').more, ...tabBarNav('web').sheet!]
    // Repos is the palette's own "All repos" command
    for (const d of dests.filter((d) => d.id !== 'repos')) expect(inRepo.find((c) => c.to === d.to), d.id).toBeTruthy()
    expect(inRepo.find((c) => c.id === 'nav.settings')).toMatchObject({ title: 'Go to Repo settings', to: '/r/web/settings', scope: 'repo' })
    expect(inRepo.find((c) => c.id === 'nav.global-settings')).toMatchObject({ title: 'Global settings', to: '/settings', scope: 'global' })
  })

  it('Go to Triage carries the repo inside a repo, and not outside', () => {
    expect(paletteNav('web').find((c) => c.id === 'nav.triage')?.to).toBe('/triage?repo=web')
    expect(paletteNav('a b').find((c) => c.id === 'nav.triage')?.to).toBe('/triage?repo=a%20b')
    expect(paletteNav(null).find((c) => c.id === 'nav.triage')?.to).toBe('/triage')
    expect(headerNav('web').primary[1].to).toBe('/triage?repo=web')
    expect(headerNav(null).primary[1].to).toBe('/triage')
    expect(tabBarNav(null, { id: 'web', name: 'Web' }).tabs.find((i) => i.id === 'triage')?.to).toBe('/triage')
  })

  it('outside a repo: the global destinations', () => {
    expect(paletteNav(null).map((c) => c.id)).toEqual(['nav.inbox', 'nav.triage', 'nav.dashboard', 'nav.toggles', 'nav.skills', 'nav.global-settings'])
  })
})

describe('isNavActive', () => {
  it('tells repo settings from global settings, and highlights nothing for the way back', () => {
    const [repoSettings, globalSettings] = [headerNav('web').more[4], headerNav('web').more[7]]
    expect(isNavActive(repoSettings, '/r/web/settings')).toBe(true)
    expect(isNavActive(globalSettings, '/r/web/settings')).toBe(false)
    expect(isNavActive(globalSettings, '/settings')).toBe(true)
    expect(isNavActive(repoSettings, '/settings')).toBe(false)
    expect(isNavActive(headerNav(null, 0, { id: 'api', name: 'API' }).more[0], '/')).toBe(false)
    expect(isNavActive(headerNav('web').primary[2], '/r/web/runs/3/1')).toBe(true)
    expect(isNavActive(headerNav('web').primary[0], '/inbox')).toBe(true)
    expect(isNavActive(headerNav('web').primary[1], '/triage/recent')).toBe(true)
  })
})

describe('the Lab entry (#1418)', () => {
  it('is in no menu while the toggle is off (the default)', () => {
    expect(headerNav('web').primary.map((i) => i.id)).not.toContain('lab')
    expect(tabBarNav('web').sheet?.map((i) => i.id)).not.toContain('lab')
    expect(paletteNav('web').map((n) => n.id)).not.toContain('nav.lab')
  })

  it('marks the Inbox link with data-action="open-attention" in the header and the phone tabs (#1424)', () => {
    expect(headerNav('web').primary.find((i) => i.id === 'inbox')).toMatchObject({ to: '/inbox', action: 'open-attention' })
    expect(tabBarNav('web').tabs.find((i) => i.id === 'inbox')).toMatchObject({ action: 'open-attention' })
  })

  it('comes right after Challenger in the header, the phone sheet and the palette while it is on, and opens the list', () => {
    const header = headerNav('web', 0, null, 0, 0, true).primary
    expect(ids(header).slice(-2)).toEqual(['challenger', 'lab'])
    expect(header.at(-1)).toMatchObject({ to: '/r/web/lab', label: 'Lab', action: 'open-lab' })
    const sheet = ids(tabBarNav('web', null, 0, 0, 0, true).sheet ?? [])
    expect(sheet[sheet.indexOf('challenger') + 1]).toBe('lab')
    const palette = paletteNav('web', true).map((n) => n.id)
    expect(palette[palette.indexOf('nav.challenger') + 1]).toBe('nav.lab')
  })

  it('is never offered outside a repo', () => {
    expect(ids(headerNav(null, 0, null, 0, 0, true).primary)).not.toContain('lab')
    expect(paletteNav(null, true).map((n) => n.id)).not.toContain('nav.lab')
  })
})
