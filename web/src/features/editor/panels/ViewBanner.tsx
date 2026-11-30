import { useState } from 'react'
import { ArrowLeft, ChevronDown, GitCompare, Loader2, Power, RotateCcw } from 'lucide-react'
import { Button } from '@/components/ui/button'
import { cn } from '@/lib/utils'
import { useEditorActions } from '../actions'
import { useEditor, useView } from '../lib/context'
import { fieldLabel, type DiffMark, type GraphDiff } from '../lib/diff'
import { formatRelative } from '../lib/hooks'
import { usePersistence } from '../persistence'

const MARK_TEXT: Record<DiffMark, string> = { added: 'text-status-ok-text', removed: 'text-destructive', changed: 'text-status-warn-text', moved: 'text-status-warn-text' }
const MARK_DOT: Record<DiffMark, string> = { added: 'bg-status-ok', removed: 'bg-destructive', changed: 'bg-status-warn', moved: 'bg-status-warn/60' }

/** Banner shown while a published version is open read-only: what it is, plus Activate / Restore / Compare / Back. */
export function ViewBanner() {
  const p = usePersistence()
  const { version, diff, compare } = useView()
  const [listOpen, setListOpen] = useState(false)
  if (version == null) return null
  const info = p.detail.versions.find((v) => v.version === version)
  const isActive = p.activeVersion === version
  const canCompare = compare.baseVersion != null

  return (
    <div role="region" aria-label={`Viewing v${version}`} data-testid="view-banner" className="shrink-0 border-b bg-muted/60">
      <div className="flex flex-wrap items-center gap-x-3 gap-y-2 px-3 py-2 text-sm">
        <span className="min-w-0 flex-1 basis-56">
          <strong data-testid="view-banner-title" className="font-medium">Viewing v{version} (read-only)</strong>
          <span className="ml-2 text-xs text-muted-foreground">
            {isActive && 'Active · '}
            {info ? formatRelative(info.created_at) : ''}
            {info?.note ? ` · ${info.note}` : ''}
          </span>
        </span>
        <div className="flex flex-wrap items-center gap-2">
          {!isActive && (
            <Button
              size="sm"
              data-testid="activate-version"
              className="max-md:h-10 max-md:px-3"
              disabled={p.activating}
              onClick={() => void p.activateVersion(version)}
            >
              {p.activating ? <Loader2 className="animate-spin" /> : <Power />} Activate v{version}
            </Button>
          )}
          <Button
            size="sm"
            variant="outline"
            data-testid="restore-version"
            className="max-md:h-10 max-md:px-3"
            disabled={p.restoring}
            onClick={() => p.requestRestore(version)}
          >
            <RotateCcw /> Restore to draft
          </Button>
          {canCompare && (
            <Button
              size="sm"
              variant={compare.on ? 'secondary' : 'outline'}
              data-testid="compare-toggle"
              aria-pressed={compare.on}
              className="max-md:h-10 max-md:px-3"
              onClick={compare.toggle}
            >
              <GitCompare /> Compare with active
            </Button>
          )}
          <Button size="sm" variant="ghost" data-testid="back-to-draft" className="max-md:h-10 max-md:px-3" onClick={p.backToDraft}>
            <ArrowLeft /> Back to draft
          </Button>
        </div>
      </div>

      {compare.on && (
        <div className="border-t px-3 py-2" data-testid="compare-panel">
          {compare.loading || !diff ? (
            <p className="flex items-center gap-2 text-xs text-muted-foreground"><Loader2 className="size-3.5 animate-spin" /> Loading v{compare.baseVersion}…</p>
          ) : (
            <>
              <button
                type="button"
                aria-expanded={listOpen}
                aria-controls="compare-list"
                data-testid="compare-summary"
                onClick={() => setListOpen((o) => !o)}
                className="flex min-h-9 w-full items-center gap-2 rounded-md text-left text-xs outline-none focus-visible:ring-3 focus-visible:ring-ring/50"
              >
                <span className="text-muted-foreground">v{version} vs active v{compare.baseVersion}:</span>
                <DiffSummary diff={diff} />
                <ChevronDown className={cn('ml-auto size-4 shrink-0 text-muted-foreground transition-transform', listOpen && 'rotate-180')} aria-hidden />
              </button>
              {listOpen && <DiffList id="compare-list" diff={diff} />}
            </>
          )}
        </div>
      )}
    </div>
  )
}

function Pill({ mark, n, label }: { mark: DiffMark; n: number; label: string }) {
  if (!n) return null
  return (
    <span className={cn('inline-flex items-center gap-1 font-medium tabular-nums', MARK_TEXT[mark])}>
      <span aria-hidden className={cn('size-2 rounded-full', MARK_DOT[mark])} />
      {n} {label}
    </span>
  )
}

