import { describe, expect, it } from 'vitest'
import { repoPageOf, repoPagePath, triageExitPath, triageTicketPath } from './repo'

describe('repoPageOf (switching repos keeps the page kind)', () => {
  it('maps every repo page', () => {
    expect(repoPageOf('/r/web')).toBe('board')
    expect(repoPageOf('/r/web/w/dev')).toBe('board')
    expect(repoPageOf('/r/web/runs/174/1')).toBe('board')
    expect(repoPageOf('/r/web/workflows/dev')).toBe('workflows')
    expect(repoPageOf('/r/web/settings')).toBe('settings')
    expect(repoPageOf('/r/web/knowledge')).toBe('knowledge')
    expect(repoPageOf('/r/web/logs')).toBe('logs')
  })
  it('builds the same page in another repo', () => {
    expect(repoPagePath('api', repoPageOf('/r/web/knowledge'))).toBe('/r/api/knowledge')
    expect(repoPagePath('api', 'board')).toBe('/r/api')
  })
})

describe('triageTicketPath', () => {
  it('is the detail screen of one ticket', () => expect(triageTicketPath('my repo', 7)).toBe('/r/my%20repo/triage/7'))
})

describe('triageExitPath', () => {
  it('leads to the triage list on that repo, keeping a set age', () => {
    expect(triageExitPath('widgets')).toBe('/triage?repo=widgets')
    expect(triageExitPath('widgets', 'any')).toBe('/triage?repo=widgets')
    expect(triageExitPath('widgets', 'week')).toBe('/triage?repo=widgets&age=week')
    expect(triageExitPath('a/b c')).toBe('/triage?repo=a%2Fb+c')
  })
})
