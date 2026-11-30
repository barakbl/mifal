import {
  AlertDialog, AlertDialogAction, AlertDialogCancel, AlertDialogContent, AlertDialogDescription, AlertDialogFooter,
  AlertDialogHeader, AlertDialogTitle,
} from '@/components/ui/alert-dialog'

/** "This replaces the work on PR #N": the confirm before a person's start resets a branch with an open PR. The old
 * head is kept (refs/mifal/replaced/…) and the PR gets a comment. */
export function ReplaceDialog({ pr, onCancel, onConfirm }: { pr: number | null; onCancel: () => void; onConfirm: () => void }) {
  return (
    <AlertDialog open={pr !== null} onOpenChange={(o) => !o && onCancel()}>
      <AlertDialogContent data-testid="replace-dialog">
        <AlertDialogHeader>
          <AlertDialogTitle>This replaces the work on PR #{pr}</AlertDialogTitle>
          <AlertDialogDescription>
            The branch starts again from the base branch. The current head of PR #{pr} is kept as a ref and the PR gets a
            comment saying so, but the new run does not build on that work and its changes need a person's review before they merge.
          </AlertDialogDescription>
        </AlertDialogHeader>
        <AlertDialogFooter className="max-md:flex-col-reverse">
          <AlertDialogCancel className="max-md:h-11">Keep the PR</AlertDialogCancel>
          <AlertDialogAction variant="destructive" className="max-md:h-11" data-testid="replace-confirm" onClick={onConfirm}>
            Replace
          </AlertDialogAction>
        </AlertDialogFooter>
      </AlertDialogContent>
    </AlertDialog>
  )
}
