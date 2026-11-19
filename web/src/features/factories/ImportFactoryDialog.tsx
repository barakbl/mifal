import { useEffect, useId, useState } from 'react'
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { LoaderCircleIcon } from 'lucide-react'
import { useNavigate } from 'react-router'
import { toast } from 'sonner'
import { create } from 'zustand'
import { ResponsiveModal } from '@/components/responsive-modal'
import { Button } from '@/components/ui/button'
import { Input } from '@/components/ui/input'
import { Select, SelectContent, SelectItem, SelectTrigger, SelectValue } from '@/components/ui/select'
import { api, qk } from '@/lib/api/client'
import { FACTORY_NAME_RE } from '@/lib/api/types'
import { repoPath, useOptionalRepoId, useRepos } from '@/lib/repo'
import { cn } from '@/lib/utils'

interface ImportDialogState {
  isOpen: boolean
  open: () => void
  close: () => void
}

export const useImportFactoryDialog = create<ImportDialogState>((set) => ({
  isOpen: false,
  open: () => set({ isOpen: true }),
  close: () => set({ isOpen: false }),
}))

function nameError(name: string, existing: string[]): string | null {
  if (!name) return null
  if (!FACTORY_NAME_RE.test(name)) return 'Use letters, numbers, dots, dashes and underscores (max 64).'
  if (existing.some((n) => n.toLowerCase() === name.toLowerCase())) return `A factory named “${name}” already exists here.`
  return null
}

