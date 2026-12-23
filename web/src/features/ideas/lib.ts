import type { Idea, IdeaMaturity, IdeaStatus } from '@/lib/api/types'

export const MATURITIES: { id: IdeaMaturity; label: string; hint: string }[] = [
  { id: 'spark', label: 'Spark', hint: 'One line, just caught' },
  { id: 'shaping', label: 'Shaping', hint: 'Notes, brief, grill' },
  { id: 'ready', label: 'Ready', hint: 'Brief you confirmed' },
  { id: 'in_work', label: 'In work', hint: 'Ticket on a board' },
  { id: 'closed', label: 'Closed', hint: 'Kept and searchable' },
]

export const STATUSES: { id: IdeaStatus; label: string }[] = [
  { id: 'active', label: 'Active' },
  { id: 'needs_you', label: 'Needs you' },
  { id: 'parked', label: 'Parked' },
]

export type GroupBy = 'maturity' | 'status' | 'tag'

export interface Group { id: string; label: string; hint: string; ideas: Idea[] }

export const SOURCE_LABEL: Record<string, string> = {
  page: 'Ideas page', header: 'Quick add', cli: 'CLI', telegram: 'Telegram', run: 'A run', claude: 'Claude', surprise: 'Surprise me',
}

/** The lower-case text one idea is searched in: title, notes, brief and tags. */
export function haystack(i: Idea): string {
  return [i.title, ...i.notes.map((n) => n.text), i.brief, ...i.tags].join('\n').toLowerCase()
}

/** Every word of `q` occurs in `hay` (a `haystack`); an empty query matches everything. */
export function matchText(hay: string, q: string): boolean {
  return q.toLowerCase().split(/\s+/).filter(Boolean).every((w) => hay.includes(w))
}

export interface Filters { q: string; tags: string[]; status: IdeaStatus | 'all' }

export const NO_FILTERS: Filters = { q: '', tags: [], status: 'all' }

/** `hays` is the haystack per idea id, built once per list so typing never re-joins 200 ideas' notes. Closed ideas count:
 *  they are the Closed column. */
export function filterIdeas(ideas: Idea[], f: Filters, hays?: Map<number, string>): Idea[] {
  return ideas.filter((i) => {
    if (f.status !== 'all' && i.status !== f.status) return false
    if (f.tags.length && !f.tags.every((t) => i.tags.includes(t))) return false
    return !f.q.trim() || matchText(hays?.get(i.id) ?? haystack(i), f.q)
  })
}

export const STATUS_GROUPS: { id: string; label: string; hint: string }[] = [
  { id: 'active', label: 'Active', hint: 'Moving along' },
  { id: 'needs_you', label: 'Needs you', hint: 'Waiting for your call' },
  { id: 'parked', label: 'Parked', hint: 'On hold, not closed' },
  { id: 'closed', label: 'Closed', hint: 'Kept and searchable' },
]

/** Maturity: always the five columns. Status: Active, Needs you, Parked and Closed (a closed idea is only in Closed). Tag: one
 *  group per tag in use. */
export function groupIdeas(ideas: Idea[], by: GroupBy): Group[] {
  if (by === 'maturity') {
    return MATURITIES.map((m) => ({ id: m.id, label: m.label, hint: m.hint, ideas: ideas.filter((i) => i.maturity === m.id) }))
  }
  if (by === 'status') {
    return STATUS_GROUPS.map((s) => ({ ...s, ideas: ideas.filter((i) => (s.id === 'closed' ? i.maturity === 'closed' : i.maturity !== 'closed' && i.status === s.id)) }))
  }
  const tags = [...new Set(ideas.flatMap((i) => i.tags))].sort()
  const groups: Group[] = tags.map((t) => ({ id: t, label: `#${t}`, hint: '', ideas: ideas.filter((i) => i.tags.includes(t)) }))
  groups.push({ id: '', label: 'No tag', hint: '', ideas: ideas.filter((i) => i.tags.length === 0) })
  return groups.filter((g) => g.ideas.length > 0)
}

// -- sticky notes (design #976, option E) -----------------------------------------------------------

export type NoteColor = 'yellow' | 'pink' | 'blue' | 'green' | 'orange' | 'violet' | 'teal'

/** The hue of each note color (`--hue` of the CSS): the tint is this mixed into the page background. */
export const NOTE_HUES: Record<NoteColor, string> = {
  yellow: '#facc15', pink: '#f472b6', blue: '#60a5fa', green: '#4ade80', orange: '#fb923c', violet: '#a78bfa', teal: '#2dd4bf',
}

const TAG_COLOR: Record<string, NoteColor> = {
  feature: 'yellow', ui: 'pink', architecture: 'blue', research: 'green', bug: 'orange', infra: 'violet', app: 'teal',
}

