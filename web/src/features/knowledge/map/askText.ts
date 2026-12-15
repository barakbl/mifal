export const money = (v: number | null | undefined) => `$${(v ?? 0).toFixed(2)}`

/** A small line diff (old text against new), as unified-diff lines for `Diff`. Long texts fall back to "all replaced". */
export function lineDiff(before: string, after: string): string {
  const a = before.trim().split('\n')
  const b = after.trim().split('\n')
  if (a.length * b.length > 250_000) return [...a.map((l) => `-${l}`), ...b.map((l) => `+${l}`)].join('\n')
  const t = Array.from({ length: a.length + 1 }, () => new Array<number>(b.length + 1).fill(0))
  for (let i = a.length - 1; i >= 0; i--) for (let j = b.length - 1; j >= 0; j--) t[i][j] = a[i] === b[j] ? t[i + 1][j + 1] + 1 : Math.max(t[i + 1][j], t[i][j + 1])
  const out: string[] = []
  let i = 0
  let j = 0
  while (i < a.length || j < b.length) {
    if (i < a.length && j < b.length && a[i] === b[j]) { out.push(` ${a[i]}`); i++; j++ }
    else if (j < b.length && (i === a.length || t[i][j + 1] >= t[i + 1][j])) out.push(`+${b[j++]}`)
    else out.push(`-${a[i++]}`)
  }
  return out.join('\n')
}
