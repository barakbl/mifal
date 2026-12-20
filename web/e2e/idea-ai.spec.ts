// Grill me, Review, Chat and Ask on ideas (#1145, design 976). The ideas API answers from an in-memory stub (the server
// side is covered by server/tests/test_idea_ai.py). Every model call is a POST the stub records, so a test can show that
// nothing runs before a click. Screenshots (360 and desktop, light and dark) go to
// $MIFAL_SPEC_SHOTS_DIR/<screen>--<state>/<viewport>-<theme>.png.
import { expect, test, type Page } from '@playwright/test'
import { noHorizontalScroll, rp } from './helpers'
import { shoot } from './spec-shots'

const ROUTE = /\/api\/repos\/alpha\/ideas(\/[^?]*)?(\?.*)?$/
const BRIEF_V1 = '## Problem\nShoppers lose their cart when they log in on another device.\n\n## Scope\nCart items and quantities only.\n\n## Risks\nA stale cart overwrites a newer one.'
const BRIEF_V2 = BRIEF_V1.replace('Cart items and quantities only.', 'Cart items and quantities only. No wishlists.')
const EST = { grill_quick: 0.4, grill_normal: 1.2, grill_deep: 2.8, review: 0.5, chat: 0.1, ask: 0.15, questions: { quick: 5, normal: 10, deep: 20 } }
const QUESTIONS = [
  { id: 'q1', text: 'Which devices should share one cart?', why: 'It decides how the merge works.', options: [{ id: 'o1', label: 'Every device the shopper logs in on' }, { id: 'o2', label: 'Phone and laptop only' }, { id: 'o3', label: 'Only the last device used' }], recommended: { option_id: 'o1', why: 'It is what shoppers expect.' }, runner_up: { option_id: 'o2', why: 'Fewer cases to test.' } },
  { id: 'q2', text: 'What wins when quantities differ?', why: 'A stale cart must not overwrite a newer one.', options: [{ id: 'o1', label: 'The newest change' }, { id: 'o2', label: 'The larger quantity' }], recommended: { option_id: 'o1', why: 'Simple to explain.' }, runner_up: null },
]
const REVIEW = {
  value: { level: 'high', why: 'Lost carts lose sales.' }, effort: { level: 'medium', why: 'An API and a merge rule.' }, risk: { level: 'low', why: 'Nothing else depends on it.' },
  findings: [
    { id: 'f1', kind: 'overlap', title: 'Overlaps ticket #41 (cart sync)', body: 'Same merge rule, different trigger.', target: { kind: 'ticket', ref: '41', label: 'ticket #41: Cart sync' } },
    { id: 'f2', kind: 'overlap', title: 'Overlaps idea 3 (one-tap reorder)', body: 'Both change what the cart holds.', target: { kind: 'idea', ref: '3', label: 'idea 3: One-tap reorder' } },
    { id: 'f3', kind: 'code', title: 'The cart already has a version field', body: 'Use it for the merge instead of a timestamp.', target: null },
    { id: 'f4', kind: 'missing', title: 'No success measure', body: 'Say which number should move.', target: null },
  ],
  cost_usd: 0.52, created_at: '2026-12-19T09:00:00Z', applied_version: null, applied_ids: [],
}

interface Msg { id: number; role: string; text: string; cost_usd: number; proposal: Record<string, unknown> | null; created_at: string }
interface Stub {
  idea: Record<string, unknown>
  ideas: Record<string, unknown>[]
  versions: { version: number; text: string; by: string; created_at: string }[]
  messages: Msg[]
  review: typeof REVIEW | null
  /** every model call that reached the API: "POST /grill/questions" … */
  calls: string[]
  /** the next call to this tail answers 502 */
  fail: Set<string>
  /** a held call waits until `release()` */
  hold: Map<string, Promise<void>>
  release: Map<string, () => void>
}

