// Approve several screens one after the other (the server approves one per call). Stops at the first failure and says which.
import { useCallback, useState } from 'react'
import { useScreenApproval } from './hooks'

export interface ApproveProgress { done: number; total: number; failed: string | null }

export function useApproveMany(number: number, option: string) {
  const approval = useScreenApproval(number, option)
  const { mutateAsync } = approval
  const [progress, setProgress] = useState<ApproveProgress | null>(null)
  const [running, setRunning] = useState(false)
  /** Resolves true when every screen was approved. `leaveOut`: the screens approved anyway (their open changes are left out). */
  const run = useCallback(async (screens: string[], leaveOut: ReadonlySet<string> = new Set()): Promise<boolean> => {
    setRunning(true)
    setProgress({ done: 0, total: screens.length, failed: null })
    try {
      for (let i = 0; i < screens.length; i++) {
        try {
          await mutateAsync({ screen: screens[i], leaveOut: leaveOut.has(screens[i]) })
        } catch {
          // the mutation already toasted the server's message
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
  return { run, running, progress, approveOne: approval.mutateAsync, pending: approval.isPending }
}
