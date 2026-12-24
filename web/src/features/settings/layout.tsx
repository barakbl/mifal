import { useEffect, useRef, useState } from 'react'
import { LoaderCircleIcon, RotateCwIcon, TriangleAlertIcon } from 'lucide-react'
import { useBlocker, useLocation } from 'react-router'
import {
  AlertDialog, AlertDialogAction, AlertDialogCancel, AlertDialogContent, AlertDialogDescription,
  AlertDialogFooter, AlertDialogHeader, AlertDialogTitle,
} from '@/components/ui/alert-dialog'
import { Button } from '@/components/ui/button'
import { Skeleton } from '@/components/ui/skeleton'
import { cn } from '@/lib/utils'

export function SectionCard({ id, title, description, children, action }: {
  id: string; title: string; description: string; children: React.ReactNode; action?: React.ReactNode
}) {
  return (
    <section id={id} aria-labelledby={`${id}-title`} className="scroll-mt-24">
      <div className="mb-3 flex flex-wrap items-end gap-x-3 gap-y-2">
        <div className="min-w-0 flex-1">
          <h2 id={`${id}-title`} className="text-base font-semibold tracking-tight">{title}</h2>
          <p className="mt-0.5 text-sm text-muted-foreground">{description}</p>
        </div>
        {action}
      </div>
      <div className="divide-y overflow-hidden rounded-xl border bg-card shadow-[var(--shadow-card)]">{children}</div>
    </section>
  )
}

export interface SectionDef { id: string; label: string }

export function SectionNav({ sections, active, onPick }: { sections: readonly SectionDef[]; active: string; onPick: (id: string) => void }) {
  return (
    <nav aria-label="Settings sections" className="max-md:-mx-4 max-md:overflow-x-auto max-md:px-4 max-md:pb-1 md:sticky md:top-24 md:max-h-[calc(100dvh-7rem-var(--safe-bottom))] md:self-start md:overflow-y-auto">
      <ul className="flex gap-1.5 md:flex-col md:gap-0.5">
        {sections.map((s) => (
          <li key={s.id} className="shrink-0">
            <button
              type="button"
              data-testid={`settings-nav-${s.id}`}
              aria-current={active === s.id ? 'true' : undefined}
              onClick={() => onPick(s.id)}
              className={cn(
                'inline-flex h-11 items-center rounded-full border px-4 text-sm font-medium outline-none transition-colors focus-visible:ring-3 focus-visible:ring-ring/50',
                'md:h-8 md:w-full md:rounded-md md:border-transparent md:px-3',
                active === s.id ? 'border-foreground/20 bg-muted text-foreground' : 'text-muted-foreground hover:bg-muted/60 hover:text-foreground',
              )}
            >
              {s.label}
            </button>
          </li>
        ))}
      </ul>
    </nav>
  )
}

export function useScrollSpy(sections: readonly SectionDef[]): [string, (id: string) => void] {
  const [active, setActive] = useState<string>(sections[0].id)
  const key = sections.map((s) => s.id).join()
  useEffect(() => {
    if (typeof IntersectionObserver === 'undefined') return
    const io = new IntersectionObserver(
      (entries) => {
        const visible = entries.filter((e) => e.isIntersecting).sort((a, b) => a.boundingClientRect.top - b.boundingClientRect.top)
        if (visible[0]) setActive(visible[0].target.id)
      },
      { rootMargin: '-96px 0px -60% 0px' },
    )
    for (const id of key.split(',')) {
      const el = document.getElementById(id)
      if (el) io.observe(el)
    }
    return () => io.disconnect()
  }, [key])
  const pick = (id: string, instant = false) => {
    setActive(id)
    const reduce = window.matchMedia?.('(prefers-reduced-motion: reduce)').matches
    document.getElementById(id)?.scrollIntoView({ behavior: reduce || instant ? 'auto' : 'smooth', block: 'start' })
  }
  return [active, pick]
}

