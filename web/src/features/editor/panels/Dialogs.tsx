import { Loader2 } from 'lucide-react'
import { ResponsiveModal } from '@/components/responsive-modal'
import {
  AlertDialog, AlertDialogAction, AlertDialogCancel, AlertDialogContent, AlertDialogDescription, AlertDialogFooter, AlertDialogHeader, AlertDialogTitle,
} from '@/components/ui/alert-dialog'
import { Button } from '@/components/ui/button'
import { useEditorActions } from '../actions'
import { usePersistence } from '../persistence'
import { DetailsDialog } from './DetailsDialog'
import { IssuesList } from './IssuesList'
import { PublishDialog } from './PublishDialog'

export function EditorDialogs() {
  const p = usePersistence()
  return (
    <>
      <PublishDialog />
      <DetailsDialog />
      <ActivationFailureDialog />

      <AlertDialog open={p.confirmDiscardOpen} onOpenChange={p.setConfirmDiscardOpen}>
        <AlertDialogContent data-testid="discard-dialog">
          <AlertDialogHeader>
            <AlertDialogTitle>Discard the draft?</AlertDialogTitle>
            <AlertDialogDescription>
              {p.latestVersion != null
                ? `The editor goes back to v${p.latestVersion}. The unpublished changes are deleted.`
                : 'The unpublished changes are deleted and the editor starts over from Start → End.'}
            </AlertDialogDescription>
          </AlertDialogHeader>
          <AlertDialogFooter>
            <AlertDialogCancel>Keep editing</AlertDialogCancel>
            <AlertDialogAction variant="destructive" data-testid="discard-confirm" onClick={() => void p.discardChanges()}>Discard draft</AlertDialogAction>
          </AlertDialogFooter>
        </AlertDialogContent>
      </AlertDialog>

      <AlertDialog open={p.restoreTarget != null} onOpenChange={(o) => !o && p.cancelRestore()}>
        <AlertDialogContent data-testid="restore-dialog">
          <AlertDialogHeader>
            <AlertDialogTitle>Replace the draft with v{p.restoreTarget}?</AlertDialogTitle>
            <AlertDialogDescription>
              You have unpublished changes. Restoring v{p.restoreTarget} overwrites them. Published versions are never changed.
            </AlertDialogDescription>
          </AlertDialogHeader>
          <AlertDialogFooter>
            <AlertDialogCancel>Cancel</AlertDialogCancel>
            <AlertDialogAction variant="destructive" data-testid="restore-confirm" onClick={() => void p.confirmRestore()}>Replace draft</AlertDialogAction>
          </AlertDialogFooter>
        </AlertDialogContent>
      </AlertDialog>

      <AlertDialog open={!!p.leave} onOpenChange={(o) => !o && p.leave?.cancel()}>
        <AlertDialogContent data-testid="leave-dialog">
          <AlertDialogHeader>
            <AlertDialogTitle>Your latest edits are not saved yet</AlertDialogTitle>
            <AlertDialogDescription>
              The draft is still saving, or saving failed. If you leave now, the most recent changes may be lost. Everything saved so far is kept as the draft.
            </AlertDialogDescription>
          </AlertDialogHeader>
          <AlertDialogFooter>
            <AlertDialogCancel data-testid="leave-stay">Stay</AlertDialogCancel>
            <AlertDialogAction variant="destructive" data-testid="leave-confirm" onClick={() => p.leave?.proceed()}>Leave</AlertDialogAction>
          </AlertDialogFooter>
        </AlertDialogContent>
      </AlertDialog>
    </>
  )
}

/** 422 from "Activate vN": lists why that version cannot be activated. */
function ActivationFailureDialog() {
  const p = usePersistence()
  const actions = useEditorActions()
  const f = p.activationFailure
  return (
    <ResponsiveModal
      open={f !== null}
      onOpenChange={(o) => !o && p.closeActivationFailure()}
      title={f ? `Can’t activate v${f.version}` : 'Can’t activate'}
      description="Versions never change. Fix the problems in the draft, publish a new version, and activate that."
    >
      <div data-testid="activation-issues-dialog" className="grid gap-4">
        {f && f.issues.length === 0 ? (
          <p role="alert" className="rounded-lg border bg-muted/40 p-3 text-sm">{f.detail}</p>
        ) : (
          f && (
            <IssuesList
              issues={f.issues}
              onPick={(i) => {
                p.closeActivationFailure()
                actions.focusIssue({ nodeId: i.node_id ?? undefined, edgeId: i.edge_id ?? undefined })
              }}
            />
          )
        )}
        <div className="flex flex-col-reverse gap-2 sm:flex-row sm:justify-end">
          <Button type="button" variant="ghost" className="max-md:h-11" onClick={p.closeActivationFailure}>Close</Button>
          {f && (
            <Button type="button" className="max-md:h-11" disabled={p.restoring} onClick={() => { const v = f.version; p.closeActivationFailure(); p.requestRestore(v) }}>
              {p.restoring && <Loader2 className="animate-spin" />}
              Restore v{f.version} to draft
            </Button>
          )}
        </div>
      </div>
    </ResponsiveModal>
  )
}
