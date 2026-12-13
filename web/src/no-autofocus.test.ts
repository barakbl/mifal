import fs from 'node:fs'
import path from 'node:path'
import { describe, expect, it } from 'vitest'

// #730: a field that takes focus when it renders opens the keyboard on a phone (page load, list rows). These components
// gate it with `useAutoFocus()` (desktop only); the typed-yes confirm moves focus itself, through `initialFocus`.
// Files allowed to pass a bare `autoFocus`: BrainReview (the Cancel button of a discard confirm the person just tapped) and
// the call sites that hand it to PathField / TypeFields, which gate it.
const ALLOWED_BARE = new Set([
  'features/knowledge/BrainReview.tsx', 'features/repos/RelocateRepoDialog.tsx', 'features/settings/WorkflowTypesSection.tsx',
])
const src = (f: string) => fs.readFileSync(path.join(__dirname, f), 'utf8')

function tsxFiles(dir: string): string[] {
  return fs.readdirSync(path.join(__dirname, dir), { withFileTypes: true }).flatMap((e) => {
    const rel = dir ? `${dir}/${e.name}` : e.name
    if (e.isDirectory()) return tsxFiles(rel)
    return e.name.endsWith('.tsx') && !/\.test\.tsx$/.test(e.name) ? [rel] : []
  })
}

const bareLines = (text: string) => text.split('\n')
  .filter((l) => !/autoFocus\?: boolean/.test(l) && !/\bautoFocus,|\bautoFocus \}/.test(l)) // a prop declaration or destructuring
  .filter((l) => /\bautoFocus\b/.test(l.replace(/autoFocus=\{(autoFocusOk( && [^}]+)?|false)\}?/g, '')))

describe('no autoFocus on a phone', () => {
  const files = tsxFiles('')
  it('finds the components', () => { expect(files.length).toBeGreaterThan(100) })

  it.each(files)('%s only uses autoFocus through useAutoFocus()', (f) => {
    const text = src(f)
    if (!/\bautoFocus\b/.test(text) || ALLOWED_BARE.has(f)) return
    expect(bareLines(text)).toEqual([])
    if (/autoFocus=\{autoFocusOk/.test(text)) expect(text).toContain('useAutoFocus')
  })

  it('the skill notes form focuses on open (a tap), not through autoFocus', () => {
    expect(src('features/skills/SkillBar.tsx')).not.toMatch(/\bautoFocus\b/)
  })

  it('the typed-yes input is focused through initialFocus', () => {
    expect(src('components/confirm-sheet.tsx')).toMatch(/initialFocus=\{inputRef\}/)
  })
})
