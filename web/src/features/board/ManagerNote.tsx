import { CompassIcon, Loader2Icon, Undo2Icon } from 'lucide-react'
import { useState } from 'react'
import { Link } from 'react-router'
import { ConfirmSheet } from '@/components/confirm-sheet'
import { useIsMobile } from '@/hooks/use-mobile'
import { repoPath, useRepoId } from '@/lib/repo'
import { cn } from '@/lib/utils'
import type { ManagerNoteData } from './noteFor'

const TONE: Record<ManagerNoteData['tone'], string> = {
  looking: 'text-muted-foreground',
  suggests: 'text-status-warn-text',
  acted: 'text-status-ok-text',
}

/** The one line the manager leaves on a card: a link to the problem in its log, and Undo while an automatic action can be taken back. */
export function ManagerNote({ ticket, note, onUndo, undoing = null }: { ticket: number; note: ManagerNoteData; onUndo?: (eventId: number) => void; undoing?: number | null }) {
  const repo = useRepoId()
  const mobile = useIsMobile()
  // The Undo button sits next to a full-width link on a phone: ask before taking an action back.
  const [confirming, setConfirming] = useState(false)
  const to = `${repoPath(repo, '/manager')}${note.problemKey ? `?problem=${encodeURIComponent(note.problemKey)}` : ''}`
  return (
    <div data-testid={`manager-note-${ticket}`} className="flex items-center gap-1 px-3 pb-3 text-[11px] leading-snug">
      <Link
        to={to}
        title="Open in the manager log"
        aria-label={`${note.text}, open in the log`}
        className={cn(
          'flex min-h-5 min-w-0 flex-1 items-center gap-1.5 rounded px-0.5 hover:underline focus-visible:ring-2 focus-visible:ring-ring/50 focus-visible:outline-none max-md:min-h-11',
          TONE[note.tone],
        )}
      >
        <CompassIcon className="size-3 shrink-0" aria-hidden />
        <span className="min-w-0 break-words">{note.text}</span>
        {note.tone === 'suggests' && <span className="shrink-0 font-medium underline">Review</span>}
      </Link>
      {note.undoId != null && onUndo && (
        <button
          type="button"
          disabled={undoing === note.undoId}
          data-testid={`manager-note-undo-${ticket}`}
          aria-label={`Undo: ${note.text}`}
          onClick={(e) => {
            e.stopPropagation()
            if (mobile) setConfirming(true)
            else onUndo(note.undoId!)
          }}
          className="inline-flex min-h-5 shrink-0 items-center gap-1 rounded px-1.5 font-medium text-foreground underline-offset-2 hover:underline focus-visible:ring-2 focus-visible:ring-ring/50 focus-visible:outline-none disabled:opacity-50 max-md:min-h-11 max-md:px-3"
        >
          {undoing === note.undoId ? <Loader2Icon className="size-3 animate-spin" aria-hidden /> : <Undo2Icon className="size-3" aria-hidden />} Undo
        </button>
      )}
      {note.undoId != null && onUndo && (
        <ConfirmSheet
          open={confirming}
          title="Undo this action?"
          description={note.text}
          confirmLabel="Undo"
          testId={`manager-note-undo-dialog-${ticket}`}
          confirmTestId={`manager-note-undo-confirm-${ticket}`}
          onCancel={() => setConfirming(false)}
          onConfirm={() => { setConfirming(false); onUndo(note.undoId!) }}
        />
      )}
    </div>
  )
}
