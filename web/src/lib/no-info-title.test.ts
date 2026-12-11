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
 * Elements that keep a `title` on purpose, per file. Each is an action whose label is visible and whose `title`
 * only names it again on hover (an icon button's name is also its aria-label), or sits on an element that cannot
 * be wrapped. Do not add informational text here: wrap it in <Hint>.
 */
const ALLOWED: Record<string, number> = {
  // links and buttons whose visible label already names the action; the title only repeats or extends it on hover
  'features/board/IssueCard.tsx': 1, // blocker link: the label is repo#number
  'features/board/IssuePreviewSheet.tsx': 1, // blocker link
  'features/board/ManagerControl.tsx': 1, // repeats the visible (truncated) status
  'features/board/ManagerNote.tsx': 1,
  'features/board/NewTicketDialog.tsx': 6, // 3 × shortcut hint (no meaning on a phone), 3 action descriptions
  'features/board/stack.tsx': 1, // the badge link: "on #5" / "umbrella #5" is visible
  'features/editor/inspector/Inspector.tsx': 2, // false positives: <Header title=…> is a component prop
  'features/editor/panels/TopBar.tsx': 1,
  'features/followups/FollowUpCard.tsx': 1,
  'features/followups/LegacyFollowUps.tsx': 1,
  'features/knowledge/BrainReview.tsx': 1,
  'features/logs/LogsPage.tsx': 2,
  'features/logs/RefLink.tsx': 1,
  'features/runs/TraceView.tsx': 1,
  'features/runs/WhereToLook.tsx': 1,
  'features/runs/common.tsx': 1,
  'features/skills/SkillBar.tsx': 3,
  'features/toggles/TogglesPage.tsx': 4,
  'features/triage/Stepper.tsx': 1,
  'features/triage/TriagePage.tsx': 1,
  'features/triage/TriageRow.tsx': 1,
  'features/workflows/TypePicker.tsx': 2,
  'features/workflows/WorkflowCard.tsx': 1,
  'features/workflows/WorkflowCountChips.tsx': 1,
}

function walk(dir: string, out: string[] = []): string[] {
  for (const name of readdirSync(dir)) {
    const p = join(dir, name)
    if (statSync(p).isDirectory()) walk(p, out)
    else if (p.endsWith('.tsx') && !p.includes('.test.')) out.push(p)
  }
  return out
}

function domTitles(file: string): number {
  const lines = readFileSync(file, 'utf8').split('\n')
  let n = 0
  lines.forEach((line, i) => {
    for (const m of line.matchAll(/\btitle=(\{[^}]*\}|"[^"]*")/g)) {
      let tag: string | undefined
      for (let j = i; j >= Math.max(0, i - 8) && !tag; j--) {
        const seg = j === i ? line.slice(0, m.index) : lines[j]
        const t = [...seg.matchAll(/<([A-Za-z][\w.]*)/g)]
        if (t.length) tag = t[t.length - 1][1]
      }
      if (tag && !NOT_DOM.has(tag) && (/^[a-z]/.test(tag) || DOM_LIKE.has(tag))) n++
    }
  })
  return n
}

describe('no informational title=', () => {
  it('only the listed elements keep a native title', () => {
    const found: Record<string, number> = {}
    for (const f of walk(SRC)) {
      const n = domTitles(f)
      if (n) found[relative(SRC, f)] = n
    }
    expect(found).toEqual(ALLOWED)
  })
})
