import { useState } from 'react'
import { useMutation, useQueryClient } from '@tanstack/react-query'
import { LoaderCircleIcon, PencilIcon, PlusIcon, Trash2Icon } from 'lucide-react'
import { toast } from 'sonner'
import { ResponsiveModal } from '@/components/responsive-modal'
import {
  AlertDialog, AlertDialogCancel, AlertDialogContent, AlertDialogDescription, AlertDialogFooter, AlertDialogHeader,
  AlertDialogTitle,
} from '@/components/ui/alert-dialog'
import { Badge } from '@/components/ui/badge'
import { Button } from '@/components/ui/button'
import { Skeleton } from '@/components/ui/skeleton'
import { conflictReason, errorBody, useWorkflowTypes } from '@/features/workflows/hooks'
import { EMPTY_TYPE_DRAFT, TypeFields, type TypeDraft } from '@/features/workflows/TypePicker'
import { api, qk } from '@/lib/api/client'
import type { TypeUsage, WorkflowType } from '@/lib/api/types'
import { WorkflowTypeIcon } from '@/lib/workflow-style'
import { SectionCard } from './layout'

function TypeDialog({ editing, onClose }: { editing: WorkflowType | 'new' | null; onClose: () => void }) {
  return (
    <ResponsiveModal
      open={editing !== null}
      onOpenChange={(o) => !o && onClose()}
      title={editing === 'new' ? 'New workflow type' : 'Edit workflow type'}
      description="A type is an icon and a color. It groups workflows and tells them apart on tabs and cards."
    >
      {editing && <TypeForm key={editing === 'new' ? 'new' : editing.id} editing={editing} onClose={onClose} />}
    </ResponsiveModal>
  )
}

// no <form>: this renders inside the settings form (portals bubble submit events up React's tree)
function TypeForm({ editing, onClose }: { editing: WorkflowType | 'new'; onClose: () => void }) {
  const qc = useQueryClient()
  const [draft, setDraft] = useState<TypeDraft>(editing === 'new' ? EMPTY_TYPE_DRAFT : { name: editing.name, icon: editing.icon, color: editing.color })
  const [error, setError] = useState<string | null>(null)
  const save = useMutation({
    mutationFn: () =>
      editing === 'new'
        ? api.createWorkflowType({ name: draft.name.trim(), icon: draft.icon, color: draft.color })
        : api.updateWorkflowType(editing.id, { name: draft.name.trim(), icon: draft.icon, color: draft.color }),
    onSuccess: (t) => {
      void qc.invalidateQueries({ queryKey: qk.workflowTypes })
      toast.success(editing === 'new' ? `Added ${t.name}` : `Saved ${t.name}`)
      onClose()
    },
    onError: (e: Error) => setError(e.message),
  })
  const canSave = draft.name.trim().length > 0 && !save.isPending
  const submit = () => { if (canSave) save.mutate() }
  return (
    <div className="grid gap-5" onKeyDown={(e) => { if (e.key === 'Enter' && e.target instanceof HTMLInputElement) { e.preventDefault(); submit() } }}>
      <TypeFields value={draft} onChange={(v) => { setDraft(v); setError(null) }} nameError={error} autoFocus testIdPrefix="type-form" />
      <div className="flex flex-col-reverse gap-2 sm:flex-row sm:justify-end">
        <Button type="button" variant="ghost" className="max-md:h-11" onClick={onClose}>Cancel</Button>
        <Button type="button" data-testid="type-save" className="max-md:h-11" disabled={!canSave} onClick={submit}>
          {save.isPending && <LoaderCircleIcon className="animate-spin" />}
          {editing === 'new' ? 'Add type' : 'Save'}
        </Button>
      </div>
    </div>
  )
}

