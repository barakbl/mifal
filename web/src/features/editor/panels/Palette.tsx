import { cn } from '@/lib/utils'
import { useEditorActions } from '../actions'
import { PALETTE_MIME } from '../canvas/Canvas'
import { useEditor } from '../lib/context'
import { AFTER_MERGE_TYPES, NODE_META, NODE_TYPES } from '../lib/node-meta'
import type { NodeType } from '@/lib/api/types'

export function Palette() {
  const actions = useEditorActions()
  const hasStart = useEditor((s) => s.graph.nodes.some((n) => n.type === 'start'))
  const hasProd = useEditor((s) => s.graph.nodes.some((n) => n.type === 'prod_verify'))
  return (
    <aside aria-label="Node palette" data-testid="palette" className="hidden w-60 shrink-0 flex-col border-r bg-background lg:flex">
      <div className="px-4 pt-4 pb-2">
        <h2 className="text-sm font-medium">Add a node</h2>
        <p className="mt-0.5 text-xs text-muted-foreground">Drag onto the canvas, or click to place it in view.</p>
      </div>
      <ul className="flex min-h-0 flex-col gap-1.5 overflow-y-auto p-3">
        {NODE_TYPES.map((t: NodeType) => {
          const m = NODE_META[t]
          const disabled = (t === 'start' && hasStart) || (t === 'prod_verify' && hasProd)
          return (
            <li key={t}>
              {t === AFTER_MERGE_TYPES[0] && (
                <h3 className="px-1 pt-2 pb-1.5 text-[11px] font-semibold tracking-wide text-muted-foreground uppercase">After merge</h3>
              )}
              <button
                type="button"
                data-testid={`palette-item-${t}`}
                data-node-type={t}
                aria-disabled={disabled || undefined}
                disabled={disabled}
                draggable={!disabled}
                title={disabled ? `This workflow already has a ${m.label} node` : undefined}
                onDragStart={(e) => {
                  e.dataTransfer.setData(PALETTE_MIME, t)
                  e.dataTransfer.setData('text/plain', t)
                  e.dataTransfer.effectAllowed = 'copy'
                }}
                onClick={() => actions.addNode(t)}
                className={cn(
                  'group flex w-full items-start gap-3 rounded-xl border bg-card p-2.5 text-left outline-none transition-colors',
                  'hover:border-foreground/25 hover:bg-muted/50 focus-visible:ring-3 focus-visible:ring-ring/50',
                  'cursor-grab active:cursor-grabbing disabled:cursor-not-allowed disabled:opacity-50 disabled:hover:border-border disabled:hover:bg-card',
                )}
              >
                <span className={cn('mt-0.5 grid size-8 shrink-0 place-items-center rounded-lg', m.tile)}>
                  <m.icon className="size-4" aria-hidden />
                </span>
                <span className="min-w-0">
                  <span className="block text-sm font-medium">{m.label}</span>
                  <span className="block text-xs leading-snug text-muted-foreground">
                    {disabled ? 'Already on the canvas.' : m.description}
                  </span>
                </span>
              </button>
            </li>
          )
        })}
      </ul>
    </aside>
  )
}
