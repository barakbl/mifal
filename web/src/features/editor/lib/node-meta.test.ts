import { describe, expect, it } from 'vitest'
import { CHECK_KINDS } from '@/lib/api/types'
import { checkKindSubtitle, CHECK_KIND_LABEL, CI_META, NODE_META, STEP_META } from './node-meta'

describe('node meta', () => {
  it('labels every check kind and subtitles it as following the profile', () => {
    expect(CHECK_KINDS.map((k) => CHECK_KIND_LABEL[k])).toEqual(['Test', 'Lint', 'Typecheck', 'Build'])
    expect(checkKindSubtitle('test')).toBe('Test · profile')
  })

  it('STEP_META adds the synthetic repair step on top of every editor node', () => {
    for (const k of Object.keys(NODE_META)) expect(STEP_META[k as keyof typeof NODE_META]).toBe(NODE_META[k as keyof typeof NODE_META])
    expect(STEP_META.repair.label).toBe('Repair')
  })

  it('gives the net node its own icon and plain copy, and the CI entry its own icon (#775)', () => {
    expect(NODE_META.net.icon).not.toBe(NODE_META.check.icon)
    expect(NODE_META.net.description).toBe('Waits here while the safety net is built.')
    expect(NODE_META.net.description).not.toMatch(/umbrella/i)
    expect(CI_META.icon).not.toBe(NODE_META.check.icon)
  })
})
