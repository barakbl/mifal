import { describe, expect, it } from 'vitest'
import type { PremortemRisk } from '@/lib/api/types'
import { applyRisks, buildBody, newTask, taskLabel } from './ticket-template'

describe('taskLabel index prefix', () => {
  it('prefixes a titled tab with its number and keeps Task N for an untitled one', () => {
    const t = newTask()
    expect(taskLabel(t, 1)).toBe('Task 2')
    expect(taskLabel({ ...t, draft: { ...t.draft, title: ' Fix it ' } }, 1)).toBe('2. Fix it')
  })
})

const risk = (over: Partial<PremortemRisk> = {}): PremortemRisk => ({
  risk: 'A test breaks.', why_here: 'tests/test_x.py', likelihood: 'medium', sign: 'check_failed:tests', prevention: 'Run it first.', ...over,
})

describe('applyRisks', () => {
  it('appends a Risks (premortem) section at the end of the context, one line per risk', () => {
    const out = applyRisks('See #3.', [risk(), risk({ risk: 'Scope is vague.', likelihood: 'high', prevention: 'Pin it.' })])
    expect(out).toBe(
      'See #3.\n\n## Risks (premortem)\n\n- [medium] A test breaks. Prevention: Run it first.\n- [high] Scope is vague. Prevention: Pin it.',
    )
  })

  it('makes the section alone when the context is empty, and replaces an earlier one instead of stacking', () => {
    const first = applyRisks('', [risk()])
    expect(first.startsWith('## Risks (premortem)')).toBe(true)
    const twice = applyRisks(`Notes\n\n${first}`, [risk({ risk: 'Other.' })])
    expect(twice.match(/## Risks \(premortem\)/g)).toHaveLength(1)
    expect(twice).toContain('Other.')
    expect(twice).not.toContain('A test breaks.')
    expect(twice.startsWith('Notes')).toBe(true)
  })

  it('keeps a heading that follows the old section, and leaves the acceptance criteria out of the body change', () => {
    const draft = { title: 't', summary: 's', acceptance: ['Works'], context: 'c' }
    const before = buildBody(draft)
    const after = buildBody({ ...draft, context: applyRisks('c\n\n## Risks (premortem)\n\n- [low] old\n\n## Links\n\nx', [risk()]) })
    expect(after).toContain('## Links\n\nx')
    expect(after.split('## Acceptance criteria')[1].split('## Context')[0]).toBe(before.split('## Acceptance criteria')[1].split('## Context')[0])
  })
})
