import { useCallback, useEffect, useRef, useState } from 'react'
import { useQueryClient } from '@tanstack/react-query'
import { toast } from 'sonner'
import { api, qk } from '@/lib/api/client'
import type { Idea, IdeaList, IdeaMaturity, IdeaPatch } from '@/lib/api/types'
import { useRepoId } from '@/lib/repo'
import { maturityLabel, neighbourMaturity } from './lib'

/** Move an idea to another maturity column (drag, Alt + arrow, the stepper): the note moves at once, a failed save puts it
 *  back with a message, a saved one toasts the move with Undo. A move to In work never saves: it opens Move to Triage
 *  (`onTriage`) and the idea stays where it was until tickets exist. */
export function useMoveIdea(onTriage: (idea: Idea) => void) {
  const repo = useRepoId()
  const qc = useQueryClient()
  const [announcement, setAnnouncement] = useState('')
  const refocus = useRef<number | null>(null)

  const setMaturity = useCallback((id: number, maturity: IdeaMaturity) => {
    qc.setQueryData<IdeaList>(qk.ideas(repo), (l) => l && { ...l, ideas: l.ideas.map((i) => (i.id === id ? { ...i, maturity } : i)) })
  }, [qc, repo])

  const move = useCallback((idea: Idea, to: IdeaMaturity, undo = false, closedReason?: string | null) => {
    const from = idea.maturity
    if (to === from) return
    if (from === 'in_work' && (idea.ticket_number !== null || (idea.ticket_numbers?.length ?? 0) > 0)) {
      const text = `“${idea.title}” has tickets. Close or reopen it from its page.`
      setAnnouncement(text)
      toast.error(text)
      return
    }
    if (to === 'in_work') {
      if (!undo) {
        onTriage(idea)
        return
      }
      if (idea.ticket_number === null) return // only Move to Triage puts an idea In work
    }
    setMaturity(idea.id, to)
    // a move out of Closed keeps its reason for Undo; a move into Closed restores it
    const body: IdeaPatch = to === 'closed' && undo ? { maturity: to, closed_reason: closedReason ?? null } : { maturity: to }
    api.patchIdea(repo, idea.id, body).then(
      () => {
        void qc.invalidateQueries({ queryKey: qk.ideas(repo) })
        const text = `${undo ? 'Moved back' : 'Moved'} “${idea.title}” to ${maturityLabel(to)}.`
        setAnnouncement(text)
        if (undo) toast(text)
        else toast(text, { action: { label: 'Undo', onClick: () => move({ ...idea, maturity: to, closed_reason: null }, from, true, idea.closed_reason) } })
      },
      (e: Error) => {
        setMaturity(idea.id, from)
        const text = `Could not move “${idea.title}” to ${maturityLabel(to)}: ${e.message}. It is back in ${maturityLabel(from)}.`
        setAnnouncement(text)
        toast.error(text)
      },
    )
  }, [onTriage, qc, repo, setMaturity])

  /** Alt + ← / →: one column over. At the end of the row nothing happens. */
  const step = useCallback((idea: Idea, dir: -1 | 1) => {
    const to = neighbourMaturity(idea.maturity, dir)
    if (!to) return
    if (to !== 'in_work') refocus.current = idea.id
    move(idea, to)
  }, [move])

  return { move, step, announcement, refocus }
}

/** After a move the note is a new element in another column: give it the focus again (keyboard users keep their place). */
export function useRefocus(refocus: React.RefObject<number | null>, dep: unknown) {
  useEffect(() => {
    const id = refocus.current
    if (id === null) return
    const el = document.getElementById(`note-${id}`)
    refocus.current = null
    el?.focus()
  }, [refocus, dep])
}
