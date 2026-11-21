// SHARED CONTRACT — global command registry for the Cmd+K palette.
// Owned by the shell (palette UI); features register commands via useRegisterCommands.
import { useEffect } from 'react'
import { create } from 'zustand'

export interface Command {
  id: string // unique, e.g. "editor.autoLayout"
  title: string
  group: string // "Workflow" | "Editor" | "Add node" | "Navigate" | "View" ...
  keywords?: string[]
  shortcut?: string[] // display only, e.g. ["⌘", "S"]
  icon?: React.ComponentType<{ className?: string }>
  disabled?: boolean
  run: () => void
}

interface CommandState {
  commands: Record<string, Command>
  open: boolean
  setOpen: (open: boolean) => void
  register: (cmds: Command[]) => () => void
}

export const useCommandStore = create<CommandState>((set) => ({
  commands: {},
  open: false,
  setOpen: (open) => set({ open }),
  register: (cmds) => {
    set((s) => ({ commands: { ...s.commands, ...Object.fromEntries(cmds.map((c) => [c.id, c])) } }))
    return () =>
      set((s) => {
        const next = { ...s.commands }
        for (const c of cmds) delete next[c.id]
        return { commands: next }
      })
  },
}))

/** Register commands while the calling component is mounted. Pass a memoized array. */
export function useRegisterCommands(cmds: Command[]) {
  const register = useCommandStore((s) => s.register)
  useEffect(() => register(cmds), [cmds, register])
}
