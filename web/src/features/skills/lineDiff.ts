/** A small line diff (longest common subsequence) for the skill update review. No dependency. */

export type DiffKind = 'same' | 'del' | 'add'
export interface DiffLine { kind: DiffKind; text: string }
/** One row of the side-by-side view: the old line on the left, the new one on the right (either may be empty). */
export interface SideRow {
  kind: 'same' | 'change' | 'del' | 'add'
  left: { n: number; text: string } | null
  right: { n: number; text: string } | null
}

/** Above this many cells the table is not built: the whole file shows as removed and added. */
const MAX_CELLS = 4_000_000

const lines = (text: string): string[] => (text === '' ? [] : text.replace(/\r\n/g, '\n').split('\n'))

export function diffLines(oldText: string, newText: string): DiffLine[] {
  const a = lines(oldText)
  const b = lines(newText)
  let start = 0
  while (start < a.length && start < b.length && a[start] === b[start]) start++
  let endA = a.length
  let endB = b.length
  while (endA > start && endB > start && a[endA - 1] === b[endB - 1]) { endA--; endB-- }
  const head: DiffLine[] = a.slice(0, start).map((text) => ({ kind: 'same', text }))
  const tail: DiffLine[] = a.slice(endA).map((text) => ({ kind: 'same', text }))
  const x = a.slice(start, endA)
  const y = b.slice(start, endB)
  const mid: DiffLine[] = []
  if ((x.length + 1) * (y.length + 1) > MAX_CELLS) {
    mid.push(...x.map((text): DiffLine => ({ kind: 'del', text })), ...y.map((text): DiffLine => ({ kind: 'add', text })))
  } else {
    const w = y.length + 1
    const t = new Uint32Array((x.length + 1) * w)
    for (let i = x.length - 1; i >= 0; i--) {
      for (let j = y.length - 1; j >= 0; j--) {
        t[i * w + j] = x[i] === y[j] ? t[(i + 1) * w + j + 1] + 1 : Math.max(t[(i + 1) * w + j], t[i * w + j + 1])
      }
    }
    let i = 0
    let j = 0
    while (i < x.length && j < y.length) {
      if (x[i] === y[j]) { mid.push({ kind: 'same', text: x[i] }); i++; j++ }
      else if (t[(i + 1) * w + j] >= t[i * w + j + 1]) mid.push({ kind: 'del', text: x[i++] })
      else mid.push({ kind: 'add', text: y[j++] })
    }
    while (i < x.length) mid.push({ kind: 'del', text: x[i++] })
    while (j < y.length) mid.push({ kind: 'add', text: y[j++] })
  }
  return [...head, ...mid, ...tail]
}

/** Pairs a run of removed lines with the added lines that follow it, so a changed line sits on one row. */
export function sideBySide(oldText: string, newText: string): SideRow[] {
  const rows: SideRow[] = []
  let l = 0
  let r = 0
  const diff = diffLines(oldText, newText)
  for (let k = 0; k < diff.length; ) {
    const d = diff[k]
    if (d.kind === 'same') {
      rows.push({ kind: 'same', left: { n: ++l, text: d.text }, right: { n: ++r, text: d.text } })
      k++
      continue
    }
    const dels: string[] = []
    const adds: string[] = []
    while (k < diff.length && diff[k].kind !== 'same') {
      if (diff[k].kind === 'del') dels.push(diff[k].text)
      else adds.push(diff[k].text)
      k++
    }
    for (let m = 0; m < Math.max(dels.length, adds.length); m++) {
      const left = m < dels.length ? { n: ++l, text: dels[m] } : null
      const right = m < adds.length ? { n: ++r, text: adds[m] } : null
      rows.push({ kind: left && right ? 'change' : left ? 'del' : 'add', left, right })
    }
  }
  return rows
}
