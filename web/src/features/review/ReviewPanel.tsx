import { MessageSquareMoreIcon, XIcon } from 'lucide-react'
import { Button } from '@/components/ui/button'
import { Sheet, SheetClose, SheetContent, SheetDescription, SheetTitle } from '@/components/ui/sheet'
import { ReviewForm, type ReviewFormProps } from './ReviewForm'

export interface ReviewPanelProps extends Omit<ReviewFormProps, 'layout'> {
  open: boolean
  onOpenChange: (open: boolean) => void
  /** issue title, shown under the heading */
  title?: string
}

/**
 * The answer panel for a run that waits at a User review: a right-hand sheet on desktop, full screen on phones.
 * Opened from the board card, the issue sheet and the run view.
 */
export function ReviewPanel({ open, onOpenChange, title, onDone, ...form }: ReviewPanelProps) {
  return (
    <Sheet open={open} onOpenChange={onOpenChange}>
      <SheetContent
        side="right"
        showCloseButton={false}
        data-testid="review-panel"
        className="w-full! max-w-none! gap-0 p-0 sm:w-[min(640px,100vw)]!"
      >
        <div className="flex shrink-0 items-start gap-3 border-b p-4 pt-[max(1rem,env(safe-area-inset-top))] sm:px-5">
          <span className="mt-0.5 grid size-8 shrink-0 place-items-center rounded-lg bg-brand/12 text-brand"><MessageSquareMoreIcon className="size-4" aria-hidden /></span>
          <div className="min-w-0 flex-1">
            <SheetTitle className="text-base leading-snug font-semibold">Waiting for your answer</SheetTitle>
            <SheetDescription className="mt-0.5 line-clamp-2 text-sm break-words text-muted-foreground">
              <span className="font-mono text-xs">#{form.number}</span>{title ? ` ${title}` : ''}
            </SheetDescription>
          </div>
          <SheetClose render={<Button variant="ghost" size="icon-sm" aria-label="Close" className="max-md:size-11" />}><XIcon /></SheetClose>
        </div>
        <ReviewForm {...form} layout="sheet" onDone={(r) => { onDone?.(r); onOpenChange(false) }} />
      </SheetContent>
    </Sheet>
  )
}
