// Unified diff parser (as produced by `git show`). Pure, forgiving.

export type DiffLineType = 'add' | 'del' | 'ctx' | 'note'
export interface DiffLine { type: DiffLineType; oldNo: number | null; newNo: number | null; text: string }
export interface DiffHunk { header: string; lines: DiffLine[] }
export type DiffFileStatus = 'modified' | 'added' | 'deleted' | 'renamed'
export interface DiffFile {
  path: string
  oldPath: string | null
  status: DiffFileStatus
  binary: boolean
  additions: number
  deletions: number
  hunks: DiffHunk[]
}

const stripPrefix = (p: string) => p.replace(/^"?[ab]\//, '').replace(/"$/, '')

export function parseUnifiedDiff(text: string): DiffFile[] {
  const files: DiffFile[] = []
  let file: DiffFile | null = null
  let hunk: DiffHunk | null = null
  let oldNo = 0
  let newNo = 0

  for (const raw of text.replace(/\r\n/g, '\n').split('\n')) {
    if (raw.startsWith('diff --git ')) {
      const m = /^diff --git (?:"?a\/(.+?)"?) (?:"?b\/(.+?)"?)$/.exec(raw)
      file = {
        path: m ? m[2] : raw.slice(11), oldPath: m ? m[1] : null, status: 'modified', binary: false,
        additions: 0, deletions: 0, hunks: [],
      }
      files.push(file)
      hunk = null
      continue
    }
    if (!file) {
      // plain `--- a/x` diffs without a `diff --git` line
      if (raw.startsWith('--- ')) {
        file = { path: stripPrefix(raw.slice(4)), oldPath: null, status: 'modified', binary: false, additions: 0, deletions: 0, hunks: [] }
        files.push(file)
      }
      continue
    }
    if (!hunk) {
      if (raw.startsWith('new file mode')) file.status = 'added'
      else if (raw.startsWith('deleted file mode')) file.status = 'deleted'
      else if (raw.startsWith('rename from ')) { file.status = 'renamed'; file.oldPath = raw.slice(12) }
      else if (raw.startsWith('rename to ')) file.path = raw.slice(10)
      else if (raw.startsWith('Binary files') || raw.startsWith('GIT binary patch')) file.binary = true
      else if (raw.startsWith('--- ')) { if (raw.slice(4) === '/dev/null') file.status = 'added' }
      else if (raw.startsWith('+++ ')) {
        const to = raw.slice(4)
        if (to === '/dev/null') file.status = 'deleted'
        else if (file.oldPath === null && file.status === 'modified' && file.path === '/dev/null') {
          file.path = stripPrefix(to)
          file.status = 'added'
        } else if (file.oldPath === null && file.status === 'modified' && stripPrefix(to) !== file.path) {
          // a plain `--- a/x` / `+++ b/y` diff (a repaired check written to a new script): name the new file
          file.oldPath = file.path
          file.path = stripPrefix(to)
          file.status = 'renamed'
        }
      }
    }
    const h = /^@@ -(\d+)(?:,\d+)? \+(\d+)(?:,\d+)? @@/.exec(raw)
    if (h) {
      hunk = { header: raw, lines: [] }
      file.hunks.push(hunk)
      oldNo = Number(h[1])
      newNo = Number(h[2])
      continue
    }
    if (!hunk) continue
    if (raw.startsWith('+')) {
      hunk.lines.push({ type: 'add', oldNo: null, newNo: newNo++, text: raw.slice(1) })
      file.additions++
    } else if (raw.startsWith('-')) {
      hunk.lines.push({ type: 'del', oldNo: oldNo++, newNo: null, text: raw.slice(1) })
      file.deletions++
    } else if (raw.startsWith('\\')) {
      hunk.lines.push({ type: 'note', oldNo: null, newNo: null, text: raw })
    } else if (raw.startsWith(' ')) {
      hunk.lines.push({ type: 'ctx', oldNo: oldNo++, newNo: newNo++, text: raw.slice(1) })
    } else if (raw === '' ) {
      // blank line at the very end of the patch, or an empty context line stripped of its space
      continue
    }
  }
  return files
}
