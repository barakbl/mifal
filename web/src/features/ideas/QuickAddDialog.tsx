import { useEffect, useRef, useState } from 'react'
import { LightbulbIcon, PlusIcon } from 'lucide-react'
import { useQueryClient } from '@tanstack/react-query'
import { toast } from 'sonner'
import { Button } from '@/components/ui/button'
import { Textarea } from '@/components/ui/textarea'
import { useAutoFocus, useIsMobile } from '@/hooks/use-mobile'
import { api, qk } from '@/lib/api/client'
import type { IdeaCreated } from '@/lib/api/types'
import { useRepoId } from '@/lib/repo'
import { cn } from '@/lib/utils'
import { useCreateIdea } from './hooks'
import { SavedNotice } from './SavedNotice'

/** The header quick add: a 340 px popover under the + Idea button (a card under the header on a phone) with one text field.
 *  A failure shows under the field and keeps the text; a save shows "Saved to Spark." with the suggested tags and Open idea. */
export function QuickAddDialog({ open, onOpenChange }: { open: boolean; onOpenChange: (open: boolean) => void }) {
  const repo = useRepoId()
  const qc = useQueryClient()
  const [text, setText] = useState('')
  const [error, setError] = useState<string | null>(null)
  const [saved, setSaved] = useState<IdeaCreated | null>(null)
  const autoFocusOk = useAutoFocus()
  const mobile = useIsMobile()
  const create = useCreateIdea()
  const box = useRef<HTMLDivElement>(null)
  const close = () => { setError(null); setSaved(null); onOpenChange(false) }

  useEffect(() => {
    if (!open) return
    const onKey = (e: KeyboardEvent) => { if (e.key === 'Escape') { setError(null); setSaved(null); onOpenChange(false) } }
    const onDown = (e: PointerEvent) => {
      const target = e.target as Element | null
      if (box.current && target && !box.current.contains(target) && !target.closest('[data-testid="quick-add-idea"]')) { setError(null); setSaved(null); onOpenChange(false) }
    }
    document.addEventListener('keydown', onKey)
    document.addEventListener('pointerdown', onDown)
    return () => { document.removeEventListener('keydown', onKey); document.removeEventListener('pointerdown', onDown) }
  }, [open, onOpenChange])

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
        onSuccess: (created) => { setText(''); setSaved(created) },
        onError: (e) => setError(`Could not save the idea: ${e.message}`),
      },
    )
  }
  if (!open) return null
  return (
    <div
      ref={box}
      role="dialog"
      aria-label="Quick add idea"
      data-testid="quick-add-popover"
      className={cn(
        'z-50 border bg-popover p-4 text-popover-foreground shadow-lg',
        mobile ? 'fixed inset-x-3 top-[calc(3.5rem+var(--safe-top)+0.5rem)] right-[calc(0.75rem+var(--safe-right))] left-[calc(0.75rem+var(--safe-left))] rounded-xl' : 'absolute top-[calc(100%+0.5rem)] right-0 w-[340px] rounded-xl',
      )}
    >
      {saved ? (
        <SavedNotice created={saved} onTags={saveTags} onClose={close} className="flex-col items-start [&>span:last-child]:ml-0" />
      ) : (
        <form data-testid="quick-add-form" className="flex flex-col gap-3" onSubmit={(e) => { e.preventDefault(); save() }}>
          <label htmlFor="quick-add-input" className="flex items-center gap-1.5 text-sm font-medium"><LightbulbIcon className="size-4 text-amber-500" aria-hidden />New idea</label>
          <p className="-mt-2 text-xs text-muted-foreground">One line is enough. You can add notes later.</p>
          <Textarea
            id="quick-add-input"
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
            <Button type="button" variant="outline" className="max-md:h-11 max-md:flex-1" onClick={close}>Cancel</Button>
            <Button type="submit" disabled={create.isPending} className="max-md:h-11 max-md:flex-1">{create.isPending ? 'Saving…' : 'Save'}</Button>
          </div>
        </form>
      )}
    </div>
  )
}

/** The header button that opens the quick add; only inside an open repo. The popover hangs under it. */
export function QuickAddButton() {
  const [open, setOpen] = useState(false)
  return (
    <div className="relative shrink-0">
      <Button
        variant="outline"
        data-testid="quick-add-idea"
        aria-label="Quick add idea"
        aria-expanded={open}
        onClick={() => setOpen((o) => !o)}
        className="shrink-0 gap-1.5 md:max-xl:size-8 max-md:size-11 max-xl:px-0 xl:h-8"
      >
        <PlusIcon className="size-4" />
        <span className="max-xl:sr-only">Idea</span>
      </Button>
      <QuickAddDialog open={open} onOpenChange={setOpen} />
    </div>
  )
}
