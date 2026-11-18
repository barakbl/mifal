import { useMemo, useRef } from 'react'
import {
  Keyboard, LayoutDashboard, Power, Map as MapIcon, Maximize, Redo2, Save, SaveAll, Undo2, LocateFixed,
} from 'lucide-react'
import { useRegisterCommands, type Command } from '@/app/commands'
import { useEditorActions } from './actions'
import { useEditorActivation } from './activation'
import { useEditor } from './lib/context'
import { MOD_LABEL } from './lib/hooks'
import { NODE_META, NODE_TYPES } from './lib/node-meta'
import { useEditorUi } from './lib/ui-store'
import { usePersistence } from './persistence'

/** Registers editor commands in the global ⌘K palette while the editor is mounted. */
export function useEditorCommands() {
  const actions = useEditorActions()
  const p = usePersistence()
  const hasStart = useEditor((s) => s.factory.nodes.some((n) => n.type === 'start'))
  const nodesKey = useEditor((s) => s.factory.nodes.map((n) => `${n.id}\u0000${n.name}\u0000${n.type}`).join('\u0001'))
  const minimap = useEditorUi((s) => s.minimap)
  const activation = useEditorActivation()
  const live = useRef({ actions, p, activation })
  live.current = { actions, p, activation }
  const activeKnown = activation.known && !activation.isActive

  const commands = useMemo<Command[]>(() => {
    const a = () => live.current.actions
    const pp = () => live.current.p
    const cmds: Command[] = NODE_TYPES.map((t) => ({
      id: `editor.add.${t}`,
      title: `Add ${NODE_META[t].label} node`,
      group: 'Add node',
      keywords: ['create', 'new', 'node', t],
      icon: NODE_META[t].icon,
      disabled: t === 'start' && hasStart,
      run: () => a().addNode(t),
    }))
    cmds.push(
      { id: 'editor.autoLayout', title: 'Auto-layout', group: 'Editor', keywords: ['arrange', 'tidy', 'organize'], shortcut: [MOD_LABEL, '⇧', 'L'], icon: LayoutDashboard, run: () => void a().autoLayout() },
      { id: 'editor.save', title: 'Save factory', group: 'Factory', shortcut: [MOD_LABEL, 'S'], icon: Save, run: () => void pp().save() },
      { id: 'editor.activate', title: 'Set as active factory', group: 'Factory', keywords: ['activate', 'run', 'enable'], icon: Power, disabled: !activeKnown, run: () => live.current.activation.request() },
      { id: 'editor.saveAs', title: 'Save as…', group: 'Factory', keywords: ['copy', 'duplicate'], icon: SaveAll, run: () => pp().setSaveAsOpen('saveas') },
      { id: 'editor.undo', title: 'Undo', group: 'Editor', shortcut: [MOD_LABEL, 'Z'], icon: Undo2, run: () => a().undo() },
      { id: 'editor.redo', title: 'Redo', group: 'Editor', shortcut: [MOD_LABEL, '⇧', 'Z'], icon: Redo2, run: () => a().redo() },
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
  }, [hasStart, nodesKey, minimap, activeKnown])

  useRegisterCommands(commands)
}
