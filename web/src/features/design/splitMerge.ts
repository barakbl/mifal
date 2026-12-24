// #1416: "Make the list again" keeps what the person decided. The new list is the agent's; on top of it go the titles, the
// workflow and "start now" the person changed, and the tickets they added. What cannot be kept is said (never lost quietly):
// edited text of a body (it can be put back), a ticket they removed, a requirement or transition they moved, an order they set.
import type { SplitDraft } from '@/lib/api/types'

/** One thing of the person's edits that the new list does not hold. `body` is set for an edited text that can be put back. */
export interface NotKept { id: string; text: string; ticket?: string; body?: string }

const norm = (s: string) => s.trim().toLowerCase().replace(/\s+/g, ' ')
const sameSet = (a: string[], b: string[]) => a.length === b.length && a.every((x) => b.includes(x))

/** The ticket of `fresh` that is the old ticket `o`: the one with its title, else the one that shares the most screens with it. */
function counterpart(o: SplitDraft, fresh: SplitDraft[], used: Set<string>): SplitDraft | null {
  const free = fresh.filter((f) => !used.has(f.key))
  const byTitle = free.find((f) => norm(f.title) === norm(o.title))
  if (byTitle) return byTitle
  let best: SplitDraft | null = null
  let most = 0
  for (const f of free) {
    const shared = f.screens.filter((s) => o.screens.some((x) => x.screen === s.screen)).length
    if (shared > most) { best = f; most = shared }
  }
  return best
}

const ownerOf = (tickets: SplitDraft[], id: string, field: 'requirements' | 'flows') => tickets.find((t) => t[field].includes(id))?.key ?? ''

const nextKey = (taken: Set<string>): string => {
  let n = taken.size + 1
  while (taken.has(`t${n}`)) n += 1
  return `t${n}`
}

/**
 * `original`: the list as the agent made it; `edited`: what the person has now; `fresh`: the new list.
 * Returns the new list with the person's titles, workflow, "start now" and added tickets, and what was not kept.
 */
export function mergeEdits(original: SplitDraft[], edited: SplitDraft[], fresh: SplitDraft[]): { tickets: SplitDraft[]; notKept: NotKept[] } {
  const origByKey = new Map(original.map((t) => [t.key, t]))
  const used = new Set<string>()
  const pair = new Map<string, SplitDraft>() // key of an edited ticket -> its ticket in the new list
  for (const e of edited) {
    const o = origByKey.get(e.key)
    if (!o) continue
    const f = counterpart(o, fresh, used)
    if (f) { used.add(f.key); pair.set(e.key, f) }
  }
  const notKept: NotKept[] = []
  const tickets = fresh.map((f) => {
    const eKey = [...pair].find(([, v]) => v === f)?.[0]
    if (eKey === undefined) return f
    const e = edited.find((t) => t.key === eKey) as SplitDraft
    const o = origByKey.get(eKey) as SplitDraft
    if (e.body !== o.body) {
      notKept.push({ id: `body-${f.key}`, ticket: f.key, body: e.body, text: `Your changes to the text of “${e.title.trim() || f.title}”: the new text is the agent's.` })
    }
    return { ...f, title: e.title !== o.title ? e.title : f.title, workflow: e.workflow !== o.workflow ? e.workflow : f.workflow, start: e.start !== o.start ? e.start : f.start }
  })
  // removed by the person, back in the new list
  for (const o of original) {
    if (edited.some((e) => e.key === o.key)) continue
    const f = counterpart(o, fresh, used)
    if (f) { used.add(f.key); notKept.push({ id: `removed-${o.key}`, text: `You removed “${o.title}”: it is in the new list again.` }) }
  }
  // an edited ticket the new list has nothing like
  for (const e of edited) {
    if (origByKey.has(e.key) && !pair.has(e.key)) notKept.push({ id: `gone-${e.key}`, text: `“${e.title}” has no ticket like it in the new list.` })
  }
  // ownership the person moved
  const moved: string[] = []
  const ids = (field: 'requirements' | 'flows') => [...new Set([...original, ...edited].flatMap((t) => t[field]))]
  for (const field of ['requirements', 'flows'] as const) {
    for (const id of ids(field)) if (ownerOf(original, id, field) !== ownerOf(edited, id, field)) moved.push(id)
  }
  if (moved.length > 0) {
    const shown = moved.slice(0, 6).join(', ')
    notKept.push({ id: 'moved', text: `${moved.length} requirement${moved.length === 1 ? '' : 's'} or transition${moved.length === 1 ? '' : 's'} you gave to another ticket (${shown}${moved.length > 6 ? ', …' : ''}): the new list places them by the criteria.` })
  }
  const survivors = edited.filter((e) => origByKey.has(e.key)).map((e) => e.key)
  const reordered = edited.some((e) => { const o = origByKey.get(e.key); return o !== undefined && !sameSet(o.blocked_by, e.blocked_by) })
    || original.filter((o) => survivors.includes(o.key)).some((o, i) => o.key !== survivors[i])
  if (reordered) notKept.push({ id: 'order', text: 'The build order you set: the new list has its own.' })
  // tickets the person added keep their place at the end
  const taken = new Set(tickets.map((t) => t.key))
  const keyOf = new Map<string, string>([...pair].map(([k, v]) => [k, v.key]))
  const added = edited.filter((e) => !origByKey.has(e.key))
  for (const e of added) {
    const key = taken.has(e.key) ? nextKey(taken) : e.key
    taken.add(key)
    keyOf.set(e.key, key)
  }
  for (const e of added) {
    tickets.push({ ...e, key: keyOf.get(e.key) as string, blocked_by: e.blocked_by.map((k) => keyOf.get(k)).filter((k): k is string => k !== undefined), flows: [], requirements: [] })
  }
  return { tickets, notKept }
}
