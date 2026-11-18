import { useEffect, useState } from 'react'
import { AlertDialog, AlertDialogAction, AlertDialogCancel, AlertDialogContent, AlertDialogDescription, AlertDialogFooter, AlertDialogHeader, AlertDialogTitle } from '@/components/ui/alert-dialog'
import { Button } from '@/components/ui/button'
import { Dialog, DialogContent, DialogDescription, DialogFooter, DialogHeader, DialogTitle } from '@/components/ui/dialog'
import { Input } from '@/components/ui/input'
import { ActivationDialogs } from '../activation'
import { formatRelative } from '../lib/hooks'
import { useIssues } from '../lib/queries'
import { countIssues } from '../model/validation'
import { usePersistence } from '../persistence'

export function EditorDialogs() {
  const p = usePersistence()
  const { issues } = useIssues()
  const { errors, warnings } = countIssues(issues)
  return (
    <>
      <AlertDialog open={p.confirmSaveOpen} onOpenChange={p.setConfirmSaveOpen}>
        <AlertDialogContent data-testid="confirm-save-dialog">
          <AlertDialogHeader>
            <AlertDialogTitle>Save with problems?</AlertDialogTitle>
            <AlertDialogDescription>
              This factory has {errors} error{errors === 1 ? '' : 's'}{warnings ? ` and ${warnings} warning${warnings === 1 ? '' : 's'}` : ''}. It can be saved, but it will not run until they are fixed.
            </AlertDialogDescription>
          </AlertDialogHeader>
          <AlertDialogFooter>
            <AlertDialogCancel>Keep editing</AlertDialogCancel>
            <AlertDialogAction data-testid="save-anyway-button" onClick={() => void p.save({ force: true })}>Save anyway</AlertDialogAction>
          </AlertDialogFooter>
        </AlertDialogContent>
      </AlertDialog>

      <AlertDialog open={p.confirmDiscardOpen} onOpenChange={p.setConfirmDiscardOpen}>
        <AlertDialogContent>
          <AlertDialogHeader>
            <AlertDialogTitle>Discard unsaved changes?</AlertDialogTitle>
            <AlertDialogDescription>The editor goes back to the last saved version. The autosaved draft is deleted.</AlertDialogDescription>
          </AlertDialogHeader>
          <AlertDialogFooter>
            <AlertDialogCancel>Keep editing</AlertDialogCancel>
            <AlertDialogAction variant="destructive" data-testid="discard-confirm" onClick={() => void p.discardChanges()}>Discard changes</AlertDialogAction>
          </AlertDialogFooter>
        </AlertDialogContent>
      </AlertDialog>

      <AlertDialog open={p.confirmDeleteOpen} onOpenChange={p.setConfirmDeleteOpen}>
        <AlertDialogContent>
          <AlertDialogHeader>
            <AlertDialogTitle>Delete “{p.name}”?</AlertDialogTitle>
            <AlertDialogDescription>This removes the factory and its draft from this project. It cannot be undone.</AlertDialogDescription>
          </AlertDialogHeader>
          <AlertDialogFooter>
            <AlertDialogCancel>Cancel</AlertDialogCancel>
            <AlertDialogAction variant="destructive" data-testid="delete-confirm" onClick={() => void p.deleteFactory()}>Delete factory</AlertDialogAction>
          </AlertDialogFooter>
        </AlertDialogContent>
      </AlertDialog>

      <AlertDialog open={!!p.leave} onOpenChange={(o) => !o && p.leave?.cancel()}>
        <AlertDialogContent data-testid="leave-dialog">
          <AlertDialogHeader>
            <AlertDialogTitle>Leave with unsaved changes?</AlertDialogTitle>
            <AlertDialogDescription>Your changes are kept as a draft and offered again the next time you open this factory. They are not part of the saved version.</AlertDialogDescription>
          </AlertDialogHeader>
          <AlertDialogFooter>
            <AlertDialogCancel data-testid="leave-stay">Stay</AlertDialogCancel>
            <AlertDialogAction variant="destructive" data-testid="leave-confirm" onClick={() => p.leave?.proceed()}>Leave</AlertDialogAction>
          </AlertDialogFooter>
        </AlertDialogContent>
      </AlertDialog>

      <SaveAsDialog />
      <ActivationDialogs />
    </>
  )
}

function SaveAsDialog() {
  const p = usePersistence()
  const mode = p.saveAsOpen
  const [value, setValue] = useState('')
  const [error, setError] = useState<string | null>(null)
  const [busy, setBusy] = useState(false)
  useEffect(() => {
    if (mode) {
      setValue(`${p.name}-${mode === 'duplicate' ? 'copy' : 'v2'}`)
      setError(null)
      setBusy(false)
    }
  }, [mode, p.name])
  const title = mode === 'duplicate' ? 'Duplicate factory' : 'Save as…'
  const submit = async (e: React.FormEvent) => {
    e.preventDefault()
    setBusy(true)
    const r = await p.saveAs(value)
    setBusy(false)
    if (!r.ok) setError(r.error)
  }
  return (
    <Dialog open={!!mode} onOpenChange={(o) => !o && p.setSaveAsOpen(null)}>
      <DialogContent data-testid="save-as-dialog">
        <form onSubmit={submit} className="grid gap-4">
          <DialogHeader>
            <DialogTitle>{title}</DialogTitle>
            <DialogDescription>Creates a new factory with the current content, including unsaved changes. “{p.name}” stays as it is.</DialogDescription>
          </DialogHeader>
          <div className="grid gap-1.5">
            <label htmlFor="save-as-name" className="text-xs font-medium text-muted-foreground">New factory name</label>
            <Input
              id="save-as-name"
              data-testid="save-as-name"
              value={value}
              autoFocus
              autoComplete="off"
              spellCheck={false}
              aria-invalid={!!error}
              className="h-10 font-mono text-[13px] md:h-8"
              onChange={(e) => { setValue(e.target.value); setError(null) }}
            />
            {error && <p role="alert" className="text-xs text-destructive">{error}</p>}
          </div>
          <DialogFooter>
            <Button type="button" variant="outline" onClick={() => p.setSaveAsOpen(null)}>Cancel</Button>
            <Button type="submit" data-testid="save-as-submit" disabled={busy || !value.trim()}>{mode === 'duplicate' ? 'Duplicate' : 'Save as'}</Button>
          </DialogFooter>
        </form>
      </DialogContent>
    </Dialog>
  )
}

export function DraftBanner() {
  const p = usePersistence()
  if (!p.banner) return null
  return (
    <div
      role="region"
      aria-label="Unsaved draft"
      data-testid="draft-banner"
      className="flex shrink-0 flex-wrap items-center gap-x-3 gap-y-2 border-b bg-node-check/10 px-3 py-2 text-sm"
    >
      <span className="min-w-0 flex-1">
        Unsaved draft from <strong className="font-medium">{formatRelative(p.banner.at)}</strong> is newer than the saved version.
      </span>
      <div className="flex gap-2">
        <Button size="sm" data-testid="draft-restore" className="max-md:h-10 max-md:px-4" onClick={p.restoreDraft}>Restore</Button>
        <Button size="sm" variant="outline" data-testid="draft-discard" className="max-md:h-10 max-md:px-4" onClick={() => void p.dismissDraft()}>Discard</Button>
      </div>
    </div>
  )
}
