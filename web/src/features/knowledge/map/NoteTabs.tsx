import type { ReactNode } from 'react'
import { FileTextIcon, GitCommitHorizontalIcon, LinkIcon } from 'lucide-react'
import { cn } from '@/lib/utils'
import type { BrainNoteDetail, BrainNoteRelated } from '@/lib/api/types'
import { Button } from '@/components/ui/button'
import { useFillerOn } from '../hooks'
import { NoteMarkdown } from './NoteMarkdown'

export const dayOf = (iso: string | null | undefined) => (iso ? iso.slice(0, 10) : '—')
export function when(iso: string | null | undefined): string {
  if (!iso) return 'never'
  const t = Date.parse(iso)
  if (Number.isNaN(t)) return dayOf(iso)
  const days = Math.floor((Date.now() - t) / 86_400_000)
  return days <= 0 ? 'today' : days === 1 ? 'yesterday' : days < 60 ? `${days} days ago` : dayOf(iso)
}

const muted = (text: string) => <p className="text-xs text-muted-foreground">{text}</p>
function Section({ title, hint, children }: { title: ReactNode; hint?: ReactNode; children: ReactNode }) {
  return (
    <section className="grid grid-cols-[minmax(0,1fr)] gap-2">
      <h4 className="flex items-center gap-1.5 text-xs font-semibold uppercase tracking-wide text-muted-foreground">{title}{hint != null && <span className="font-normal normal-case tracking-normal">· {hint}</span>}</h4>
      {children}
    </section>
  )
}
function Pill({ children, className }: { children: ReactNode; className?: string }) {
  return <span className={cn('inline-flex max-w-full min-w-0 items-center rounded-full border px-2 py-0.5 text-[11px] font-medium [overflow-wrap:anywhere]', className)}>{children}</span>
}

export function OverviewTab({ d, onFull }: { d: BrainNoteDetail; onFull: () => void }) {
  const n = d.note
  const added = d.history.length ? dayOf(d.history[d.history.length - 1].date) : '—'
  const facts: [string, ReactNode][] = [
    ['Added', added], ['Updated', dayOf(n.updated)],
    ['Verified', n.verified ? <>{dayOf(n.verified)}{n.stale && <span className="text-amber-600 dark:text-amber-400"> (stale)</span>}</> : 'never'],
    ['Last confirmed', n.last_confirmed ? <>{dayOf(n.last_confirmed)}{n.confirmed_commit && <> · <code className="font-mono text-xs">{n.confirmed_commit}</code></>}</> : '—'],
    ['Kind', n.kind || 'unclassified'], ['Visible to', n.team ? 'Team' : 'Only you'], ['Last used', when(n.last_used)],
  ]
  const preview = d.body_md.split('\n').slice(0, 14).join('\n')
  return (
    <div className="grid grid-cols-[minmax(0,1fr)] gap-5" data-testid="note-overview">
      <p className="text-sm">{n.summary || <span className="text-muted-foreground">No summary yet.</span>}</p>
      <div className="grid grid-cols-[repeat(auto-fit,minmax(min(100%,14rem),1fr))] gap-3">
        <div className="grid min-w-0 grid-cols-[minmax(0,1fr)] content-start gap-2 rounded-xl border bg-muted/40 p-3">
          <h4 className="text-xs font-semibold">Why it was added</h4>
          <p className="text-sm [overflow-wrap:anywhere]">{d.why || <span className="text-muted-foreground">The librarian gave no reason.</span>}</p>
          {d.trigger && <Pill className="w-fit">trigger: {d.trigger}</Pill>}
        </div>
        <div className="grid min-w-0 grid-cols-[minmax(0,1fr)] content-start gap-2 rounded-xl border bg-muted/40 p-3">
          <h4 className="text-xs font-semibold">What it solves</h4>
          <p className="text-sm [overflow-wrap:anywhere]">{d.solves || <span className="text-muted-foreground">Not stated.</span>}</p>
          {d.runs > 0 && <Pill className="w-fit">reported by {d.runs} run{d.runs > 1 ? 's' : ''}</Pill>}
        </div>
      </div>
      <dl className="grid grid-cols-[repeat(2,minmax(0,1fr))] gap-x-4 gap-y-2.5 text-sm">
        {facts.map(([k, v]) => <div key={k} className="min-w-0"><dt className="text-xs text-muted-foreground">{k}</dt><dd className="[overflow-wrap:anywhere]">{v}</dd></div>)}
      </dl>
      <Section title="Sources" hint="raw runs" >
        {n.sources.length ? <div className="flex flex-wrap gap-1.5" id="note-sources" data-testid="note-sources">{n.sources.map((s) => <Pill key={s} className="font-mono"><FileTextIcon className="mr-1 size-3 shrink-0" />{s}</Pill>)}</div> : muted('No source runs are recorded.')}
      </Section>
      {d.evidence.length > 0 && <Section title="Evidence"><ul className="grid gap-1">{d.evidence.map((e) => <li key={e} className="rounded-md bg-muted/60 [overflow-wrap:anywhere] px-2 py-1 font-mono text-xs">{e}</li>)}</ul></Section>}
      <Section title="Code paths cited">
        {d.paths.length ? <ul className="grid gap-1">{d.paths.map((p) => <li key={p} className="flex items-center gap-1.5 font-mono text-xs [overflow-wrap:anywhere]"><FileTextIcon className="size-3 shrink-0 text-muted-foreground" />{p}</li>)}</ul> : muted('This note cites no code paths.')}
      </Section>
      <Section title="Note text">
        <div className="min-w-0 rounded-xl border bg-muted/30 p-3"><NoteMarkdown text={preview} onLink={() => undefined} /></div>
        <button type="button" onClick={onFull} className="inline-flex h-9 w-fit items-center gap-1.5 rounded-lg border px-3 text-sm font-medium hover:bg-muted max-md:h-11"><FileTextIcon className="size-4" />Read the full note</button>
      </Section>
    </div>
  )
}

