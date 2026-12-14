import type { BrainMapNote } from '@/lib/api/types'

/** The notes whose title, summary or id contains every word of `q` (case-insensitive), title matches first. */
export function searchNotes(notes: BrainMapNote[], q: string, ok: (n: BrainMapNote) => boolean = () => true): BrainMapNote[] {
  const words = q.toLowerCase().split(/\s+/).filter(Boolean)
  if (!words.length) return []
  const hits: { n: BrainMapNote; rank: number }[] = []
  for (const n of notes) {
    if (!ok(n)) continue
    const title = n.title.toLowerCase()
    const rest = `${n.summary} ${n.id}`.toLowerCase()
    if (!words.every((w) => title.includes(w) || rest.includes(w))) continue
    hits.push({ n, rank: words.every((w) => title.includes(w)) ? 0 : 1 })
  }
  return hits.sort((a, b) => a.rank - b.rank).map((h) => h.n)
}

/** `text` split around the first occurrence of `q`, for a <mark>. */
export function splitMatch(text: string, q: string): [string, string, string] {
  const i = q.trim() ? text.toLowerCase().indexOf(q.trim().toLowerCase()) : -1
  return i < 0 ? [text, '', ''] : [text.slice(0, i), text.slice(i, i + q.trim().length), text.slice(i + q.trim().length)]
}
