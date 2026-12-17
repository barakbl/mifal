import { describe, expect, it } from 'vitest'
import { ago, fmtSize, jobKindOf, parseRepoRef, scrubHome, validRepoName } from './lib'

describe('parseRepoRef', () => {
  it.each([
    ['https://github.com/orenk/notes', 'orenk/notes'],
    ['https://github.com/orenk/notes.git', 'orenk/notes'],
    ['git@github.com:harbor-tools/harbor-api.git', 'harbor-tools/harbor-api'],
    ['github.com/orenk/notes/', 'orenk/notes'],
    ['  orenk/notes ', 'orenk/notes'],
  ])('%s → %s', (q, ref) => expect(parseRepoRef(q)).toBe(ref))
  it.each(['', 'notes', 'a/b/c', 'harbor'])('%j is not a repo ref', (q) => expect(parseRepoRef(q)).toBeNull())
})

describe('helpers', () => {
  it('fmtSize', () => {
    expect(fmtSize(214)).toBe('214 B')
    expect(fmtSize(2140)).toBe('2.1 KB')
    expect(fmtSize(224395264)).toBe('214 MB')
  })
  it('jobKindOf maps the verdicts that open the flow', () => {
    expect(jobKindOf('empty')).toBe('create')
    expect(jobKindOf('files_no_git')).toBe('files')
    expect(jobKindOf('git_no_remote')).toBe('history')
    expect(jobKindOf('ready')).toBeNull()
  })
  it('validRepoName', () => {
    expect(validRepoName('new-idea')).toBe(true)
    expect(validRepoName('a b')).toBe(false)
    expect(validRepoName('..')).toBe(false)
    expect(validRepoName('x.git')).toBe(false)
  })
  it('scrubHome hides the absolute home path', () => {
    expect(scrubHome("denied: '/Users/orenk/dev/x' and /home/oren/y")).toBe("denied: '~/dev/x' and ~/y")
  })
  it('ago', () => {
    const now = Date.parse('2026-12-18T12:00:00Z')
    expect(ago('2026-12-18T11:30:00Z', now)).toBe('30 min ago')
    expect(ago('2026-12-16T12:00:00Z', now)).toBe('2 d ago')
  })
})
