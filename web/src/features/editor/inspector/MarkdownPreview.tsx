import { Hint } from '@/components/hint'
import { Fragment, useMemo, type ReactNode } from 'react'

/** Minimal, safe markdown renderer (no HTML injection): headings, lists, code, quotes, rules, emphasis. */

export function splitFrontmatter(src: string): { meta: Record<string, string>; body: string } {
  const m = /^---\r?\n([\s\S]*?)\r?\n---\r?\n?/.exec(src)
  if (!m) return { meta: {}, body: src }
  const meta: Record<string, string> = {}
  for (const line of m[1].split(/\r?\n/)) {
    const kv = /^([A-Za-z0-9_-]+):\s*(.*)$/.exec(line)
    if (kv) meta[kv[1]] = kv[2].replace(/^["']|["']$/g, '')
  }
  return { meta, body: src.slice(m[0].length) }
}

function inline(text: string): ReactNode[] {
  const out: ReactNode[] = []
  const re = /(`[^`]+`)|(\*\*[^*]+\*\*)|(__[^_]+__)|(\*[^*\s][^*]*\*)|(_[^_\s][^_]*_)|(\[[^\]]+\]\([^)]+\))|(https?:\/\/[^\s<>()\]]+[^\s<>()\].,;:!?'"])/g
  let last = 0
  let k = 0
  for (const m of text.matchAll(re)) {
    if (m.index! > last) out.push(text.slice(last, m.index))
    const t = m[0]
    if (m[1]) out.push(<code key={k++} className="rounded bg-muted px-1 py-0.5 font-mono text-[0.85em]">{t.slice(1, -1)}</code>)
    else if (m[2] || m[3]) out.push(<strong key={k++} className="font-semibold">{t.slice(2, -2)}</strong>)
    else if (m[4] || m[5]) out.push(<em key={k++}>{t.slice(1, -1)}</em>)
    else if (m[6]) {
      const lm = /\[([^\]]+)\]\(([^)]+)\)/.exec(t)!
      const href = lm[2].trim()
      if (/^https?:\/\//i.test(href)) out.push(<a key={k++} href={href} target="_blank" rel="noreferrer noopener" className="text-primary underline underline-offset-2 touch-target-inline">{lm[1]}</a>)
      else out.push(<Hint key={k++} text={lm[2]}><span className="underline decoration-muted-foreground/50 underline-offset-2">{lm[1]}</span></Hint>)
    } else if (m[7]) {
      out.push(<a key={k++} href={t} target="_blank" rel="noreferrer noopener" className="text-primary underline underline-offset-2 touch-target-inline">{t}</a>)
    }
    last = m.index! + t.length
  }
  if (last < text.length) out.push(text.slice(last))
  return out
}

type Block =
  | { t: 'h'; level: number; text: string }
  | { t: 'p'; text: string }
  | { t: 'code'; text: string }
  | { t: 'ul' | 'ol'; items: string[] }
  | { t: 'quote'; text: string }
  | { t: 'hr' }
  | { t: 'table'; head: string[]; rows: string[][] }

function isTableRow(line: string): boolean {
  return line.includes('|') && line.trim().length > 0
}

function splitRow(line: string): string[] {
  return line.trim().replace(/^\|/, '').replace(/\|$/, '').split(/(?<!\\)\|/).map((c) => c.replace(/\\\|/g, '|').trim())
}

export function parseBlocks(md: string): Block[] {
  const lines = md.replace(/\r\n/g, '\n').split('\n')
  const blocks: Block[] = []
  let i = 0
  while (i < lines.length) {
    const line = lines[i]
    if (!line.trim()) { i++; continue }
    if (/^```/.test(line)) {
      const buf: string[] = []
      i++
      while (i < lines.length && !/^```/.test(lines[i])) buf.push(lines[i++])
      i++
      blocks.push({ t: 'code', text: buf.join('\n') })
      continue
    }
    if (isTableRow(line) && i + 1 < lines.length && /^\s*\|?\s*:?-{2,}:?\s*(\|\s*:?-{2,}:?\s*)*\|?\s*$/.test(lines[i + 1]) && lines[i + 1].includes('|')) {
      const head = splitRow(line)
      i += 2
      const rows: string[][] = []
      while (i < lines.length && isTableRow(lines[i])) rows.push(splitRow(lines[i++]))
      blocks.push({ t: 'table', head, rows })
      continue
    }
    const h = /^(#{1,6})\s+(.*)$/.exec(line)
    if (h) { blocks.push({ t: 'h', level: h[1].length, text: h[2] }); i++; continue }
    if (/^(-{3,}|\*{3,})\s*$/.test(line)) { blocks.push({ t: 'hr' }); i++; continue }
    if (/^>\s?/.test(line)) {
      const buf: string[] = []
      while (i < lines.length && /^>\s?/.test(lines[i])) buf.push(lines[i++].replace(/^>\s?/, ''))
      blocks.push({ t: 'quote', text: buf.join(' ') })
      continue
    }
    if (/^\s*[-*+]\s+/.test(line) || /^\s*\d+[.)]\s+/.test(line)) {
      const ordered = /^\s*\d+[.)]\s+/.test(line)
      const items: string[] = []
      while (i < lines.length && (ordered ? /^\s*\d+[.)]\s+/ : /^\s*[-*+]\s+/).test(lines[i])) {
        items.push(lines[i++].replace(/^\s*(?:[-*+]|\d+[.)])\s+/, ''))
      }
      blocks.push({ t: ordered ? 'ol' : 'ul', items })
      continue
    }
    const buf: string[] = []
    while (i < lines.length && lines[i].trim() && !/^(```|#{1,6}\s|>\s?|\s*[-*+]\s+|\s*\d+[.)]\s+)/.test(lines[i])) buf.push(lines[i++])
    blocks.push({ t: 'p', text: buf.join(' ') })
  }
  return blocks
}

export function MarkdownPreview({ source }: { source: string }) {
  const { meta, body } = useMemo(() => splitFrontmatter(source), [source])
  const blocks = useMemo(() => parseBlocks(body), [body])
  return (
    <div data-testid="markdown-preview" className="space-y-2.5 text-[13px] leading-relaxed">
      {Object.keys(meta).length > 0 && (
        <dl className="grid grid-cols-[auto_1fr] gap-x-3 gap-y-0.5 rounded-md bg-muted/60 px-2.5 py-2 font-mono text-[11px]">
          {Object.entries(meta).map(([k, v]) => (
            <Fragment key={k}>
              <dt className="text-muted-foreground">{k}</dt>
              <dd className="truncate">{v || '—'}</dd>
            </Fragment>
          ))}
        </dl>
      )}
      {blocks.map((b, i) => {
        switch (b.t) {
          case 'h':
            return (
              <p key={i} className={b.level <= 2 ? 'pt-1 text-sm font-semibold' : 'pt-0.5 text-[13px] font-semibold'}>
                {inline(b.text)}
              </p>
            )
          case 'p':
            return <p key={i}>{inline(b.text)}</p>
          case 'code':
            return <pre key={i} className="overflow-x-auto rounded-md bg-muted px-2.5 py-2 font-mono text-[11.5px] leading-snug">{b.text}</pre>
          case 'ul':
            return <ul key={i} className="list-disc space-y-0.5 pl-5">{b.items.map((t, j) => <li key={j}>{inline(t)}</li>)}</ul>
          case 'ol':
            return <ol key={i} className="list-decimal space-y-0.5 pl-5">{b.items.map((t, j) => <li key={j}>{inline(t)}</li>)}</ol>
          case 'quote':
            return <blockquote key={i} className="border-l-2 pl-3 text-muted-foreground">{inline(b.text)}</blockquote>
          case 'table':
            return (
              <div key={i} className="overflow-x-auto rounded-md border">
                <table className="w-full border-collapse text-left text-[12px]">
                  <thead className="bg-muted/60">
                    <tr>{b.head.map((c, j) => <th key={j} className="border-b px-2 py-1 font-semibold">{inline(c)}</th>)}</tr>
                  </thead>
                  <tbody>
                    {b.rows.map((r, j) => <tr key={j} className="border-b last:border-0">{r.map((c, n) => <td key={n} className="px-2 py-1 align-top">{inline(c)}</td>)}</tr>)}
                  </tbody>
                </table>
              </div>
            )
          case 'hr':
            return <hr key={i} className="border-border" />
        }
      })}
    </div>
  )
}
