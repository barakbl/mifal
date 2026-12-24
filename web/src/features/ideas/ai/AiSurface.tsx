import type { ReactNode } from 'react'
import { ABOVE_TAB_BAR } from '@/components/mobile-tab-bar'
import { cn } from '@/lib/utils'

interface Props {
  title: string
  description: string
  testId: string
  children: ReactNode
  /** under the body: the answer box and its buttons, or the chat input; it stays in view while the body scrolls */
  footer?: ReactNode
}

/** The frame of Grill me, Review and Chat inside a tab of the idea page's AI card (#1304: no window and no drawer): a
 *  heading with one line of help, the body, and a footer that sticks to the bottom of the card. */
export function AiSurface({ title, description, testId, children, footer }: Props) {
  return (
    <section data-testid={testId} aria-label={title} className="flex min-h-0 flex-col">
      <header className="px-4 pt-4">
        <h2 className="text-lg font-semibold">{title}</h2>
        <p className="text-sm text-muted-foreground">{description}</p>
      </header>
      <div className="px-4 py-3">{children}</div>
      {footer && <footer className={cn(ABOVE_TAB_BAR, 'sticky bottom-0 rounded-b-xl bg-card px-4 pt-2 pb-4 md:pb-[calc(1rem+var(--safe-bottom))]')}>{footer}</footer>}
    </section>
  )
}
