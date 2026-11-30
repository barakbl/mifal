import {
  AlertDialog, AlertDialogAction, AlertDialogCancel, AlertDialogContent, AlertDialogDescription, AlertDialogFooter,
  AlertDialogHeader, AlertDialogTitle,
} from '@/components/ui/alert-dialog'

/** Asked before a person's action restarts a ticket from the base while its PR is still open. */
export function ReplaceWorkDialog({ open, title, prNumber, onCancel, onConfirm }: {
  open: boolean
  title: string
  prNumber?: number
  onCancel: () => void
  onConfirm: () => void
}) {
  return (
    <AlertDialog open={open} onOpenChange={(o) => !o && onCancel()}>
      <AlertDialogContent data-testid="retry-dialog">
        <AlertDialogHeader>
          <AlertDialogTitle>{title}</AlertDialogTitle>
          <AlertDialogDescription>
            This replaces the work on PR #{prNumber}. The branch starts from the base again. The previous version stays recoverable: its commit is saved under a mifal/replaced ref, and the PR gets a comment naming it.
          </AlertDialogDescription>
        </AlertDialogHeader>
        <AlertDialogFooter>
          <AlertDialogCancel>Keep the work</AlertDialogCancel>
          <AlertDialogAction variant="destructive" data-testid="retry-confirm" onClick={() => { onConfirm(); onCancel() }}>
            Replace the work
          </AlertDialogAction>
        </AlertDialogFooter>
      </AlertDialogContent>
    </AlertDialog>
  )
}
