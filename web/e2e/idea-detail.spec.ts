// The idea detail page (#1144, design 976): header, actions, the brief with versions, files, the whiteboard sketch and
// links. The idea API answers from an in-memory stub (server side: server/tests/test_idea_detail_api.py); one test goes
// through the real API. Screenshots (360 and desktop, light and dark) go to
// $MIFAL_SPEC_SHOTS_DIR/<screen>--<state>/<viewport>-<theme>.png.
import zlib from 'node:zlib'
import { expect, test, type Page } from '@playwright/test'
import { api, noHorizontalScroll, rp } from './helpers'
import { shoot } from './spec-shots'

const API = /\/api\/repos\/alpha\/ideas\/7(\/[^?]*)?(\?.*)?$/
const MB = 1024 * 1024

interface Version { version: number; text: string; by: string; created_at: string }
interface Stub {
  idea: Record<string, unknown> & { files: { id: number; name: string; mime: string; size: number; is_image: boolean; created_at: string }[]; links: { id: number; kind: string; target: string; label: string }[] }
  versions: Version[]
  sketch: { scene: unknown[]; has_png: boolean; drawing: boolean; ops_id: number; ops: unknown[] }
  deleted: boolean
  uploads: string[]
}

const BRIEF_V1 = '## Problem\nShoppers lose their cart when they log in on another device.\n\n## Who it is for\nReturning shoppers on phone and laptop.\n\n## Shape of a solution\nStore the cart on the account and merge it at login.\n\n## Scope\nCart items and quantities only.\n\n## Open questions\nWhat happens to quantities that differ?\n\n## Risks\nA stale cart overwrites a newer one.'
const BRIEF_V2 = BRIEF_V1.replace('What happens to quantities that differ?', 'Which wins when quantities differ?\nHow long is a guest cart kept?')
const BRIEF_V3 = BRIEF_V2.replace('Cart items and quantities only.', 'Cart items and quantities only. No wishlists.')
const BRIEF_V4 = BRIEF_V3.replace('A stale cart overwrites a newer one.', 'A stale cart overwrites a newer one. Merge by timestamp.')
const ver = (version: number, text: string, by: string): Version => ({ version, text, by, created_at: `2026-12-1${version}T09:00:00Z` })

/** A PNG with a gradient, so a preview shows something. */
function makePng(w = 320, h = 200): Buffer {
  const crcTable = Array.from({ length: 256 }, (_, n) => { let c = n; for (let k = 0; k < 8; k++) c = c & 1 ? 0xedb88320 ^ (c >>> 1) : c >>> 1; return c >>> 0 })
  const crc = (b: Buffer) => { let c = 0xffffffff; for (const x of b) c = crcTable[(c ^ x) & 0xff] ^ (c >>> 8); return (c ^ 0xffffffff) >>> 0 }
  const chunk = (type: string, data: Buffer) => {
    const body = Buffer.concat([Buffer.from(type), data])
    const len = Buffer.alloc(4); len.writeUInt32BE(data.length)
    const sum = Buffer.alloc(4); sum.writeUInt32BE(crc(body))
    return Buffer.concat([len, body, sum])
  }
  const ihdr = Buffer.alloc(13); ihdr.writeUInt32BE(w, 0); ihdr.writeUInt32BE(h, 4); ihdr[8] = 8; ihdr[9] = 2
  const raw = Buffer.alloc((w * 3 + 1) * h)
  for (let y = 0; y < h; y++) for (let x = 0; x < w; x++) { const o = y * (w * 3 + 1); raw[o + 1 + x * 3] = (x * 255) / w; raw[o + 2 + x * 3] = (y * 255) / h; raw[o + 3 + x * 3] = 180 }
  return Buffer.concat([Buffer.from([0x89, 0x50, 0x4e, 0x47, 0x0d, 0x0a, 0x1a, 0x0a]), chunk('IHDR', ihdr), chunk('IDAT', zlib.deflateSync(raw)), chunk('IEND', Buffer.alloc(0))])
}
const PNG = makePng()

