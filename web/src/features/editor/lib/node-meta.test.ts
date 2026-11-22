import { describe, expect, it } from 'vitest'
import { CHECK_KINDS } from '@/lib/api/types'
import { checkKindSubtitle, CHECK_KIND_LABEL, NODE_META, STEP_META } from './node-meta'

describe('node meta', () => {
  it('labels every check kind and subtitles it as following the profile', () => {
    expect(CHECK_KINDS.map((k) => CHECK_KIND_LABEL[k])).toEqual(['Test', 'Lint', 'Typecheck', 'Build'])
    expect(checkKindSubtitle('test')).toBe('Test · profile')
  })

  it('STEP_META adds the synthetic repair step on top of every editor node', () => {
    for (const k of Object.keys(NODE_META)) expect(STEP_META[k as keyof typeof NODE_META]).toBe(NODE_META[k as keyof typeof NODE_META])
    expect(STEP_META.repair.label).toBe('Repair')
  })
})