function DiffSummary({ diff }: { diff: GraphDiff }) {
  if (diff.empty) return <span className="font-medium">identical</span>
  const e = diff.edges
  return (
    <span className="flex min-w-0 flex-wrap items-center gap-x-3 gap-y-0.5">
      <Pill mark="added" n={diff.nodes.added.length + e.added.length} label="added" />
      <Pill mark="removed" n={diff.nodes.removed.length + e.removed.length} label="removed" />
      <Pill mark="changed" n={diff.nodes.changed.length + e.changed.length} label="changed" />
      <Pill mark="moved" n={diff.nodes.moved.length} label="moved" />
    </span>
  )
}

function DiffList({ id, diff }: { id: string; diff: GraphDiff }) {
  const actions = useEditorActions()
  const graph = useEditor((s) => s.graph)
  const nodeName = (n: { name: string }) => n.name || 'Unnamed'
  const edgeName = (e: { source: string; target: string; outcome: string }) => {
    const nm = (nid: string) => [...graph.nodes, ...diff.nodes.removed].find((n) => n.id === nid)?.name ?? nid
    return `${nm(e.source)} → ${nm(e.target)} (${e.outcome})`
  }
  const sections: { title: string; rows: { key: string; mark: DiffMark; text: string; detail?: string; focus?: { nodeId?: string; edgeId?: string } }[] }[] = [
    {
      title: 'Nodes',
      rows: [
        ...diff.nodes.added.map((n) => ({ key: `na-${n.id}`, mark: 'added' as const, text: nodeName(n), detail: n.type, focus: { nodeId: n.id } })),
        ...diff.nodes.removed.map((n) => ({ key: `nr-${n.id}`, mark: 'removed' as const, text: nodeName(n), detail: n.type })),
        ...diff.nodes.changed.map((c) => ({ key: `nc-${c.id}`, mark: 'changed' as const, text: nodeName(c.after), detail: c.fields.map(fieldLabel).join(', '), focus: { nodeId: c.id } })),
        ...diff.nodes.moved.map((m) => ({ key: `nm-${m.id}`, mark: 'moved' as const, text: nodeName(m.after), detail: 'moved', focus: { nodeId: m.id } })),
      ],
    },
    {
      title: 'Connections',
      rows: [
        ...diff.edges.added.map((e) => ({ key: `ea-${e.id}`, mark: 'added' as const, text: edgeName(e), focus: { edgeId: e.id } })),
        ...diff.edges.removed.map((e) => ({ key: `er-${e.id}`, mark: 'removed' as const, text: edgeName(e) })),
        ...diff.edges.changed.map((c) => ({ key: `ec-${c.id}`, mark: 'changed' as const, text: edgeName(c.after), detail: c.fields.map(fieldLabel).join(', '), focus: { edgeId: c.id } })),
      ],
    },
  ]
  if (diff.empty) return <p id={id} className="py-2 text-xs text-muted-foreground">No differences.</p>
  return (
    <div id={id} data-testid="compare-list" className="mt-1 grid max-h-[min(34dvh,16rem)] gap-3 overflow-y-auto pb-1">
      {sections.filter((s) => s.rows.length).map((s) => (
        <section key={s.title}>
          <h3 className="mb-1 text-[11px] font-medium tracking-wide text-muted-foreground uppercase">{s.title}</h3>
          <ul className="divide-y rounded-lg border bg-background">
            {s.rows.map((r) => {
              const inner = (
                <>
                  <span aria-hidden className={cn('mt-1.5 size-2 shrink-0 rounded-full', MARK_DOT[r.mark])} />
                  <span className="min-w-0 flex-1 text-sm">
                    <span className={cn('mr-1.5 text-xs font-medium capitalize', MARK_TEXT[r.mark])}>{r.mark}</span>
                    <span className="break-words">{r.text}</span>
                    {r.detail && <span className="ml-1.5 text-xs text-muted-foreground">{r.detail}</span>}
                  </span>
                </>
              )
              return (
                <li key={r.key} data-testid="compare-row" data-mark={r.mark}>
                  {r.focus ? (
                    <button type="button" onClick={() => actions.focusIssue(r.focus!)} className="flex min-h-10 w-full items-start gap-2 px-3 py-2 text-left outline-none hover:bg-muted focus-visible:bg-muted">
                      {inner}
                    </button>
                  ) : (
                    <div className="flex min-h-10 items-start gap-2 px-3 py-2">{inner}</div>
                  )}
                </li>
              )
            })}
          </ul>
        </section>
      ))}
    </div>
  )
}