/** Scroll to the section named by the URL hash (e.g. `#sandboxes`) once the sections are mounted; once per hash. */
export function useHashScroll(sections: readonly SectionDef[], pick: (id: string, instant?: boolean) => void) {
  const { hash } = useLocation()
  const done = useRef<string | null>(null)
  useEffect(() => {
    const id = hash.slice(1)
    if (!id || done.current === id || !sections.some((s) => s.id === id)) return
    done.current = id
    pick(id, true) // the page may still reflow: jump, do not animate
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [hash])
}

export function PageHeader({ title, description, children }: { title: React.ReactNode; description?: React.ReactNode; children?: React.ReactNode }) {
  return (
    <div className="mb-6 flex flex-wrap items-start gap-3 md:mb-8">
      <div className="min-w-0 flex-1">
        <h1 className="text-2xl font-semibold tracking-tight">{title}</h1>
        {description && <div className="mt-1 text-sm text-muted-foreground">{description}</div>}
      </div>
      {children}
    </div>
  )
}

export function LoadError({ title, error, onRetry, retrying, testId = 'settings-error' }: {
  title: string; error: Error | null; onRetry: () => void; retrying: boolean; testId?: string
}) {
  return (
    <div role="alert" data-testid={testId} className="flex flex-col items-center rounded-2xl border bg-card px-6 py-14 text-center">
      <div className="mb-4 grid size-11 place-items-center rounded-full bg-destructive/10 text-destructive"><TriangleAlertIcon className="size-5" /></div>
      <h2 className="text-base font-semibold">{title}</h2>
      <p className="mt-1 max-w-sm text-sm text-muted-foreground">{error?.message || 'The server did not respond.'}</p>
      <Button variant="outline" className="mt-5 max-md:h-11" onClick={onRetry} disabled={retrying}>
        <RotateCwIcon className={retrying ? 'animate-spin' : ''} /> Retry
      </Button>
    </div>
  )
}

export function FormSkeleton({ sections = 4 }: { sections?: number }) {
  return (
    <div className="grid grid-cols-[minmax(0,1fr)] gap-6 md:grid-cols-[11rem_minmax(0,1fr)] md:gap-10" aria-busy="true" aria-label="Loading settings">
      <div className="flex gap-2 md:flex-col">
        {Array.from({ length: sections }, (_, i) => <Skeleton key={i} className="h-8 w-24 md:w-full" />)}
      </div>
      <div className="grid grid-cols-[minmax(0,1fr)] gap-10">
        {[2, 3].map((rows) => (
          <div key={rows} className="space-y-3">
            <Skeleton className="h-5 w-32" />
            <div className="divide-y rounded-xl border bg-card">
              {Array.from({ length: rows }, (_, i) => (
                <div key={i} className="grid gap-3 p-5 md:grid-cols-[1fr_19rem]">
                  <div className="space-y-2"><Skeleton className="h-4 w-40" /><Skeleton className="h-3.5 w-3/4" /></div>
                  <Skeleton className="h-9 w-full" />
                </div>
              ))}
            </div>
          </div>
        ))}
      </div>
    </div>
  )
}

/** Sticky save bar (rides above the mobile tab bar) + leave-page guard. Render inside the form. */
export function SaveBar({ dirty, errorCount, saving, onDiscard }: { dirty: boolean; errorCount: number; saving: boolean; onDiscard: () => void }) {
  const blocker = useBlocker(({ currentLocation, nextLocation }) => dirty && currentLocation.pathname !== nextLocation.pathname)
  useEffect(() => {
    if (!dirty) return
    const onBeforeUnload = (e: BeforeUnloadEvent) => { e.preventDefault(); e.returnValue = '' }
    window.addEventListener('beforeunload', onBeforeUnload)
    return () => window.removeEventListener('beforeunload', onBeforeUnload)
  }, [dirty])
  return (
    <>
      {dirty && (
        <div
          data-testid="settings-save-bar"
          role="region"
          aria-label="Unsaved changes"
          className="sticky bottom-0 z-20 -mx-4 mt-8 border-t bg-background/90 px-4 py-3 backdrop-blur-md animate-in fade-in-0 slide-in-from-bottom-2 sm:-mx-6 sm:px-6 md:pb-[calc(0.75rem+var(--safe-bottom))] max-md:bottom-[calc(3.5rem+var(--safe-bottom))]"
        >
          <div className="mx-auto flex max-w-5xl flex-col gap-2 sm:flex-row sm:items-center sm:justify-end sm:gap-3">
            <p role="status" className="flex items-center gap-2 text-sm text-muted-foreground sm:mr-auto">
              <span aria-hidden className={cn('size-1.5 rounded-full', errorCount > 0 ? 'bg-destructive' : 'bg-status-warn')} />
              {errorCount > 0 ? `${errorCount} ${errorCount === 1 ? 'field needs' : 'fields need'} attention` : 'Unsaved changes'}
            </p>
            <div className="grid grid-cols-2 gap-2 sm:flex">
              <Button type="button" variant="outline" data-testid="settings-discard" className="h-11 sm:h-9" disabled={saving} onClick={onDiscard}>Discard</Button>
              <Button type="submit" data-testid="settings-save" className="h-11 sm:h-9" disabled={saving}>
                {saving && <LoaderCircleIcon className="animate-spin" />}
                Save changes
              </Button>
            </div>
          </div>
        </div>
      )}
      <AlertDialog open={blocker.state === 'blocked'} onOpenChange={(o) => !o && blocker.state === 'blocked' && blocker.reset()}>
        <AlertDialogContent data-testid="settings-leave-dialog">
          <AlertDialogHeader>
            <AlertDialogTitle>Discard unsaved changes?</AlertDialogTitle>
            <AlertDialogDescription>Your changes to the settings have not been saved.</AlertDialogDescription>
          </AlertDialogHeader>
          <AlertDialogFooter>
            <AlertDialogCancel data-testid="settings-leave-stay">Keep editing</AlertDialogCancel>
            <AlertDialogAction variant="destructive" data-testid="settings-leave-confirm" onClick={() => blocker.state === 'blocked' && blocker.proceed()}>Discard and leave</AlertDialogAction>
          </AlertDialogFooter>
        </AlertDialogContent>
      </AlertDialog>
    </>
  )
}
