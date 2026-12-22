import { useState } from 'react'
import { PlusIcon } from 'lucide-react'
import { useQueryClient } from '@tanstack/react-query'
import { ResponsiveModal } from '@/components/responsive-modal'
import { Button } from '@/components/ui/button'
import { Textarea } from '@/components/ui/textarea'
import { toast } from 'sonner'
import { useAutoFocus, useIsMobile } from '@/hooks/use-mobile'
import { api, qk } from '@/lib/api/client'
import { useRepoId } from '@/lib/repo'
import { useCreateIdea } from './hooks'
import { showSavedToast } from './SavedNotice'

/** The header quick add: a compact modal (a bottom sheet on a phone) with one text field. A failure shows under the
 *  field and keeps the text; a save closes it and toasts the suggested tags. */
export function QuickAddDialog({ open, onOpenChange }: { open: boolean; onOpenChange: (open: boolean) => void }) {
  const repo = useRepoId()
  const qc = useQueryClient()
  const [text, setText] = useState('')
  const [error, setError] = useState<string | null>(null)
  const autoFocusOk = useAutoFocus()
  const mobile = useIsMobile()
  const create = useCreateIdea()
  const close = (next: boolean) => {
    if (!next) setError(null)
    onOpenChange(next)
  }
  const saveTags = (id: number, tags: string[]) => {
    api.patchIdea(repo, id, { tags }).then(() => qc.invalidateQueries({ queryKey: qk.ideas(repo) })).catch((e: Error) => {
      console.error('idea tags', e)
      toast.error(`The tags were not saved: ${e.message}. The idea is saved.`)
    })
  }
  const save = () => {
    if (!text.trim()) {
      setError('Write something first: one line is enough.')
      return
    }
    setError(null)
    create.mutate(
      { text, source_kind: 'header' },
      {
        onSuccess: (created) => { setText(''); onOpenChange(false); showSavedToast(created, saveTags) },
        onError: (e) => setError(`Could not save the idea: ${e.message}`),
      },
    )
  }
  return (
    <ResponsiveModal open={open} onOpenChange={close} title="Quick add an idea" description="One line is enough. You can add notes later.">
      <form data-testid="quick-add-form" className="flex flex-col gap-3" onSubmit={(e) => { e.preventDefault(); save() }}>
        <Textarea
          value={text}
          onChange={(e) => { setText(e.target.value); if (error) setError(null) }}
          onKeyDown={(e) => { if (e.key === 'Enter' && !mobile && !e.shiftKey && !e.nativeEvent.isComposing) { e.preventDefault(); save() } }}
          placeholder="Drop an idea…"
          aria-label="New idea"
          aria-invalid={error ? true : undefined}
          aria-describedby={error ? 'quick-add-error' : undefined}
          maxLength={2000}
          rows={3}
          autoFocus={autoFocusOk}
        />
        {error && <p id="quick-add-error" role="alert" className="text-sm text-destructive">{error}</p>}
        <div className="flex justify-end gap-2">
          <Button type="button" variant="outline" className="max-md:h-11 max-md:flex-1" onClick={() => close(false)}>Cancel</Button>
          <Button type="submit" disabled={create.isPending} className="max-md:h-11 max-md:flex-1">{create.isPending ? 'Saving…' : 'Save'}</Button>
        </div>
      </form>
    </ResponsiveModal>
  )
}

/** The header button that opens the quick add; only inside an open repo. */
export function QuickAddButton() {
  const [open, setOpen] = useState(false)
  return (
    <>
      <Button
        variant="outline"
        data-testid="quick-add-idea"
        aria-label="Quick add idea"
        onClick={() => setOpen(true)}
        className="shrink-0 gap-1.5 md:max-xl:size-8 max-md:size-11 max-xl:px-0 xl:h-8"
      >
        <PlusIcon className="size-4" />
        <span className="max-xl:sr-only">Idea</span>
      </Button>
      {open && <QuickAddDialog open={open} onOpenChange={setOpen} />}
    </>
  )
}
