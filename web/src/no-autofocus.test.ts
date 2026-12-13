import fs from 'node:fs'
import path from 'node:path'
import { describe, expect, it } from 'vitest'

// #730: a field that takes focus when it renders opens the keyboard on a phone (page load, list rows). These components
// gate it with `useAutoFocus()` (desktop only); the typed-yes confirm moves focus itself, through `initialFocus`.
const GATED = [
  'features/design/ApproveDialog.tsx', 'features/design/ReviewStatus.tsx', 'features/design/InspectorBox.tsx', 'features/design/ChangesPanel.tsx',
  'features/design/UnreachedBox.tsx', 'features/repos/AddRepoDialog.tsx', 'features/repos/RenameRepoDialog.tsx', 'features/repos/PathField.tsx',
  'features/board/NewTicketDialog.tsx', 'features/board/BoardColumn.tsx', 'features/workflows/NewWorkflowDialog.tsx', 'features/workflows/TypePicker.tsx',
  'features/review/ReviewForm.tsx', 'features/review/QuestionOptions.tsx', 'features/runs/DecisionsHold.tsx', 'features/editor/panels/PublishDialog.tsx',
  'features/knowledge/ReasonPicker.tsx', 'features/skills/ImportDialog.tsx', 'components/repo-switcher.tsx',
]
const src = (f: string) => fs.readFileSync(path.join(__dirname, f), 'utf8')

describe('no autoFocus on a phone', () => {
  it.each(GATED)('%s only uses autoFocus through useAutoFocus()', (f) => {
    const text = src(f)
    const bare = text.split('\n')
      .filter((l) => !/autoFocus\?: boolean/.test(l) && !/\bautoFocus,|\bautoFocus \}/.test(l)) // a prop declaration or destructuring
      .filter((l) => /\bautoFocus\b/.test(l.replace(/autoFocus=\{autoFocusOk( && autoFocus)?/g, '')))
    expect(bare).toEqual([])
    expect(text).toContain('useAutoFocus')
  })

  it('the skill notes form focuses on open (a tap), not through autoFocus', () => {
    expect(src('features/skills/SkillBar.tsx')).not.toMatch(/\bautoFocus\b/)
  })

  it('the typed-yes input is focused through initialFocus', () => {
    expect(src('components/confirm-sheet.tsx')).toMatch(/initialFocus=\{inputRef\}/)
  })
})
