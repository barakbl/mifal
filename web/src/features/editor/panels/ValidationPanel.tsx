import { AlertCircle, AlertTriangle, CheckCircle2, X } from 'lucide-react'
import { Button } from '@/components/ui/button'
import { cn } from '@/lib/utils'
import { useEditorActions } from '../actions'
import { useEditor } from '../lib/context'
import { useIsMobile } from '../lib/hooks'
import { useIssues } from '../lib/queries'
import { useEditorUi } from '../lib/ui-store'
import type { Issue } from '../model/validation'

export function ValidationPanel() {
  const open = useEditorUi((s) => s.validationOpen)
  const set = useEditorUi((s) => s.set)
  const { issues } = useIssues()
  const actions = useEditorActions()
  const isMobile = useIsMobile()
  const factory = useEditor((s) => s.factory)
  if (!open) return null

  const nodeName = (id?: string) => factory.nodes.find((n) => n.id === id)?.name
  const errors = issues.filter((i) => i.severity === 'error')
  const warnings = issues.filter((i) => i.severity === 'warning')

  return (
    <section
      data-testid="validation-panel"
      aria-label="Problems"
      className={cn(
        'absolute z-10 flex max-h-[min(60%,28rem)] flex-col overflow-hidden rounded-xl border bg-popover text-popover-foreground shadow-lg',
        'animate-in fade-in-0 slide-in-from-top-1 duration-150',
        isMobile ? 'inset-x-2 top-2' : 'top-3 left-3 w-96',
      )}
    >
      <header className="flex items-center gap-2 border-b px-3 py-2">
        <h2 className="text-sm font-medium">Problems</h2>
        <span className="text-xs text-muted-foreground">
          {issues.length === 0 ? 'None' : `${errors.length} error${errors.length === 1 ? '' : 's'}, ${warnings.length} warning${warnings.length === 1 ? '' : 's'}`}
        </span>
        <Button variant="ghost" size="icon-sm" className="ml-auto" aria-label="Close problems" onClick={() => set({ validationOpen: false })}>
          <X />
        </Button>
      </header>
      <div className="overflow-y-auto">
        {issues.length === 0 ? (
          <p className="flex items-center gap-2 px-3 py-6 text-sm text-muted-foreground">
            <CheckCircle2 className="size-4 text-node-start" aria-hidden /> This factory is valid.
          </p>
        ) : (
          <>
            <Group title="Errors" issues={errors} nodeName={nodeName} onPick={actions.focusIssue} />
            <Group title="Warnings" issues={warnings} nodeName={nodeName} onPick={actions.focusIssue} />
          </>
        )}
      </div>
    </section>
  )
}

function Group({ title, issues, nodeName, onPick }: {
  title: string
  issues: Issue[]
  nodeName: (id?: string) => string | undefined
  onPick: (i: Issue) => void
}) {
  if (!issues.length) return null
  return (
    <div role="group" aria-label={title}>
      <h3 className="sticky top-0 bg-popover/95 px-3 pt-2.5 pb-1 text-xs font-medium text-muted-foreground backdrop-blur">
        {title} ({issues.length})
      </h3>
      <ul>
        {issues.map((i, idx) => {
          const clickable = !!(i.nodeId || i.edgeId)
          return (
            <li key={`${i.code}-${i.nodeId}-${i.edgeId}-${idx}`}>
              <button
                type="button"
                data-testid="validation-issue"
                data-severity={i.severity}
                disabled={!clickable}
                onClick={() => onPick(i)}
                className="flex min-h-11 w-full items-start gap-2.5 px-3 py-2 text-left text-sm outline-none enabled:hover:bg-muted focus-visible:bg-muted md:min-h-0"
              >
                {i.severity === 'error' ? (
                  <AlertCircle className="mt-0.5 size-4 shrink-0 text-destructive" aria-label="Error" />
                ) : (
                  <AlertTriangle className="mt-0.5 size-4 shrink-0 text-node-check" aria-label="Warning" />
                )}
                <span className="min-w-0 flex-1">
                  <span className="block">{i.message}</span>
                  {i.nodeId && nodeName(i.nodeId) && (
                    <span className="block truncate font-mono text-[11px] text-muted-foreground">{nodeName(i.nodeId)}</span>
                  )}
                </span>
              </button>
            </li>
          )
        })}
      </ul>
    </div>
  )
}
