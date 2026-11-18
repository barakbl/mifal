import { describe, expect, it } from 'vitest'
import { diffPatch } from '../fixtures'
import { parseUnifiedDiff } from './diff'

describe('parseUnifiedDiff', () => {
  const files = parseUnifiedDiff(diffPatch)
  it('splits files and counts changes', () => {
    expect(files.map((f) => [f.path, f.status, f.additions, f.deletions])).toEqual([
      ['src/api/issues.py', 'modified', 3, 1],
      ['src/api/cursor.py', 'added', 4, 0],
    ])
  })
  it('tracks line numbers across hunks', () => {
    const lines = files[0].hunks[0].lines
    expect(files[0].hunks[0].header).toMatch(/^@@ -80,7 \+80,12 @@/)
    expect(lines[0]).toMatchObject({ type: 'ctx', oldNo: 80, newNo: 80 })
    const del = lines.find((l) => l.type === 'del')!
    expect(del).toMatchObject({ oldNo: 81, newNo: null, text: '    return items' })
    const add = lines.find((l) => l.type === 'add')!
    expect(add).toMatchObject({ oldNo: null, newNo: 81 })
  })
  it('keeps "---" content lines inside a hunk as deletions', () => {
    const f = parseUnifiedDiff('diff --git a/a.md b/a.md\n--- a/a.md\n+++ b/a.md\n@@ -1,2 +1,1 @@\n--- old rule\n keep\n')
    expect(f[0].deletions).toBe(1)
    expect(f[0].hunks[0].lines[0].text).toBe('-- old rule')
  })
  it('handles deletes, renames, binaries and no-newline markers', () => {
    const f = parseUnifiedDiff([
      'diff --git a/old.txt b/old.txt', 'deleted file mode 100644', '--- a/old.txt', '+++ /dev/null', '@@ -1 +0,0 @@', '-bye', '\\ No newline at end of file',
      'diff --git a/x.py b/y.py', 'similarity index 100%', 'rename from x.py', 'rename to y.py',
      'diff --git a/img.png b/img.png', 'Binary files a/img.png and b/img.png differ',
    ].join('\n'))
    expect(f.map((x) => x.status)).toEqual(['deleted', 'renamed', 'modified'])
    expect(f[0].hunks[0].lines.map((l) => l.type)).toEqual(['del', 'note'])
    expect(f[1]).toMatchObject({ path: 'y.py', oldPath: 'x.py' })
    expect(f[2].binary).toBe(true)
  })
  it('returns [] for empty input', () => {
    expect(parseUnifiedDiff('')).toEqual([])
    expect(parseUnifiedDiff('\n\n')).toEqual([])
  })
})