const HOW_TONE: Record<string, string> = { opened: 'border-sky-500/40 text-sky-700 dark:text-sky-300', cited: 'border-emerald-500/40 text-emerald-700 dark:text-emerald-300', shown: 'border-border text-muted-foreground', inlined: 'border-violet-500/40 text-violet-700 dark:text-violet-300' }

/** A note that stopped being used as filler (docs/brain.md §12): the day, and the owner's switch. */
function FillerOff({ id, since }: { id: string; since: string }) {
  const fill = useFillerOn()
  return (
    <div data-testid="note-filler-off" className="flex flex-wrap items-center gap-2 rounded-xl border border-dashed p-3 text-sm">
      <span>Not used as filler since {since}</span>
      <Button type="button" size="sm" variant="outline" className="max-md:h-11" data-testid="note-filler-on" disabled={fill.isPending} onClick={() => fill.mutate(id)}>
        Turn filler back on
      </Button>
    </div>
  )
}

export function UsageTab({ d }: { d: BrainNoteDetail }) {
  const n = d.note
  const tiles: [string, number, string][] = [['Shown', n.shown, 'in briefings'], ['Delivered', n.delivered, `in a prompt, ${n.relevant} matched`], ['Opened', n.opened, 'read in full'], ['Cited', n.cited, 'in a step result'], ['Inlined', n.inlined, 'pasted in a prompt']]
  return (
    <div className="grid grid-cols-[minmax(0,1fr)] gap-4" data-testid="note-usage">
      <div className="grid grid-cols-[repeat(2,minmax(0,1fr))] gap-2 sm:grid-cols-5">
        {tiles.map(([k, v, sub]) => (
          <div key={k} className="grid gap-0.5 rounded-xl border p-3"><span className="text-xs text-muted-foreground">{k}</span><span className="text-xl font-semibold tabular-nums">{v}</span><span className="text-[11px] text-muted-foreground">{sub}</span></div>
        ))}
      </div>
      {n.last_delivered && muted(`Last delivered ${when(n.last_delivered)} (${dayOf(n.last_delivered)})`)}
      {n.filler_off_since && <FillerOff id={n.id} since={n.filler_off_since} />}
      {muted(`Last used ${when(n.last_used)}${n.last_used ? ` (${dayOf(n.last_used)})` : ''} · from the steps’ brain.json`)}
      {d.uses.length === 0 ? (
        <div className="grid gap-1 rounded-xl border border-dashed p-4 text-sm"><strong>No agent has opened this note yet</strong><span className="text-muted-foreground">It was shown {n.shown} time{n.shown === 1 ? '' : 's'} in briefings. If it stays unopened it may need a clearer title.</span></div>
      ) : (
        <div className="overflow-x-auto rounded-xl border">
          <table className="w-full text-left text-sm">
            <thead className="bg-muted/50 text-xs text-muted-foreground"><tr><th className="px-3 py-2 font-medium">Ticket</th><th className="px-3 py-2 font-medium">Run · step</th><th className="px-3 py-2 font-medium">Agent</th><th className="px-3 py-2 font-medium">How</th><th className="px-3 py-2 font-medium">When</th></tr></thead>
            <tbody>
              {d.uses.map((u) => (
                <tr key={`${u.ticket}-${u.run}-${u.step}-${u.how}`} className="border-t">
                  <td className="px-3 py-2">#{u.ticket}</td>
                  <td className="whitespace-nowrap px-3 py-2 font-mono text-xs">{u.run} · {u.step}</td>
                  <td className="px-3 py-2">{u.role}</td>
                  <td className="px-3 py-2"><Pill className={HOW_TONE[u.how]}>{u.how}</Pill></td>
                  <td className="whitespace-nowrap px-3 py-2 text-muted-foreground">{when(u.at)}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
    </div>
  )
}

const RC_TONE: Record<string, string> = { confirmed: 'border-emerald-500/40 text-emerald-700 dark:text-emerald-300', rewrite: 'border-amber-500/40 text-amber-700 dark:text-amber-300', retire: 'border-red-500/40 text-red-700 dark:text-red-300' }

export function Diff({ text }: { text: string }) {
  return (
    <pre className="max-h-72 max-w-full overflow-auto rounded-md bg-muted/50 py-2 font-mono text-[11px] leading-snug">
      {text.split('\n').map((l, i) => (
        <span key={i} className={cn('block whitespace-pre px-3', l.startsWith('@@') && 'bg-sky-500/10 text-sky-700 dark:text-sky-300', l.startsWith('+') && !l.startsWith('+++') && 'bg-emerald-500/15 text-emerald-800 dark:text-emerald-300', l.startsWith('-') && !l.startsWith('---') && 'bg-red-500/15 text-red-800 dark:text-red-300')}>{l || ' '}</span>
      ))}
    </pre>
  )
}

export function HistoryTab({ d }: { d: BrainNoteDetail }) {
  return (
    <div className="grid grid-cols-[minmax(0,1fr)] gap-5" data-testid="note-history">
      <Section title="Re-check results">
        {d.rechecks.length ? (
          <ul className="grid gap-1.5">{d.rechecks.map((r, i) => (
            <li key={i} className="flex flex-wrap items-center gap-2 text-sm"><Pill className={RC_TONE[r.result]}>{r.result || 'unknown'}</Pill><span>{dayOf(r.date)}{r.commit && <> · <code className="font-mono text-xs">{r.commit}</code></>}</span><span className="min-w-0 text-xs text-muted-foreground [overflow-wrap:anywhere]">{r.reason}</span></li>
          ))}</ul>
        ) : muted('Never re-checked.')}
      </Section>
      <Section title="Versions" hint="git">
        {d.history.length ? (
          <ol className="grid gap-3">{d.history.map((v, i) => (
            <li key={v.commit} className="grid min-w-0 grid-cols-[minmax(0,1fr)] gap-1.5 border-l-2 pl-3">
              <div className="flex flex-wrap items-center gap-2 text-sm"><GitCommitHorizontalIcon className="size-4 text-muted-foreground" /><code className="font-mono text-xs">{v.commit}</code><span className="text-muted-foreground">{dayOf(v.date)}</span></div>
              <p className="text-sm [overflow-wrap:anywhere]">{v.msg}</p>
              <details open={i === 0}><summary className="cursor-pointer text-xs text-muted-foreground">Diff</summary><div className="mt-1.5"><Diff text={v.diff} /></div></details>
            </li>
          ))}</ol>
        ) : muted('No versions in git yet.')}
      </Section>
      <Section title="log.md">
        {d.log.length ? <ul className="grid gap-1 font-mono text-xs">{d.log.map((l, i) => <li key={i} className="[overflow-wrap:anywhere]">{l}</li>)}</ul> : muted('The log does not mention this note.')}
      </Section>
    </div>
  )
}

export function LinksTab({ d, titles, onOpen }: { d: BrainNoteDetail; titles: Record<string, string>; onOpen: (id: string) => void }) {
  const ref = (id: string, label?: string, key = id) => (
    <button key={key} type="button" onClick={() => onOpen(id)} className="flex min-h-9 w-full items-center justify-between gap-2 rounded-lg border px-3 py-1.5 text-left text-sm hover:bg-muted max-md:min-h-11">
      <span className="min-w-0 [overflow-wrap:anywhere]">{titles[id] || id}</span>{label && <span className="shrink-0 text-xs text-muted-foreground">{label}</span>}
    </button>
  )
  const list = (items: ReactNode[]) => (items.length ? <div className="grid gap-1.5">{items}</div> : muted('None.'))
  const rel = (rs: BrainNoteRelated[], label: (r: BrainNoteRelated) => string) => list(rs.map((r) => ref(r.id, label(r))))
  const out = d.links_out.filter((l) => !l.broken)
  return (
    <div className="grid grid-cols-[minmax(0,1fr)] gap-5" data-testid="note-links">
      <Section title={<><LinkIcon className="size-3.5" />Links out <span className="font-normal">{out.length}</span></>}>{list(out.map((l) => ref(l.dst)))}</Section>
      <Section title={<>Links in <span className="font-normal">{d.links_in.length}</span></>}>{list(d.links_in.map((l) => ref(l.src)))}</Section>
      {d.broken.length > 0 && (
        <Section title={<span className="text-destructive">Broken or ambiguous</span>}>
          <ul className="grid gap-1">{d.broken.map((b) => <li key={b} className="font-mono text-xs [overflow-wrap:anywhere]">{b.replace(/^\?/, '')} <span className="font-sans text-muted-foreground">no such note</span></li>)}</ul>
        </Section>
      )}
      <Section title="Used together">{rel(d.together, (r) => `${r.weight}× together`)}</Section>
      <Section title="Same source run">{rel(d.same_source, (r) => r.label)}</Section>
      <Section title="Same code paths">{rel(d.same_paths, (r) => r.label)}</Section>
    </div>
  )
}

export function FullText({ d, onBack, onLink }: { d: BrainNoteDetail; onBack: () => void; onLink: (t: string) => void }) {
  return (
    <div className="grid grid-cols-[minmax(0,1fr)] gap-3" data-testid="note-full-text">
      <div className="flex flex-wrap items-center gap-2">
        <button type="button" onClick={onBack} className="inline-flex h-9 items-center gap-1.5 rounded-lg px-2 text-sm font-medium hover:bg-muted max-md:h-11">← Back to Overview</button>
        <span className="min-w-0 text-xs text-muted-foreground [overflow-wrap:anywhere]">Rendered from {d.note.path}</span>
      </div>
      <article className="min-w-0 rounded-xl border p-4"><NoteMarkdown text={d.body_md} onLink={onLink} /></article>
    </div>
  )
}
