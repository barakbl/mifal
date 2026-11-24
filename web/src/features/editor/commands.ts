import { useMemo, useRef } from 'react'
import {
  Keyboard, LayoutDashboard, MessageSquare, Map as MapIcon, Maximize, Redo2, Settings2, Undo2, Undo as RevertIcon, Upload, LocateFixed,
} from 'lucide-react'
import { useRegisterCommands, type Command } from '@/app/commands'
import { useEditorActions } from './actions'
import { useEditor, useView } from './lib/context'
import { MOD_LABEL } from './lib/hooks'
import { NODE_META, NODE_TYPES } from './lib/node-meta'
import { useEditorUi } from './lib/ui-store'
import { usePersistence } from './persistence'

/** Registers editor commands in the global ⌘K palette while the editor is mounted. */
export function useEditorCommands() {
  const actions = useEditorActions()
  const p = usePersistence()
  const hasStart = useEditor((s) => s.graph.nodes.some((n) => n.type === 'start'))
  const nodesKey = useEditor((s) => s.graph.nodes.map((n) => `${n.id}\u0000${n.name}\u0000${n.type}`).join('\u0001'))
  const minimap = useEditorUi((s) => s.minimap)
  const { readOnly } = useView()
  const live = useRef({ actions, p })
  live.current = { actions, p }
  const hasDraft = p.hasDraft
  const canPublish = p.latestVersion == null || p.hasDraft

  const commands = useMemo<Command[]>(() => {
    const a = () => live.current.actions
    const pp = () => live.current.p
    const cmds: Command[] = readOnly ? [] : NODE_TYPES.map((t) => ({
      id: `editor.add.${t}`,
      title: `Add ${NODE_META[t].label} node`,
      group: 'Add node',
      keywords: ['create', 'new', 'node', t],
      icon: NODE_META[t].icon,
      disabled: t === 'start' && hasStart,
      run: () => a().addNode(t),
    }))
    if (!readOnly) {
      cmds.push(
        { id: 'editor.autoLayout', title: 'Auto-layout', group: 'Editor', keywords: ['arrange', 'tidy', 'organize'], shortcut: [MOD_LABEL, '⇧', 'L'], icon: LayoutDashboard, run: () => void a().autoLayout() },
        { id: 'editor.publish', title: 'Publish new version…', group: 'Workflow', keywords: ['save', 'version', 'release'], shortcut: [MOD_LABEL, 'S'], icon: Upload, disabled: !canPublish, run: () => pp().requestPublish() },
        { id: 'editor.discard', title: 'Discard draft…', group: 'Workflow', keywords: ['revert', 'reset'], icon: RevertIcon, disabled: !hasDraft, run: () => pp().setConfirmDiscardOpen(true) },
        { id: 'editor.chat', title: 'Chat about this workflow', group: 'Editor', keywords: ['ask', 'tips', 'improve', 'assistant', 'planner'], icon: MessageSquare, run: () => useEditorUi.getState().set({ chatOpen: !useEditorUi.getState().chatOpen }) },
        { id: 'editor.undo', title: 'Undo', group: 'Editor', shortcut: [MOD_LABEL, 'Z'], icon: Undo2, run: () => a().undo() },
        { id: 'editor.redo', title: 'Redo', group: 'Editor', shortcut: [MOD_LABEL, '⇧', 'Z'], icon: Redo2, run: () => a().redo() },
      )
    }
    cmds.push(
      { id: 'editor.details', title: 'Workflow details…', group: 'Workflow', keywords: ['name', 'description', 'type', 'rename'], icon: Settings2, run: () => pp().setDetailsOpen(true) },
      { id: 'editor.fitView', title: 'Fit view', group: 'View', shortcut: ['⇧', '1'], icon: Maximize, keywords: ['zoom'], run: () => a().fitView() },
      { id: 'editor.toggleMinimap', title: `${minimap ? 'Hide' : 'Show'} minimap`, group: 'View', icon: MapIcon, run: () => a().toggleMinimap() },
      { id: 'editor.shortcuts', title: 'Keyboard shortcuts', group: 'Help', shortcut: ['?'], icon: Keyboard, run: () => a().showShortcuts() },
    )
    if (nodesKey) {
      for (const rec of nodesKey.split('\u0001')) {
        const [id, name, type] = rec.split('\u0000')
        cmds.push({
          id: `editor.jump.${id}`,
          title: `Jump to node ${name || 'Unnamed'}`,
          group: 'Navigate',
          keywords: ['go', 'focus', 'find', type, name],
          icon: LocateFixed,
          run: () => {
            a().focusIssue({ nodeId: id })
          },
        })
      }
    }
    return cmds
  }, [hasStart, nodesKey, minimap, readOnly, hasDraft, canPublish])

  useRegisterCommands(commands)
}
