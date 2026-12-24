import { useState } from 'react'
import type { DashBreakdownRow } from '@/lib/api/types'
import { formatCost, formatDuration } from '@/lib/format-run'
import { cn } from '@/lib/utils'
import { formatPct, shareRows, type ShareRow, type SpendMetric } from './lib/series'
import { PanelEmpty, PanelShell, SegToggle } from './PanelShell'
import { roleColor } from './style'

type Where = 'repos' | 'boards'

/** The key of the skill turns' own entry in the role and board breakdowns (docs/dashboard.md). */
const SKILLS_KEY = 'skills'

interface Props {
  byRole: DashBreakdownRow[]
  byRepo: DashBreakdownRow[]
  byBoard: DashBreakdownRow[]
  activeRepos: string[]
  activeBoards: string[]
  onRepo: (repo: string) => void
  onBoard: (repo: string, workflow: string | null) => void
}

/** A board row's key is `<repo>:<workflow>`; explore runs have no workflow (`explore`). */
export function splitBoardKey(key: string): { repo: string; workflow: string | null } {
  const i = key.lastIndexOf(':')
  if (i < 0) return { repo: key, workflow: null }
  const wf = key.slice(i + 1)
  return { repo: key.slice(0, i), workflow: wf === 'explore' ? null : wf }
}

function Bars({ rows, metric, testid, color, active, onPick, canPick }: { rows: ShareRow[]; metric: SpendMetric; testid: string; color: (r: ShareRow) => string; active?: (r: ShareRow) => boolean; onPick?: (r: ShareRow) => void; canPick?: (r: ShareRow) => boolean }) {
  const max = Math.max(...rows.map((r) => r.value), 0)
  return (
    <ul className="flex flex-col gap-1" data-testid={testid}>
      {rows.map((r) => {
        const value = metric === 'cost' ? formatCost(r.value) : formatDuration(r.value)
        const body = (
          <>
            <span className="flex items-baseline justify-between gap-3 text-sm">
              <span className="min-w-0 truncate text-xs">{r.label}</span>
              <span className="shrink-0 text-xs tabular-nums text-muted-foreground"><span className="font-medium text-foreground">{value}</span> · {formatPct(r.pct)}</span>
            </span>
            <span aria-hidden className="mt-1 block h-1.5 overflow-hidden rounded-full bg-muted">
              <span className={cn('block h-full rounded-full', color(r))} style={{ width: `${max > 0 ? Math.max((r.value / max) * 100, 2) : 0}%` }} />
            </span>
          </>
        )
        return (
          <li key={r.key}>
            {onPick && (canPick?.(r) ?? true) ? (
              <button
                type="button"
                data-testid="spend-row"
                data-multi-row
                data-key={r.key}
                aria-pressed={active?.(r) ?? false}
                aria-label={`${r.label}: ${value}, ${formatPct(r.pct)}. Filter by this`}
                onClick={() => onPick(r)}
                className={cn('w-full rounded-lg px-2 py-1.5 text-left outline-none transition-colors hover:bg-muted/60 focus-visible:ring-2 focus-visible:ring-ring ', active?.(r) && 'bg-muted ring-1 ring-border')}
              >
                {body}
              </button>
            ) : (
              <div data-testid="spend-row" data-key={r.key} role="group" aria-label={`${r.label}: ${value}, ${formatPct(r.pct)}`} className="px-2 py-1.5">{body}</div>
            )}
          </li>
        )
      })}
    </ul>
  )
}

export function SpendPanel({ byRole, byRepo, byBoard, activeRepos, activeBoards, onRepo, onBoard }: Props) {
  const [metric, setMetric] = useState<SpendMetric>('cost')
  const [where, setWhere] = useState<Where>('repos')
  const roles = shareRows(byRole, metric)
  const places = shareRows(where === 'repos' ? byRepo : byBoard, metric)
  return (
    <PanelShell
      testid="spend-panel"
      title="Where time & money go"
      hint="By step role and by repo or board."
      className="md:col-span-2 xl:col-span-1"
      action={<SegToggle label="Measure" testid="spend-toggle" value={metric} onChange={setMetric} options={[{ value: 'cost', label: 'Cost' }, { value: 'duration', label: 'Duration' }]} />}
    >
      {roles.length === 0 && places.length === 0 ? (
        <PanelEmpty testid="spend-empty">No {metric === 'cost' ? 'cost' : 'time'} recorded in this window.</PanelEmpty>
      ) : (
        <div className="flex min-w-0 flex-col gap-5">
          <div>
            <h3 className="mb-2 text-xs font-medium uppercase tracking-wide text-muted-foreground">By step role</h3>
            {roles.length === 0 ? <PanelEmpty testid="spend-roles-empty">Nothing here yet.</PanelEmpty> : (
              <Bars rows={roles} metric={metric} testid="spend-roles" color={(r) => roleColor(r.key, r.key === 'check' ? 'check' : undefined)} />
            )}
          </div>
          <div>
            <div className="mb-2 flex items-center justify-between gap-2">
              <h3 className="text-xs font-medium uppercase tracking-wide text-muted-foreground">{where === 'repos' ? 'By repo' : 'By board'}</h3>
              <SegToggle label="Group by" testid="spend-where" value={where} onChange={setWhere} options={[{ value: 'repos', label: 'Repos' }, { value: 'boards', label: 'Boards' }]} />
            </div>
            {places.length === 0 ? <PanelEmpty testid="spend-places-empty">Nothing here yet.</PanelEmpty> : (
              <Bars
                rows={places}
                metric={metric}
                testid="spend-places"
                color={() => 'bg-brand'}
                canPick={(r) => where === 'repos' || r.key !== SKILLS_KEY} // skill turns belong to no board: nothing to filter by
                active={(r) => (where === 'repos' ? activeRepos.includes(r.key) : (() => { const b = splitBoardKey(r.key); return b.workflow ? activeBoards.includes(b.workflow) && activeRepos.includes(b.repo) : activeRepos.includes(b.repo) })())}
                onPick={(r) => (where === 'repos' ? onRepo(r.key) : (() => { const b = splitBoardKey(r.key); onBoard(b.repo, b.workflow) })())}
              />
            )}
          </div>
        </div>
      )}
    </PanelShell>
  )
}
