import { createContext, useContext } from 'react'
import { ChevronLeftIcon } from 'lucide-react'
import { Button } from '@/components/ui/button'

/** True while a step shows in the workspace's right panel (desktop); the phone renders the steps inline in the modal. */
export const PanelMode = createContext(false)
export const usePanelMode = () => useContext(PanelMode)

export interface StepFrameProps {
  /** small-caps context line in the panel; the second line of the heading on the phone */
  eyebrow: string
  title: string
  /** the back chevron of the panel header (hidden when absent) */
  onBack?: () => void
  /** the actions: secondary first, primary last. Bottom right of the panel; a row under the body on the phone */
  footer?: React.ReactNode
  /** makes the frame a <form>, so the footer's submit button works from outside the body */
  onSubmit?: (e: React.FormEvent) => void
  testId: string
  dataState?: string
  /** the phone shows the eyebrow in mono (a path) or plain (a sentence) */
  mono?: boolean
  children: React.ReactNode
}

/**
 * One step of Add repo. In the workspace (desktop) it is the right panel: header with back chevron, eyebrow and title,
 * a scrolling body and the footer actions. On the phone it is what the steps always were: a heading, the body, the actions.
 */
export function StepFrame({ eyebrow, title, onBack, footer, onSubmit, testId, dataState, mono, children }: StepFrameProps) {
  const panel = usePanelMode()
  const Root = onSubmit ? 'form' : 'div'
  const rootProps = { 'data-testid': testId, 'data-state': dataState, ...(onSubmit ? { onSubmit, noValidate: true } : {}) }
  if (!panel) {
    return (
      <Root {...rootProps} className="grid grid-cols-1 gap-4">
        <div className="min-w-0">
          <h3 className="text-sm font-semibold">{title}</h3>
          <p className={mono ? 'truncate font-mono text-xs text-muted-foreground' : 'truncate text-xs text-muted-foreground'}>{eyebrow}</p>
        </div>
        {children}
        {footer && <div className="flex flex-col-reverse gap-2 sm:flex-row sm:justify-end">{footer}</div>}
      </Root>
    )
  }
  return (
    <aside aria-label={title} data-testid="step-panel" className="flex h-full w-[480px] max-w-[50vw] shrink-0 flex-col border-l">
      <Root {...rootProps} className="flex min-h-0 flex-1 flex-col">
        <header className="flex items-start gap-2 border-b px-4 py-3">
          {onBack && (
            <Button type="button" variant="ghost" size="icon" aria-label="Back" data-testid="panel-back" onClick={onBack} className="-ml-2 shrink-0">
              <ChevronLeftIcon aria-hidden />
            </Button>
          )}
          <div className="min-w-0">
            <p data-testid="panel-eyebrow" className="truncate text-xs tracking-wide text-muted-foreground uppercase">{eyebrow}</p>
            <h2 data-testid="panel-title" className="truncate text-base font-semibold">{title}</h2>
          </div>
        </header>
        <div className="grid min-h-0 flex-1 grid-cols-1 content-start gap-4 overflow-y-auto p-4">{children}</div>
        {footer && <footer className="flex justify-end gap-2 border-t px-4 py-3">{footer}</footer>}
      </Root>
    </aside>
  )
}
