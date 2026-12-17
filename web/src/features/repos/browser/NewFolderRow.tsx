import { useId, useState } from 'react'
import { useMutation } from '@tanstack/react-query'
import { LoaderCircleIcon, XIcon } from 'lucide-react'
import { Button } from '@/components/ui/button'
import { Input } from '@/components/ui/input'
import { useAutoFocus } from '@/hooks/use-mobile'
import { api } from '@/lib/api/client'
import type { MkdirResult } from '@/lib/api/types'
import { BAD_NAME_TEXT, newFolderProblem, newFolderText, validFolderName } from './copy'

/** Input + Create + cancel in one row; errors in one alert line. All three are 44px on touch screens. */
export function NewFolderRow({ parent, parentName, onCreated, onCancel }: {
  /** absolute path sent to the server */
  parent: string
  /** how the parent reads in messages (its folder name or "~") */
  parentName: string
  onCreated: (r: MkdirResult) => void
  onCancel: () => void
}) {
  const uid = useId()
  const autoFocusOk = useAutoFocus()
  const [name, setName] = useState('')
  const [error, setError] = useState<string | null>(null)
  const make = useMutation({
    mutationFn: (n: string) => api.makeFolder(parent, n),
    onSuccess: onCreated,
    onError: (e, n) => setError(newFolderText(newFolderProblem(e), n, parentName)),
  })

  const submit = (e: React.FormEvent) => {
    e.preventDefault()
    const n = name.trim()
    if (make.isPending) return
    if (!validFolderName(n)) { setError(BAD_NAME_TEXT); return }
    setError(null)
    make.mutate(n)
  }

  return (
    <form onSubmit={submit} noValidate data-testid="new-folder-row" className="grid grid-cols-1 gap-1.5">
      <div className="flex items-center gap-2">
        <label htmlFor={`${uid}-name`} className="sr-only">New folder name</label>
        <Input
          id={`${uid}-name`}
          data-testid="new-folder-input"
          autoFocus={autoFocusOk}
          autoComplete="off"
          autoCapitalize="none"
          spellCheck={false}
          placeholder="New folder name"
          value={name}
          aria-invalid={!!error || undefined}
          aria-describedby={error ? `${uid}-err` : undefined}
          onChange={(e) => { setName(e.target.value); setError(null) }}
          onKeyDown={(e) => { if (e.key === 'Escape') { e.preventDefault(); e.stopPropagation(); onCancel() } }}
          className="h-10 min-w-0 flex-1 text-[15px] pointer-coarse:h-11 md:h-9 md:text-sm md:pointer-coarse:h-11"
        />
        <Button type="submit" data-testid="new-folder-create" disabled={make.isPending} className="h-10 pointer-coarse:h-11 pointer-coarse:min-w-11 md:h-9 md:pointer-coarse:h-11">
          {make.isPending && <LoaderCircleIcon className="animate-spin" />}
          Create
        </Button>
        <Button
          type="button"
          variant="ghost"
          data-testid="new-folder-cancel"
          aria-label="Cancel new folder"
          onClick={onCancel}
          className="size-10 pointer-coarse:size-11 md:size-9 md:pointer-coarse:size-11"
        >
          <XIcon aria-hidden />
        </Button>
      </div>
      {error && (
        <p id={`${uid}-err`} role="alert" data-testid="new-folder-error" className="text-sm text-status-fail-text">{error}</p>
      )}
    </form>
  )
}