const idea = (id: number, title: string, over: Record<string, unknown> = {}) => ({
  id, title, maturity: 'shaping', status: 'active', tags: ['feature'], source_kind: 'page', source_detail: '', brief: '', brief_versions: 0,
  notes: [{ id, text: title, via: 'page', created_at: '2026-12-18T09:00:00Z' }], ticket_number: null, closed_reason: null, ready_suggested: false,
  ticket_numbers: [], ticket_state: null, ticket_closed_unmerged: false, total_cost_usd: 0, cost_by_kind: {}, files: [], links: [], has_sketch: false,
  created_at: '2026-12-18T09:00:00Z', updated_at: '2026-12-18T09:00:00Z', ...over,
})

async function stub(page: Page, over: Record<string, unknown> = {}): Promise<Stub> {
  const s: Stub = {
    idea: idea(7, 'Saved carts should survive logging in on another device', { brief: BRIEF_V1, brief_versions: 1, ...over }),
    ideas: [idea(3, 'One-tap reorder from the order history'), idea(2, 'Dark mode for the order emails', { maturity: 'spark' })],
    versions: [{ version: 1, text: BRIEF_V1, by: 'ai', created_at: '2026-12-18T10:00:00Z' }],
    messages: [], review: null, calls: [], fail: new Set(), hold: new Map(), release: new Map(),
  }
  const gate = (tail: string) => {
    let release!: () => void
    s.hold.set(tail, new Promise<void>((r) => { release = r }))
    s.release.set(tail, release)
  }
  Object.assign(s, { gate })
  const cost = (kind: string, usd: number) => {
    const by = (s.idea.cost_by_kind as Record<string, number>)
    by[kind] = Math.round(((by[kind] ?? 0) + usd) * 100) / 100
    s.idea.total_cost_usd = Math.round(((s.idea.total_cost_usd as number) + usd) * 100) / 100
  }
  const saveBrief = (text: string, by: string) => {
    s.versions.push({ version: s.versions.length + 1, text, by, created_at: '2026-12-19T10:00:00Z' })
    Object.assign(s.idea, { brief: text, brief_versions: s.versions.length })
  }
  await page.route(ROUTE, async (route) => {
    const req = route.request()
    const tail = /ideas(\/[^?]*)?/.exec(new URL(req.url()).pathname)?.[1] ?? ''
    const method = req.method()
    const json = (body: unknown, status = 200) => route.fulfill({ status, json: body })
    if (method === 'POST') {
      const key = `${method} ${tail.replace(/^\/7/, '')}`
      s.calls.push(key)
      const held = s.hold.get(tail)
      if (held) await held
      if (s.fail.delete(tail)) return json({ detail: 'error: the planner could not finish. next: try again; nothing was changed' }, 502)
    }
    if (tail === '' && method === 'GET') return json({ ideas: [s.idea, ...s.ideas], starter_tags: [] })
    if (tail === '/7' && method === 'GET') return json(s.idea)
    if (tail === '/7/brief/versions') return json({ versions: s.versions })
    if (tail === '/ai/estimates') return json(EST)
    if (tail === '/ask') {
      cost('ask', 0.14)
      return json({ answer: 'Two ideas touch the cart:\n\n- **Saved carts** keeps it across devices\n- **One-tap reorder** fills it from an old order', ideas: [{ id: 7, title: s.idea.title }, { id: 3, title: 'One-tap reorder from the order history' }], cost_usd: 0.14 })
    }
    if (tail === '/7/grill/questions') {
      const rounds = (req.postDataJSON() as { rounds: unknown[] }).rounds
      cost('grill', 0.1)
      return json({ questions: QUESTIONS, round: rounds.length + 1, done: true, reason: 'frontier_empty', cost_usd: 0.1 })
    }
    if (tail === '/7/grill/finish') {
      cost('grill', 0.22)
      saveBrief(BRIEF_V2, 'grill')
      return json({ brief_version: 2, previous_version: 1, changes: ['Scope: no wishlists', 'Risks: stale cart wins on conflict'], summary: 'Every device shares one cart; the newest change wins.', cost_usd: 0.22 })
    }
    if (tail === '/7/review' && method === 'GET') return json(s.review)
    if (tail === '/7/review' && method === 'POST') { cost('review', 0.52); s.review = structuredClone(REVIEW); return json(s.review) }
    if (tail === '/7/review/apply') {
      const ids = (req.postDataJSON() as { finding_ids: string[] }).finding_ids
      saveBrief(`${BRIEF_V1}\n\n## Open questions\n- No success measure`, 'review')
      s.review = { ...s.review!, applied_version: s.versions.length, applied_ids: ids }
      return json(s.review)
    }
    if (tail === '/7/links') return json(s.idea, 201)
    if (tail === '/7/chat' && method === 'GET') return json({ messages: s.messages, total_cost_usd: s.messages.reduce((n, m) => n + m.cost_usd, 0), examples: ['What is the smallest version of this?', 'Who would use this first?', 'What could go wrong?'] })
    if (tail === '/7/chat' && method === 'POST') {
      const text = (req.postDataJSON() as { text: string }).text
      cost('chat', 0.08)
      const n = s.messages.length
      s.messages.push({ id: n + 1, role: 'user', text, cost_usd: 0, proposal: null, created_at: '2026-12-19T09:00:00Z' })
      const propose = /rewrite|propose/i.test(text)
      s.messages.push({
        id: n + 2, role: 'assistant', cost_usd: 0.08, created_at: '2026-12-19T09:00:05Z',
        text: propose ? 'The problem reads better with who loses what. I propose this edit.' : 'Start with logged-in shoppers on two devices; guests can come later.',
        proposal: propose ? { id: n + 2, section: 'Problem', before: 'Shoppers lose their cart when they log in on another device.', after: 'Logged-in shoppers lose the items they added on one device when they log in on another.', state: 'pending', version: null } : null,
      })
      return json({ messages: s.messages, total_cost_usd: 0.16, examples: [] })
    }
    const decide = /^\/7\/chat\/proposals\/(\d+)\/(accept|reject)$/.exec(tail)
    if (decide) {
      const m = s.messages.find((x) => x.id === Number(decide[1]))!
      const p = m.proposal as Record<string, unknown>
      if (decide[2] === 'accept') { saveBrief(BRIEF_V1.replace(p.before as string, p.after as string), 'chat'); Object.assign(p, { state: 'accepted', version: s.versions.length }) } else p.state = 'rejected'
      return json({ messages: s.messages, total_cost_usd: 0.16, examples: [] })
    }
    return json({ detail: `not stubbed: ${method} ${tail}` }, 405)
  })
  return s
}

