import { useCallback, useRef, useState } from 'react'
import type { Idea } from '@/lib/api/types'
import { useRepoId } from '@/lib/repo'
import { prefersReducedMotion, readSoundOn, writeSoundOn } from './lib'
import { playShred } from './sound'
import type { Fx } from './ShredStrips'
import { useShred } from './useShred'

/** Everything a shred does on the Ideas page: hide the note and toast the line (`useShred`), play the sound when it is on, draw the strips
 *  unless the person asked for reduced motion, and keep the keyboard's place (the focus goes to the next note, else the capture box). */
export function useShredFlow(onShredded?: (idea: Idea) => void, ms?: number) {
  const repo = useRepoId()
  const { hidden, shred } = useShred(repo, ms)
  const [fx, setFx] = useState<Fx[]>([])
  const [soundOn, setSound] = useState(readSoundOn)
  const nextKey = useRef(0)

  const onShred = useCallback((idea: Idea) => {
    const el = document.getElementById(`note-${idea.id}`)
    const rect = el?.getBoundingClientRect()
    const next = el ? neighbour(el) : null
    const hadFocus = !!el?.parentElement?.contains(document.activeElement)
    if (!shred(idea)) return
    onShredded?.(idea)
    if (soundOn) playShred()
    if (rect && !prefersReducedMotion()) {
      const key = ++nextKey.current
      setFx((l) => [...l, { key, idea, rect: { left: rect.left, top: rect.top, width: rect.width, height: rect.height } }])
    }
    if (hadFocus) (next ?? document.querySelector<HTMLInputElement>('[data-testid="capture-box"] input'))?.focus()
  }, [shred, onShredded, nextKey, soundOn])

  const endFx = useCallback((key: number) => setFx((l) => l.filter((f) => f.key !== key)), [])
  const toggleSound = useCallback(() => { setSound(!soundOn); writeSoundOn(!soundOn) }, [soundOn])
  return { hidden, onShred, fx, endFx, soundOn, toggleSound }
}

/** The note after this one on the page (or the one before when it was the last), to give the focus to. */
function neighbour(el: HTMLElement): HTMLElement | null {
  const all = [...document.querySelectorAll<HTMLElement>('[data-testid="idea-card"]')]
  const at = all.indexOf(el)
  return all[at + 1] ?? all[at - 1] ?? null
}
