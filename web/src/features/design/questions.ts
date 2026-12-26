// The open questions of the brief and their answers (mirrors server design_brief.answers / unanswered).
export const CODER_DECIDES = 'Coder decides'

export const DESIGNER_DECIDES = 'Designer decides'
export const DESIGNER_DECIDED = 'Designer decided:'
export const OWNER_CORRECTED = 'Owner corrected:'

/** What an answer is: nobody (open), left to the designer (pending), the designer's, the owner's correction of it, `Coder decides`, or the owner's own. */
export type QuestionKind = 'open' | 'pending' | 'designer' | 'corrected' | 'coder' | 'owner'

export interface Question { question: string; answer: string | null; kind: QuestionKind }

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

export function kindOf(answer: string | null): QuestionKind {
  if (answer === null) return 'open'
  const low = answer.toLowerCase()
  if (low.startsWith(DESIGNER_DECIDED.toLowerCase())) return 'designer'
  if (low.startsWith(DESIGNER_DECIDES.toLowerCase())) return 'pending'
  if (low.startsWith(OWNER_CORRECTED.toLowerCase())) return 'corrected'
  if (low.startsWith(CODER_DECIDES.toLowerCase())) return 'coder'
  return 'owner'
}

/** Every open question of the brief with its answer (`null` while unanswered). */
export function parseQuestions(markdown: string): Question[] {
  const given = new Map<string, string>()
  for (const item of sectionBullets(markdown, '## Answers')) {
    const at = item.lastIndexOf(' → ')
    if (at > 0 && item.slice(at + 3).trim()) given.set(item.slice(0, at).trim(), item.slice(at + 3).trim())
  }
  return sectionBullets(markdown, '## Open questions').map((question) => {
    const answer = given.get(question) ?? null
    return { question, answer, kind: kindOf(answer) }
  })
}

/** Questions with no answer yet; one left to the designer still counts, as on the server (`unanswered`). */
export const unansweredCount = (markdown: string) => parseQuestions(markdown).filter((q) => q.kind === 'open' || q.kind === 'pending').length

/**
 * How many questions wait for the owner (#1501). An open one always does, and so does a surface question (a dialog or a full
 * window) answered `Coder decides`: that is a design choice. One left to the designer waits only once something is built
 * (the designer answers in a build) or when the design has no screens (there is no designer then).
 */
export function needsOwner(markdown: string, surface: readonly string[], built: boolean, hasUi = true): number {
  return parseQuestions(markdown).filter((q) => {
    if (q.kind === 'open') return true
    if (q.kind === 'coder') return surface.includes(q.question)
    if (q.kind === 'pending') return built || !hasUi
    return false
  }).length
}

/** `Coder decides: keep it small` or `Designer decides: keep it small` → the constraint; null for any other answer. */
function constraintAfter(answer: string | null, head: string): string | null {
  if (answer === null || !answer.toLowerCase().startsWith(head.toLowerCase())) return null
  return answer.slice(head.length).replace(/^:\s*/, '')
}
export const coderDecides = (answer: string | null) => constraintAfter(answer, CODER_DECIDES)
export const designerDecides = (answer: string | null) => (kindOf(answer) === 'pending' ? constraintAfter(answer, DESIGNER_DECIDES) : null)
/** The sentences after `Designer decided:` or `Owner corrected:`; the answer itself for any other. */
export function decidedBody(answer: string): string {
  for (const head of [DESIGNER_DECIDED, OWNER_CORRECTED]) {
    if (answer.startsWith(head)) return answer.slice(head.length).trim()
  }
  return answer
}

/** What the studio calls the designer on screen. */
export const DESIGNER_LABEL = 'Designer decides'

const ARROW = ' → '

/**
 * "Skip questions": the markdown with every open question that has no answer yet written under `## Answers`, in the line
 * format of the server's set_answer. With screens the designer decides (`Designer decides`: it answers in a build). With no
 * screens there is no designer: the coder decides, except the questions the server calls surface questions (a dialog or a
 * full window), which stay open for the owner. Answered questions are kept as they are.
 */
export function withDesignerDecides(markdown: string, hasUi = true, surface: readonly string[] = []): string {
  const open = parseQuestions(markdown).filter((q) => q.answer === null && (hasUi || !surface.includes(q.question))).map((q) => q.question)
  if (open.length === 0) return markdown
  const answer = hasUi ? DESIGNER_DECIDES : CODER_DECIDES
  const lines = markdown.replace(/\n+$/, '').split('\n')
  const added = open.map((q) => `- ${q.split(/\s+/).join(' ')}${ARROW}${answer}`)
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
