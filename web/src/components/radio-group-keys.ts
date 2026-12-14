import { useRef, type KeyboardEvent } from 'react'

/**
 * Roving-tabindex keys for a `role=radiogroup` of buttons: the arrow keys select the next/previous item and move
 * focus to it. Give each radio `ref={ref(i)}` and `onKeyDown={onKeyDown(i)}`; the selected one gets `tabIndex=0`.
 */
export function useRadioGroupKeys(count: number, select: (index: number) => void) {
  const els = useRef<(HTMLElement | null)[]>([])
  const ref = (i: number) => (el: HTMLElement | null) => { els.current[i] = el }
  const onKeyDown = (i: number) => (e: KeyboardEvent) => {
    let dir = 0
    if (e.key === 'ArrowRight' || e.key === 'ArrowDown') dir = 1
    else if (e.key === 'ArrowLeft' || e.key === 'ArrowUp') dir = -1
    if (dir === 0) return
    e.preventDefault()
    const next = (i + dir + count) % count
    select(next)
    els.current[next]?.focus()
  }
  return { ref, onKeyDown }
}
