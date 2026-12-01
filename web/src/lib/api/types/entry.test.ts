import { readdirSync, readFileSync } from 'node:fs'
import { dirname, join } from 'node:path'
import { fileURLToPath } from 'node:url'
import { describe, expect, it } from 'vitest'

const here = dirname(fileURLToPath(import.meta.url))
const entry = readFileSync(join(here, '..', 'types.ts'), 'utf8')
const files = readdirSync(here).filter((f) => f.endsWith('.ts') && !f.endsWith('.test.ts'))
const EXPORT_LINE = /^export (\*|type \{[^}]*\}|\{[^}]*\}) from '\.\/types\/[\w-]+'$/

describe('api types entry point', () => {
  it('types.ts holds only comments and `export … from` lines', () => {
    const bad = entry
      .split('\n')
      .map((l) => l.trim())
      .filter((l) => l && !l.startsWith('//'))
      .filter((l) => !EXPORT_LINE.test(l))
    expect(bad).toEqual([])
  })

  it('re-exports every feature file', () => {
    for (const f of files) {
      expect(entry).toContain(`from './types/${f.replace(/\.ts$/, '')}'`)
    }
  })

  it('keeps every feature file at about 400 lines or fewer', () => {
    for (const f of files) {
      const lines = readFileSync(join(here, f), 'utf8').split('\n').length
      expect({ f, ok: lines <= 400 }).toEqual({ f, ok: true })
    }
  })
})
