import { useEffect } from 'react'
import { toast } from 'sonner'
import { useEditorActions } from './actions'
import { useEditorStoreApi, useView } from './lib/context'
import { isEditableTarget, useHotkeys } from './lib/hooks'
import { useEditorUi } from './lib/ui-store'
import { usePersistence } from './persistence'

/** Editor keyboard shortcuts + clipboard events. ⌘K is owned by the shell. */
export function useEditorHotkeys() {
  const actions = useEditorActions()
  const p = usePersistence()
  const store = useEditorStoreApi()
  const { readOnly } = useView()

  const edit = [
    { key: 's', mod: true, allowInInput: true, handler: () => { if (p.latestVersion == null || p.hasDraft) p.requestPublish() } },
    { key: 'z', mod: true, shift: false, handler: () => actions.undo() },
    { key: 'z', mod: true, shift: true, handler: () => actions.redo() },
    { key: 'y', mod: true, handler: () => actions.redo() },
    { key: 'd', mod: true, handler: () => actions.duplicate() },
    { key: 'l', mod: true, shift: true, handler: () => void actions.autoLayout() },
    { key: 'Delete', handler: () => actions.deleteSelection() },
    { key: 'Backspace', handler: () => actions.deleteSelection() },
  ]
  useHotkeys([
    ...(readOnly ? [{ key: 's', mod: true, allowInInput: true, handler: () => {} }] : edit),
    { key: 'a', mod: true, handler: () => actions.selectAll() },
    {
      key: 'Escape',
      handler: () => {
        const ui = useEditorUi.getState()
        if (ui.contextMenu) ui.set({ contextMenu: null })
        else if (ui.validationOpen) ui.set({ validationOpen: false })
        else actions.clearSelection()
      },
    },
    { code: 'Digit1', shift: true, handler: () => actions.fitView() },
    { key: '?', handler: () => actions.showShortcuts() },
  ])

  // copy / paste through real clipboard events (no permission prompt)
  useEffect(() => {
    const target = (e: Event) => e.target as HTMLElement | null
    const onCopy = (e: ClipboardEvent) => {
      if (isEditableTarget(target(e)) || window.getSelection()?.toString()) return
      if (store.getState().selection.nodes.length) {
        if (actions.copyToEvent(e)) toast.success('Copied')
      }
    }
    const onCut = (e: ClipboardEvent) => {
      if (readOnly || isEditableTarget(target(e)) || !store.getState().selection.nodes.length) return
      if (actions.copyToEvent(e)) actions.deleteSelection()
    }
    const onPaste = (e: ClipboardEvent) => {
      if (readOnly || isEditableTarget(target(e))) return
      e.preventDefault()
      void actions.pasteFromText(e.clipboardData?.getData('text/plain'))
    }
    document.addEventListener('copy', onCopy)
    document.addEventListener('cut', onCut)
    document.addEventListener('paste', onPaste)
    return () => {
      document.removeEventListener('copy', onCopy)
      document.removeEventListener('cut', onCut)
      document.removeEventListener('paste', onPaste)
    }
  }, [actions, store, readOnly])
}