function ImportForm({ target, onClose }: { target: string; onClose: () => void }) {
  const uid = useId()
  const qc = useQueryClient()
  const navigate = useNavigate()
  const repos = useRepos().data?.repos ?? []
  const sources = repos.filter((r) => r.id !== target && r.state === 'ok')
  const [from, setFrom] = useState<string | null>(null)
  const [factory, setFactory] = useState<string | null>(null)
  const [name, setName] = useState<string | null>(null) // null = follow the source name

  const fromId = from ?? sources[0]?.id ?? null
  const list = useQuery({
    queryKey: qk.factories(fromId ?? ''),
    queryFn: () => api.listFactories(fromId!),
    enabled: !!fromId,
  })
  const factories = list.data ?? []
  const factoryName = factory && factories.some((f) => f.name === factory) ? factory : (factories[0]?.name ?? null)
  const targetFactories = useQuery({ queryKey: qk.factories(target), queryFn: () => api.listFactories(target) })
  const existing = (targetFactories.data ?? []).map((f) => f.name)
  const nameValue = name ?? factoryName ?? ''
  const error = nameError(nameValue, existing)
  const canSubmit = !!fromId && !!factoryName && nameValue !== '' && !error

  // reset the name when the user switches source factory
  useEffect(() => { setName(null) }, [fromId, factoryName])

  const importMut = useMutation({
    mutationFn: () => api.createFactory(target, { source: 'import', name: nameValue, from_repo: fromId!, from_factory: factoryName! }),
    onSuccess: (detail) => {
      void qc.invalidateQueries({ queryKey: qk.factories(target) })
      void qc.invalidateQueries({ queryKey: qk.agents(target) })
      void qc.invalidateQueries({ queryKey: qk.checks(target) })
      const skipped = detail.import_skipped ?? []
      toast.success(`Imported ${detail.name}`, {
        description: skipped.length
          ? `Kept your existing ${skipped.join(', ')} (different content).`
          : undefined,
      })
      onClose()
      navigate(repoPath(target, `/f/${encodeURIComponent(detail.name)}`))
    },
    onError: (e: Error) => toast.error('Could not import factory', { description: e.message }),
  })

  const label = 'text-sm font-medium'
  const triggerCls = 'h-10 w-full md:h-9'
  const repoItems = sources.map((r) => ({ value: r.id, label: r.name }))
  const factoryItems = factories.map((f) => ({ value: f.name, label: f.name }))

  if (sources.length === 0) {
    return (
      <div data-testid="import-no-sources" className="grid grid-cols-1 gap-4">
        <p className="rounded-lg border border-dashed p-4 text-sm text-muted-foreground">
          There is no other repo to import from. Add another repo first.
        </p>
        <div className="flex justify-end"><Button variant="ghost" className="max-md:h-11" onClick={onClose}>Close</Button></div>
      </div>
    )
  }

  return (
    <form
      noValidate
      data-testid="import-form"
      className="grid grid-cols-1 gap-4"
      onSubmit={(e) => { e.preventDefault(); if (canSubmit && !importMut.isPending) importMut.mutate() }}
    >
      <div className="grid grid-cols-1 gap-1.5">
        <label id={`${uid}-repo-l`} className={label}>From repo</label>
        <Select value={fromId ?? ''} items={repoItems} onValueChange={(v) => { setFrom(v as string); setFactory(null) }}>
          <SelectTrigger aria-labelledby={`${uid}-repo-l`} data-testid="import-repo" className={triggerCls}><SelectValue /></SelectTrigger>
          <SelectContent alignItemWithTrigger={false}>
            {sources.map((r) => (
              <SelectItem key={r.id} value={r.id} className="min-h-11 md:min-h-0">
                {r.name}
                {r.github && <span className="text-xs text-muted-foreground">{r.github}</span>}
              </SelectItem>
            ))}
          </SelectContent>
        </Select>
      </div>

      <div className="grid grid-cols-1 gap-1.5">
        <label id={`${uid}-fac-l`} className={label}>Factory</label>
        {list.isPending ? (
          <div className="h-10 animate-pulse rounded-lg bg-muted md:h-9" aria-label="Loading factories" />
        ) : factories.length === 0 ? (
          <p data-testid="import-no-factories" className="rounded-lg border border-dashed p-3 text-sm text-muted-foreground">This repo has no factories yet.</p>
        ) : (
          <Select value={factoryName ?? ''} items={factoryItems} onValueChange={(v) => setFactory(v as string)}>
            <SelectTrigger aria-labelledby={`${uid}-fac-l`} data-testid="import-factory" className={triggerCls}><SelectValue /></SelectTrigger>
            <SelectContent alignItemWithTrigger={false}>
              {factories.map((f) => (
                <SelectItem key={f.name} value={f.name} className="min-h-11 md:min-h-0">{f.name}</SelectItem>
              ))}
            </SelectContent>
          </Select>
        )}
        <p className="text-xs text-muted-foreground">Agents and checks the factory uses come along. Files you already have are kept.</p>
      </div>

      <div className="grid grid-cols-1 gap-1.5">
        <label htmlFor={`${uid}-name`} className={label}>Name in this repo</label>
        <Input
          id={`${uid}-name`}
          data-testid="import-name"
          value={nameValue}
          autoComplete="off"
          autoCapitalize="none"
          spellCheck={false}
          aria-invalid={!!error || undefined}
          aria-describedby={`${uid}-name-err`}
          onChange={(e) => setName(e.target.value.trim())}
          className="h-10 font-mono text-[15px] md:h-9 md:text-sm"
        />
        <p id={`${uid}-name-err`} role={error ? 'alert' : undefined} className={cn('min-h-4 text-xs text-destructive')}>{error}</p>
      </div>

      <div className="flex flex-col-reverse gap-2 sm:flex-row sm:justify-end">
        <Button type="button" variant="ghost" className="max-md:h-11" onClick={onClose}>Cancel</Button>
        <Button type="submit" data-testid="import-submit" disabled={!canSubmit || importMut.isPending} className="max-md:h-11">
          {importMut.isPending && <LoaderCircleIcon className="animate-spin" />}
          Import
        </Button>
      </div>
    </form>
  )
}

/** Mounted once (RootLayout); imports into the repo in the URL. */
export function ImportFactoryDialog() {
  const { isOpen, close } = useImportFactoryDialog()
  const target = useOptionalRepoId()
  return (
    <ResponsiveModal
      open={isOpen && !!target}
      onOpenChange={(o) => !o && close()}
      title="Import a factory"
      description="Copy a factory from another repo, with the agents and checks it uses."
    >
      {target && <ImportForm target={target} onClose={close} />}
    </ResponsiveModal>
  )
}