const gate = (s: Stub, tail: string) => (s as unknown as { gate: (t: string) => void }).gate(tail)
const open = async (page: Page) => {
  await page.goto(rp('/ideas/7'))
  await expect(page.getByTestId('idea-title')).toBeVisible()
}
const openTool = async (page: Page, name: string) => { await page.getByRole('button', { name, exact: true }).click() }

test.describe('idea AI tools', () => {
  test.describe.configure({ mode: 'serial' }) // the tests merge into one shots index.json
  test.skip(({ isMobile }) => isMobile, 'it resizes to 360 px itself')

  test('R75 nothing runs on its own: opening the page and every surface calls no model, and each start shows its cost', async ({ page }) => {
    const s = await stub(page)
    await open(page)
    await openTool(page, 'Grill me')
    await expect(page.getByRole('button', { name: /Start normal grill · ~\$1\.20/ })).toBeVisible()
    await page.keyboard.press('Escape')
    await openTool(page, 'Review')
    await expect(page.getByRole('button', { name: /Run review · ~\$0\.50/ })).toBeVisible()
    await page.keyboard.press('Escape')
    await openTool(page, 'Chat')
    await expect(page.getByTestId('chat-empty')).toBeVisible()
    await expect(page.getByTestId('chat-panel')).toContainText('no spending cap')
    await page.keyboard.press('Escape')
    expect(s.calls).toEqual([])
  })

  test('R27 Grill me · picking depth: three depths with their cost', async ({ page }) => {
    await stub(page)
    await open(page)
    await openTool(page, 'Grill me')
    for (const d of ['quick', 'normal', 'deep']) await expect(page.getByTestId(`depth-${d}`)).toContainText('~$')
    await shoot(page, 'R27', 'grill-me', 'picking-depth', async () => { await expect(page.getByTestId('grill-panel')).toBeVisible(); await noHorizontalScroll(page) })
  })

  test('R28 R29 Grill me · a question, then the brief is updated', async ({ page }) => {
    const s = await stub(page)
    await open(page)
    await openTool(page, 'Grill me')
    await page.getByTestId('depth-quick').click()
    await page.getByRole('button', { name: /Start quick grill/ }).click()
    await expect(page.getByTestId('grill-question')).toContainText('Question 1 of 2')
    await shoot(page, 'R28', 'grill-me', 'a-question', async () => { await expect(page.getByTestId('grill-question')).toBeVisible(); await noHorizontalScroll(page) })
    await page.getByLabel(/Every device/).check()
    await page.getByRole('button', { name: 'Answer', exact: true }).click()
    await page.getByLabel(/The newest change/).check()
    await page.getByRole('button', { name: 'Answer', exact: true }).click()
    await expect(page.getByTestId('grill-done')).toContainText('Brief updated to v2')
    expect(s.calls).toEqual(['POST /grill/questions', 'POST /grill/finish'])
    await shoot(page, 'R29', 'grill-me', 'done-brief-updated', async () => { await expect(page.getByTestId('grill-done')).toBeVisible() })
    await page.getByRole('button', { name: 'Compare v1 → v2' }).click()
    await expect(page.getByTestId('brief-version')).toContainText('v2')
  })

  test('R30 Grill me · failed: the answers are kept and Try again finishes', async ({ page }) => {
    const s = await stub(page)
    await open(page)
    await openTool(page, 'Grill me')
    await page.getByTestId('depth-quick').click()
    await page.getByRole('button', { name: /Start quick grill/ }).click()
    await page.getByLabel(/Every device/).check()
    await page.getByRole('button', { name: 'Answer', exact: true }).click()
    s.fail.add('/7/grill/finish')
    await page.getByLabel(/The newest change/).check()
    await page.getByRole('button', { name: 'Answer', exact: true }).click()
    await expect(page.getByTestId('grill-failed')).toContainText('The grill stopped')
    await shoot(page, 'R30', 'grill-me', 'failed', async () => { await expect(page.getByTestId('grill-failed')).toBeVisible() })
    await page.getByRole('button', { name: 'Try again' }).click()
    await expect(page.getByTestId('grill-done')).toContainText('Brief updated to v2')
  })

  test('R31 Review · running', async ({ page }) => {
    const s = await stub(page)
    gate(s, '/7/review')
    await open(page)
    await openTool(page, 'Review')
    await page.getByRole('button', { name: /Run review/ }).click()
    await expect(page.getByTestId('review-running')).toContainText('Reviewing')
    await shoot(page, 'R31', 'review', 'running', async () => { await expect(page.getByTestId('review-running')).toBeVisible() })
    s.release.get('/7/review')!()
    await expect(page.getByTestId('review-findings')).toBeVisible()
  })

  test('R32 R68 Review · findings with overlaps; Link them is its own click', async ({ page }) => {
    const s = await stub(page)
    await open(page)
    await openTool(page, 'Review')
    await page.getByRole('button', { name: /Run review/ }).click()
    await expect(page.getByTestId('review-findings')).toContainText('Overlaps ticket #41')
    await expect(page.getByTestId('finding-f2')).toContainText('idea 3')
    await shoot(page, 'R32', 'review', 'findings', async () => { await expect(page.getByTestId('review-findings')).toBeVisible(); await noHorizontalScroll(page) })
    await shoot(page, 'R68', 'review', 'findings-and-overlaps', async () => { await expect(page.getByTestId('finding-f1')).toBeVisible() })
    await page.getByTestId('finding-f2').getByRole('button', { name: 'Link them' }).click()
    expect(s.calls).toContain('POST /links')
  })

  test('R33 Review · the ticked findings are applied to the brief', async ({ page }) => {
    const s = await stub(page)
    await open(page)
    await openTool(page, 'Review')
    await page.getByRole('button', { name: /Run review/ }).click()
    await expect(page.getByTestId('review-findings')).toBeVisible()
    await page.getByTestId('finding-f1').getByRole('checkbox').uncheck()
    await page.getByRole('button', { name: /Apply 3 to the brief/ }).click()
    await expect(page.getByTestId('review-applied')).toContainText('Applied to the brief: v2')
    expect(s.calls).toContain('POST /review/apply')
    await shoot(page, 'R33', 'review', 'findings-applied-to-the-brief', async () => { await expect(page.getByTestId('review-applied')).toBeVisible() })
  })

  test('R34 Review · failed, and Try again runs it once more', async ({ page }) => {
    const s = await stub(page)
    s.fail.add('/7/review')
    await open(page)
    await openTool(page, 'Review')
    await page.getByRole('button', { name: /Run review/ }).click()
    await expect(page.getByTestId('review-failed')).toContainText('could not finish')
    await shoot(page, 'R34', 'review', 'failed', async () => { await expect(page.getByTestId('review-failed')).toBeVisible() })
    await page.getByRole('button', { name: /Try again · ~\$0\.50/ }).click()
    await expect(page.getByTestId('review-findings')).toBeVisible()
  })

  test('R35 Chat · empty with example prompts', async ({ page }) => {
    const s = await stub(page)
    await open(page)
    await openTool(page, 'Chat')
    await expect(page.getByTestId('chat-empty')).toContainText('Nothing is sent until you press Send')
    await shoot(page, 'R35', 'chat', 'empty-with-example-prompts', async () => { await expect(page.getByTestId('chat-empty')).toBeVisible() })
    await page.getByRole('button', { name: 'Who would use this first?' }).click()
    await expect(page.getByLabel('Message')).toHaveValue('Who would use this first?')
    expect(s.calls).toEqual([])
  })

  test('R36 Chat · answering, then the answer with its cost', async ({ page }) => {
    const s = await stub(page)
    gate(s, '/7/chat')
    await open(page)
    await openTool(page, 'Chat')
    await page.getByLabel('Message').fill('What is the smallest version of this?')
    await page.getByRole('button', { name: /^Send/ }).click()
    await expect(page.getByTestId('chat-answering')).toBeVisible()
    await shoot(page, 'R36', 'chat', 'answering', async () => { await expect(page.getByTestId('chat-answering')).toBeVisible() })
    s.release.get('/7/chat')!()
    await expect(page.getByTestId('chat-panel')).toContainText('$0.08')
  })

  test('R37 R77 Chat · a proposed edit is only a proposal until Accept; Reject changes nothing', async ({ page }) => {
    const s = await stub(page)
    await open(page)
    await openTool(page, 'Chat')
    await page.getByLabel('Message').fill('Rewrite the problem')
    await page.getByRole('button', { name: /^Send/ }).click()
    await expect(page.getByTestId('proposal')).toContainText('+ Logged-in shoppers')
    expect(s.idea.brief).toBe(BRIEF_V1)
    expect(s.versions).toHaveLength(1)
    await shoot(page, 'R37', 'chat', 'proposed-brief-edit-to-accept-or-reject', async () => { await expect(page.getByTestId('proposal')).toBeVisible() })
    await page.getByRole('button', { name: 'Reject' }).click()
    await expect(page.getByTestId('proposal')).toContainText('Edit rejected · the brief is unchanged')
    expect(s.versions).toHaveLength(1)
    await page.getByLabel('Message').fill('Propose it again')
    await page.getByRole('button', { name: /^Send/ }).click()
    await expect(page.getByRole('button', { name: 'Accept as v2' })).toBeVisible()
    expect(s.versions).toHaveLength(1)
    await page.getByRole('button', { name: 'Accept as v2' }).click()
    await expect(page.getByText('Edit accepted · brief is now v2')).toBeVisible()
    expect(s.versions.map((v) => v.by)).toEqual(['ai', 'chat'])
  })

  test('R38 Chat · failed: the message stays and Retry sends it again', async ({ page }) => {
    const s = await stub(page)
    s.fail.add('/7/chat')
    await open(page)
    await openTool(page, 'Chat')
    await page.getByLabel('Message').fill('What could go wrong?')
    await page.getByRole('button', { name: /^Send/ }).click()
    await expect(page.getByTestId('chat-failed')).toContainText('could not finish')
    await shoot(page, 'R38', 'chat', 'failed', async () => { await expect(page.getByTestId('chat-failed')).toBeVisible() })
    await page.getByRole('button', { name: 'Retry' }).click()
    await expect(page.getByTestId('chat-panel')).toContainText('guests can come later')
  })

  test('R67 the cost of each tool and the total per idea', async ({ page }) => {
    const s = await stub(page)
    await open(page)
    await openTool(page, 'Review')
    await page.getByRole('button', { name: /Run review/ }).click()
    await expect(page.getByTestId('review-findings')).toBeVisible()
    await page.keyboard.press('Escape')
    await openTool(page, 'Chat')
    await page.getByLabel('Message').fill('What could go wrong?')
    await page.getByRole('button', { name: /^Send/ }).click()
    await expect(page.getByTestId('chat-panel')).toContainText('$0.08')
    await page.keyboard.press('Escape')
    await expect(page.getByTestId('idea-cost')).toContainText('Total cost $0.60')
    await expect(page.getByTestId('idea-cost-kinds')).toContainText('Review $0.52 · Chat $0.08')
    expect(s.idea.total_cost_usd).toBe(0.6)
    await shoot(page, 'R67', 'idea-detail', 'cost-per-tool', async () => { await page.getByTestId('idea-cost').scrollIntoViewIfNeeded(); await expect(page.getByTestId('idea-cost')).toBeVisible() })
  })

  test('R7 Ideas page · Ask answering', async ({ page }) => {
    const s = await stub(page)
    gate(s, '/ask')
    await page.goto(rp('/ideas'))
    await expect(page.getByTestId('ask-box')).toBeVisible()
    await expect(page.getByRole('button', { name: /^Ask · ~\$0\.15/ })).toBeDisabled()
    await page.getByLabel('Ask a question about your ideas').fill('Which ideas change the cart?')
    expect(s.calls).toEqual([])
    await page.getByRole('button', { name: /^Ask/ }).click()
    await expect(page.getByTestId('ask-answering')).toBeVisible()
    await shoot(page, 'R7', 'ideas-page', 'ask-answering', async () => { await expect(page.getByTestId('ask-answering')).toBeVisible(); await noHorizontalScroll(page) })
    s.release.get('/ask')!()
    await expect(page.getByTestId('ask-answer')).toBeVisible()
  })

  test('R8 Ideas page · Ask with links to the ideas, and a failure with Retry', async ({ page }) => {
    const s = await stub(page)
    s.fail.add('/ask')
    await page.goto(rp('/ideas'))
    await page.getByLabel('Ask a question about your ideas').fill('Which ideas change the cart?')
    await page.getByRole('button', { name: /^Ask/ }).click()
    await expect(page.getByTestId('ask-failed')).toContainText('could not finish')
    await page.getByRole('button', { name: 'Retry' }).click()
    await expect(page.getByTestId('ask-answer')).toContainText('Two ideas touch the cart')
    await expect(page.getByTestId('ask-answer')).toContainText('This answer cost $0.14')
    await shoot(page, 'R8', 'ideas-page', 'ask-with-links', async () => { await expect(page.getByRole('link', { name: 'One-tap reorder from the order history' }).first()).toBeVisible(); await noHorizontalScroll(page) })
    await page.getByTestId('ask-answer').getByRole('link', { name: 'One-tap reorder from the order history' }).click()
    await expect(page).toHaveURL(new RegExp(`${rp('/ideas/3')}$`))
  })
})
