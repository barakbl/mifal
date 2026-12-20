import { useState } from 'react'
import { HistoryIcon, PencilIcon } from 'lucide-react'
import { Button } from '@/components/ui/button'
import { Textarea } from '@/components/ui/textarea'
import type { Idea } from '@/lib/api/types'
import { cn } from '@/lib/utils'
import { useBriefVersions, useRestoreBrief, useSaveBrief } from '../hooks'
import { BriefHistory, byLabel } from './BriefHistory'
import { composeBrief, parseBrief, type Section } from './briefLib'
import { SECTION_BTN } from './touch'

/** The brief: its six sections, the version it is at and who wrote it, Edit (saves a new version by you) and History. */
export function BriefSection({ idea, className, historyRequest = 0 }: { idea: Idea; className?: string; historyRequest?: number }) {
  const [mode, setMode] = useState<'view' | 'edit' | 'history'>('view')
  const [seen, setSeen] = useState(historyRequest)
  if (historyRequest !== seen) { setSeen(historyRequest); setMode('history') } // the grill's "Compare" opens the history
  const [draft, setDraft] = useState<Section[]>([])
  const versions = useBriefVersions(idea.id, idea.brief_versions > 0, idea.brief_versions)
  const save = useSaveBrief(idea.id)
  const restore = useRestoreBrief(idea.id)
  const list = versions.data?.versions ?? []
  const latest = list.at(-1)
  const hasBrief = idea.brief.trim().length > 0
  const sections = parseBrief(idea.brief)
  const edit = () => { setDraft(parseBrief(idea.brief)); setMode('edit') }
  const next = idea.brief_versions + 1
  const changed = composeBrief(draft).trim() !== idea.brief.trim()

  return (
    <section data-testid="idea-brief" aria-labelledby="brief-h" className={className}>
      <div className="mb-2 flex flex-wrap items-center gap-2">
        <h2 id="brief-h" className="text-base font-semibold">The brief</h2>
        {latest && (
          <span data-testid="brief-version" data-by={latest.by} className={cn('rounded-full border px-2 py-0.5 text-xs', latest.by === 'you' && 'border-violet-300 bg-violet-50 text-violet-900 dark:bg-violet-950/40 dark:text-violet-100')}>
            v{latest.version} · {byLabel(latest.by)}
          </span>
        )}
        {hasBrief && mode !== 'edit' && (
          <span className="ml-auto flex gap-1">
            <Button type="button" variant="ghost" className={SECTION_BTN} aria-pressed={mode === 'history'} onClick={() => setMode(mode === 'history' ? 'view' : 'history')}><HistoryIcon aria-hidden />History</Button>
            <Button type="button" variant="ghost" className={SECTION_BTN} onClick={edit}><PencilIcon aria-hidden />Edit</Button>
          </span>
        )}
      </div>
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
      ) : hasBrief ? (
        <>
          <div className="flex flex-col gap-3">
            {sections.filter((s) => s.text).map((s) => (
              <div key={s.heading}>
                <h3 className="text-sm font-medium text-muted-foreground">{s.heading}</h3>
                <p className="text-sm break-words whitespace-pre-wrap">{s.text}</p>
              </div>
            ))}
          </div>
          {mode === 'history' && list.length > 0 && (
            <BriefHistory
              key={list.length}
              versions={list}
              current={latest?.version ?? 0}
              busy={restore.isPending}
              onRestore={(v) => restore.mutate(v, { onSuccess: () => setMode('view') })}
              onClose={() => setMode('view')}
            />
          )}
        </>
      ) : (
        <div data-testid="brief-empty" className="rounded-lg border border-dashed p-4 text-sm">
          <p><strong>No brief yet.</strong> It is a one-line Spark. A brief appears when you grill, review or chat about it, or write one yourself.</p>
          <Button type="button" variant="outline" className={`${SECTION_BTN} mt-3`} onClick={edit}>Write it myself</Button>
        </div>
      )}
    </section>
  )
}
