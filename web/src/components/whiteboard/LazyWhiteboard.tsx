import { lazy, Suspense } from 'react'
import { LoaderCircleIcon } from 'lucide-react'
import type { WhiteboardProps } from './Whiteboard'

export type { WhiteboardHandle } from './Whiteboard'

// the editor is large: it loads when a board is first opened
const Whiteboard = lazy(() => import('./Whiteboard'))

/** The shared whiteboard, loaded on demand. Any bot chat can render it and pass the board to the bot. */
export function LazyWhiteboard(props: WhiteboardProps) {
  return (
    <Suspense
      fallback={
        <div className="flex h-full min-h-72 items-center justify-center gap-2 text-sm text-muted-foreground" data-testid="whiteboard-loading">
          <LoaderCircleIcon className="size-4 animate-spin" aria-hidden /> Loading the board…
        </div>
      }
    >
      <Whiteboard {...props} />
    </Suspense>
  )
}
