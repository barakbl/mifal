import { useState } from 'react'
import { FlameIcon, HistoryIcon, PencilIcon } from 'lucide-react'
import { Button } from '@/components/ui/button'
import { Textarea } from '@/components/ui/textarea'
import type { Idea } from '@/lib/api/types'
import { cn } from '@/lib/utils'
import { useBriefVersions, useRestoreBrief, useSaveBrief } from '../hooks'
import { BriefHistory, byLabel } from './BriefHistory'
import { composeBrief, parseBrief, type Section } from './briefLib'
import { Card } from './Card'
import { noteDate } from './NotesSection'
import { SECTION_BTN } from './touch'

/** A part's text: lines that start with "- " are a bullet list, the rest are paragraphs. */
function PartText({ text }: { text: string }) {
  const lines = text.split('\n')
  return (
    <div className="flex flex-col gap-1 text-sm break-words">
      {lines.map((l, i) => (/^\s*[-*]\s+/.test(l)
        ? <p key={i} className="flex gap-2"><span aria-hidden>•</span><span>{l.replace(/^\s*[-*]\s+/, '')}</span></p>
        : <p key={i} className="whitespace-pre-wrap">{l}</p>))}
    </div>
  )
}

export interface HistoryRequest { n: number; from?: number; to?: number }

/** The brief: a bar at each of its six parts ("Not covered yet." when empty, "updated" on the parts the last grill or review
 *  changed), the version it is at, Edit (saves a new version by you) and History, which opens inside the card. */
