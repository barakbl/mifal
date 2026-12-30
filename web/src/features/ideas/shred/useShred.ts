import { useCallback, useEffect, useMemo, useRef, useState } from 'react'
import { useQueryClient } from '@tanstack/react-query'
import { toast } from 'sonner'
import { api, qk } from '@/lib/api/client'
import { HttpError } from '@/lib/api/client/http'
import type { Idea, IdeaList } from '@/lib/api/types'
import { UNDO_MS } from '../lib'
import { canShred, pickLine } from './lib'

interface Entry { repo: string; idea: Idea; timer: ReturnType<typeof setTimeout> }

const keyOf = (repo: string, id: number) => `${repo}#${id}`
const toastId = (repo: string, id: number) => `shred-${repo}-${id}`

/** Shred an idea: the note is hidden and a toast with a funny line and *Undo* shows; after `ms` the idea is deleted for good
 *  (the same permanent DELETE as the idea page), and also when the page is left. Several can wait at once. Each entry keeps the
 *  repo of the moment it was shredded, so a repo switch never hides or deletes another repo's idea. `ms` is a parameter so a test
 *  does not wait. A failed delete shows the note again with an error toast. */
export function useShred(repo: string, ms = UNDO_MS) {
  const qc = useQueryClient()
  const entries = useRef(new Map<string, Entry>())
  const [hiddenKeys, setHiddenKeys] = useState<ReadonlySet<string>>(new Set())

  const setHidden = useCallback((key: string, on: boolean) => {
    setHiddenKeys((s) => {
      if (s.has(key) === on) return s
      const next = new Set(s)
      if (on) next.add(key)
      else next.delete(key)
      return next
    })
  }, [])

  const send = useCallback((entry: Entry) => {
    const { repo: r, idea } = entry
    const key = keyOf(r, idea.id)
    entries.current.delete(key)
    toast.dismiss(toastId(r, idea.id))
    // the note leaves the loaded list at once, so a failed refresh cannot bring it back; a 404 means it is gone already
    const gone = async () => {
      await qc.cancelQueries({ queryKey: qk.ideas(r), exact: true }) // an older fetch must not put the note back
      qc.setQueryData<IdeaList>(qk.ideas(r), (list) => (list ? { ...list, ideas: list.ideas.filter((i) => i.id !== idea.id) } : list))
      setHidden(key, false)
      await qc.invalidateQueries({ queryKey: qk.ideas(r) }).catch(() => undefined)
    }
    api.deleteIdea(r, idea.id).then(gone, (e: Error) => {
      if (e instanceof HttpError && e.status === 404) return gone()
      setHidden(key, false)
      toast.error(`Could not delete “${idea.title}”: ${e.message}. It is back on the board.`)
    })
  }, [qc, setHidden])

  const undo = useCallback((r: string, id: number) => {
    const key = keyOf(r, id)
    const e = entries.current.get(key)
    if (!e) return
    clearTimeout(e.timer)
    entries.current.delete(key)
    setHidden(key, false)
    toast.dismiss(toastId(r, id))
  }, [setHidden])

  const shred = useCallback((idea: Idea): boolean => {
    const key = keyOf(repo, idea.id)
    if (!canShred(idea) || entries.current.has(key)) return false
    const timer = setTimeout(() => { const e = entries.current.get(key); if (e) send(e) }, ms)
    entries.current.set(key, { repo, idea, timer })
    setHidden(key, true)
    toast(pickLine(), {
      id: toastId(repo, idea.id),
      description: `“${idea.title}” is gone for good in ${Math.round(ms / 1000)} s, unless you undo.`,
      dismissible: false, // a swipe must not remove Undo while the delete is still on its timer
      duration: Infinity, // the delete is on the hook's timer: a toast that pauses on hover must not outlive it
      action: { label: 'Undo', onClick: () => undo(repo, idea.id) },
    })
    return true
  }, [repo, ms, send, setHidden, undo])

  // leaving the page ends every undo window: what is pending is deleted now
  useEffect(() => {
    const map = entries.current
    return () => {
      for (const e of [...map.values()]) {
        clearTimeout(e.timer)
        send(e)
      }
    }
  }, [send])

  const hidden = useMemo(() => {
    const ids = new Set<number>()
    for (const e of hiddenKeys) {
      const at = e.lastIndexOf('#')
      if (e.slice(0, at) === repo) ids.add(Number(e.slice(at + 1)))
    }
    return ids
  }, [hiddenKeys, repo])

  return { hidden, shred, undo: (id: number) => undo(repo, id) }
}
