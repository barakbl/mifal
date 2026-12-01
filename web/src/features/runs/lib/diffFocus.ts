/** "Where to look" file links: open a step's Diff tab with one file's section expanded and in view. */
export interface DiffFocus { step: string; path: string }

const EVENT = 'mifal:diff-focus'
let pending: DiffFocus | null = null

export function focusDiffFile(f: DiffFocus): void {
  pending = f
  window.dispatchEvent(new CustomEvent(EVENT, { detail: f }))
}

/** the focus waiting for this step (a panel or diff that mounts after the click reads it) */
export function pendingDiffFocus(step: string): DiffFocus | null {
  return pending && pending.step === step ? pending : null
}

export function clearDiffFocus(f: DiffFocus): void {
  if (pending === f) pending = null
}

export function onDiffFocus(listener: (f: DiffFocus) => void): () => void {
  const handler = (e: Event) => listener((e as CustomEvent<DiffFocus>).detail)
  window.addEventListener(EVENT, handler)
  return () => window.removeEventListener(EVENT, handler)
}
