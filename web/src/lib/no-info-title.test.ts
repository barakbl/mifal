// A native `title` is hover-only: a phone never shows it. Information goes through <Hint> / <DisabledReason>
// (components/hint.tsx), which opens on tap. This scan fails on a new `title=` on a DOM element or a
// Button/Badge/Link-like component. Component props (`<ResponsiveModal title=…>`, `<PageHeader title=…>`) are not DOM titles.
import { readdirSync, readFileSync, statSync } from 'node:fs'
import { join, relative } from 'node:path'
import { describe, expect, it } from 'vitest'

const SRC = join(__dirname, '..')
const NOT_DOM = new Set(['iframe']) // an iframe title names the frame for assistive technology; it is not hover text
const DOM_LIKE = new Set(['Button', 'Badge', 'Pill', 'Link', 'NavLink', 'Toggle', 'Input', 'Textarea', 'DropdownMenuItem', 'TabsTrigger'])

/**
 * A `title` may stay only when it repeats text the user already has: the element's `aria-label`, or visible text on
 * the element. Anything else is information a phone cannot reach: wrap it in <Hint> (long-press / tap) or show it.
 * `KEEP` lists the rest by file and exact title source, so a swapped title fails. Keep it empty if you can.
 */
const KEEP: Record<string, string[]> = {}

function walk(dir: string, out: string[] = []): string[] {
  for (const name of readdirSync(dir)) {
    const p = join(dir, name)
    if (statSync(p).isDirectory()) walk(p, out)
    else if (p.endsWith('.tsx') && !p.includes('.test.')) out.push(p)
  }
  return out
}

type Found = { file: string; src: string; tag: string; element: string }

/** The JSX tag a prop at `at` belongs to: scan back to the nearest `<Tag` that is not inside a `{…}` group. */
function enclosingTag(text: string, at: number): { tag: string; start: number } | null {
  let depth = 0
  for (let i = at - 1; i >= 0; i--) {
    const c = text[i]
    if (c === '}') depth++
    else if (c === '{') depth--
    else if (c === '<' && depth <= 0 && /[A-Za-z]/.test(text[i + 1] ?? '')) {
      return { tag: /^[\w.]+/.exec(text.slice(i + 1))![0], start: i }
    }
  }
  return null
}

/** The opening tag text from `start` to its closing `>` (tracks `{}` so `=>` and JSX in props do not end it). */
function elementFrom(text: string, start: number): string {
  let depth = 0
  let end = start
  for (; end < text.length; end++) {
    const c = text[end]
    if (c === '{') depth++
    else if (c === '}') depth--
    else if (c === '>' && depth === 0 && text[end - 1] !== '=') break
  }
  return text.slice(start, end + 1)
}

/** Text between the end of the opening tag and the next `</` (a rough "visible text" of the element). */
function visibleAfter(text: string, from: number): string {
  const close = text.indexOf('</', from)
  return text.slice(from, close < 0 ? from : close)
}

/** The title is the same expression as the element's aria-label, or a literal the label literal contains. */
function repeatsLabel(element: string, src: string): boolean {
  const m = element.match(/\baria-label=("[^"]*"|\{(?:[^{}]|\{[^{}]*\})*\})/)
  if (!m) return false
  const strip = (x: string) => x.slice(1, -1).trim()
  const label = strip(m[1])
  const title = strip(src)
  return label === title || (src.startsWith('"') && m[1].startsWith('"') && label.toLowerCase().includes(title.toLowerCase()))
}

function domTitles(file: string, text = readFileSync(file, 'utf8')): (Found & { ok: boolean })[] {
  const out: (Found & { ok: boolean })[] = []
  for (const m of text.matchAll(/\btitle=(\{(?:[^{}]|\{[^{}]*\})*\}|"[^"]*")/g)) {
    const at = m.index ?? 0
    const enc = enclosingTag(text, at)
    if (!enc) continue
    const { tag, start } = enc
    if (NOT_DOM.has(tag) || !(/^[a-z]/.test(tag) || DOM_LIKE.has(tag))) continue
    const element = elementFrom(text, start)
    const src = m[1]
    const value = src.slice(1, -1).trim()
    const literal = src.startsWith('"') ? value : null
    const visible = visibleAfter(text, start + element.length)
    const ok =
      repeatsLabel(element, src) ||
      (literal != null && literal.length > 0 && visible.includes(literal)) ||
      (literal == null && visible.includes(src)) ||
      (KEEP[relative(SRC, file)] ?? []).includes(src)
    out.push({ file: relative(SRC, file), src, tag, element, ok })
  }
  return out
}

describe('no informational title=', () => {
  it('every native title repeats an aria-label or visible text', () => {
    const bad = walk(SRC).flatMap((f) => domTitles(f)).filter((t) => !t.ok).map((t) => `${t.file}: title=${t.src}`)
    expect(bad).toEqual([])
  })

  it('fails a title that matches neither', () => {
    const t = domTitles('x.tsx', '<button onClick={go}\n  title="Explains something">Go</button>')
    expect(t).toHaveLength(1)
    expect(t[0].ok).toBe(false)
  })

  it('accepts a title that repeats visible text or an aria-label', () => {
    expect(domTitles('x.tsx', '<a href="/" title="Open">Open</a>')[0].ok).toBe(true)
    expect(domTitles('x.tsx', '<button aria-label="Close" title="Close">x</button>')[0].ok).toBe(true)
  })
})