/** The color of a note or tag chip: the first tag's, yellow when it has none or it is not one of the seven. */
export function noteColor(tags: readonly string[]): NoteColor {
  return TAG_COLOR[tags[0] ?? ''] ?? 'yellow'
}

/** The color of one tag (chips): its own color, yellow for a tag with none. */
export function tagColor(tag: string): NoteColor {
  return TAG_COLOR[tag] ?? 'yellow'
}

/** A small fixed tilt per idea, in degrees: the same note always leans the same way, never flat, never more than 1.6. */
export function tilt(id: number): number {
  const steps = [-1.4, 0.9, -0.6, 1.3, -1.0, 0.5, 1.6, -1.6, 0.7, -0.4]
  return steps[Math.abs(id) % steps.length]
}

/** Text split into plain and marked parts, for the words of a search ("<mark>" in the notes). */
export function splitMarks(text: string, q: string): { text: string; mark: boolean }[] {
  const words = [...new Set(q.toLowerCase().split(/\s+/).filter(Boolean))].sort((a, b) => b.length - a.length)
  if (!words.length) return [{ text, mark: false }]
  const re = new RegExp(`(${words.map((w) => w.replace(/[.*+?^${}()|[\]\\]/g, '\\$&')).join('|')})`, 'gi')
  return text.split(re).map((s, i) => ({ text: s, mark: i % 2 === 1 })).filter((p) => p.text !== '')
}

/** The maturity one column to the left (-1) or right (+1), or null at the end of the row. */
export function neighbourMaturity(m: IdeaMaturity, dir: -1 | 1): IdeaMaturity | null {
  return MATURITIES[MATURITIES.findIndex((x) => x.id === m) + dir]?.id ?? null
}

/** "12 h", "3 d": how long ago, in the compact form of the notes. */
export function ago(iso: string, now = Date.now()): string {
  const min = Math.max(0, Math.round((now - new Date(iso).getTime()) / 60000))
  if (Number.isNaN(min)) return ''
  if (min < 60) return `${min} min`
  if (min < 60 * 24) return `${Math.round(min / 60)} h`
  return `${Math.round(min / 60 / 24)} d`
}

/** Notes shown in one column before "Show N more". */
export const NOTES_PER_COLUMN = 40

/** The tab to show on a phone: the picked one while it has ideas, else the first group that has some (never an empty Spark
 *  tab above a search result). With nothing anywhere, the picked one, else the first. */
export function activeGroup(groups: Group[], picked: string | null): string {
  const hit = groups.find((g) => g.id === picked)
  if (hit && hit.ideas.length > 0) return hit.id
  return groups.find((g) => g.ideas.length > 0)?.id ?? hit?.id ?? groups[0]?.id ?? ''
}

/** Tags offered in the Filters panel: the starter set first, then every other tag in use, with counts. */
export function tagCounts(ideas: Idea[], starter: string[]): { tag: string; count: number }[] {
  const counts = new Map<string, number>()
  for (const t of starter) counts.set(t, 0)
  for (const i of ideas) for (const t of i.tags) counts.set(t, (counts.get(t) ?? 0) + 1)
  return [...counts].map(([tag, count]) => ({ tag, count }))
}

const SOURCE_EXPLAIN: Record<string, string> = {
  page: 'Written on the Ideas page. The text is kept as written.',
  header: 'Added with Quick add from the header. The text is kept as written.',
  cli: 'Added with `mifal idea add`. The text is kept as written.',
  telegram: 'Sent from your Telegram bot. The text is kept as written.',
  run: 'Saved from a run with Save as idea. The text is kept as written.',
  claude: 'Saved from a Claude Code session. The text is kept as written.',
  surprise: 'Suggested by Surprise me and kept by you.',
}

/** What the source banner of the detail page shows: the label, the detail, one line of explanation and the run it names. */
export function sourceInfo(i: Pick<Idea, 'source_kind' | 'source_detail'>): { where: string; detail: string; explain: string; runNumber: number | null } {
  const run = i.source_kind === 'run' ? /run #(\d+)/.exec(i.source_detail) : null
  const runNumber = run ? Number(run[1]) : null
  const where = i.source_kind === 'page' ? 'the Ideas page' : i.source_kind === 'header' ? 'Quick add' : i.source_kind === 'run' ? 'A run' : (SOURCE_LABEL[i.source_kind] ?? i.source_kind)
  const explain = i.source_kind === 'run' && runNumber !== null
    ? `Saved from run #${runNumber} with Save as idea. The text is kept as written.`
    : (SOURCE_EXPLAIN[i.source_kind] ?? 'The text is kept as written.')
  return { where, detail: i.source_detail, explain, runNumber }
}

export function maturityLabel(m: IdeaMaturity): string {
  return MATURITIES.find((x) => x.id === m)?.label ?? m
}

/** How long a deleted idea can be brought back, from the click (the list and the detail page). */
export const UNDO_MS = 6000