function DeleteTypeDialog({ type, onClose }: { type: WorkflowType | null; onClose: () => void }) {
  const qc = useQueryClient()
  const [usedBy, setUsedBy] = useState<TypeUsage[] | null>(null)
  const close = () => { setUsedBy(null); onClose() }
  const del = useMutation({
    mutationFn: () => api.deleteWorkflowType(type!.id),
    onSuccess: () => {
      void qc.invalidateQueries({ queryKey: qk.workflowTypes })
      toast.success(`Deleted ${type?.name}`)
      close()
    },
    onError: (e: Error) => {
      if (conflictReason(e) === 'type_in_use') {
        const list = errorBody(e).used_by
        setUsedBy(Array.isArray(list) ? (list as TypeUsage[]) : [])
      } else {
        toast.error('Could not delete the type', { description: e.message })
        close()
      }
    },
  })
  return (
    <AlertDialog open={type !== null} onOpenChange={(o) => !o && !del.isPending && close()}>
      <AlertDialogContent data-testid="delete-type-dialog">
        <AlertDialogHeader>
          <AlertDialogTitle>{usedBy ? `${type?.name} is in use` : `Delete ${type?.name}?`}</AlertDialogTitle>
          <AlertDialogDescription>
            {usedBy ? 'Change the type of these workflows first, then delete it.' : 'Workflows can no longer pick this type. This can’t be undone.'}
          </AlertDialogDescription>
        </AlertDialogHeader>
        {usedBy && (
          <ul data-testid="type-in-use" className="max-h-48 divide-y overflow-y-auto rounded-lg border text-sm">
            {usedBy.map((u) => (
              <li key={`${u.repo}/${u.workflow}`} className="flex items-center gap-2 px-3 py-2">
                <span className="font-mono text-xs text-muted-foreground">{u.repo}</span>
                <span aria-hidden className="text-muted-foreground">/</span>
                <span className="min-w-0 truncate font-medium">{u.workflow}</span>
              </li>
            ))}
          </ul>
        )}
        <AlertDialogFooter>
          <AlertDialogCancel disabled={del.isPending}>{usedBy ? 'Close' : 'Cancel'}</AlertDialogCancel>
          {!usedBy && (
            <Button variant="destructive" data-testid="type-delete-confirm" disabled={del.isPending} onClick={() => del.mutate()}>
              {del.isPending && <LoaderCircleIcon className="animate-spin" />} Delete type
            </Button>
          )}
        </AlertDialogFooter>
      </AlertDialogContent>
    </AlertDialog>
  )
}

/** Global workflow types: list, add, edit, delete (built-ins can be edited but not deleted). */
export function WorkflowTypesSection() {
  const q = useWorkflowTypes()
  const [editing, setEditing] = useState<WorkflowType | 'new' | null>(null)
  const [deleting, setDeleting] = useState<WorkflowType | null>(null)
  const types = q.data ?? []
  return (
    <SectionCard
      id="types"
      title="Workflow types"
      description="An icon and a color that group workflows across repos."
      action={<Button type="button" size="sm" className="max-md:h-11" data-testid="add-type" onClick={() => setEditing('new')}><PlusIcon /> Add type</Button>}
    >
      {q.isPending ? (
        <div className="space-y-3 p-4" aria-busy="true" aria-label="Loading workflow types">{[0, 1].map((i) => <Skeleton key={i} className="h-11" />)}</div>
      ) : q.isError ? (
        <p role="alert" className="p-4 text-sm text-destructive">Couldn’t load workflow types: {(q.error as Error).message}</p>
      ) : (
        <ul aria-label="Workflow types" className="divide-y" data-testid="type-list">
          {types.map((t) => (
            <li key={t.id} data-testid={`type-row-${t.id}`} className="flex items-center gap-3 px-4 py-3 sm:px-5">
              <WorkflowTypeIcon type={t} tile className="size-9 [&_svg]:size-[18px]" />
              <div className="min-w-0 flex-1">
                <p className="flex flex-wrap items-center gap-x-2 gap-y-1">
                  <span className="truncate text-sm font-medium">{t.name}</span>
                  {t.builtin && <Badge variant="secondary" className="h-5" data-testid="builtin-badge">Built-in</Badge>}
                </p>
                <p className="truncate text-xs text-muted-foreground">
                  <span className="font-mono">{t.id}</span>
                  <span aria-hidden> · </span>
                  <span data-testid={`type-templates-${t.id}`}>{t.template_count === 1 ? '1 template' : `${t.template_count} templates`}</span>
                </p>
              </div>
              <Button type="button" variant="ghost" size="icon" aria-label={`Edit ${t.name}`} data-testid={`type-edit-${t.id}`} className="size-9 max-md:size-11" onClick={() => setEditing(t)}>
                <PencilIcon />
              </Button>
              {!t.builtin && (
                <Button type="button" variant="ghost" size="icon" aria-label={`Delete ${t.name}`} data-testid={`type-delete-${t.id}`} className="size-9 text-muted-foreground hover:text-destructive max-md:size-11" onClick={() => setDeleting(t)}>
                  <Trash2Icon />
                </Button>
              )}
            </li>
          ))}
        </ul>
      )}
      <TypeDialog editing={editing} onClose={() => setEditing(null)} />
      <DeleteTypeDialog type={deleting} onClose={() => setDeleting(null)} />
    </SectionCard>
  )
}
