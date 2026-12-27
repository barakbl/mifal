// The run view as a right-hand sheet (board: `?run=<ticket>/<seq>`); full screen on mobile.
import { useCallback } from 'react'
import { MaximizeIcon } from 'lucide-react'
import { Link, useSearchParams } from 'react-router'
import { Sheet, SheetClose, SheetContent, SheetDescription, SheetTitle } from '@/components/ui/sheet'
import { Button, buttonVariants } from '@/components/ui/button'
import { XIcon } from 'lucide-react'
import { repoPath, useRepoId } from '@/lib/repo'
import { RunView } from './RunView'

export interface RunSheetProps {
  ticket: string
  seq: number
  open: boolean
  onOpenChange: (open: boolean) => void
}

export function RunSheet({ ticket, seq, open, onOpenChange }: RunSheetProps) {
  const [, setParams] = useSearchParams()
  const repo = useRepoId()
  const onSelectSeq = useCallback(
    (s: number) => setParams((p) => { const n = new URLSearchParams(p); n.set('run', `${ticket}/${s}`); return n }, { replace: true }),
    [ticket, setParams],
  )
  return (
    <Sheet open={open} onOpenChange={onOpenChange}>
      <SheetContent
        side="right"
        showCloseButton={false}
        data-testid="run-sheet"
        className="w-full! max-w-none! gap-0 p-0 data-[side=right]:right-0! data-[side=right]:pr-(--safe-right) sm:w-[min(880px,100vw)]!"
      >
        <SheetTitle className="sr-only">{ticket === 'explore' ? 'Explore run' : `Issue #${ticket}`}, run {seq}</SheetTitle>
        <SheetDescription className="sr-only">Steps, timings, traces and results of this run.</SheetDescription>
        <div className="flex h-12 shrink-0 items-center gap-2 border-b px-3 sm:px-4">
          <SheetClose render={<Button variant="ghost" size="icon-sm" aria-label="Close run view" />}><XIcon /></SheetClose>
          <span className="flex-1 truncate text-sm text-muted-foreground">{ticket === 'explore' ? 'Explorer' : `Issue #${ticket}`} · Run {seq}</span>
          <Link to={repoPath(repo, `/runs/${ticket}/${seq}`)} className={buttonVariants({ variant: 'outline', size: 'sm' })} data-testid="open-full-page">
            <MaximizeIcon />Open full page
          </Link>
        </div>
        <div className="min-h-0 flex-1 overflow-y-auto overscroll-contain p-4 sm:px-6" style={{ ["--sheet-bar-bottom" as string]: "0px" }} data-testid="run-sheet-scroll">
          <RunView ticket={ticket} seq={seq} onSelectSeq={onSelectSeq} />
        </div>
      </SheetContent>
    </Sheet>
  )
}
