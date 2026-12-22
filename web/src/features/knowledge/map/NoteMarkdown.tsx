import type { ReactNode } from 'react'

/** A small, safe markdown subset for a note's text, built from React elements (no raw HTML): headings, lists, fenced
 *  code, **bold**, `code` and [[wikilinks]] (buttons that open that note). */
const INLINE = /(\*\*[^*]+\*\*|`[^`\n]+`|\[\[[^\]]+\]\])/g

function inline(text: string, onLink: (target: string) => void, key: string): ReactNode[] {
  return text.split(INLINE).filter(Boolean).map((part, i) => {
    const k = `${key}-${i}`
    if (part.startsWith('**') && part.endsWith('**') && part.length > 4) return <strong key={k}>{part.slice(2, -2)}</strong>
    if (part.startsWith('`') && part.endsWith('`') && part.length > 2) return <code key={k} className="rounded bg-muted px-1 py-0.5 font-mono text-[0.85em] [overflow-wrap:anywhere]">{part.slice(1, -1)}</code>
    if (part.startsWith('[[') && part.endsWith(']]')) {
      const target = part.slice(2, -2).split(/[|#]/)[0].trim()
      const label = part.slice(2, -2).split('|').pop()!.trim()
      return <button key={k} type="button" className="font-medium text-primary underline-offset-2 hover:underline" onClick={() => onLink(target)}>{label}</button>
    }
    return part
  })
}

type Block = { kind: 'h'; level: number; text: string } | { kind: 'p'; text: string } | { kind: 'ul'; items: string[] } | { kind: 'ol'; items: string[] } | { kind: 'code'; text: string }

export function parseBlocks(md: string): Block[] {
  const out: Block[] = []
  const lines = md.replace(/\r\n/g, '\n').split('\n')
  for (let i = 0; i < lines.length; i++) {
    const line = lines[i]
    if (line.trim().startsWith('```')) {
      const code: string[] = []
      for (i++; i < lines.length && !lines[i].trim().startsWith('```'); i++) code.push(lines[i])
      out.push({ kind: 'code', text: code.join('\n') })
      continue
    }
    const h = /^(#{1,4})\s+(.*)$/.exec(line)
    if (h) { out.push({ kind: 'h', level: h[1].length, text: h[2] }); continue }
    const li = /^\s*([-*]|\d+\.)\s+(.*)$/.exec(line)
    if (li) {
      const kind: 'ol' | 'ul' = /\d/.test(li[1]) ? 'ol' : 'ul'
      const last = out[out.length - 1]
      if (last && last.kind === kind) last.items.push(li[2])
      else out.push({ kind, items: [li[2]] })
      continue
    }
    if (!line.trim()) continue
    const last = out[out.length - 1]
    if (last && last.kind === 'p') last.text += ` ${line.trim()}`
    else out.push({ kind: 'p', text: line.trim() })
  }
  return out
}

export function NoteMarkdown({ text, onLink, className = '' }: { text: string; onLink: (target: string) => void; className?: string }) {
  return (
    <div className={`min-w-0 space-y-2.5 text-sm [overflow-wrap:anywhere] leading-relaxed ${className}`}>
      {parseBlocks(text).map((b, i) => {
        const key = `b${i}`
        if (b.kind === 'h') return <p key={key} role="heading" aria-level={b.level + 1} className={b.level === 1 ? 'pt-1 text-base font-semibold' : 'pt-1 text-sm font-semibold'}>{inline(b.text, onLink, key)}</p>
        if (b.kind === 'code') return <pre key={key} className="max-w-full overflow-x-auto whitespace-pre rounded-md bg-muted p-3 font-mono text-xs [overflow-wrap:normal]">{b.text}</pre>
        if (b.kind === 'ul' || b.kind === 'ol') {
          const Tag = b.kind
          return <Tag key={key} className={`space-y-1 pl-5 ${b.kind === 'ul' ? 'list-disc' : 'list-decimal'}`}>{b.items.map((it, j) => <li key={j}>{inline(it, onLink, `${key}-${j}`)}</li>)}</Tag>
        }
        return <p key={key}>{inline(b.text, onLink, key)}</p>
      })}
    </div>
  )
}
