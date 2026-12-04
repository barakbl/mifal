import { Fragment, useState } from 'react'
import { Cable, CopyPlus, GitPullRequestArrow, Pencil, Plus, Trash2, X } from 'lucide-react'
import { toast } from 'sonner'
import { Button } from '@/components/ui/button'
import { Drawer, DrawerClose, DrawerContent, DrawerDescription, DrawerHeader, DrawerTitle } from '@/components/ui/drawer'
import type { NodeType, Outcome } from '@/lib/api/types'
import { cn } from '@/lib/utils'
import { useEditorActions } from '../actions'
import { InspectorBody } from '../inspector/Inspector'
import { useEditor, useEditorStoreApi } from '../lib/context'
import { useIsMobile } from '../lib/hooks'
import { NODE_META, NODE_TYPES, OUTCOME_COLOR } from '../lib/node-meta'
import { useEditorUi } from '../lib/ui-store'
import { connectableTargets, freeOutcomes, OUTCOME_LABEL } from '../model/connection'
import { ResponsiveSheet } from './ResponsiveSheet'

const rowCls =
  'flex min-h-12 w-full items-center gap-3 rounded-xl px-3 py-2 text-left text-sm outline-none transition-colors hover:bg-muted focus-visible:bg-muted disabled:pointer-events-none disabled:opacity-45'

/** Floating + button (mobile). */
export function AddNodeFab() {
  const set = useEditorUi((s) => s.set)
  return (
    <Button
      data-testid="add-node-fab"
      aria-label="Add node"
      size="icon-lg"
      onClick={() => set({ addSheetOpen: true })}
      className="absolute right-4 bottom-[max(1rem,env(safe-area-inset-bottom))] z-10 size-14 rounded-full shadow-lg lg:hidden [&_svg:not([class*='size-'])]:size-6"
    >
      <Plus />
    </Button>
  )
}

export function AddNodeSheet() {
  const open = useEditorUi((s) => s.addSheetOpen)
  const set = useEditorUi((s) => s.set)
  const actions = useEditorActions()
  const hasStart = useEditor((s) => s.graph.nodes.some((n) => n.type === 'start'))
  const hasProd = useEditor((s) => s.graph.nodes.some((n) => n.type === 'prod_verify'))
  return (
    <ResponsiveSheet open={open} onOpenChange={(o) => set({ addSheetOpen: o })} title="Add a node" description="It will be placed in the middle of your view." testId="add-node-sheet">
      <ul className="grid gap-1">
        {NODE_TYPES.map((t: NodeType) => {
          const m = NODE_META[t]
          const disabled = (t === 'start' && hasStart) || (t === 'prod_verify' && hasProd)
          return (
            <Fragment key={t}>
            {t === 'join' && (
              <li>
                <button
                  type="button"
                  data-testid="add-node-option-ci"
                  className={rowCls}
                  onClick={() => {
                    set({ addSheetOpen: false })
                    actions.addCiNode()
                  }}
                >
                  <span className={cn('grid size-9 shrink-0 place-items-center rounded-lg', NODE_META.check.tile)}><GitPullRequestArrow className="size-5" /></span>
                  <span className="min-w-0">
                    <span className="block font-medium">GitHub CI</span>
                    <span className="block text-xs text-muted-foreground">Pushes the branch, waits for the GitHub checks, and sends a red run back to the Coder.</span>
                  </span>
                </button>
              </li>
            )}
            <li>
              <button
                type="button"
                data-testid={`add-node-option-${t}`}
                disabled={disabled}
                className={rowCls}
                onClick={() => {
                  set({ addSheetOpen: false })
                  actions.addNode(t)
                }}
              >
                <span className={cn('grid size-9 shrink-0 place-items-center rounded-lg', m.tile)}><m.icon className="size-5" /></span>
                <span className="min-w-0">
                  <span className="block font-medium">{m.label}</span>
                  <span className="block text-xs text-muted-foreground">{disabled ? 'Already on the canvas.' : m.description}</span>
                </span>
              </button>
            </li>
            </Fragment>
          )
        })}
      </ul>
    </ResponsiveSheet>
  )
}

/** Long-press action sheet for a node. */
export function NodeActionSheet() {
  const id = useEditorUi((s) => s.nodeSheetId)
  const set = useEditorUi((s) => s.set)
  const store = useEditorStoreApi()
  const actions = useEditorActions()
  const node = useEditor((s) => s.graph.nodes.find((n) => n.id === id))
  const canConnect = useEditor((s) => (id ? freeOutcomes(s.graph, id, undefined, s.agents).length > 0 : false))
  const close = () => set({ nodeSheetId: null })
  return (
    <ResponsiveSheet open={!!id && !!node} onOpenChange={(o) => !o && close()} title={node?.name || 'Node'} description="Node actions" testId="node-action-sheet">
      {node && (
        <ul className="grid gap-1">
          <li>
            <button type="button" data-testid="node-action-edit" className={rowCls} onClick={() => { store.getState().selectNode(node.id); set({ nodeSheetId: null, inspectorOpen: true }) }}>
              <Pencil className="size-5 text-muted-foreground" /> Edit
            </button>
          </li>
          <li>
            <button type="button" data-testid="connect-to-button" disabled={!canConnect} className={rowCls} onClick={() => { store.getState().selectNode(node.id); actions.openConnect(node.id) }}>
              <Cable className="size-5 text-muted-foreground" /> Connect to…
            </button>
          </li>
          <li>
            <button type="button" data-testid="node-action-duplicate" className={rowCls} onClick={() => { store.getState().selectNode(node.id); actions.duplicate(); close() }}>
              <CopyPlus className="size-5 text-muted-foreground" /> Duplicate
            </button>
          </li>
          <li>
            <button type="button" data-testid="node-action-delete" className={cn(rowCls, 'text-destructive hover:bg-destructive/10')} onClick={() => { actions.deleteNode(node.id); close() }}>
              <Trash2 className="size-5" /> Delete
            </button>
          </li>
        </ul>
      )}
    </ResponsiveSheet>
  )
}