export function BriefSection({ idea, className, historyRequest }: { idea: Idea; className?: string; historyRequest?: HistoryRequest }) {
  const [mode, setMode] = useState<'view' | 'edit' | 'history'>('view')
  const [range, setRange] = useState<{ from: number; to: number } | undefined>(undefined)
  const [seen, setSeen] = useState(historyRequest?.n ?? 0)
  if (historyRequest && historyRequest.n !== seen) { // the grill's "Compare" opens the history
    setSeen(historyRequest.n)
    setRange(historyRequest.from && historyRequest.to ? { from: historyRequest.from, to: historyRequest.to } : undefined)
    setMode('history')
  }
  const [draft, setDraft] = useState<Section[]>([])
  const versions = useBriefVersions(idea.id, idea.brief_versions > 0, idea.brief_versions)
  const save = useSaveBrief(idea.id)
  const restore = useRestoreBrief(idea.id)
  const list = versions.data?.versions ?? []
  const latest = list.at(-1)
  const before = list.at(-2)
  const hasBrief = idea.brief.trim().length > 0
  const sections = parseBrief(idea.brief)
  const edit = () => { setDraft(parseBrief(idea.brief)); setMode('edit') }
  const next = idea.brief_versions + 1
  const changed = composeBrief(draft).trim() !== idea.brief.trim()
  // the parts the latest version changed, when a grill, a review or a chat edit made it
  const aiMade = !!latest && !!before && ['grill', 'review', 'chat'].includes(latest.by)
  const updated = new Set(aiMade ? parseBrief(latest.text).filter((s, i) => s.text !== (parseBrief(before.text)[i]?.text ?? '')).map((s) => s.heading) : [])
  const openHistory = (from?: number, to?: number) => { setRange(from && to ? { from, to } : undefined); setMode('history') }

  return (
    <Card
      testId="idea-brief"
      id="brief-h"
      title="The brief"
      className={className}
      sub={latest && (
        <span data-testid="brief-version" data-by={latest.by} className={cn('rounded-full border bg-background px-2 py-0.5 text-xs', latest.by === 'you' && 'border-violet-300 bg-violet-50 text-violet-900 dark:bg-violet-950/40 dark:text-violet-100')}>
          v{latest.version} · {noteDate(latest.created_at).split(',')[0]} · {byLabel(latest.by).toLowerCase()}
        </span>
      )}
      action={hasBrief && mode !== 'edit' && (
        <>
          <Button type="button" variant="ghost" className={SECTION_BTN} aria-pressed={mode === 'history'} onClick={() => (mode === 'history' ? setMode('view') : openHistory())}><HistoryIcon aria-hidden />History</Button>
          <Button type="button" variant="ghost" className={SECTION_BTN} onClick={edit}><PencilIcon aria-hidden />Edit</Button>
        </>
      )}
    >
      {mode === 'edit' ? (
        <form
          className="flex flex-col gap-3"
          onSubmit={(e) => { e.preventDefault(); save.mutate(composeBrief(draft), { onSuccess: () => setMode('view') }) }}
        >
          {draft.map((s, i) => (
            <label key={s.heading} className="flex flex-col gap-1 text-sm font-medium">
              {s.heading}
              <Textarea
                value={s.text}
                rows={i === 0 || i === 2 ? 4 : 3}
                onChange={(e) => setDraft((d) => d.map((x, j) => (j === i ? { ...x, text: e.target.value } : x)))}
                className="text-base font-normal md:text-sm"
              />
            </label>
          ))}
          {save.error && <p role="alert" className="text-sm text-destructive">{save.error.message}</p>}
          <div className="flex flex-wrap gap-2">
            <Button type="submit" className={SECTION_BTN} disabled={!changed || save.isPending}>Save as v{next}</Button>
            <Button type="button" variant="ghost" className={SECTION_BTN} onClick={() => setMode('view')}>Cancel</Button>
          </div>
        </form>
      ) : mode === 'history' && list.length > 0 ? (
        <BriefHistory
          key={`${list.length}-${range?.from}-${range?.to}`}
          versions={list}
          current={latest?.version ?? 0}
          busy={restore.isPending}
          initial={range}
          onRestore={(v) => restore.mutate(v, { onSuccess: () => setMode('view') })}
          onClose={() => setMode('view')}
        />
      ) : hasBrief ? (
        <div className="flex flex-col gap-3">
          {aiMade && latest && before && (
            <p data-testid="brief-updated" className="flex flex-wrap items-center gap-2 rounded-lg bg-emerald-100 px-3 py-2 text-sm text-emerald-950 dark:bg-emerald-500/15 dark:text-emerald-100">
              <FlameIcon className="size-4" aria-hidden />{byLabel(latest.by)} ·{' '}
              <button type="button" onClick={() => openHistory(1, latest.version)} className="font-medium text-blue-700 underline-offset-2 hover:underline max-md:min-h-11 dark:text-blue-300">Compare with v1</button>
            </p>
          )}
          {sections.map((s) => (
            <div key={s.heading} data-testid="brief-part" data-updated={updated.has(s.heading) || undefined} className={cn('rounded-r-md border-l-[3px] py-1.5 pl-3', updated.has(s.heading) ? 'border-emerald-600 bg-emerald-50 dark:border-emerald-400 dark:bg-emerald-500/10' : 'border-border')}>
              <h3 className="mb-0.5 flex items-center gap-2 text-xs font-semibold tracking-wider text-muted-foreground uppercase">
                {s.heading}
                {updated.has(s.heading) && <span className="rounded-full bg-emerald-100 px-1.5 text-[11px] font-medium tracking-normal text-emerald-800 normal-case dark:bg-emerald-500/20 dark:text-emerald-200">updated</span>}
              </h3>
              {s.text ? <PartText text={s.text} /> : <p className="text-sm text-muted-foreground">Not covered yet.</p>}
            </div>
          ))}
        </div>
      ) : (
        <div data-testid="brief-empty" className="rounded-lg border border-dashed p-4 text-sm">
          <p><strong>No brief yet.</strong> It is a one-line Spark. A brief appears when you grill, review or chat about it, or write one yourself.</p>
          <Button type="button" variant="outline" className={`${SECTION_BTN} mt-3`} onClick={edit}>Write it myself</Button>
        </div>
      )}
    </Card>
  )
}
