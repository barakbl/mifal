import { Hint } from '@/components/hint'
import { useState } from 'react'
import { Sheet, SheetContent, SheetDescription, SheetHeader, SheetTitle } from '@/components/ui/sheet'
import { Skeleton } from '@/components/ui/skeleton'
import { LoadError } from '@/features/settings/layout'
import { relativeTime } from '@/features/workflows/format'
import { useIsMobile } from '@/hooks/use-mobile'
import { useToggleHistory } from './hooks'
import { STATES } from './lib'

const label = (s: string | null) => (s === null ? 'created' : (STATES.find((x) => x.value === s)?.label ?? s))

export function HistoryDrawer({ target, onClose }: { target: { repo: string; service: string; name: string } | null; onClose: () => void }) {
  const mobile = useIsMobile()
  const q = useToggleHistory(target?.repo ?? null, target?.name ?? null)
  const [last, setLast] = useState(target)
  if (target && target !== last) setLast(target) // keep the title while the sheet animates closed
  const shown = target ?? last
  return (
    <Sheet open={target !== null} onOpenChange={(o) => !o && onClose()}>
      <SheetContent side={mobile ? 'bottom' : 'right'} data-testid="history-drawer" className="max-md:max-h-[85dvh] sm:max-w-md">
        <SheetHeader>
          <SheetTitle>History of {shown?.name}</SheetTitle>
          <SheetDescription>{shown?.service}</SheetDescription>
        </SheetHeader>
        <div className="min-h-0 flex-1 overflow-y-auto px-4 pb-6">
          {q.isPending ? (
            <div className="space-y-2" aria-busy="true" aria-label="Loading history">{[0, 1, 2].map((i) => <Skeleton key={i} className="h-12 w-full" />)}</div>
          ) : q.isError ? (
            <LoadError title="Couldn’t load the history" error={q.error as Error} onRetry={() => void q.refetch()} retrying={q.isFetching} testId="history-error" />
          ) : q.data.length === 0 ? (
            <p data-testid="history-empty" className="py-8 text-center text-sm text-muted-foreground">No changes recorded yet.</p>
          ) : (
            <ol className="space-y-3 border-l pl-4">
              {q.data.map((h, i) => (
                <li key={`${h.at}-${i}`} data-testid="history-entry" className="relative text-sm">
                  <span aria-hidden className="absolute top-1.5 -left-[1.3rem] size-2 rounded-full bg-brand" />
                  <p className="font-medium">
                    {h.from_state === null ? `Created as ${label(h.to_state)}` : h.from_state === h.to_state ? 'Description edited' : `${label(h.from_state)} → ${label(h.to_state)}`}
                  </p>
                  <p className="text-xs text-muted-foreground">
                    {h.by || 'unknown'} · <Hint text={h.at}><time dateTime={h.at}>{relativeTime(h.at) || h.at}</time></Hint>
                  </p>
                </li>
              ))}
            </ol>
          )}
        </div>
      </SheetContent>
    </Sheet>
  )
}