/** Pick an outcome, then a target. Works as a dialog on desktop and a drawer on mobile. */
export function ConnectSheet() {
  const from = useEditorUi((s) => s.connectFrom)
  const set = useEditorUi((s) => s.set)
  return (
    <ResponsiveSheet
      open={!!from}
      onOpenChange={(o) => !o && set({ connectFrom: null })}
      title="Connect to…"
      description="Choose which outcome to connect, then where it goes."
      testId="connect-sheet"
    >
      {from && <ConnectFlow key={from} sourceId={from} />}
    </ResponsiveSheet>
  )
}

function ConnectFlow({ sourceId }: { sourceId: string }) {
  const store = useEditorStoreApi()
  const set = useEditorUi((s) => s.set)
  const graph = useEditor((s) => s.graph)
  const source = graph.nodes.find((n) => n.id === sourceId)
  const agents = useEditor((s) => s.agents)
  const free = freeOutcomes(graph, sourceId, undefined, agents)
  const [outcome, setOutcome] = useState<Outcome | null>(null)
  if (!source) return null

  if (!free.length) {
    return <p className="py-4 text-sm text-muted-foreground">Every outcome of “{source.name}” is already connected. Remove a connection to make a new one.</p>
  }
  if (!outcome) {
    return (
      <div className="grid gap-1">
        <p className="px-1 pb-1 text-sm text-muted-foreground">When “{source.name}” finishes with…</p>
        {free.map((o) => (
          <button key={o} type="button" data-testid={`connect-outcome-${o}`} className={rowCls} onClick={() => setOutcome(o)}>
            <span className="size-2.5 rounded-full" style={{ background: OUTCOME_COLOR[o] }} aria-hidden />
            <span className="font-mono">{OUTCOME_LABEL[o]}</span>
          </button>
        ))}
      </div>
    )
  }
  const targets = connectableTargets(graph, sourceId, outcome, agents)
  return (
    <div className="grid gap-1">
      <p className="flex items-center gap-2 px-1 pb-1 text-sm text-muted-foreground">
        <span className="size-2 rounded-full" style={{ background: OUTCOME_COLOR[outcome] }} aria-hidden />
        <span className="font-mono">{OUTCOME_LABEL[outcome]}</span> goes to…
        {free.length > 1 && (
          <button type="button" className="ml-auto rounded px-1 text-xs underline underline-offset-2" onClick={() => setOutcome(null)}>Change outcome</button>
        )}
      </p>
      {targets.length === 0 && <p className="py-3 text-sm text-muted-foreground">No valid targets yet. Add another node first.</p>}
      {targets.map((t) => {
        const m = NODE_META[t.type]
        return (
          <button
            key={t.id}
            type="button"
            data-testid={`connect-target-${t.id}`}
            className={rowCls}
            onClick={() => {
              const r = store.getState().connect(sourceId, outcome, t.id)
              if (!r.ok) toast.error(r.reason)
              else toast.success(`Connected ${source.name} → ${t.name}`)
              set({ connectFrom: null })
            }}
          >
            <span className={cn('grid size-8 shrink-0 place-items-center rounded-lg', m.tile)}><m.icon className="size-4" /></span>
            <span className="min-w-0">
              <span className="block truncate font-medium">{t.name || 'Unnamed'}{t.id === sourceId ? ' (itself)' : ''}</span>
              <span className="block text-xs text-muted-foreground">{m.label}</span>
            </span>
          </button>
        )
      })}
    </div>
  )
}

/** Non-modal bottom drawer hosting the inspector on mobile. */
export function InspectorDrawer() {
  const isMobile = useIsMobile()
  const open = useEditorUi((s) => s.inspectorOpen)
  const set = useEditorUi((s) => s.set)
  if (!isMobile) return null
  return (
    <Drawer open={open} onOpenChange={(o) => set({ inspectorOpen: o })} modal={false} disablePointerDismissal showSwipeHandle>
      <DrawerContent data-testid="inspector" className="max-h-[58dvh]">
        <DrawerHeader className="flex-row items-center pb-1 text-left">
          <div className="min-w-0 flex-1">
            <DrawerTitle>Inspector</DrawerTitle>
            <DrawerDescription className="sr-only">Edit the selected node or connection</DrawerDescription>
          </div>
          <DrawerClose render={<Button variant="ghost" size="icon" aria-label="Close inspector" className="size-11" />}>
            <X />
          </DrawerClose>
        </DrawerHeader>
        <div className="overflow-y-auto px-4 pt-2 pb-[max(1.5rem,env(safe-area-inset-bottom))]">
          <InspectorBody />
        </div>
      </DrawerContent>
    </Drawer>
  )
}
