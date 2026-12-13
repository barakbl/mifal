import { useQuery } from '@tanstack/react-query'
import { Button } from '@/components/ui/button'
import { api, qk } from '@/lib/api/client'
import { formatK } from '@/features/runs/lib/context'
import { PanelEmpty, PanelShell } from './PanelShell'
import { Sparkline } from './Sparkline'

/** The repo view of context (#714): median starting context and peak by role over the last 30 days, and each prompt section's size over time. */
export function ContextPanel({ repo }: { repo: string }) {
  const q = useQuery({ queryKey: qk.repoContext(repo), queryFn: () => api.getRepoContext(repo), staleTime: 60_000 })
  const d = q.data
  const growing = d ? d.sections.filter((s) => s.points.length > 1).sort((a, b) => b.median - a.median).slice(0, 8) : []
  return (
    <PanelShell title="Agent context" hint={`Medians over the last ${d?.days ?? 30} days · tokens are estimates`} testid="context-panel" className="md:col-span-2 xl:col-span-3">
      {q.isError ? (
        <PanelEmpty testid="context-panel-error">
          <span role="alert">Could not load context. </span>
          <Button type="button" size="sm" variant="outline" className="ml-2" onClick={() => void q.refetch()} disabled={q.isFetching}>Retry</Button>
        </PanelEmpty>
      ) : q.isPending ? (
        <div className="h-24 animate-pulse rounded-lg bg-muted/50" aria-busy="true" aria-label="Loading" />
      ) : d && d.roles.length === 0 ? (
        <PanelEmpty testid="context-panel-empty">No context data yet. It appears after an agent step finishes.</PanelEmpty>
      ) : d ? (
        <div className="grid gap-5 lg:grid-cols-2">
          <div className="overflow-x-auto">
            <table className="w-full text-xs" data-testid="context-roles">
              <caption className="sr-only">Median starting and peak context by role</caption>
              <thead>
                <tr className="text-left text-muted-foreground">
                  <th scope="col" className="py-1 pr-3 font-medium">Role</th>
                  <th scope="col" className="py-1 pr-3 text-right font-medium">Steps</th>
                  <th scope="col" className="py-1 pr-3 text-right font-medium">Median start</th>
                  <th scope="col" className="py-1 text-right font-medium">Median peak</th>
                </tr>
              </thead>
              <tbody>
                {d.roles.map((r) => (
                  <tr key={r.role} className="border-t">
                    <th scope="row" className="py-1.5 pr-3 text-left font-medium">{r.role}</th>
                    <td className="py-1.5 pr-3 text-right tabular-nums">{r.steps}</td>
                    <td className="py-1.5 pr-3 text-right tabular-nums">{formatK(r.median_start)}</td>
                    <td className="py-1.5 text-right tabular-nums">{formatK(r.median_peak)}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
          <div>
            <h3 className="mb-1 text-xs font-medium text-muted-foreground">Prompt sections over time</h3>
            {growing.length === 0 ? (
              <p className="text-xs text-muted-foreground" data-testid="context-sections-empty">A section appears here once it has two days of data.</p>
            ) : (
              <ul className="space-y-1.5" data-testid="context-sections">
                {growing.map((s) => (
                  <li key={`${s.role}/${s.id}`} className="grid grid-cols-[minmax(0,1fr)_5rem_3rem] items-center gap-2 text-xs">
                    <span className="min-w-0 truncate">{s.title} <span className="text-muted-foreground">{s.role}</span></span>
                    <Sparkline values={s.points.map((p) => p.tokens)} label={`${s.title} for ${s.role}, tokens per day`} />
                    <span className="text-right tabular-nums text-muted-foreground">{formatK(s.median)}</span>
                  </li>
                ))}
              </ul>
            )}
          </div>
        </div>
      ) : null}
    </PanelShell>
  )
}
