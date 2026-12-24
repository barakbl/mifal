// Approve several screens one after the other (the server approves one per call). Stops at the first failure and says which.
import { useCallback, useState } from 'react'
import type { ApproveScreenExtra } from '@/lib/api/types'
import { isChangesMoved, useScreenApproval } from './hooks'

export interface ApproveProgress { done: number; total: number; failed: string | null }

export function useApproveMany(number: number, option: string) {
  const approval = useScreenApproval(number, option)
  const { mutateAsync } = approval
  const [progress, setProgress] = useState<ApproveProgress | null>(null)
  const [running, setRunning] = useState(false)
  /** the last run stopped because a screen's open changes are not the list the owner saw */
  const [moved, setMoved] = useState(false)
  /**
   * Resolves true when every screen was approved. `extra`: per screen, the ids dropped or carried (the list the owner
   * confirmed). The screens of one run share one batch, so one Undo gives them all back.
   */
  const run = useCallback(async (screens: string[], extra: Readonly<Record<string, ApproveScreenExtra>> = {}): Promise<boolean> => {
    const batch = `b${Date.now().toString(36)}${Math.random().toString(36).slice(2, 6)}`
    setRunning(true)
    setMoved(false)
    setProgress({ done: 0, total: screens.length, failed: null })
    try {
      for (let i = 0; i < screens.length; i++) {
        try {
          const mine = extra[screens[i]]
          await mutateAsync({ screen: screens[i], extra: mine ? { ...mine, batch } : undefined })
        } catch (e) {
          // the mutation already toasted the server's message (none for a moved list: the dialog shows it again)
          if (isChangesMoved(e)) setMoved(true)
          setProgress({ done: i, total: screens.length, failed: screens[i] })
          return false
        }
        setProgress({ done: i + 1, total: screens.length, failed: null })
      }
      return true
    } finally {
      setRunning(false)
    }
  }, [mutateAsync])
  return { run, running, progress, moved, approveOne: approval.mutateAsync, pending: approval.isPending }
}
