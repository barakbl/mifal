import { useState, type ReactNode } from 'react'
import { FlameIcon, MessageSquareIcon, ShieldCheckIcon } from 'lucide-react'
import type { Idea } from '@/lib/api/types'
import { cn } from '@/lib/utils'
import { ChatPanel } from '../ai/ChatPanel'
import { GrillPanel } from '../ai/GrillPanel'
import { ReviewPanel } from '../ai/ReviewPanel'

export type Tool = 'grill' | 'review' | 'chat'

export const TOOLS_META: { id: Tool; label: string; Icon: typeof FlameIcon }[] = [
  { id: 'grill', label: 'Grill me', Icon: FlameIcon },
  { id: 'review', label: 'Review', Icon: ShieldCheckIcon },
  { id: 'chat', label: 'Chat', Icon: MessageSquareIcon },
]

/** The one card at the right of the idea page: the tabs Grill me, Review and Chat with what each cost. No window, no drawer.
 *  All three stay mounted and the other two are only hidden, so a running grill, review or chat goes on while another tab is
 *  open (#1304 D15). */
export function AiCard({ idea, tab, onTab, onCompare, className }: { idea: Idea; tab: Tool; onTab: (t: Tool) => void; onCompare: (from: number, to: number) => void; className?: string }) {
  const [grillKey, setGrillKey] = useState(0)
  const panels: Record<Tool, ReactNode> = {
    grill: <GrillPanel key={grillKey} idea={idea} onClose={() => setGrillKey((k) => k + 1)} onCompare={onCompare} />,
    review: <ReviewPanel idea={idea} />,
    chat: <ChatPanel idea={idea} />,
  }
  return (
    <section id="ai-card" data-testid="ai-card" aria-label="AI tools" className={cn('min-w-0 scroll-mt-20 rounded-xl border bg-card text-card-foreground shadow-xs', className)}>
      <div role="tablist" aria-label="AI tools" className="flex border-b">
        {TOOLS_META.map(({ id, label, Icon }) => {
          const cost = idea.cost_by_kind?.[id] ?? 0
          const on = tab === id
          return (
            <button
              key={id}
              type="button"
              role="tab"
              id={`ai-tab-${id}`}
              aria-selected={on}
              aria-controls={`ai-panel-${id}`}
              data-testid={`ai-tab-${id}`}
              onClick={() => onTab(id)}
              className={cn('-mb-px flex h-12 flex-1 items-center justify-center gap-1.5 border-b-2 px-2 text-sm outline-offset-[-2px] max-md:text-[13px]', on ? 'border-foreground font-medium' : 'border-transparent text-muted-foreground hover:text-foreground')}
            >
              <Icon className="size-4 shrink-0" aria-hidden />
              {label}
              {cost > 0 && <span className="text-xs tabular-nums text-muted-foreground max-sm:hidden">${cost.toFixed(2)}</span>}
            </button>
          )
        })}
      </div>
      {TOOLS_META.map(({ id }) => (
        <div key={id} role="tabpanel" id={`ai-panel-${id}`} aria-labelledby={`ai-tab-${id}`} hidden={tab !== id} data-testid={`ai-panel-${id}`}>
          {panels[id]}
        </div>
      ))}
    </section>
  )
}
