/** The six sections of a brief, as `## ` headings of the markdown the server stores. */
export const BRIEF_SECTIONS = ['Problem', 'Who it is for', 'Shape of a solution', 'Scope', 'Open questions', 'Risks'] as const

export interface Section { heading: string; text: string }

/** Split a brief into its sections: the six known ones first, in order (empty when missing), then any other heading as
 *  written. Text before the first heading belongs to Problem. */
export function parseBrief(md: string): Section[] {
  const found = new Map<string, string[]>()
  let current = 'Problem'
  for (const line of md.replace(/\r\n/g, '\n').split('\n')) {
    const m = /^##\s+(.+?)\s*$/.exec(line)
    if (m) { current = m[1]; if (!found.has(current)) found.set(current, []); continue }
    if (!found.has(current)) found.set(current, [])
    found.get(current)!.push(line)
  }
  const text = (h: string) => (found.get(h) ?? []).join('\n').trim()
  const known: Section[] = BRIEF_SECTIONS.map((h) => ({ heading: h, text: text(h) }))
  const extra: Section[] = [...found.keys()].filter((h) => !(BRIEF_SECTIONS as readonly string[]).includes(h)).map((h) => ({ heading: h, text: text(h) })).filter((s) => s.text)
  return [...known, ...extra]
}

/** The markdown of sections; an empty one is left out. */
export function composeBrief(sections: Section[]): string {
  return sections.filter((s) => s.text.trim()).map((s) => `## ${s.heading}\n${s.text.trim()}`).join('\n\n')
}