function baseIdea(over: Record<string, unknown> = {}): Stub['idea'] {
  return {
    id: 7, title: 'Saved carts should survive logging in on another device', maturity: 'spark', status: 'active', tags: ['feature'], source_kind: 'page', source_detail: '',
    brief: '', brief_versions: 0, notes: [{ id: 1, text: 'Saved carts should survive logging in on another device', via: 'page', created_at: '2026-12-18T09:00:00Z' }],
    ticket_number: null, closed_reason: null, ready_suggested: false, ticket_numbers: [], ticket_state: null, ticket_closed_unmerged: false, total_cost_usd: 0,
    files: [], links: [], has_sketch: false, file_count: 0, image_count: 0, tickets: [], created_at: '2026-12-18T09:00:00Z', updated_at: '2026-12-18T09:00:00Z', ...over,
  } as Stub['idea']
}

/** An in-memory idea API for idea 7 of repo `alpha`. `limit`: the size over which an upload answers 413. */
async function stub(page: Page, over: Record<string, unknown> = {}, versions: Version[] = [], opts: { limit?: number; drawing?: boolean } = {}) {
  const idea = baseIdea({ ...over, brief: versions.at(-1)?.text ?? (over.brief as string | undefined) ?? '', brief_versions: versions.length })
  const s: Stub = { idea, versions: [...versions], sketch: { scene: [], has_png: false, drawing: !!opts.drawing, ops_id: 0, ops: [] }, deleted: false, uploads: [] }
  if (opts.drawing) {
    s.sketch.ops_id = 1
    s.sketch.ops = [
      { kind: 'rect', id: 'cart', x: 0, y: 0, w: 160, h: 70, text: 'Cart' },
      { kind: 'rect', id: 'acct', x: 260, y: 0, w: 160, h: 70, text: 'Account' },
      { kind: 'arrow', from: 'cart', to: 'acct', text: 'merge at login' },
    ]
  }
  await page.route(API, async (route) => {
    const req = route.request()
    const url = new URL(req.url())
    const tail = /ideas\/7(\/[^?]*)?/.exec(url.pathname)?.[1] ?? ''
    const m = req.method()
    const json = (body: unknown, status = 200) => route.fulfill({ status, json: body })
    if (tail === '' && m === 'GET') return json(s.idea)
    if (tail === '' && m === 'PATCH') { Object.assign(s.idea, req.postDataJSON()); return json(s.idea) }
    if (tail === '' && m === 'DELETE') { s.deleted = true; return route.fulfill({ status: 204 }) }
    if (tail === '/brief/versions') return json({ versions: s.versions })
    if (tail === '/brief' && m === 'PUT') {
      const text = (req.postDataJSON() as { text: string }).text
      s.versions.push(ver(s.versions.length + 1, text, 'you'))
      Object.assign(s.idea, { brief: text, brief_versions: s.versions.length })
      return json(s.idea)
    }
    if (tail === '/close') { Object.assign(s.idea, { maturity: 'closed', closed_reason: (req.postDataJSON() as { reason: string }).reason || null }); return json(s.idea) }
    if (tail === '/reopen') { Object.assign(s.idea, { maturity: 'shaping', closed_reason: null }); return json(s.idea) }
    if (tail === '/files' && m === 'POST') {
      const name = url.searchParams.get('name') ?? 'file'
      const size = req.postDataBuffer()?.length ?? 0
      if (opts.limit && size > opts.limit) return json({ detail: `file is ${Math.round(size / MB)} MB; the limit is ${Math.round(opts.limit / MB)} MB. next: pick a smaller file or link to it instead` }, 413)
      s.uploads.push(name)
      const isImage = /\.(png|jpe?g)$/i.test(name)
      const file = { id: 100 + s.uploads.length, name, mime: isImage ? 'image/png' : 'application/pdf', size, is_image: isImage, created_at: '2026-12-19T09:00:00Z' }
      s.idea.files.push(file)
      return json(file, 201)
    }
    if (/^\/files\/\d+$/.test(tail) && m === 'GET') return route.fulfill({ status: 200, contentType: 'image/png', body: PNG })
    if (tail === '/links' && m === 'POST') {
      const body = req.postDataJSON() as { kind: string; target: string }
      s.idea.links.push({ id: s.idea.links.length + 1, kind: body.kind, target: body.target, label: '' })
      return json(s.idea, 201)
    }
    if (tail === '/sketch' && m === 'GET') return json(s.sketch)
    if (tail === '/sketch' && m === 'PUT') { const b = req.postDataJSON() as { scene: unknown[] }; s.sketch.scene = b.scene; s.idea.has_sketch = b.scene.length > 0; return json(s.sketch) }
    if (tail === '/sketch/ops') { s.sketch.drawing = false; return json(s.sketch) }
    if (tail === '/sketch.png') return route.fulfill({ status: 200, contentType: 'image/png', body: PNG })
    return json({ detail: 'not stubbed' }, 405)
  })
  return s
}

