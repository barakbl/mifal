import { Sheet, SheetContent, SheetDescription, SheetHeader, SheetTitle } from '@/components/ui/sheet'
import type { SurfaceDetail } from '@/lib/api/types'
import { StatusChip } from './StatusChip'

const MUTANT_LABEL = { flip_condition: 'condition flipped', drop_call: 'call dropped', change_constant: 'constant changed' } as const

function List({ title, empty, children, testId }: { title: string; empty: string; children: React.ReactNode[]; testId: string }) {
  return (
    <section data-testid={testId}>
      <h3 className="mb-1.5 text-xs font-medium text-muted-foreground">{title} · {children.length}</h3>
      {children.length === 0 ? <p className="text-sm text-muted-foreground">{empty}</p> : <ul className="grid gap-1.5 text-sm">{children}</ul>}
    </section>
  )
}

/** One surface item: the scenarios that cover it, the code they reach and the mutants that survived them. */
export function SurfaceDetailSheet({ item, onClose }: { item: SurfaceDetail | null; onClose: () => void }) {
  return (
    <Sheet open={item != null} onOpenChange={(o) => !o && onClose()}>
      <SheetContent side="right" data-testid="surface-detail" className="w-full gap-0 p-0 data-[side=right]:sm:max-w-xl">
        {item && (
          <>
            <SheetHeader className="gap-1.5 border-b p-4 pr-12 sm:p-5 sm:pr-14">
              <p className="text-xs font-medium text-muted-foreground">{item.kind.replace(/_/g, ' ')} · {item.area}</p>
              <SheetTitle className="text-base leading-snug font-semibold break-all">{item.name}</SheetTitle>
              <SheetDescription className="sr-only">Scenarios, reached code and surviving mutants of this surface item</SheetDescription>
              <div><StatusChip status={item.status} /></div>
            </SheetHeader>
            <div className="grid min-h-0 flex-1 content-start gap-5 overflow-y-auto p-4 sm:p-5">
              {item.status === 'weak' && (
                <p role="status" className="rounded-lg border border-status-warn/40 bg-status-warn/5 p-3 text-sm" data-testid="surface-weak-note">
                  A mutant of the code this item reaches stayed alive, so its scenarios do not check enough. A gap ticket asks for stronger assertions.
                </p>
              )}
              <List title="Scenarios" empty={item.status === 'missing' ? 'No scenario tags this item yet.' : 'None recorded.'} testId="surface-scenarios">
                {item.scenarios.map((s) => <li key={s} className="rounded-md bg-muted/40 px-2 py-1.5 break-all">{s}</li>)}
              </List>
              <List title="Code it reaches" empty="None recorded." testId="surface-reach">
                {item.reach.map((f) => <li key={f} className="rounded-md bg-muted/40 px-2 py-1.5 font-mono text-xs break-all">{f}</li>)}
              </List>
              <List title="Surviving mutants" empty="None survived." testId="surface-survivors">
                {item.survivors.map((m) => (
                  <li key={`${m.file}:${m.line}:${m.kind}`} className="rounded-md bg-status-warn/5 px-2 py-1.5 ring-1 ring-status-warn/25 ring-inset" data-testid="surface-survivor">
                    <p className="font-mono text-xs break-all">{m.file}:{m.line} · <span className="font-sans">{MUTANT_LABEL[m.kind]}</span></p>
                    {(m.before || m.after) && <p className="mt-1 font-mono text-xs break-all"><span className="text-muted-foreground line-through">{m.before}</span> → {m.after}</p>}
                  </li>
                ))}
              </List>
            </div>
          </>
        )}
      </SheetContent>
    </Sheet>
  )
}
