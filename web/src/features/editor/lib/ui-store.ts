import { create } from 'zustand'
import type { ChatQuestion, Position, WorkflowGraph } from '@/lib/api/types'
import type { LoadedSkill } from '@/features/skills/hooks'

export interface CanvasApi {
  fitView: (opts?: { duration?: number }) => void
  centerOn: (target: { nodeId?: string; edgeId?: string }) => void
  viewportCenter: () => Position
}

export interface ContextMenuState {
  x: number
  y: number
  kind: 'node' | 'edge' | 'pane'
  id?: string
  /** flow-space position for pane menus */
  flow?: Position
}

export interface ChatItem {
  /** stable React key */
  id?: number
  role: 'user' | 'assistant'
  content: string
  /** a failed request: shown with a retry, never sent back to the planner */
  error?: boolean
  proposal?: WorkflowGraph | null
  applied?: boolean
  /** the graph the planner saw: the proposal is stale once the graph is no longer this one */
  baseGraph?: WorkflowGraph
  /** a skill's questions, shown as selectable cards under the latest reply */
  questions?: ChatQuestion[]
}

interface UiState {
  /** the workflow chat panel (desktop side panel / mobile sheet) */
  chatOpen: boolean
  /** the chat history lives for the editor session only (not saved) */
  chat: ChatItem[]
  chatPending: boolean
  /** the skill the chat has loaded (client state: the chat is stateless) */
  chatSkill: LoadedSkill | null
  /** bumped when the chat is cleared or the editor resets, so a reply to an older conversation is dropped */
  chatSession: number
  minimap: boolean
  validationOpen: boolean
  /** mobile inspector drawer */
  inspectorOpen: boolean
  shortcutsOpen: boolean
  addSheetOpen: boolean
  nodeSheetId: string | null
  connectFrom: string | null
  contextMenu: ContextMenuState | null
  /** transient positions while auto-layout animates */
  layoutOverride: Record<string, Position> | null
  canvas: CanvasApi | null
  set: (patch: Partial<Omit<UiState, 'set'>>) => void
  reset: () => void
}

function loadMinimap(): boolean {
  try {
    return localStorage.getItem('mifal.editor.minimap') !== '0'
  } catch {
    return true
  }
}

const initial = () => ({
  chatOpen: false,
  chat: [] as ChatItem[],
  chatPending: false,
  chatSkill: null as LoadedSkill | null,
  chatSession: 0,
  minimap: loadMinimap(),
  validationOpen: false,
  inspectorOpen: false,
  shortcutsOpen: false,
  addSheetOpen: false,
  nodeSheetId: null,
  connectFrom: null,
  contextMenu: null,
  layoutOverride: null,
  canvas: null,
})

export const useEditorUi = create<UiState>((set) => ({
  ...initial(),
  set: (patch) => {
    if ('minimap' in patch) {
      try {
        localStorage.setItem('mifal.editor.minimap', patch.minimap ? '1' : '0')
      } catch { /* storage unavailable */ }
    }
    set(patch)
  },
  reset: () => set((st) => ({ ...initial(), chatSession: st.chatSession + 1 })),
}))