const file = (id: number, name: string, image: boolean, size = 180_000) => ({ id, name, mime: image ? 'image/png' : 'application/pdf', size, is_image: image, created_at: '2026-12-19T09:00:00Z' })
const T123 = { number: 123, title: 'Address autocomplete at checkout', state: 'open', column: 'In review', board: 'Development', step: 'pr', pr_number: 131 }
const SHAPING = { maturity: 'shaping', tags: ['feature', 'ui'], source_kind: 'telegram', source_detail: 'voice note, 18 Dec' }

const open = async (page: Page) => {
  await page.goto(rp('/ideas/7'))
  await expect(page.getByTestId('idea-title')).toBeVisible()
}
const title = (page: Page) => page.getByTestId('idea-title')

test.describe('idea detail', () => {
  test.describe.configure({ mode: 'serial' }) // the tests merge into one shots index.json
  test.skip(({ isMobile }) => isMobile, 'it resizes to 360 px itself')

  test('D13 Spark (one line): the title, chips, source and an empty brief', async ({ page }) => {
    await stub(page)
    await open(page)
    await expect(page.getByTestId('stepper-spark')).toHaveAttribute('aria-checked', 'true')
    await expect(page.getByTestId('brief-empty')).toContainText('No brief yet')
    await expect(page.getByTestId('idea-cost')).toContainText('$0.00 total')
    await expect(page.getByTestId('idea-source')).toHaveCount(0) // an idea from the page shows no source line
  })

  test('D13 D14 D16 D18 Shaping: head, two panes, paper notes, the brief, files and sketch in one card, links', async ({ page }) => {
    const s = await stub(page, { ...SHAPING, files: [file(1, 'checkout-flow.png', true), file(2, 'cart-research.pdf', false, 2.4 * MB)], has_sketch: true, total_cost_usd: 0.42, links: [{ id: 1, kind: 'url', target: 'https://example.com/cart-study', label: '' }, { id: 2, kind: 'idea', target: '3', label: '' }] },
      [ver(1, BRIEF_V1, 'ai')])
    s.idea.notes = [...(s.idea.notes as unknown[]), { id: 2, text: 'Guest carts too?', via: 'telegram', created_at: '2026-12-18T10:00:00Z' }]
    await open(page)
    for (const id of ['idea-notes', 'idea-brief', 'idea-files', 'sketch-tile', 'idea-links', 'ai-card']) await expect(page.getByTestId(id)).toBeVisible()
    await expect(page.getByTestId('idea-cost')).toContainText('$0.42 total')
    await expect(page.getByTestId('stepper-shaping')).toHaveAttribute('aria-checked', 'true')
    await expect(page.getByTestId('idea-note')).toHaveCount(2)
    await expect(page.getByRole('button', { name: 'Move to Triage' })).toBeVisible()
    for (const tab of ['grill', 'review', 'chat']) await expect(page.getByTestId(`ai-tab-${tab}`)).toBeVisible() // no window, no drawer
    await expect(page.getByRole('dialog')).toHaveCount(0)
    const shot = async () => { await expect(page.getByTestId('brief-version')).toBeVisible() }
    await shoot(page, 'D13', 'idea-detail', 'shaping', shot)
    await shoot(page, 'D14', 'idea-detail', 'shaping', shot)
    await shoot(page, 'D16', 'idea-detail', 'shaping', shot)
    await shoot(page, 'D18', 'idea-detail', 'shaping', shot)
  })

  test('D13 Ready suggested: the user confirms, nothing moves by itself', async ({ page }) => {
    const s = await stub(page, { maturity: 'shaping', ready_suggested: true, tags: ['feature'] }, [ver(1, BRIEF_V1, 'ai'), ver(2, BRIEF_V2, 'grill')])
    await open(page)
    await expect(page.getByTestId('ready-banner')).toContainText('This looks Ready')
    expect(s.idea.maturity).toBe('shaping')
    await page.getByRole('button', { name: 'Mark Ready' }).click()
    await expect(page.getByTestId('stepper-ready')).toHaveAttribute('aria-checked', 'true')
  })

  test('D19 In work → #123: board, column, PR and the steps, Open on Board', async ({ page }) => {
    await stub(page, { maturity: 'in_work', ticket_number: 123, ticket_numbers: [123], ticket_state: 'open', tickets: [T123], tags: ['feature'] }, [ver(1, BRIEF_V1, 'ai'), ver(2, BRIEF_V2, 'grill')])
    await open(page)
    const banner = page.getByTestId('ticket-banner')
    await expect(banner).toContainText('In work → #123')
    await expect(banner).toContainText('on Development · In review · PR #131')
    await expect(banner.getByTestId('ticket-steps').locator('[aria-current="step"]')).toHaveText('PR')
    await expect(banner.getByRole('link', { name: 'Open on Board' })).toBeVisible()
    await shoot(page, 'D19', 'idea-detail', 'in-work-123', async () => { await expect(page.getByTestId('ticket-banner')).toBeVisible() })
  })

  test('D19 split into several tickets: one line per ticket with title and column', async ({ page }) => {
    await stub(page, { maturity: 'in_work', ticket_number: 123, ticket_numbers: [123, 124, 125], ticket_state: 'open', tickets: [T123, { ...T123, number: 124, title: 'Address book sync', column: 'Running' }, { ...T123, number: 125, title: 'Autocomplete tests', column: 'Queued' }] }, [ver(1, BRIEF_V1, 'ai'), ver(2, BRIEF_V2, 'grill')])
    await open(page)
    await expect(page.getByTestId('ticket-banner')).toContainText('split into 3 tickets')
    await expect(page.getByTestId('ticket-line')).toHaveCount(3)
    await expect(page.getByTestId('ticket-line').nth(1)).toContainText('Address book sync')
    await shoot(page, 'D19', 'idea-detail', 'split', async () => { await expect(page.getByTestId('ticket-banner')).toBeVisible() })
  })

  test('D19 Closed: its date and reason, Reopen', async ({ page }) => {
    await stub(page, { maturity: 'closed', closed_reason: 'Not now: the loyalty work comes first' }, [ver(1, BRIEF_V1, 'ai')])
    await open(page)
    await expect(page.getByTestId('closed-banner')).toContainText('Not now')
    await shoot(page, 'D19', 'idea-detail', 'closed', async () => { await expect(page.getByTestId('closed-banner')).toBeVisible() })
    await page.getByTestId('closed-banner').getByRole('button', { name: 'Reopen' }).click()
    await expect(page.getByTestId('stepper-shaping')).toHaveAttribute('aria-checked', 'true')
  })

  test('delete shows a short undo; Undo keeps the idea, nothing was sent', async ({ page }) => {
    const s = await stub(page, SHAPING, [ver(1, BRIEF_V1, 'ai')])
    await open(page)
    await page.getByRole('button', { name: 'Delete', exact: true }).click()
    await expect(page.getByTestId('deleted-bar')).toContainText('Deleted “Saved carts')
    expect(s.deleted).toBe(false)
    await page.getByRole('button', { name: 'Undo' }).click()
    await expect(title(page)).toBeVisible()
    expect(s.deleted).toBe(false)
  })

  test('the delete is sent when the undo window ends and the page returns to the list', async ({ page }) => {
    const s = await stub(page, SHAPING)
    await page.route(/\/api\/repos\/alpha\/ideas(\?.*)?$/, (route) => route.fulfill({ json: { ideas: [], starter_tags: [] } }))
    await open(page)
    await page.getByRole('button', { name: 'Delete', exact: true }).click()
    await expect(page.getByTestId('deleted-bar')).toBeVisible()
    await expect(page).toHaveURL(new RegExp(`${rp('/ideas')}$`), { timeout: 15_000 })
    expect(s.deleted).toBe(true)
  })

  test('D13 captured elsewhere: the source of a Telegram, run, Claude or Surprise me idea', async ({ page }) => {
    await stub(page, { ...SHAPING, source_kind: 'telegram' }, [ver(1, BRIEF_V1, 'ai')])
    await open(page)
    await expect(page.getByTestId('idea-source')).toContainText('Captured from Telegram · voice note, 18 Dec')
    const cases = [['run', 'run #121 · reviewer note', 'A run'], ['claude', 'from a chat on the phone', 'Claude'], ['surprise', 'Surprise me · what if carts synced', 'Surprise me']]
    for (const [kind, detail, label] of cases) {
      await page.unroute(API)
      await stub(page, { ...SHAPING, source_kind: kind, source_detail: detail }, [ver(1, BRIEF_V1, 'ai')])
      await page.reload()
      await expect(page.getByTestId('idea-source')).toContainText(`Captured from ${label} · ${detail}`)
    }
  })

  test('D14 360: one column, the AI card last, a bar under the actions that scrolls to it, buttons 44 px', async ({ page }) => {
    await stub(page, { maturity: 'in_work', ticket_number: 123, ticket_numbers: [123], ticket_state: 'open', tickets: [T123], tags: ['feature', 'ui'] }, [ver(1, BRIEF_V1, 'ai'), ver(2, BRIEF_V2, 'grill')])
    await page.setViewportSize({ width: 360, height: 780 })
    await open(page)
    const row = page.getByTestId('idea-action-row').getByRole('button')
    await expect.poll(async () => (await row.all()).length).toBe(2) // Close, Delete: icons with names
    const boxes = await Promise.all([...(await row.all()), ...(await page.getByTestId('idea-jump-bar').getByRole('button').all())].map((b) => b.boundingBox()))
    for (const b of boxes) expect(b!.height).toBeGreaterThanOrEqual(44)
    // single column, in order: actions, bar, banner, notes, brief, files, links, the AI card
    const order = await Promise.all(['idea-action-row', 'idea-jump-bar', 'ticket-banner', 'idea-notes', 'idea-brief', 'idea-files', 'idea-links', 'ai-card'].map(async (t) => (await page.getByTestId(t).boundingBox())!.y))
    expect(order).toEqual([...order].sort((a, b) => a - b))
    expect(await noHorizontalScroll(page)).toBe(true)
    await page.getByTestId('idea-jump-bar').getByRole('button', { name: 'Review' }).click()
    await expect(page.getByTestId('ai-tab-review')).toHaveAttribute('aria-selected', 'true')
    await expect.poll(async () => (await page.getByTestId('ai-card').boundingBox())!.y).toBeLessThan(400) // in view (the page ends there, so it cannot reach the very top)
  })

  test('the brief, first version', async ({ page }) => {
    await stub(page, SHAPING, [ver(1, BRIEF_V1, 'ai')])
    await open(page)
    await expect(page.getByTestId('brief-version')).toContainText(/v1 · .* · first version/)
    for (const h of ['Problem', 'Who it is for', 'Shape of a solution', 'Scope', 'Open questions', 'Risks']) await expect(page.getByTestId('idea-brief').getByRole('heading', { name: h })).toBeVisible()
  })

  test('D17 the brief, updated after a grill: bar per part, updated marks, Compare with v1', async ({ page }) => {
    await stub(page, SHAPING, [ver(1, BRIEF_V1, 'ai'), ver(2, BRIEF_V2, 'grill')])
    await open(page)
    await expect(page.getByTestId('brief-version')).toContainText(/v2 · .* · updated after a grill/)
    await expect(page.getByTestId('idea-brief')).toContainText('Which wins when quantities differ?')
    await expect(page.getByTestId('brief-part').filter({ hasText: 'updated' })).toHaveCount(1)
    await expect(page.getByRole('button', { name: 'Compare with v1' })).toBeVisible()
    await shoot(page, 'D17', 'the-brief', 'updated-after-a-grill', async () => { await expect(page.getByTestId('brief-version')).toBeVisible() })
  })

  test('D17 version history opens inside the card: versions left, comparison right, Restore and Done', async ({ page }) => {
    await stub(page, SHAPING, [ver(1, BRIEF_V1, 'ai'), ver(2, BRIEF_V2, 'grill'), ver(3, BRIEF_V3, 'review')])
    await open(page)
    await page.getByRole('button', { name: 'History' }).click()
    const history = page.getByTestId('brief-history')
    await expect(history).toBeVisible()
    await expect(history.locator('[data-diff="add"]').first()).toContainText('No wishlists')
    await expect(history.locator('[data-diff="del"]').first()).toBeVisible()
    await expect(page.getByRole('dialog')).toHaveCount(0)
    await expect(history.getByRole('button', { name: /Restore/ }).first()).toBeVisible()
    await expect(history.getByRole('button', { name: 'Done' })).toBeVisible()
    await shoot(page, 'D17', 'the-brief', 'version-history-and-compare', async () => { await expect(history).toBeVisible() })
  })

  test('the brief, edited by you: a save makes a new version by you', async ({ page }) => {
    const s = await stub(page, SHAPING, [ver(1, BRIEF_V1, 'ai'), ver(2, BRIEF_V2, 'grill'), ver(3, BRIEF_V3, 'review')])
    await open(page)
    await page.getByRole('button', { name: 'Edit' }).click()
    const risks = page.getByLabel('Risks')
    await risks.fill('A stale cart overwrites a newer one. Merge by timestamp.')
    await page.getByRole('button', { name: 'Save as v4' }).click()
    await expect(page.getByTestId('brief-version')).toContainText(/v4 · .* · edited by you/)
    expect(s.versions.at(-1)?.text).toBe(BRIEF_V4)
  })

  test('D18 upload: one drop zone, the file lands as a line; a picture as a tile', async ({ page }) => {
    const s = await stub(page, SHAPING, [ver(1, BRIEF_V1, 'ai')])
    await open(page)
    await expect(page.getByTestId('drop-zone')).toContainText('Drop images or files')
    await page.getByTestId('file-input').setInputFiles({ name: 'cart-research.pdf', mimeType: 'application/pdf', buffer: Buffer.alloc(2 * MB, 1) })
    await expect(page.getByTestId('idea-files')).toContainText('cart-research.pdf')
    expect(s.uploads).toEqual(['cart-research.pdf'])
  })

  test('image preview: a thumbnail opens the image large (full screen on a phone)', async ({ page }) => {
    await stub(page, { ...SHAPING, files: [file(1, 'checkout-flow.png', true)] }, [ver(1, BRIEF_V1, 'ai')])
    await open(page)
    await page.getByRole('button', { name: 'Preview checkout-flow.png' }).click()
    const box = page.getByTestId('image-lightbox')
    await expect(box).toBeVisible()
    await expect(box.locator('img')).toBeVisible()
  })

  test('whiteboard open: the Excalidraw canvas in a large modal', async ({ page }) => {
    await stub(page, SHAPING, [ver(1, BRIEF_V1, 'ai')])
    await open(page)
    await page.getByRole('button', { name: 'Open whiteboard' }).click()
    const dialog = page.getByTestId('sketch-dialog')
    await expect(dialog.getByTestId('whiteboard')).toBeVisible({ timeout: 20_000 })
  })

  test('AI drawing on the whiteboard: "Claude is drawing", the shapes appear, Stop ends it', async ({ page }) => {
    const s = await stub(page, SHAPING, [ver(1, BRIEF_V1, 'ai')], { drawing: true })
    await open(page)
    await page.getByRole('button', { name: 'Open whiteboard' }).click()
    const dialog = page.getByTestId('sketch-dialog')
    await expect(dialog.getByTestId('ai-drawing')).toContainText('Claude is drawing')
    await expect(dialog.getByTestId('whiteboard')).toHaveAttribute('data-count', /^[3-9]/, { timeout: 20_000 })
    await dialog.getByRole('button', { name: 'Stop' }).click()
    await expect(dialog.getByTestId('ai-drawing')).toHaveCount(0)
    expect(s.sketch.drawing).toBe(false)
  })

  test('upload too large: refused in the page with the reason, nothing is sent', async ({ page }) => {
    const s = await stub(page, SHAPING, [ver(1, BRIEF_V1, 'ai')], { limit: 10 * MB })
    await open(page)
    await page.getByTestId('file-input').setInputFiles({ name: 'walkthrough.mov', mimeType: 'video/quicktime', buffer: Buffer.alloc(12 * MB, 1) })
    await expect(page.getByTestId('upload-error')).toContainText('walkthrough.mov: file is 12 MB; the limit is 10 MB')
    expect(s.uploads).toEqual([])
  })

  test('links to a URL, a ticket, a brain note and another idea', async ({ page }) => {
    const s = await stub(page, { ...SHAPING, files: [file(1, 'checkout-flow.png', true), file(2, 'cart-research.pdf', false)] }, [ver(1, BRIEF_V1, 'ai')])
    await open(page)
    const links = page.getByTestId('idea-links')
    for (const [kind, target] of [['URL', 'https://example.com/cart-study'], ['Ticket', '123'], ['Brain note', 'repos/o/r/gotchas/carts'], ['Idea', '3']]) {
      await links.getByRole('button', { name: 'Link', exact: true }).click()
      await links.getByLabel('Kind of link').selectOption({ label: kind })
      await links.getByLabel('Link target').fill(target)
      await links.getByRole('button', { name: 'Add link' }).click()
      await expect(links.getByRole('list')).toContainText(kind === 'Ticket' ? 'Ticket #123' : kind === 'Idea' ? 'Idea #3' : target)
    }
    expect(s.idea.links.map((l) => l.kind)).toEqual(['url', 'ticket', 'brain', 'idea'])
  })

  test('through the real API: create, brief versions, upload and the page', async ({ page, request }) => {
    const created = await request.post(`${api()}/ideas`, { data: { text: `Real detail idea ${Date.now().toString(36)}`, source_kind: 'cli' } })
    expect(created.status(), await created.text()).toBe(201)
    const id = (await created.json()).idea.id as number
    expect((await request.put(`${api()}/ideas/${id}/brief`, { data: { text: BRIEF_V1, by: 'grill' } })).status()).toBe(200)
    const up = await request.post(`${api()}/ideas/${id}/files?name=flow.png`, { data: PNG, headers: { 'content-type': 'image/png' } })
    expect(up.status(), await up.text()).toBe(201)
    await page.goto(rp(`/ideas/${id}`))
    await expect(page.getByTestId('brief-version')).toContainText(/v1 · .* · updated after a grill/)
    await expect(page.getByTestId('idea-files')).toContainText('flow.png')
    await page.getByRole('button', { name: 'Edit' }).click()
    await page.getByLabel('Scope').fill('Cart items only')
    await page.getByRole('button', { name: 'Save as v2' }).click()
    await expect(page.getByTestId('brief-version')).toContainText(/v2 · .* · edited by you/)
    const versions = await (await request.get(`${api()}/ideas/${id}/brief/versions`)).json()
    expect(versions.versions.map((v: Version) => [v.version, v.by])).toEqual([[1, 'grill'], [2, 'you']])
    await request.delete(`${api()}/ideas/${id}`)
  })
})
