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

/** What the studio calls "Coder decides" on screen; the stored text (and the server) keep CODER_DECIDES. */
export const DESIGNER_LABEL = 'Designer decides'

const ARROW = ' → '

/**
 * "Skip questions": the markdown with every open question that has no answer yet written under `## Answers` as
 * "Coder decides", in the line format of the server's set_answer. Answered questions are kept as they are.
 */
export function withDesignerDecides(markdown: string): string {
  const open = parseQuestions(markdown).filter((q) => q.answer === null).map((q) => q.question)
  if (open.length === 0) return markdown
  const lines = markdown.replace(/\n+$/, '').split('\n')
  const added = open.map((q) => `- ${q.split(/\s+/).join(' ')}${ARROW}${CODER_DECIDES}`)
  const start = lines.findIndex((l) => l.trim().toLowerCase() === '## answers')
  if (start < 0) return [...lines, '', '## Answers', ...added].join('\n') + '\n'
  let at = lines.findIndex((l, i) => i > start && l.startsWith('## '))
  if (at < 0) at = lines.length
  while (at > start + 1 && !lines[at - 1].trim()) at--
  lines.splice(at, 0, ...added)
  return lines.join('\n') + '\n'
}

// ---- session-only marks of the studio (no server field): "Skip for now" per question, the option count picked on Start ----
const skippedKey = (number: number) => `mifal.design.skipped.${number}`
const countKey = (number: number) => `mifal.design.count.${number}`

function read(key: string): string | null {
  try { return window.sessionStorage.getItem(key) } catch { return null }
}
function write(key: string, value: string) {
  try { window.sessionStorage.setItem(key, value) } catch { /* a private window without storage: the mark lasts this page only */ }
}

export function skippedQuestions(number: number): string[] {
  try {
    const v: unknown = JSON.parse(read(skippedKey(number)) ?? '[]')
    return Array.isArray(v) ? v.filter((x): x is string => typeof x === 'string') : []
  } catch { return [] }
}
export function setSkipped(number: number, question: string, skipped: boolean) {
  const rest = skippedQuestions(number).filter((q) => q !== question)
  write(skippedKey(number), JSON.stringify(skipped ? [...rest, question] : rest))
}

/** The option count (1 to 3) picked on Start, for the Options step to begin with; null when none was picked. */
export function pickedCount(number: number): number | null {
  const n = Number(read(countKey(number)))
  return Number.isInteger(n) && n >= 1 && n <= 3 ? n : null
}
export const setPickedCount = (number: number, n: number) => write(countKey(number), String(n))
