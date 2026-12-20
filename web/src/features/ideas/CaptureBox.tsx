import { useState } from 'react'
import { LightbulbIcon } from 'lucide-react'
import { Button } from '@/components/ui/button'
import { Kbd } from '@/components/ui/kbd'
import type { IdeaCreated } from '@/lib/api/types'
import { useCreateIdea } from './hooks'

/** The one-line capture box at the top of the Ideas page. Enter saves; a failure shows under the box and keeps the text. */
export function CaptureBox({ onSaved }: { onSaved: (created: IdeaCreated) => void }) {
  const [text, setText] = useState('')
  const [error, setError] = useState<string | null>(null)
  const create = useCreateIdea()
  const save = () => {
    if (!text.trim()) {
      setError('Write something first: one line is enough.')
      return
    }
    setError(null)
    create.mutate(
      { text, source_kind: 'page' },
      {
        onSuccess: (created) => { setText(''); onSaved(created) },
        onError: (e) => setError(`Could not save the idea: ${e.message}`),
      },
    )
  }
  return (
    <form data-testid="capture-box" onSubmit={(e) => { e.preventDefault(); save() }}>
      <div className="flex items-center gap-2 rounded-xl border border-amber-300 bg-amber-100 px-3 py-2 shadow-sm dark:border-amber-700/60 dark:bg-amber-950/40">
        <LightbulbIcon className="size-5 shrink-0 text-amber-600 dark:text-amber-400" aria-hidden />
        <input
          value={text}
          onChange={(e) => { setText(e.target.value); if (error) setError(null) }}
          placeholder="Drop an idea…"
          aria-label="New idea"
          aria-invalid={error ? true : undefined}
          aria-describedby={error ? 'capture-error' : undefined}
          maxLength={2000}
          className="h-11 min-w-0 flex-1 bg-transparent text-base outline-none placeholder:text-muted-foreground md:h-10"
        />
        <Kbd className="max-md:hidden">Enter</Kbd>
        <Button type="submit" disabled={create.isPending} className="h-11 px-4 md:h-8 md:px-3">{create.isPending ? 'Saving…' : 'Save'}</Button>
      </div>
      {error && <p id="capture-error" role="alert" className="mt-1.5 text-sm text-destructive">{error}</p>}
    </form>
  )
}
