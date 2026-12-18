import type { DraftProposal, PremortemRisk, PremortemSave, SplitTask } from '@/lib/api/types'

/** The form behind the "New ticket" dialog. */
export interface TicketDraft {
  title: string
  summary: string
  acceptance: string[]
  context: string
}

export const EMPTY_DRAFT: TicketDraft = { title: '', summary: '', acceptance: [''], context: '' }

/** The issue body (markdown) the form produces; empty sections are left out. */
export function buildBody(d: TicketDraft): string {
  const parts: string[] = []
  if (d.summary.trim()) parts.push(`## Summary\n\n${d.summary.trim()}`)
  const items = d.acceptance.map((a) => a.trim()).filter(Boolean)
  if (items.length) parts.push(`## Acceptance criteria\n\n${items.map((a) => `- [ ] ${a}`).join('\n')}`)
  if (d.context.trim()) parts.push(`## Context\n\n${d.context.trim()}`)
  return parts.join('\n\n')
}

/**
 * An existing issue as form values: the inverse of `buildBody`. A body without any of the template's headings
 * (older or hand-written issues) goes whole into the summary so no text is lost.
 */
export function draftFromIssue(title: string, body: string): TicketDraft {
  const sections: Record<'summary' | 'acceptance' | 'context', string[]> = { summary: [], acceptance: [], context: [] }
  const preamble: string[] = []
  let current: keyof typeof sections | null = null
  let found = false
  for (const line of body.replace(/\r\n/g, '\n').split('\n')) {
    const m = /^##\s+(summary|acceptance criteria|context)\s*$/i.exec(line)
    if (m) {
      const name = m[1].toLowerCase()
      current = name === 'summary' ? 'summary' : name === 'context' ? 'context' : 'acceptance'
      found = true
    } else if (current) sections[current].push(line)
    else preamble.push(line)
  }
  if (!found) return { title, summary: body.trim(), acceptance: [''], context: '' }
  const items = sections.acceptance
    .map((l) => /^\s*[-*]\s+(?:\[[ xX]\]\s*)?(.*\S)\s*$/.exec(l)?.[1] ?? l.trim())
    .filter(Boolean)
  const summary = [preamble.join('\n').trim(), sections.summary.join('\n').trim()].filter(Boolean).join('\n\n')
  return { title, summary, acceptance: items.length ? items : [''], context: sections.context.join('\n').trim() }
}

/** True when two drafts hold the same text (ignoring blank checklist rows and surrounding whitespace). */
export function sameDraft(a: TicketDraft, b: TicketDraft): boolean {
  return a.title.trim() === b.title.trim() && buildBody(a) === buildBody(b)
}

/** A planner proposal as form values (always keeps one empty checklist row to type into). */
export function draftFromProposal(p: DraftProposal): TicketDraft {
  return { title: p.title, summary: p.summary, acceptance: p.acceptance.length ? p.acceptance : [''], context: p.context }
}

export const RISKS_HEADING = 'Risks (premortem)'

/**
 * The context with a "Risks (premortem)" section at its end: one line per risk, with its likelihood and prevention.
 * An earlier section of the same name is replaced (so applying twice does not stack). Never touches the acceptance criteria.
 */
export function applyRisks(context: string, risks: PremortemRisk[]): string {
  const heading = `## ${RISKS_HEADING}`
  const lines = context.replace(/\r\n/g, '\n').split('\n')
  const at = lines.findIndex((l) => l.trim().toLowerCase() === heading.toLowerCase())
  let rest = lines
  if (at >= 0) {
    let end = lines.findIndex((l, i) => i > at && /^##\s/.test(l))
    if (end < 0) end = lines.length
    rest = [...lines.slice(0, at), ...lines.slice(end)]
  }
  const before = rest.join('\n').trim()
  const section = [heading, '', ...risks.map((r) => `- [${r.likelihood}] ${r.risk} Prevention: ${r.prevention}`)].join('\n')
  return before ? `${before}\n\n${section}` : section
}

/** True when the form holds anything worth a "discard changes?" question. */
export function isDirty(d: TicketDraft): boolean {
  return Boolean(d.title.trim() || d.summary.trim() || d.context.trim() || d.acceptance.some((a) => a.trim()))
}

/** The most tasks one "Create task" can hold (the server's batch limit). */
export const MAX_TASKS = 8

/** One tab of the "Create task" dialog: its form, and the ids of the tabs that must finish before it. */
export interface TicketTask {
  id: string
  draft: TicketDraft
  blockedBy: string[]
  /** the Premortem risks added to this draft: stored with the issue when it is created or updated */
  premortem?: PremortemSave
}

let taskSeq = 0
export function newTask(draft: TicketDraft = EMPTY_DRAFT): TicketTask {
  taskSeq += 1
  return { id: `t${taskSeq}`, draft, blockedBy: [] }
}

/** The tabs a suggested split makes: `blocked_by` indexes become the ids of the new tabs (bad indexes are ignored). */
export function tasksFromSplit(split: SplitTask[]): TicketTask[] {
  const tasks = split.map((s) => newTask(draftFromProposal(s)))
  split.forEach((s, i) => {
    tasks[i].blockedBy = [...new Set(s.blocked_by)].filter((j) => j !== i && j >= 0 && j < tasks.length).map((j) => tasks[j].id)
  })
  return tasks
}

/** True when making `id` wait for `blockerId` would loop (the blocker already waits, directly or not, on `id`). */
export function wouldCycle(tasks: TicketTask[], id: string, blockerId: string): boolean {
  if (id === blockerId) return true
  const byId = new Map(tasks.map((t) => [t.id, t]))
  const seen = new Set<string>()
  const stack = [blockerId]
  while (stack.length) {
    const cur = stack.pop() as string
    if (cur === id) return true
    if (seen.has(cur)) continue
    seen.add(cur)
    stack.push(...(byId.get(cur)?.blockedBy ?? []))
  }
  return false
}

/** The tab's name: "N. Title", or "Task N" while it has no title. The index keeps two similar titles apart. */
export function taskLabel(t: TicketTask, index: number): string {
  const title = t.draft.title.trim()
  return title ? `${index + 1}. ${title}` : `Task ${index + 1}`
}
