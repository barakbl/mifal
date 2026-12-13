// Arrow-key navigation for a row of `role="tab"` buttons (the WAI-ARIA tabs pattern): Left / Right move between the tabs
// and wrap, Home / End jump to the ends. Only the selected tab is in the Tab order, so Tab leaves the row.
import type { KeyboardEvent } from 'react'

/** The index a key moves to, or null when the key is not one of the tab keys. */
export function nextTabIndex(key: string, index: number, count: number): number | null {
  if (count === 0) return null
  if (key === 'ArrowRight') return (index + 1) % count
  if (key === 'ArrowLeft') return (index - 1 + count) % count
  if (key === 'Home') return 0
  if (key === 'End') return count - 1
  return null
}

/**
 * Props for a tablist: `onKeyDown` moves focus and selects the tab it lands on (`select(id)`), `tabIndex(id)` gives the roving
 * tab stop. `ids` are the tab ids in order, `current` the selected one.
 */
export function rovingTabs(ids: string[], current: string, select: (id: string) => void) {
  return {
    onKeyDown: (e: KeyboardEvent<HTMLElement>) => {
      const tabs = Array.from(e.currentTarget.querySelectorAll<HTMLElement>('[role="tab"]'))
      const at = tabs.indexOf(e.target as HTMLElement)
      if (at < 0 || tabs.length !== ids.length) return
      const to = nextTabIndex(e.key, at, tabs.length)
      if (to === null) return
      e.preventDefault()
      tabs[to].focus()
      select(ids[to])
    },
    tabIndex: (id: string) => (id === current ? 0 : -1),
  }
}

/** The index an arrow key moves a radio group to (Left / Up back, Right / Down forward, wrapping), or null for another key. */
export function nextRadioIndex(key: string, index: number, count: number): number | null {
  if (count === 0) return null
  if (key === 'ArrowRight' || key === 'ArrowDown') return (index + 1) % count
  if (key === 'ArrowLeft' || key === 'ArrowUp') return (index - 1 + count) % count
  return null
}
