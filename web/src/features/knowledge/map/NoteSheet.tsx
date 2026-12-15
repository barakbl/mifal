import { XIcon } from 'lucide-react'
import { Button } from '@/components/ui/button'
import { Drawer, DrawerContent, DrawerDescription, DrawerTitle } from '@/components/ui/drawer'
import type { BrainMapNote } from '@/lib/api/types'
import type { Hops } from './focus'
import { HopsControl } from './FocusBar'
import { HEALTH_BY_KEY, healthOf } from './health'
import { HealthMark } from './HealthMark'
import { CLUSTER_LABEL, clusterColor, clusterOf, repoOf, usageOf } from './style'

function LinkList({ title, notes, onPick }: { title: string; notes: BrainMapNote[]; onPick: (id: string) => void }) {
  if (notes.length === 0) return null
  return (
    <section aria-label={title} className="min-w-0">
      <h3 className="mb-1 text-xs font-semibold uppercase tracking-wide text-muted-foreground">{title} <span className="tabular-nums font-normal">{notes.length}</span></h3>
      <ul className="grid grid-cols-[minmax(0,1fr)] gap-1">
        {notes.map((n) => (
          <li key={n.id}>
            <button type="button" data-testid="sheet-link" onClick={() => onPick(n.id)} className="flex min-h-11 w-full items-center gap-2 rounded-lg border bg-card px-3 text-left text-sm active:bg-muted">
              <span className="size-2.5 shrink-0 rounded-full" style={{ background: clusterColor(clusterOf(n)) }} />
              <span className="min-w-0 flex-1 truncate">{n.title}</span>
              <span className="shrink-0 text-xs text-muted-foreground">{CLUSTER_LABEL[clusterOf(n)]}</span>
            </button>
          </li>
        ))}
      </ul>
    </section>
  )
}

/** Phone: tapping a box opens this bottom sheet (focus mode on a small screen). The map stays usable behind it, a swipe
 *  down or Esc closes it and ends focus. */
export function NoteSheet({ note, whole, outgoing, incoming, hops, onHops, onFocus, onExit, onOpen }: {
  note: BrainMapNote | null
  whole: boolean
  outgoing: BrainMapNote[]
  incoming: BrainMapNote[]
  hops: Hops
  onHops: (h: Hops) => void
  onFocus: (id: string) => void
  onExit: () => void
  onOpen?: () => void
}) {
  const health = note ? healthOf(note) : []
  const used = note ? usageOf(note) : 0
  return (
    <Drawer open={note !== null} onOpenChange={(o) => { if (!o) onExit() }} modal={false} showSwipeHandle>
      <DrawerContent data-testid="note-sheet" className="brain-map max-h-[42dvh] pb-[env(safe-area-inset-bottom)]">
        {note && (
          <div className="grid min-h-0 min-w-0 grid-cols-[minmax(0,1fr)] gap-3 overflow-y-auto px-4 pb-4 pt-2">
            <div className="grid gap-1">
              <DrawerTitle className="text-left text-lg leading-snug">{note.title}</DrawerTitle>
              <DrawerDescription className="text-left">
                <span className="font-medium" style={{ color: clusterColor(clusterOf(note)) }}>{CLUSTER_LABEL[clusterOf(note)]}</span>
                {whole && <> · {repoOf(note)}</>}
                {note.kind && <> · {note.kind}</>} · used {used} {used === 1 ? 'time' : 'times'}
              </DrawerDescription>
              {health.length > 0 && (
                <ul className="flex flex-wrap gap-1.5 pt-1" aria-label="Health">
                  {health.map((k) => (
                    <li key={k} className="inline-flex h-7 items-center gap-1.5 rounded-full border bg-card px-2.5 text-xs"><HealthMark k={k} />{HEALTH_BY_KEY[k]?.long ?? k}</li>
                  ))}
                </ul>
              )}
            </div>
            <div className="flex items-center gap-2">
              <HopsControl hops={hops} onHops={onHops} className="min-w-0 flex-1" />
              {onOpen && <Button variant="outline" size="sm" className="h-9" onClick={onOpen} data-testid="sheet-open">Open note</Button>}
              <Button variant="outline" size="sm" className="h-9 gap-1" onClick={onExit} data-testid="sheet-exit"><XIcon /> Exit focus</Button>
            </div>
            <LinkList title="Links to" notes={outgoing} onPick={onFocus} />
            <LinkList title="Linked from" notes={incoming} onPick={onFocus} />
            {outgoing.length === 0 && incoming.length === 0 && <p className="text-sm text-muted-foreground">No links to or from this note.</p>}
          </div>
        )}
      </DrawerContent>
    </Drawer>
  )
}
