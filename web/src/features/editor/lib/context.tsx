import { createContext, useContext } from 'react'
import { useStore } from 'zustand'
import { useShallow } from 'zustand/react/shallow'
import type { EditorState, EditorStore } from '../model/store'

export const EditorStoreContext = createContext<EditorStore | null>(null)

export function useEditorStoreApi(): EditorStore {
  const s = useContext(EditorStoreContext)
  if (!s) throw new Error('useEditorStoreApi must be used inside <EditorStoreContext.Provider>')
  return s
}

export function useEditor<T>(selector: (s: EditorState) => T): T {
  return useStore(useEditorStoreApi(), selector)
}

export function useEditorShallow<T>(selector: (s: EditorState) => T): T {
  return useStore(useEditorStoreApi(), useShallow(selector))
}
