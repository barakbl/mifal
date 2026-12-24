// The versions of the option (#948): the newest first, each with its note; compare one with the current one, or restore it as a
// new version (no agent, no cost). Compare needs a wide screen: two frames are too small on a phone.
import { GitCompareIcon, GlobeIcon, RotateCcwIcon, Undo2Icon } from 'lucide-react'
import { useState } from 'react'
import { Button } from '@/components/ui/button'
import type { DesignVersion, PublishedDemo } from '@/lib/api/types'
import { formatCost } from '@/lib/format-run'
import { CompareView } from './CompareView'
import { sortVersions, versionLabel } from './versions'

export function VersionsCard({ number, option, versions, metas, editable, restoring, onRestore, published = [], unpublishing = false, onUnpublish }: {
  number: number; option: string; versions: string[]; metas: DesignVersion[]
  /** the design is open and no job runs: restoring is possible */
  editable: boolean; restoring: boolean; onRestore: (v: string) => void
  /** the published versions of the design: marked here, each with Unpublish */
  published?: PublishedDemo[]; unpublishing?: boolean; onUnpublish?: (v: string) => void
}) {
  const [confirm, setConfirm] = useState<string | null>(null)
  const [pair, setPair] = useState<[string, string] | null>(null)
  const ordered = sortVersions(versions).reverse()
  const latest = ordered[0]
  return (
    <section aria-label="Versions" id="versions" data-testid="versions-card" className="min-w-0 space-y-2.5 rounded-xl border bg-card p-3.5">
      <h2 className="text-sm font-semibold">Versions</h2>
      <ul className="space-y-1.5">
        {ordered.map((id) => {
          const m = metas.find((x) => x.id === id)
          const pub = published.find((p) => p.option === option && `v${p.version}` === id)
          return (
            <li key={id} data-testid={`version-${id}`} className="flex flex-wrap items-center gap-x-2 gap-y-1 text-sm">
              <span className="rounded-full border px-2 py-0.5 text-xs font-medium tabular-nums">{id}</span>
              <span data-testid="version-text" className="min-w-0 flex-1 basis-40 text-xs text-muted-foreground [overflow-wrap:anywhere]">
                {m ? m.summary || versionLabel(m) : ''}{m && m.kind !== 'restore' && m.cost_usd > 0 ? ` · ${formatCost(m.cost_usd)}` : ''}
              </span>
              <span data-testid="version-actions" className="flex min-w-0 max-w-full flex-wrap items-center gap-x-2 gap-y-1">
              {pub && (
                <span
                  data-testid={`published-${id}`} data-state={pub.removing ? 'removing' : pub.state}
                  className={`inline-flex items-center gap-1 rounded-full px-2 py-0.5 text-xs font-medium ${
                    pub.removing || pub.state === 'publishing' ? 'bg-muted text-muted-foreground'
                      : pub.state === 'failed' ? 'bg-status-fail/10 text-status-fail-text' : 'bg-brand/10 text-brand'
                  }`}
                >
                  <GlobeIcon className="size-3" aria-hidden />
                  {pub.removing ? 'Removing' : pub.state === 'live' ? 'Published' : pub.state === 'publishing' ? 'Publishing' : 'Publish failed'}
                </span>
              )}
              {pub && onUnpublish && !pub.removing && pub.state !== 'failed' && (
                confirm === id ? (
                  <span className="flex flex-wrap items-center gap-1.5" data-testid={`unpublish-confirm-${id}`}>
                    <span className="text-xs">Remove {id} from the site?</span>
                    <Button size="sm" variant="destructive" className="max-md:h-11" data-testid={`unpublish-yes-${id}`} disabled={unpublishing} onClick={() => { onUnpublish(id); setConfirm(null) }}>Unpublish</Button>
                    <Button size="sm" variant="ghost" className="max-md:h-11" onClick={() => setConfirm(null)}>Keep</Button>
                  </span>
                ) : (
                  <Button variant="ghost" size="sm" className="max-md:h-11" data-testid={`unpublish-${id}`} aria-label={`Unpublish ${id}`} disabled={unpublishing || pub.state === 'publishing'} onClick={() => setConfirm(id)}>
                    <Undo2Icon /> Unpublish
                  </Button>
                )
              )}
              {id === latest ? <span className="text-xs text-muted-foreground">current</span> : (
                <>
                  <Button
                    variant="ghost" size="sm" className="hidden md:inline-flex" data-testid={`compare-${id}`} aria-label={`Compare ${id} with ${latest}`}
                    aria-pressed={pair?.[0] === id} onClick={() => setPair(pair?.[0] === id ? null : [id, latest])}
                  >
                    <GitCompareIcon /> Compare
                  </Button>
                  <Button
                    variant="ghost" size="sm" className="max-md:h-11" data-testid={`restore-${id}`} aria-label={`Restore ${id}`}
                    disabled={!editable || restoring} onClick={() => onRestore(id)}
                  >
                    <RotateCcwIcon /> Restore
                  </Button>
                </>
              )}
              </span>
            </li>
          )
        })}
      </ul>
      {ordered.length > 1 && <p data-testid="no-compare-note" className="text-xs text-muted-foreground md:hidden">Comparing versions side by side needs a wider screen.</p>}
      {pair && (
        <div className="hidden md:block">
          <CompareView number={number} option={option} versions={versions} metas={metas} left={pair[0]} right={pair[1]} onChange={(l, r) => setPair([l, r])} />
        </div>
      )}
    </section>
  )
}
