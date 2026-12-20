import type { IdeaTriageQuestion, IdeaTriageRequest, IdeaTriageTicket } from '@/lib/api/types'

export type Mode = 'one' | 'several'

/** The body as the Preview tab shows it. The server builds the real one (`idea_triage.render_body`); this mirrors it for
 *  reading only. An open question is never settled here: `ask` stays under Open questions, with no answer. */
export function previewBody(ticket: IdeaTriageTicket, questions: IdeaTriageQuestion[], images: string[], ideaLine: string): string {
  const kept = questions.filter((q) => q.choice !== 'drop')
  let text = ticket.body.trim()
  if (kept.length) text += `\n\n## Open questions\n${kept.map((q) => `- ${q.text}`).join('\n')}`
  const answers = kept.filter((q) => q.choice === 'answer' || q.choice === 'coder')
  if (answers.length) {
    text += `\n\n## Answers\n${answers.map((q) => `- ${q.text} → ${q.choice === 'answer' ? q.answer.trim() : `Coder decides${q.constraint.trim() ? `: ${q.constraint.trim()}` : ''}`}`).join('\n')}`
  }
  if (images.length) text += `\n\n## Images\n\n${images.map((n) => `![${n}](…)`).join('\n\n')}`
  return `${text}\n\n---\n${ideaLine}`
}

export const asking = (qs: IdeaTriageQuestion[]) => qs.filter((q) => q.choice === 'ask').length
export const kept = (qs: IdeaTriageQuestion[]) => qs.filter((q) => q.choice !== 'drop').length

/** Why Create is not allowed yet, or null. */
export function blocker(tickets: IdeaTriageTicket[], qs: IdeaTriageQuestion[]): string | null {
  if (tickets.some((t) => !t.title.trim())) return 'Every ticket needs a title.'
  const empty = qs.find((q) => q.choice === 'answer' && !q.answer.trim())
  if (empty) return `Write an answer to “${empty.text}”, or pick Ask me.`
  return null
}

export function toRequest(mode: Mode, tickets: IdeaTriageTicket[], qs: IdeaTriageQuestion[], ideaUrl: string): IdeaTriageRequest {
  return { mode, tickets, questions: qs, idea_url: ideaUrl }
}

/** GitHub's own message from the server's one line (`GitHub failed: <why>. Nothing was created; … next: …`): the banner
 *  has the lead as its title and says the rest itself. */
export function githubMessage(message: string): string {
  const why = message.replace(/^GitHub failed:\s*/, '')
  const cut = why.indexOf('. Nothing was created')
  return cut >= 0 ? why.slice(0, cut) : why
}
