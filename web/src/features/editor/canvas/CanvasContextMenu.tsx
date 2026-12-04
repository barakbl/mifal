import { useEffect, useLayoutEffect, useRef, useState } from 'react'
import {
  ClipboardPaste, Copy, CopyPlus, Cable, GitPullRequestArrow, Trash2, LayoutDashboard, Maximize, MousePointer2,
} from 'lucide-react'
import { cn } from '@/lib/utils'
import { useEditorActions } from '../actions'
import { useEditorStoreApi } from '../lib/context'
import { MOD_LABEL } from '../lib/hooks'
import { NODE_META, NODE_TYPES } from '../lib/node-meta'
import { useEditorUi } from '../lib/ui-store'
import { freeOutcomes } from '../model/connection'

interface Item {
  label: string
  icon?: React.ComponentType<{ className?: string }>
  shortcut?: string
  destructive?: boolean
  disabled?: boolean
  run: () => void
  separatorBefore?: boolean
  iconClass?: string
}

/** Lightweight right-click menu (own implementation: item set depends on what was clicked). */
export function CanvasContextMenu() {
  const menu = useEditorUi((s) => s.contextMenu)
  const set = useEditorUi((s) => s.set)
  const store = useEditorStoreApi()
  const actions = useEditorActions()
  const ref = useRef<HTMLDivElement>(null)
  const [pos, setPos] = useState({ left: 0, top: 0 })
  const close = () => set({ contextMenu: null })

  useLayoutEffect(() => {
    if (!menu || !ref.current) return
    const r = ref.current.getBoundingClientRect()
    setPos({
      left: Math.max(8, Math.min(menu.x, window.innerWidth - r.width - 8)),
      top: Math.max(8, Math.min(menu.y, window.innerHeight - r.height - 8)),
    })
  }, [menu])

  useEffect(() => {
    if (!menu) return
    ref.current?.querySelector<HTMLElement>('button:not(:disabled)')?.focus()
    const onDown = (e: MouseEvent) => {
      if (!ref.current?.contains(e.target as Node)) close()
    }
    const onKey = (e: KeyboardEvent) => {
      if (e.key === 'Escape') {
        e.stopPropagation()
        close()
      }
      if (e.key === 'ArrowDown' || e.key === 'ArrowUp') {
        e.preventDefault()
        const btns = [...(ref.current?.querySelectorAll<HTMLElement>('button:not(:disabled)') ?? [])]
        const i = btns.indexOf(document.activeElement as HTMLElement)
        btns[(i + (e.key === 'ArrowDown' ? 1 : -1) + btns.length) % btns.length]?.focus()
      }
    }
    window.addEventListener('mousedown', onDown, true)
    window.addEventListener('keydown', onKey, true)
    window.addEventListener('blur', close)
    return () => {
      window.removeEventListener('mousedown', onDown, true)
      window.removeEventListener('keydown', onKey, true)
      window.removeEventListener('blur', close)
    }
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [menu])

  if (!menu) return null
  const f = store.getState().graph
  const items: Item[] = []
  if (menu.kind === 'node' && menu.id) {
    const id = menu.id
    const multi = store.getState().selection.nodes.length > 1
    items.push(
      { label: 'Connect to…', icon: Cable, disabled: multi || !freeOutcomes(f, id, undefined, store.getState().agents).length, run: () => actions.openConnect(id) },
      { label: multi ? 'Duplicate selection' : 'Duplicate', icon: CopyPlus, shortcut: `${MOD_LABEL}D`, run: () => actions.duplicate(), separatorBefore: true },
      { label: 'Copy', icon: Copy, shortcut: `${MOD_LABEL}C`, run: () => void actions.copy() },
      { label: multi ? 'Delete selection' : 'Delete', icon: Trash2, shortcut: '⌫', destructive: true, run: () => actions.deleteSelection(), separatorBefore: true },
    )
  } else if (menu.kind === 'edge' && menu.id) {
    items.push({ label: 'Delete connection', icon: Trash2, shortcut: '⌫', destructive: true, run: () => actions.deleteSelection() })
  } else {
    const flow = menu.flow
    for (const t of NODE_TYPES) {
      const m = NODE_META[t]
      items.push({
        label: `Add ${m.label}`, icon: m.icon, iconClass: m.text,
        disabled: (t === 'start' || t === 'prod_verify') && f.nodes.some((n) => n.type === t),
        run: () => actions.addNode(t, flow),
        separatorBefore: t === 'start' || t === 'prod_verify',
      })
      if (t === 'check') {
        items.push({ label: 'Add GitHub CI', icon: GitPullRequestArrow, iconClass: m.text, run: () => actions.addCiNode(flow) })
      }
    }
    items.push(
      { label: 'Paste', icon: ClipboardPaste, shortcut: `${MOD_LABEL}V`, run: () => void actions.paste(), separatorBefore: true },
      { label: 'Select all', icon: MousePointer2, shortcut: `${MOD_LABEL}A`, run: () => actions.selectAll() },
      { label: 'Auto-layout', icon: LayoutDashboard, run: () => void actions.autoLayout(), separatorBefore: true },
      { label: 'Fit view', icon: Maximize, shortcut: '⇧1', run: () => actions.fitView() },
    )
  }

  return (
    <div
      ref={ref}
      role="menu"
      aria-label={`${menu.kind} actions`}
      data-testid="canvas-context-menu"
      style={{ left: pos.left, top: pos.top }}
      className="fixed z-50 min-w-48 rounded-lg bg-popover p-1 text-sm text-popover-foreground shadow-md ring-1 ring-foreground/10 animate-in fade-in-0 zoom-in-95 duration-100"
    >
      {items.map((it) => (
        <div key={it.label}>
          {it.separatorBefore && <div role="separator" className="-mx-1 my-1 h-px bg-border" />}
          <button
            type="button"
            role="menuitem"
            disabled={it.disabled}
            onClick={() => {
              close()
              it.run()
            }}
            className={cn(
              'flex w-full items-center gap-2 rounded-md px-2 py-1.5 text-left outline-none select-none',
              'focus-visible:bg-accent hover:bg-accent disabled:pointer-events-none disabled:opacity-45',
              it.destructive && 'text-destructive hover:bg-destructive/10 focus-visible:bg-destructive/10',
            )}
          >
            {it.icon && <it.icon className={cn('size-4', it.iconClass)} />}
            <span className="flex-1">{it.label}</span>
            {it.shortcut && <span className="ml-4 text-xs text-muted-foreground">{it.shortcut}</span>}
          </button>
        </div>
      ))}
    </div>
  )
}
