// The open questions of the brief and their answers (mirrors server design_brief.answers / unanswered).
export const CODER_DECIDES = 'Coder decides'

export interface Question { question: string; answer: string | null }

function sectionBullets(markdown: string, heading: string): string[] {
  const lines = markdown.split('\n')
  const start = lines.findIndex((l) => l.trim().toLowerCase() === heading.toLowerCase())
  if (start < 0) return []
  const rest = lines.slice(start + 1)
  const end = rest.findIndex((l) => l.startsWith('## '))
  return (end < 0 ? rest : rest.slice(0, end))
    .map((l) => /^\s*[-*]\s+(.*\S)\s*$/.exec(l)?.[1].trim() ?? '')
    .filter((t) => t && t.toLowerCase() !== '(none)')
}

/** Every open question of the brief with its answer (`null` while unanswered). */
export function parseQuestions(markdown: string): Question[] {
  const given = new Map<string, string>()
  for (const item of sectionBullets(markdown, '## Answers')) {
    const at = item.indexOf(' → ')
    if (at > 0 && item.slice(at + 3).trim()) given.set(item.slice(0, at).trim(), item.slice(at + 3).trim())
  }
  return sectionBullets(markdown, '## Open questions').map((question) => ({ question, answer: given.get(question) ?? null }))
}

export const unansweredCount = (markdown: string) => parseQuestions(markdown).filter((q) => q.answer === null).length

/** `Coder decides: keep it small` → the constraint; null when the answer is not "Coder decides". */
export function coderDecides(answer: string | null): string | null {
  if (answer === null || !answer.startsWith(CODER_DECIDES)) return null
  return answer.slice(CODER_DECIDES.length).replace(/^:\s*/, '')
}
