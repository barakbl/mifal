/// <reference types="node" />
import { readFileSync } from 'node:fs'
import { resolve } from 'node:path'
import { describe, expect, it } from 'vitest'

// vitest runs from web/; the CSS is read as plain text (the Tailwind plugin would rewrite an ?raw import)
const read = (f: string) => readFileSync(resolve(process.cwd(), 'src', f), 'utf8')
const css = read('index.css')

type RGB = [number, number, number]

function block(selector: string): string {
  const start = css.indexOf(`\n${selector} {`)
  expect(start).toBeGreaterThan(-1)
  const end = css.indexOf('\n}', start)
  return css.slice(start, end)
}

function oklchToRgb(l: number, c: number, hDeg: number): RGB {
  const h = (hDeg * Math.PI) / 180
  const a = c * Math.cos(h)
  const b = c * Math.sin(h)
  const l_ = (l + 0.3963377774 * a + 0.2158037573 * b) ** 3
  const m_ = (l - 0.1055613458 * a - 0.0638541728 * b) ** 3
  const s_ = (l - 0.0894841775 * a - 1.291485548 * b) ** 3
  return [
    4.0767416621 * l_ - 3.3077115913 * m_ + 0.2309699292 * s_,
    -1.2684380046 * l_ + 2.6097574011 * m_ - 0.3413193965 * s_,
    -0.0041960863 * l_ - 0.7034186147 * m_ + 1.707614701 * s_,
  ].map((v) => Math.min(1, Math.max(0, v))) as RGB // linear sRGB
}

function token(scope: string, name: string): RGB {
  const m = new RegExp(`--${name}:\\s*oklch\\(([\\d.]+)\\s+([\\d.]+)\\s+([\\d.]+)\\)`).exec(scope)
  if (!m) throw new Error(`token --${name} not found`)
  return oklchToRgb(Number(m[1]), Number(m[2]), Number(m[3]))
}

const lum = ([r, g, b]: RGB) => 0.2126 * r + 0.7152 * g + 0.0722 * b
const ratio = (a: RGB, b: RGB) => {
  const [hi, lo] = [lum(a), lum(b)].sort((x, y) => y - x)
  return (hi + 0.05) / (lo + 0.05)
}
const enc = (v: number) => (v <= 0.0031308 ? 12.92 * v : 1.055 * v ** (1 / 2.4) - 0.055)
const dec = (v: number) => (v <= 0.04045 ? v / 12.92 : ((v + 0.055) / 1.055) ** 2.4)
// alpha-composite on gamma-encoded sRGB values, as a browser does
const over = (fg: RGB, bg: RGB, alpha: number): RGB =>
  fg.map((v, i) => dec(enc(v) * alpha + enc(bg[i]) * (1 - alpha))) as RGB

const TONES = ['ok', 'warn', 'fail', 'active'] as const
const TINTS = [0, 0.05, 0.08, 0.1, 0.12, 0.15]

describe.each([['light', ':root'], ['dark', '.dark']])('status text contrast, %s theme', (_name, selector) => {
  const scope = block(selector)
  for (const tone of TONES) {
    for (const surface of ['background', 'card']) {
      for (const tint of TINTS) {
        it(`${tone} text on ${surface} + ${tint * 100}% tint is at least 4.5:1`, () => {
          const bg = over(token(scope, `status-${tone}`), token(scope, surface), tint)
          expect(ratio(token(scope, `status-${tone}-text`), bg)).toBeGreaterThanOrEqual(4.5)
        })
      }
    }
  }
})

it('the dark theme text tokens equal the base status tokens', () => {
  const dark = block('.dark')
  for (const tone of TONES) expect(token(dark, `status-${tone}-text`)).toEqual(token(dark, `status-${tone}`))
})

it('status text classes use the text tokens, not the bare status colours', () => {
  const sources = Object.fromEntries(['features/review/lib.ts', 'features/runs/Timeline.tsx', 'components/runtime-pill.tsx', 'features/board/merge.ts'].map((f) => [f, read(f)]))
  for (const [name, src] of Object.entries(sources)) expect(src, name).not.toMatch(/\btext-status-(ok|warn|fail|active)(?![\w-])/)
})
