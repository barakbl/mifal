import { createContext, useContext } from 'react'
import { useStore } from 'zustand'
import { useShallow } from 'zustand/react/shallow'
import type { EditorState, EditorStore } from '../model/store'
import type { GraphDiff } from './diff'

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

/** What the canvas is showing: the editable draft, or a read-only old version (optionally compared to the active one). */
export interface ViewState {
  readOnly: boolean
  /** the viewed version number (null while editing the draft) */
  version: number | null
  diff: GraphDiff | null
  compare: {
    /** the active version to compare against (null when there is none, or it is the viewed one) */
    baseVersion: number | null
    on: boolean
    loading: boolean
    toggle: () => void
  }
}
export const ViewContext = createContext<ViewState>({
  readOnly: false, version: null, diff: null,
  compare: { baseVersion: null, on: false, loading: false, toggle: () => {} },
})
export const useView = () => useContext(ViewContext)
