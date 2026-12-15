// The versions of the option (#948): the newest first, each with its note; compare one with the current one, or restore it as a
// new version (no agent, no cost). Compare needs a wide screen: two frames are too small on a phone.
import { GitCompareIcon, RotateCcwIcon } from 'lucide-react'
import { useState } from 'react'
import { Button } from '@/components/ui/button'
import type { DesignVersion } from '@/lib/api/types'
import { formatCost } from '@/lib/format-run'
import { CompareView } from './CompareView'
import { sortVersions, versionLabel } from './versions'

export function VersionsCard({ number, option, versions, metas, editable, restoring, onRestore }: {
  number: number; option: string; versions: string[]; metas: DesignVersion[]
  /** the design is open and no job runs: restoring is possible */
  editable: boolean; restoring: boolean; onRestore: (v: string) => void
}) {
  const [pair, setPair] = useState<[string, string] | null>(null)
  const ordered = sortVersions(versions).reverse()
  const latest = ordered[0]
  return (
    <section aria-label="Versions" id="versions" data-testid="versions-card" className="min-w-0 space-y-2.5 rounded-xl border bg-card p-3.5">
      <h2 className="text-sm font-semibold">Versions</h2>
      <ul className="space-y-1.5">
        {ordered.map((id) => {
          const m = metas.find((x) => x.id === id)
          return (
            <li key={id} data-testid={`version-${id}`} className="flex flex-wrap items-center gap-x-2 gap-y-1 text-sm">
              <span className="rounded-full border px-2 py-0.5 text-xs font-medium tabular-nums">{id}</span>
              <span className="min-w-0 flex-1 break-words text-xs text-muted-foreground [overflow-wrap:anywhere]">
                {m ? m.summary || versionLabel(m) : ''}{m && m.kind !== 'restore' && m.cost_usd > 0 ? ` · ${formatCost(m.cost_usd)}` : ''}
              </span>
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
