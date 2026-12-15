// The chat dock: one shell for the studio page and the focus view. A right-side panel on a desktop, open by default and
// collapsible to a tab on the edge (the choice is remembered); a bottom sheet behind a "Chat" button on a phone.
import { useEffect, useRef, useState, type ReactNode } from 'react'
import { MessageSquareIcon, PanelRightCloseIcon, XIcon } from 'lucide-react'
import { Button } from '@/components/ui/button'
import { useIsMobile } from '@/hooks/use-mobile'
import { cn } from '@/lib/utils'
import { STUDIO_KEY, contextBadges, readCollapsed, writeCollapsed, type ChatBadge } from './chatContext'

export function ContextRow({ badges }: { badges: ChatBadge[] }) {
  if (badges.length === 0) return null
  return (
    <ul aria-label="What the chat knows" data-testid="chat-context" className="flex flex-wrap gap-1.5">
      {badges.map((b) => (
        <li key={b.id} data-testid={`chat-context-${b.id}`} className="max-w-full truncate rounded-full border bg-muted/50 px-2 py-0.5 text-xs text-muted-foreground">{b.label}</li>
      ))}
    </ul>
  )
}

export function ChatDock({ badges, children, messageCount = 0, openKey = 0, phone = 'sheet', className, testId = 'chat-dock', storageKey = STUDIO_KEY, tabLabel = 'Chat', tabCount = 0 }: {
  badges: ReturnType<typeof contextBadges>
  children: ReactNode
  /** how many messages there are: a new one while collapsed lights a dot on the tab */
  messageCount?: number
  /** a change opens the dock (a question asked from the inspector) */
  openKey?: number
  /** on a phone: a bottom sheet behind a button, or nothing (the page has its own sheet) */
  phone?: 'sheet' | 'none'
  className?: string
  testId?: string
  /** where the collapsed choice is kept: each page has its own */
  storageKey?: string
  /** the tab's label, and a count shown on it (the changes behind it) */
  tabLabel?: string
  tabCount?: number
}) {
  const mobile = useIsMobile()
  const [collapsed, setCollapsed] = useState(() => readCollapsed(storageKey))
  const [sheet, setSheet] = useState(false)
  const [seen, setSeen] = useState(messageCount)
  const box = useRef<HTMLElement>(null)
  const first = useRef(true)
  const setCollapsedStored = (v: boolean) => { setCollapsed(v); writeCollapsed(v, storageKey); if (!v) setSeen(messageCount) }
  useEffect(() => {
    if (first.current) { first.current = false; return }
    if (openKey > 0) { setCollapsed(false); writeCollapsed(false, storageKey); setSheet(true) }
  }, [openKey])
  useEffect(() => {
    if (!sheet) return
    const onKey = (e: KeyboardEvent) => { if (e.key === 'Escape') setSheet(false) }
    document.addEventListener('keydown', onKey)
    return () => document.removeEventListener('keydown', onKey)
  }, [sheet])
  const open = () => {
    setCollapsedStored(false)
    window.setTimeout(() => box.current?.querySelector<HTMLTextAreaElement>('[data-testid="chat-input"]')?.focus(), 0)
  }
  const body = (
    <div className="flex min-h-0 flex-1 flex-col gap-2.5 overflow-y-auto">
      <ContextRow badges={badges} />
      {children}
    </div>
  )
  if (mobile) {
    if (phone === 'none') return null
    return (
      <>
        {!sheet && (
          <Button
            className="fixed bottom-[calc(4.25rem+env(safe-area-inset-bottom))] right-4 z-30 h-11 rounded-full px-4 shadow-lg" data-testid="chat-fab" aria-haspopup="dialog" onClick={() => setSheet(true)}
          >
            <MessageSquareIcon /> Chat
          </Button>
        )}
        {sheet && (
          <>
            <div className="fixed inset-0 z-30 bg-black/30" aria-hidden data-testid="chat-scrim" onClick={() => setSheet(false)} />
            <section
              role="dialog" aria-modal="true" aria-label="Chat" data-testid={`${testId}-sheet`}
              className="fixed inset-x-0 bottom-0 z-40 flex h-[70dvh] flex-col rounded-t-2xl border-t bg-background p-3 pt-1 shadow-[var(--shadow-sheet)]"
            >
              <div className="relative mb-1 flex h-11 shrink-0 items-center justify-center">
                <div className="h-1 w-10 rounded-full bg-muted-foreground/30" aria-hidden />
                <Button variant="ghost" size="icon" className="absolute right-0 top-0 size-11" aria-label="Close the chat" data-testid="chat-sheet-close" onClick={() => setSheet(false)}>
                  <XIcon />
                </Button>
              </div>
              {body}
            </section>
          </>
        )}
      </>
    )
  }
  if (collapsed) {
    const unread = messageCount > seen
    return (
      <button
        type="button" data-testid="chat-tab" aria-expanded={false} aria-label={unread ? `Open ${tabLabel.toLowerCase()}, a new answer` : `Open ${tabLabel.toLowerCase()}`} onClick={open}
        className="fixed right-0 top-1/3 z-30 flex flex-col items-center gap-2 rounded-l-xl border border-r-0 bg-card px-2 py-3 text-sm font-medium shadow-md outline-none hover:bg-muted focus-visible:ring-2 focus-visible:ring-ring"
      >
        <MessageSquareIcon className="size-4" aria-hidden />
        <span className="[writing-mode:vertical-rl]">{tabLabel}</span>
        {tabCount > 0 && <span data-testid="chat-tab-count" className="rounded-full bg-brand px-1.5 text-xs text-white">{tabCount}</span>}
        {unread && <span data-testid="chat-unread" className="size-2 rounded-full bg-brand" aria-hidden />}
      </button>
    )
  }
  return (
    <aside ref={box} id={testId} data-testid={testId} data-chat-dock="" aria-label="Chat dock" data-open="true" className={cn('flex min-h-0 flex-col gap-2.5', className)}>
      <div className="flex items-center justify-end">
        <Button variant="ghost" size="sm" className="max-md:hidden" aria-label="Collapse the chat to a tab" data-testid="chat-collapse" aria-expanded onClick={() => setCollapsedStored(true)}>
          <PanelRightCloseIcon /> Collapse
        </Button>
      </div>
      {body}
    </aside>
  )
}
