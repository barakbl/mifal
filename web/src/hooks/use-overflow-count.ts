import { useLayoutEffect, useState, type RefObject } from 'react'

/**
 * How many of a row's items fit in `container` before the rest must move into a "More" menu.
 *
 * `measure` is a hidden, non-wrapping row that renders every item (`[data-measure="item"]`) followed by the More
 * trigger (`[data-measure="more"]`), so item widths are known whatever is currently visible. The More trigger's width
 * is always reserved. Re-measures when the container resizes or `key` changes (labels, badges). With no layout
 * (jsdom, hidden container) every item counts as fitting.
 */
export function useOverflowCount(container: RefObject<HTMLElement | null>, measure: RefObject<HTMLElement | null>, key: string, gap = 2): number {
  const [count, setCount] = useState(Number.POSITIVE_INFINITY)
  useLayoutEffect(() => {
    const box = container.current
    const row = measure.current
    if (!box || !row) return
    const compute = () => {
      const avail = box.clientWidth
      const items = [...row.querySelectorAll<HTMLElement>('[data-measure="item"]')].map((el) => el.getBoundingClientRect().width)
      const more = row.querySelector<HTMLElement>('[data-measure="more"]')?.getBoundingClientRect().width ?? 0
      if (avail <= 0 || items.every((w) => w === 0)) return setCount(Number.POSITIVE_INFINITY)
      let used = more
      let n = 0
      for (const w of items) {
        if (used + gap + w > avail) break
        used += gap + w
        n += 1
      }
      setCount(n)
    }
    compute()
    if (typeof ResizeObserver === 'undefined') return
    const ro = new ResizeObserver(compute)
    ro.observe(box)
    return () => ro.disconnect()
  }, [container, measure, key, gap])
  return count
}
