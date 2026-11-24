import type { DraftProposal } from '@/lib/api/types'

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

/** True when the form holds anything worth a "discard changes?" question. */
export function isDirty(d: TicketDraft): boolean {
  return Boolean(d.title.trim() || d.summary.trim() || d.context.trim() || d.acceptance.some((a) => a.trim()))
}
