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

/** A planner proposal as form values (always keeps one empty checklist row to type into). */
export function draftFromProposal(p: DraftProposal): TicketDraft {
  return { title: p.title, summary: p.summary, acceptance: p.acceptance.length ? p.acceptance : [''], context: p.context }
}

/** True when the form holds anything worth a "discard changes?" question. */
export function isDirty(d: TicketDraft): boolean {
  return Boolean(d.title.trim() || d.summary.trim() || d.context.trim() || d.acceptance.some((a) => a.trim()))
}
