import { useMemo, useState } from 'react'
import { defaultFilter } from 'cmdk'
import { useCommandStore, type Command } from '@/app/commands'
import {
  CommandDialog, CommandEmpty, CommandGroup, CommandInput, CommandItem, CommandList, CommandShortcut,
} from '@/components/ui/command'
import { Command as CommandRoot } from '@/components/ui/command'
import { Drawer, DrawerContent, DrawerDescription, DrawerTitle } from '@/components/ui/drawer'
import { Kbd, KbdGroup } from '@/components/ui/kbd'
import { useHotkey } from '@/hooks/use-hotkey'
import { useIsMobile } from '@/hooks/use-mobile'

/**
 * Items use their id as the cmdk value and carry the title as the first keyword. Rank title matches first so
 * typing a command's name runs that command rather than some fuzzy match (e.g. "New workflow" vs "Open board: x").
 */
function filter(value: string, search: string, keywords?: string[]) {
  const q = search.trim().toLowerCase()
  const title = (keywords?.[0] ?? '').toLowerCase()
  if (q && title.startsWith(q)) return 1
  if (q && title.includes(q)) return 0.95
  return defaultFilter(value, search, keywords) * 0.9
}

const GROUP_ORDER = ['Workflow', 'Editor', 'Add node', 'Repos', 'Navigate', 'Runtime', 'Issues', 'View', 'Help']

function Shortcut({ keys }: { keys: string[] }) {
  return (
    <CommandShortcut className="tracking-normal">
      <KbdGroup>
        {keys.map((k, i) => (
          <Kbd key={i}>{k}</Kbd>
        ))}
      </KbdGroup>
    </CommandShortcut>
  )
}

const keywordsOf = (c: Command) => [c.title, c.group, ...(c.keywords ?? [])]

/**
 * Groups (and the commands in them) in display order for `search`: by best `filter` score, ties in `GROUP_ORDER`.
 * cmdk is meant to re-sort the DOM itself, but its group re-sort does not take with our groups, so the first
 * highlighted item (what Enter runs) was the first fuzzy match in group order: "Go to Workflows" + Enter ran
 * "Deactivate workflow: x" from the Workflow group above Navigate. Ordering here makes the best match come first.
 */
export function orderCommands(groups: [string, Command[]][], search: string): [string, Command[]][] {
  const q = search.trim()
  if (!q) return groups
  const score = (c: Command) => filter(c.id, q, keywordsOf(c))
  return groups
    .map(([g, cmds]) => [g, [...cmds].sort((a, b) => score(b) - score(a))] as [string, Command[]])
    .map(([g, cmds], i) => ({ g, cmds, i, best: Math.max(0, ...cmds.map(score)) }))
    .sort((a, b) => b.best - a.best || a.i - b.i)
    .map(({ g, cmds }) => [g, cmds])
}

function Body({ onRun }: { onRun: (c: Command) => void }) {
  const commands = useCommandStore((s) => s.commands)
  const [search, setSearch] = useState('')
  const grouped = useMemo(() => {
    const m = new Map<string, Command[]>()
    for (const c of Object.values(commands)) {
      if (!m.has(c.group)) m.set(c.group, [])
      m.get(c.group)!.push(c)
    }
    return [...m.entries()].sort(([a], [b]) => {
      const ia = GROUP_ORDER.indexOf(a), ib = GROUP_ORDER.indexOf(b)
      return (ia < 0 ? 99 : ia) - (ib < 0 ? 99 : ib) || a.localeCompare(b)
    })
  }, [commands])
  const groups = useMemo(() => orderCommands(grouped, search), [grouped, search])

  return (
    <>
      <CommandInput
        placeholder="Type a command or search…"
        aria-label="Search commands"
        data-testid="command-input"
        value={search}
        onValueChange={setSearch}
      />
      <CommandList className="max-h-[min(24rem,60dvh)] max-md:max-h-none max-md:flex-1">
        <CommandEmpty>No matching commands.</CommandEmpty>
        {groups.map(([group, cmds]) => (
          <CommandGroup key={group} heading={group}>
            {cmds.map((c) => {
              const Icon = c.icon
              return (
                <CommandItem
                  key={c.id}
                  value={c.id}
                  keywords={keywordsOf(c)}
                  disabled={c.disabled}
                  onSelect={() => onRun(c)}
                  className="max-md:min-h-11"
                >
                  {Icon && <Icon className="text-muted-foreground" />}
                  <span className="truncate">{c.title}</span>
                  {c.shortcut && <Shortcut keys={c.shortcut} />}
                </CommandItem>
              )
            })}
          </CommandGroup>
        ))}
      </CommandList>
    </>
  )
}

export function CommandPalette() {
  const open = useCommandStore((s) => s.open)
  const setOpen = useCommandStore((s) => s.setOpen)
  const isMobile = useIsMobile()

  useHotkey('mod+k', () => setOpen(!useCommandStore.getState().open), { allowInInput: true })

  const run = (c: Command) => {
    setOpen(false)
    // let the palette close (and restore focus) before the command opens anything else
    setTimeout(() => c.run(), 0)
  }
  const rootProps = { filter }

  if (isMobile) {
    return (
      <Drawer open={open} onOpenChange={setOpen} showSwipeHandle>
        <DrawerContent className="h-[calc(var(--vvh,100dvh)-1.5rem)]! data-[swipe-direction=down]:bottom-[var(--kb-inset,0px)]! pb-[env(safe-area-inset-bottom)]">
          <DrawerTitle className="sr-only">Command palette</DrawerTitle>
          <DrawerDescription className="sr-only">Search for a command to run</DrawerDescription>
          <CommandRoot {...rootProps} className="min-h-0 flex-1 rounded-none! bg-transparent">
            <Body onRun={run} />
          </CommandRoot>
        </DrawerContent>
      </Drawer>
    )
  }
  return (
    <CommandDialog open={open} onOpenChange={setOpen} title="Command palette" className="sm:max-w-xl">
      <CommandRoot {...rootProps}>
        <Body onRun={run} />
      </CommandRoot>
    </CommandDialog>
  )
}
