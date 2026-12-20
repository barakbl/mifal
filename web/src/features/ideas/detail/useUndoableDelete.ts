import { useCallback, useEffect, useRef, useState } from 'react'
import { UNDO_MS } from '../lib'

/** How long a deleted idea can be brought back, from the click. The delete itself is permanent and is sent after this. */
export const DELETE_UNDO_MS = UNDO_MS

/** Delete with a short undo: `start()` begins the wait, `undo()` cancels it, `sent` turns true once `send` ran, and `send` runs when the wait is over or the
 *  page is left. `ms` is a parameter so a test does not wait. */
export function useUndoableDelete(send: () => void, ms = DELETE_UNDO_MS) {
  const [pending, setPending] = useState(false)
  const [sent, setSent] = useState(false)
  const timer = useRef<ReturnType<typeof setTimeout> | null>(null)
  const sendRef = useRef(send)
  useEffect(() => { sendRef.current = send })

  const finish = useCallback(() => {
    if (!timer.current) return
    clearTimeout(timer.current)
    timer.current = null
    sendRef.current()
    setSent(true)
  }, [])

  const start = useCallback(() => {
    setPending(true)
    timer.current = setTimeout(() => finish(), ms)
  }, [ms, finish])

  const undo = useCallback(() => {
    if (timer.current) clearTimeout(timer.current)
    timer.current = null
    setPending(false)
  }, [])

  useEffect(() => finish, [finish]) // leaving the page ends the undo window
  return { pending, sent, start, undo }
}
