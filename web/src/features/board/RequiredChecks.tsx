import { useState } from 'react'
import { PlusIcon, XIcon } from 'lucide-react'
import { Button } from '@/components/ui/button'
import { Input } from '@/components/ui/input'

export const MAX_REQUIRED_CHECKS = 20
const NAME_MAX = 100

/** The checks a merge waits for: removable chips, an input to add one and suggestions (names seen on the base branch). */
export function RequiredChecks({
  checks, suggestions, suggestionsState = 'ready', onChange,
}: { checks: string[]; suggestions: string[]; suggestionsState?: 'loading' | 'error' | 'ready'; onChange: (checks: string[]) => void }) {
  const [text, setText] = useState('')
  const [error, setError] = useState<string | null>(null)
  const full = checks.length >= MAX_REQUIRED_CHECKS
  const add = (raw: string) => {
    const name = raw.trim()
    if (!name) return
    if (checks.includes(name)) {
      setText('')
      setError(null)
      return
    }
    if (full) {
      setError(`At most ${MAX_REQUIRED_CHECKS} checks.`)
      return
    }
    onChange([...checks, name])
    setText('')
    setError(null)
  }
  const offered = suggestions.filter((n) => !checks.includes(n))
  return (
    <div className="flex flex-col gap-2" data-testid="required-checks">
      <label htmlFor="required-check-input" className="text-sm">Required checks</label>
      {checks.length > 0 ? (
        <ul aria-label="Required checks" className="flex flex-wrap gap-1.5">
          {checks.map((c) => (
            <li key={c} data-testid={`required-check-${c}`} className="inline-flex items-center gap-1 rounded-full bg-muted py-0.5 pr-0.5 pl-2.5 font-mono text-xs font-medium">
              {c}
              <button
                type="button"
                aria-label={`Remove check ${c}`}
                data-testid={`required-check-remove-${c}`}
                onClick={() => onChange(checks.filter((x) => x !== c))}
                className="inline-flex size-5 items-center justify-center rounded-full text-muted-foreground outline-none hover:bg-background hover:text-foreground focus-visible:ring-2 focus-visible:ring-ring"
              >
                <XIcon className="size-3" aria-hidden />
              </button>
            </li>
          ))}
        </ul>
      ) : (
        <p data-testid="required-checks-empty" className="text-xs text-muted-foreground">None: the merge waits for every check the PR has.</p>
      )}
      <div className="flex gap-2">
        <Input
          id="required-check-input"
          data-testid="required-check-input"
          placeholder="Check name"
          autoComplete="off"
          spellCheck={false}
          maxLength={NAME_MAX}
          value={text}
          aria-invalid={error ? true : undefined}
          aria-describedby={error ? 'required-check-error' : undefined}
          onChange={(e) => { setText(e.target.value); setError(null) }}
          onKeyDown={(e) => { if (e.key === 'Enter') { e.preventDefault(); add(text) } }}
          className="h-8 flex-1 max-md:h-11"
        />
        <Button type="button" variant="outline" size="sm" className="h-8 max-md:h-11" data-testid="required-check-add" disabled={!text.trim()} onClick={() => add(text)}>
          <PlusIcon aria-hidden /> Add
        </Button>
      </div>
      {error && <p id="required-check-error" role="alert" className="text-xs text-status-fail-text">{error}</p>}
      {offered.length === 0 && (
        <p data-testid="required-check-no-suggestions" className="text-xs text-muted-foreground">
          {suggestionsState === 'loading' ? 'Looking for check names on the base branch…'
            : suggestionsState === 'error' ? 'Could not ask GitHub for check names; type one.'
              : suggestions.length === 0 ? 'No check names found on the base branch; type one.'
                : 'All the check names seen on the base branch are added.'}
        </p>
      )}
      {offered.length > 0 && (
        <div className="flex flex-wrap items-center gap-1.5" data-testid="required-check-suggestions">
          <span className="text-xs text-muted-foreground">Seen on the base branch:</span>
          {offered.map((n) => (
            <button
              key={n}
              type="button"
              data-testid={`required-check-suggest-${n}`}
              aria-label={`Add check ${n}`}
              onClick={() => add(n)}
              className="inline-flex h-6 items-center gap-1 rounded-full border border-dashed px-2 font-mono text-xs text-muted-foreground outline-none hover:bg-muted hover:text-foreground focus-visible:ring-2 focus-visible:ring-ring max-md:h-11 max-md:px-3"
            >
              <PlusIcon className="size-3" aria-hidden /> {n}
            </button>
          ))}
        </div>
      )}
      <p className="text-xs text-muted-foreground">
        These must be present and green on the head before a merge (at most {MAX_REQUIRED_CHECKS}). Enforced only for names the base branch's head also has.
      </p>
    </div>
  )
}
