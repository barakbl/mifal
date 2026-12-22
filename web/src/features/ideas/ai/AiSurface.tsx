import type { ReactNode } from 'react'
import { Dialog, DialogContent, DialogDescription, DialogTitle } from '@/components/ui/dialog'
import { Sheet, SheetContent, SheetDescription, SheetTitle } from '@/components/ui/sheet'
import { cn } from '@/lib/utils'

interface Props {
  /** `dialog`: a centred panel on a desktop (Grill me). `sheet`: a drawer on the right (Review, Chat). A phone gets a full screen either way. */
  kind: 'dialog' | 'sheet'
  title: string
  description: string
  testId: string
  onClose: () => void
  /** Escape, the X and a click outside call this instead of `onClose` when set (to ask first) */
  onRequestClose?: () => void
  children: ReactNode
  /** pinned under the scrolling body: the answer box and its buttons, or the chat input */
  footer?: ReactNode
}

const FULL = 'max-md:inset-0 max-md:h-dvh max-md:max-h-dvh max-md:w-full max-md:max-w-none max-md:rounded-none'

/** The frame of Grill me, Review and Chat: a title, a body that scrolls and a footer that stays. Focus moves in on open and
 *  back to the button that opened it on close (the dialog primitive does both); Escape and the close button close it. */
export function AiSurface({ kind, title, description, testId, onClose, onRequestClose, children, footer }: Props) {
  const requestClose = onRequestClose ?? onClose
  const body = (
    <>
      <header className="shrink-0 border-b px-4 py-3 pr-14">
        {kind === 'dialog' ? <DialogTitle className="text-base font-semibold">{title}</DialogTitle> : <SheetTitle className="text-base font-semibold">{title}</SheetTitle>}
        {kind === 'dialog' ? <DialogDescription className="text-sm text-muted-foreground">{description}</DialogDescription> : <SheetDescription>{description}</SheetDescription>}
      </header>
      <div className="min-h-0 flex-1 overflow-y-auto px-4 py-4">{children}</div>
      {footer && <footer className="shrink-0 border-t px-4 py-3 pb-[calc(0.75rem+env(safe-area-inset-bottom))]">{footer}</footer>}
    </>
  )
  if (kind === 'dialog') {
    return (
      <Dialog open onOpenChange={(o) => { if (!o) requestClose() }}>
        <DialogContent data-testid={testId} className={cn('flex max-h-[min(46rem,92dvh)] flex-col gap-0 overflow-hidden p-0 sm:max-w-2xl', FULL, 'max-md:top-0 max-md:left-0 max-md:translate-x-0 max-md:translate-y-0')}>{body}</DialogContent>
      </Dialog>
    )
  }
  return (
    <Sheet open onOpenChange={(o) => { if (!o) requestClose() }}>
      <SheetContent side="right" data-testid={testId} className={cn('gap-0 p-0 data-[side=right]:sm:max-w-lg', FULL, 'max-md:data-[side=right]:w-full')}>{body}</SheetContent>
    </Sheet>
  )
}
