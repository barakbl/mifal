// #1503: equal notes are one line ("… · 25 times") that opens to its original lines, so nothing is lost.

export interface NoteGroup { key: string; text: string; items: string[] }

// `<rule> on <place> at <size>: <detail>` (the layout notes of the demo)
const QUOTED = /(["'“‘`]).*?\1/g
const LAYOUT_NOTE = /^(.+?) on (.+?) at (.+?): (.*)$/s

/** What two notes must share to be one group: their text, or for a layout note its rule and detail without the quoted labels and the numbers. */
function groupKey(note: string): string {
  const m = LAYOUT_NOTE.exec(note)
  if (!m) return `t:${note}`
  const clean = (s: string) => s.replace(QUOTED, '').replace(/\d+(?:\.\d+)?/g, '#').replace(/\s+/g, ' ').trim()
  return `l:${clean(m[1])}|${clean(m[4])}`
}

export function groupNotes(notes: string[]): NoteGroup[] {
  const by = new Map<string, string[]>()
  for (const n of notes) {
    const k = groupKey(n)
    by.set(k, [...(by.get(k) ?? []), n])
  }
  return [...by.entries()].map(([key, items]) => {
    const m = LAYOUT_NOTE.exec(items[0])
    const base = items.length > 1 && m ? `${m[1].replace(QUOTED, '…')}: ${m[4].replace(QUOTED, '…')}` : items[0]
    return { key, items, text: items.length === 1 ? items[0] : `${base} · ${items.length} times` }
  })
}
