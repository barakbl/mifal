import { create } from 'zustand'
import { Loader2 } from 'lucide-react'
import {
  AlertDialog, AlertDialogCancel, AlertDialogContent, AlertDialogDescription, AlertDialogFooter, AlertDialogHeader, AlertDialogTitle,
} from '@/components/ui/alert-dialog'
import { Button } from '@/components/ui/button'
import { ActivationIssuesDialog, useActivateFactory, useRuntimeStatus } from '@/features/factories/activation'
import { useEditorActions } from './actions'
import { useEditor } from './lib/context'
import { usePersistence } from './persistence'

const useConfirm = create<{ open: boolean; set: (o: boolean) => void }>((set) => ({ open: false, set: (open) => set({ open }) }))

/** Active-factory state and actions for the open factory. */
export function useEditorActivation() {
  const p = usePersistence()
  const runtime = useRuntimeStatus()
  const { activate, pending } = useActivateFactory()
  const setConfirm = useConfirm((s) => s.set)
  const isActive = runtime.data?.active_factory === p.name
  return {
    isActive,
    /** false until the runtime status has loaded */
    known: runtime.data !== undefined,
    pending: pending !== null,
    /** activates the saved version; with unsaved changes it asks first */
    request: () => {
      if (p.dirty) setConfirm(true)
      else void activate(p.name)
    },
    activate: () => activate(p.name),
  }
}

/** Confirmation (unsaved changes) and the validation-issues dialog for activation. */
export function ActivationDialogs() {
  const p = usePersistence()
  const open = useConfirm((s) => s.open)
  const setOpen = useConfirm((s) => s.set)
  const { activate, pending } = useEditorActivation()
  const actions = useEditorActions()
  const factory = useEditor((s) => s.factory)

  const saveAndActivate = async () => {
    const ok = await p.save()
    setOpen(false)
    if (ok) await activate()
  }

  return (
    <>
      <AlertDialog open={open} onOpenChange={setOpen}>
        <AlertDialogContent data-testid="activate-confirm-dialog">
          <AlertDialogHeader>
            <AlertDialogTitle>You have unsaved changes</AlertDialogTitle>
            <AlertDialogDescription>
              Activation uses the saved version of “{p.name}”, not what is on the canvas right now. Save first to run your latest changes.
            </AlertDialogDescription>
          </AlertDialogHeader>
          <AlertDialogFooter>
            <AlertDialogCancel>Cancel</AlertDialogCancel>
            <Button
              variant="outline"
              data-testid="activate-saved-button"
              disabled={pending}
              onClick={() => { setOpen(false); void activate() }}
            >
              Activate saved version
            </Button>
            <Button data-testid="save-activate-button" disabled={pending || p.status === 'saving'} onClick={() => void saveAndActivate()}>
              {(pending || p.status === 'saving') && <Loader2 className="animate-spin" />}
              Save and activate
            </Button>
          </AlertDialogFooter>
        </AlertDialogContent>
      </AlertDialog>

      <ActivationIssuesDialog
        onPick={(i) => {
          const exists = (i.node_id && factory.nodes.some((n) => n.id === i.node_id)) || (i.edge_id && factory.edges.some((e) => e.id === i.edge_id))
          if (exists) actions.focusIssue({ nodeId: i.node_id ?? undefined, edgeId: i.edge_id ?? undefined })
        }}
      />
    </>
  )
}
