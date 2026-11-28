import { describe, expect, it } from 'vitest'
import type { SkillRuleEntry } from '@/lib/api/types'
import { describeRule, needsReview, resolveState, withRule } from './resolve'

const rule = (o: Partial<SkillRuleEntry>): SkillRuleEntry => ({ skill_id: 's', scope: 'global', repo: null, chat_type: null, state: 'on', ...o })
const G = (state: 'on' | 'off') => rule({ state })
const R = (state: 'on' | 'off', repo = 'a') => rule({ scope: 'repo', repo, state })
const C = (state: 'on' | 'off', chat_type: 'run' | 'ticket' = 'run', repo = 'a') => rule({ scope: 'chat', repo, chat_type, state })

describe('resolveState', () => {
  it.each([
    ['no rule is off', [], { repo: 'a', chat: 'run' }, 'off'],
    ['global on', [G('on')], { repo: 'a', chat: 'run' }, 'on'],
    ['repo off beats global on', [G('on'), R('off')], { repo: 'a', chat: 'run' }, 'off'],
    ['another repo is not affected', [G('on'), R('off')], { repo: 'b', chat: 'run' }, 'on'],
    ['chat on beats repo off', [R('off'), C('on')], { repo: 'a', chat: 'run' }, 'on'],
    ['another chat type is not affected', [R('off'), C('on')], { repo: 'a', chat: 'ticket' }, 'off'],
    ['global cell ignores repo rules', [G('off'), R('on')], { repo: null, chat: null }, 'off'],
    ['repo cell ignores chat rules', [C('on')], { repo: 'a', chat: null }, 'off'],
    ['a global rule for one chat type is on there only', [rule({ chat_type: 'followups' })], { repo: 'a', chat: 'followups' }, 'on'],
    ['a global chat-type rule does not leak to other chats', [rule({ chat_type: 'followups' })], { repo: 'a', chat: 'run' }, 'off'],
    ['a global chat-type rule beats a plain global off', [G('off'), rule({ chat_type: 'followups' })], { repo: 'a', chat: 'followups' }, 'on'],
    ['a repo rule beats a global chat-type rule', [rule({ chat_type: 'followups' }), R('off')], { repo: 'a', chat: 'followups' }, 'off'],
  ] as const)('%s', (_n, rules, place, state) => {
    expect(resolveState([...rules], 's', { ...place } as never).state).toBe(state)
  })
  it('returns the deciding rule and ignores other skills', () => {
    const rules = [G('on'), R('off'), rule({ skill_id: 'other', scope: 'repo', repo: 'a', state: 'on' })]
    expect(resolveState(rules, 's', { repo: 'a', chat: 'run' }).source).toBe(rules[1])
  })
})

describe('describeRule', () => {
  it('names the rule', () => {
    expect(describeRule('off', R('off'))).toBe('Off: set for repo a')
    expect(describeRule('on', C('on', 'ticket'))).toBe('On: set for ticket chats in a')
    expect(describeRule('on', G('on'))).toBe('On: set globally')
    expect(describeRule('off', null)).toBe('Off: no rule anywhere')
  })
})

describe('withRule', () => {
  it('replaces the rule at the place and keeps the others', () => {
    const next = withRule([G('on'), R('off'), rule({ skill_id: 'x' })], 's', { repo: 'a', chat: null }, 'on')
    expect(next).toEqual([
      { scope: 'global', repo: null, chat_type: null, state: 'on' },
      { scope: 'repo', repo: 'a', chat_type: null, state: 'on' },
    ])
  })
  it('inherit removes the rule', () => {
    expect(withRule([G('on'), C('off')], 's', { repo: 'a', chat: 'run' }, 'inherit')).toEqual([{ scope: 'global', repo: null, chat_type: null, state: 'on' }])
  })
})

describe('needsReview', () => {
  it('is true until approved at the current version', () => {
    expect(needsReview({ approved_at: null, approved_version: null, current_version: 1 })).toBe(true)
    expect(needsReview({ approved_at: 'x', approved_version: 1, current_version: 2 })).toBe(true)
    expect(needsReview({ approved_at: 'x', approved_version: 2, current_version: 2 })).toBe(false)
  })
})
