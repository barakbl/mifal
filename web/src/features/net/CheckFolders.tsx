import { useId, useState } from 'react'
import { Button } from '@/components/ui/button'
import { Input } from '@/components/ui/input'
import { useNetSettings } from './hooks'

export const splitFolders = (text: string) => text.split(/[\n,]/).map((p) => p.trim()).filter(Boolean)

/** "Check new routes in" (the parent gives it a `key` of the saved folders, so it starts again from what was saved): the folders the Safety net check judges new routes in. A second program in its own folder can be left out until it is ready. */
export function CheckFolders({ issue, folders, disabled }: { issue: number; folders: string[]; disabled?: boolean }) {
  const id = useId()
  const [text, setText] = useState(folders.join(', '))
  const save = useNetSettings(issue)
  const changed = splitFolders(text).join(',') !== folders.join(',')
  return (
    <section aria-labelledby={`${id}-title`} className="rounded-2xl border bg-card p-4 sm:p-5" data-testid="check-folders">
      <h2 id={`${id}-title`} className="text-sm font-semibold">Check new routes in</h2>
      <p id={`${id}-hint`} className="mt-1 text-sm text-muted-foreground">
        A change that adds a route in one of these folders needs a test for it. Leave it empty to check the whole repo. A second program in its own folder can stay out until it is ready.
      </p>
      <form className="mt-3 flex flex-wrap gap-2" onSubmit={(e) => { e.preventDefault(); save.mutate(splitFolders(text)) }}>
        <label htmlFor={`${id}-input`} className="sr-only">Folders to check new routes in, separated by commas</label>
        <Input id={`${id}-input`} className="min-w-0 flex-1 basis-56 max-md:h-11" value={text} disabled={disabled} placeholder="server, web" aria-describedby={`${id}-hint`}
          onChange={(e) => setText(e.target.value)} data-testid="check-folders-input" />
        <Button type="submit" variant="outline" className="max-md:h-11" disabled={disabled || !changed || save.isPending} data-testid="check-folders-save">
          {save.isPending ? 'Saving…' : 'Save'}
        </Button>
      </form>
      {save.error && <p role="alert" className="mt-2 text-sm text-destructive" data-testid="check-folders-error">{save.error.message}</p>}
    </section>
  )
}
