// "Rebuild options from brief": the button (and its phone overflow item), the brief-changed notice and the dialog.
// Shared by the Canvas and the Options and Build step cards, so a changed brief can be rebuilt from either.
import { RotateCcwIcon } from 'lucide-react'
import { Button } from '@/components/ui/button'
import { Dialog, DialogContent, DialogDescription, DialogHeader, DialogTitle } from '@/components/ui/dialog'
import type { StudioState } from '@/lib/api/types'
import { OverflowMenu } from './OverflowMenu'
import { OptionsSetup } from './OptionsSetup'

export function RebuildButtons({ briefChanged, canRebuild, onOpen, testId = 'canvas-more-actions' }: {
  briefChanged: boolean; canRebuild: boolean; onOpen: () => void; testId?: string
}) {
  return (
    <>
      {canRebuild && (
        <Button variant={briefChanged ? 'default' : 'outline'} size="sm" className="max-md:hidden" data-testid="rebuild-options" onClick={onOpen}>
          <RotateCcwIcon /> Rebuild options from brief
        </Button>
      )}
      <OverflowMenu
        testId={testId} label="Options actions"
        items={canRebuild ? [{ id: 'rebuild-options', label: 'Rebuild options from brief', icon: <RotateCcwIcon />, onSelect: onOpen }] : []}
      />
    </>
  )
}

export function BriefChangedNote({ show }: { show: boolean }) {
  if (!show) return null
  return (
    <p data-testid="brief-changed-note" className="text-xs text-muted-foreground">The brief changed since these options were built. Rebuild them, or ask for the change in one option.</p>
  )
}

export function RebuildDialog({ number, state, open, onOpenChange, onStarted }: {
  number: number; state: StudioState; open: boolean; onOpenChange: (open: boolean) => void; onStarted: () => void
}) {
  return (
    <Dialog open={open} onOpenChange={onOpenChange}>
      <DialogContent className="max-h-[92dvh] w-full max-w-[calc(100%-1rem)] overflow-y-auto sm:max-w-3xl" data-testid="rebuild-dialog">
        <DialogHeader>
          <DialogTitle>Rebuild options from brief</DialogTitle>
          <DialogDescription>Earlier options and versions stay in history.</DialogDescription>
        </DialogHeader>
        <OptionsSetup number={number} state={state} rebuild onStarted={onStarted} />
      </DialogContent>
    </Dialog>
  )
}
