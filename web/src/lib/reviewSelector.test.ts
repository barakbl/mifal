// @vitest-environment jsdom
import fs from 'node:fs'
import path from 'node:path'
import { beforeAll, describe, expect, it } from 'vitest'

// The review bar's selector builder (server/src/mifal/seeds/design-kit/review.js). The fixed examples are shared with
// server/tests/test_design_review_selector.py, which checks the studio's subset (design_selector.py) accepts and finds them.
const root = path.resolve(__dirname, '../../..')
const fixture = JSON.parse(fs.readFileSync(path.join(root, 'server/tests/data/review_selectors.json'), 'utf8')) as {
  html: string
  examples: { pick: string; selector: string }[]
}
const SCRIPT = fs.readFileSync(path.join(root, 'server/src/mifal/seeds/design-kit/review.js'), 'utf8')
// the studio's subset: #id, tag.class, tag:nth-of-type(n), joined by " > "
const PART = /^(?:[a-z][a-z0-9-]*)?(?:#[A-Za-z][\w-]*)?(?:\.[A-Za-z_][\w-]*)*(?::nth-of-type\([1-9][0-9]{0,3}\))?$/

type Hook = { selectorOf: (el: Element) => string; resolve: (s: string) => Element | null }

describe('review.js selector builder', () => {
  let hook: Hook
  beforeAll(() => {
    ;(0, eval)(SCRIPT)
    hook = (window as unknown as { __mifalReview: Hook }).__mifalReview
    document.body.innerHTML = fixture.html
  })

  it.each(fixture.examples)('builds $selector', ({ pick, selector }) => {
    const el = document.querySelector(pick)!
    expect(el).not.toBeNull()
    expect(hook.selectorOf(el)).toBe(selector)
    expect(hook.resolve(selector)).toBe(el)
  })

  it('only produces the subset, and never a class of its own bar', () => {
    for (const el of Array.from(document.body.querySelectorAll('*'))) {
      const s = hook.selectorOf(el)
      expect(s.split(' > ').every((p) => PART.test(p))).toBe(true)
      expect(s).not.toContain('mifal-review')
    }
  })
})
