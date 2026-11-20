import { useId, useMemo, useState } from 'react'
import { useMutation, useQueryClient } from '@tanstack/react-query'
import { LoaderCircleIcon } from 'lucide-react'
import { useNavigate } from 'react-router'
import { toast } from 'sonner'
import { create } from 'zustand'
import { ResponsiveModal } from '@/components/responsive-modal'
import { Button } from '@/components/ui/button'
import { Input } from '@/components/ui/input'
import { api, HttpError, qk } from '@/lib/api/client'
import { useOptionalRepoId, workflowEditorPath } from '@/lib/repo'
import { cn } from '@/lib/utils'
import { slugify, useTypeMap, useWorkflows } from './hooks'
import { validateId } from './NewWorkflowDialog'
import { EMPTY_SOURCE, SourcePicker, useImportSource, type ImportSource } from './SourcePicker'

export const useImportWorkflowDialog = create<{ isOpen: boolean; open: () => void; close: () => void }>((set) => ({
  isOpen: false,
  open: () => set({ isOpen: true }),
  close: () => set({ isOpen: false }),
}))

function ImportForm({ target, onClose }: { target: string; onClose: () => void }) {
  const uid = useId()
  const qc = useQueryClient()
  const navigate = useNavigate()
  const types = useTypeMap()
  const mine = useWorkflows(target).data
  const existing = useMemo(() => (mine ?? []).map((w) => w.meta.id), [mine])
  const [src, setSrc] = useState<ImportSource>(EMPTY_SOURCE)
  const source = useImportSource(target, src)
  const [name, setName] = useState<string | null>(null) // null = follow the source name
  const [conflict, setConflict] = useState<string | null>(null)

  const meta = source.workflow?.meta
  const nameValue = name ?? meta?.name ?? ''
  const id = slugify(nameValue)
  const error = !nameValue.trim() ? null : (validateId(id, existing) ?? (conflict === id ? `A workflow with the id “${id}” already exists here.` : null))
  const canSubmit = source.ready && !!nameValue.trim() && !error

  const importMut = useMutation({
    mutationFn: () =>
      api.createWorkflow(target, {
        source: 'import',
        id,
        name: nameValue.trim(),
        description: meta!.description,
        type: types.has(meta!.type) ? meta!.type : 'dev',
        from_repo: source.resolved.repo!,
        from_workflow: source.resolved.workflow!,
        from_version: source.resolved.version,
      }),
    onSuccess: (detail) => {
      void qc.invalidateQueries({ queryKey: qk.workflows(target) })
      void qc.invalidateQueries({ queryKey: qk.repos })
      void qc.invalidateQueries({ queryKey: qk.agents(target) })
      void qc.invalidateQueries({ queryKey: qk.checks(target) })
      const skipped = detail.import_skipped ?? []
      toast.success(`Imported ${detail.meta.name}`, {
        description: skipped.length ? `Kept your existing ${skipped.join(', ')} (different content).` : undefined,
      })
      onClose()
      navigate(workflowEditorPath(target, detail.meta.id))
    },
    onError: (e: Error) => {
      if (e instanceof HttpError && e.status === 409) setConflict(id)
      else toast.error('Could not import workflow', { description: e.message })
    },
  })

  if (source.sources.length === 0) {
    return (
      <div className="grid gap-4">
        <SourcePicker value={src} onChange={setSrc} source={source} />
        <div className="flex justify-end"><Button variant="ghost" className="max-md:h-11" onClick={onClose}>Close</Button></div>
      </div>
    )
  }

  return (
    <form
      noValidate
      data-testid="import-form"
      className="grid gap-4"
      onSubmit={(e) => { e.preventDefault(); if (canSubmit && !importMut.isPending) importMut.mutate() }}
    >
      <SourcePicker value={src} onChange={(v) => { setSrc(v); setName(null); setConflict(null) }} source={source} />
      <div className="grid gap-1.5">
        <label htmlFor={`${uid}-name`} className="text-sm font-medium">Name in this repo</label>
        <Input
          id={`${uid}-name`}
          data-testid="import-name"
          value={nameValue}
          autoComplete="off"
          aria-invalid={!!error || undefined}
          aria-describedby={`${uid}-hint`}
          onChange={(e) => { setName(e.target.value); setConflict(null) }}
          className="h-10 md:h-9"
        />
        <p id={`${uid}-hint`} role={error ? 'alert' : undefined} className={cn('min-h-4 text-xs', error ? 'text-destructive' : 'text-muted-foreground')}>
          {error ?? (id ? <>id: <span className="font-mono">{id}</span></> : '')}
        </p>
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
export function ImportWorkflowDialog() {
  const { isOpen, close } = useImportWorkflowDialog()
  const target = useOptionalRepoId()
  return (
    <ResponsiveModal
      open={isOpen && !!target}
      onOpenChange={(o) => !o && close()}
      title="Import a workflow"
      description="Copy a workflow from another repo, with the agents and checks it uses."
    >
      {target && <ImportForm target={target} onClose={close} />}
    </ResponsiveModal>
  )
}
