// "Import from another repo": repo → workflow → version (default: the latest).
import { useId } from 'react'
import { useQuery } from '@tanstack/react-query'
import { WorkflowTypeIcon } from '@/lib/workflow-style'
import { Select, SelectContent, SelectItem, SelectTrigger, SelectValue } from '@/components/ui/select'
import { api, qk } from '@/lib/api/client'
import type { RepoSummary, WorkflowSummary } from '@/lib/api/types'
import { useRepos } from '@/lib/repo'
import { useTypeMap } from './hooks'

export interface ImportSource {
  repo: string | null
  workflow: string | null
  /** null = latest */
  version: number | null
}
export const EMPTY_SOURCE: ImportSource = { repo: null, workflow: null, version: null }
const LATEST = 'latest'

/** Resolves the effective selection (first repo / first workflow when nothing is picked yet) and loads the lists. */
export function useImportSource(target: string, value: ImportSource, enabled = true) {
  const repos = useRepos().data?.repos ?? []
  const sources: RepoSummary[] = repos.filter((r) => r.id !== target && r.state === 'ok')
  const repo = value.repo && sources.some((r) => r.id === value.repo) ? value.repo : (sources[0]?.id ?? null)
  const list = useQuery({ queryKey: qk.workflows(repo ?? ''), queryFn: () => api.listWorkflows(repo!), enabled: enabled && !!repo })
  const workflows = list.data ?? []
  const withVersion = workflows.filter((w) => w.latest_version != null)
  const picked = withVersion.find((w) => w.meta.id === value.workflow) ?? withVersion[0] ?? null
  const detail = useQuery({
    queryKey: qk.workflow(repo ?? '', picked?.meta.id ?? ''),
    queryFn: () => api.getWorkflow(repo!, picked!.meta.id),
    enabled: enabled && !!repo && !!picked,
  })
  const versions = detail.data?.versions ?? []
  const version = value.version != null && versions.some((v) => v.version === value.version) ? value.version : null
  return {
    sources, repo, list, workflows: withVersion, hiddenEmpty: workflows.length - withVersion.length, workflow: picked,
    versions, version, resolved: { repo, workflow: picked?.meta.id ?? null, version } satisfies ImportSource,
    ready: !!repo && !!picked,
  }
}

export function SourcePicker({ onChange, source }: {
  /** the raw selection lives in the parent (it feeds `useImportSource`); the effective one is `source.resolved` */
  value?: ImportSource
  onChange: (v: ImportSource) => void
  source: ReturnType<typeof useImportSource>
}) {
  const uid = useId()
  const types = useTypeMap()
  const label = 'text-sm font-medium'
  const trigger = 'h-10 w-full md:h-9'
  const repoItems = source.sources.map((r) => ({ value: r.id, label: r.name }))
  const wfItems = source.workflows.map((w) => ({ value: w.meta.id, label: w.meta.name }))
  const verItems = [
    { value: LATEST, label: source.workflow?.latest_version != null ? `Latest (v${source.workflow.latest_version})` : 'Latest' },
    ...source.versions.slice().reverse().map((v) => ({ value: String(v.version), label: `v${v.version}${v.note ? ` · ${v.note}` : ''}` })),
  ]
  if (source.sources.length === 0) {
    return (
      <p data-testid="import-no-sources" className="rounded-lg border border-dashed p-4 text-sm text-muted-foreground">
        There is no other repo to import from. Add another repo first.
      </p>
    )
  }
  return (
    <div className="grid gap-4" data-testid="import-source">
      <div className="grid gap-1.5">
        <label id={`${uid}-repo`} className={label}>From repo</label>
        <Select value={source.repo ?? ''} items={repoItems} onValueChange={(v) => onChange({ repo: v as string, workflow: null, version: null })}>
          <SelectTrigger aria-labelledby={`${uid}-repo`} data-testid="import-repo" className={trigger}><SelectValue /></SelectTrigger>
          <SelectContent alignItemWithTrigger={false}>
            {source.sources.map((r) => (
              <SelectItem key={r.id} value={r.id} className="min-h-11 md:min-h-0">
                {r.name}
                {r.github && <span className="text-xs text-muted-foreground">{r.github}</span>}
              </SelectItem>
            ))}
          </SelectContent>
        </Select>
      </div>

      <div className="grid gap-1.5">
        <label id={`${uid}-wf`} className={label}>Workflow</label>
        {source.list.isPending ? (
          <div className="h-10 animate-pulse rounded-lg bg-muted md:h-9" aria-label="Loading workflows" />
        ) : source.workflows.length === 0 ? (
          <p data-testid="import-no-workflows" className="rounded-lg border border-dashed p-3 text-sm text-muted-foreground">
            This repo has no published workflows yet.
          </p>
        ) : (
          <Select value={source.workflow?.meta.id ?? ''} items={wfItems} onValueChange={(v) => onChange({ repo: source.repo, workflow: v as string, version: null })}>
            <SelectTrigger aria-labelledby={`${uid}-wf`} data-testid="import-workflow" className={trigger}>
              <SelectValue>
                {(v: string) => {
                  const w = source.workflows.find((x) => x.meta.id === v)
                  return w ? <><WorkflowTypeIcon type={types.get(w.meta.type)} />{w.meta.name}</> : null
                }}
              </SelectValue>
            </SelectTrigger>
            <SelectContent alignItemWithTrigger={false}>
              {source.workflows.map((w: WorkflowSummary) => (
                <SelectItem key={w.meta.id} value={w.meta.id} className="min-h-11 md:min-h-0">
                  <WorkflowTypeIcon type={types.get(w.meta.type)} />{w.meta.name}
                </SelectItem>
              ))}
            </SelectContent>
          </Select>
        )}
      </div>

      {source.workflow && (
        <div className="grid gap-1.5">
          <label id={`${uid}-ver`} className={label}>Version</label>
          <Select
            value={source.version == null ? LATEST : String(source.version)}
            items={verItems}
            onValueChange={(v) => onChange({ repo: source.repo, workflow: source.workflow!.meta.id, version: v === LATEST ? null : Number(v) })}
          >
            <SelectTrigger aria-labelledby={`${uid}-ver`} data-testid="import-version" className={trigger}><SelectValue /></SelectTrigger>
            <SelectContent alignItemWithTrigger={false}>
              {verItems.map((v) => <SelectItem key={v.value} value={v.value} className="min-h-11 md:min-h-0">{v.label}</SelectItem>)}
            </SelectContent>
          </Select>
          <p className="text-xs text-muted-foreground">Agents and checks the workflow uses come along. Files you already have are kept.</p>
        </div>
      )}
    </div>
  )
}
