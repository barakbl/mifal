import { CheckCircle2Icon } from 'lucide-react'
import type { IdeaTriageResult } from '@/lib/api/types'

/** The created state: what was made and what the idea is now. */
export function ResultView({ result, slug }: { result: IdeaTriageResult; slug?: string }) {
  const many = result.tickets.length > 1
  return (
    <div data-testid="triage-created" className="flex flex-col gap-4">
      <div role="status" className="flex items-start gap-3 rounded-xl border border-emerald-300 bg-emerald-50 p-3 text-sm dark:border-emerald-800/60 dark:bg-emerald-950/30">
        <CheckCircle2Icon className="mt-0.5 size-5 shrink-0 text-emerald-600" aria-hidden />
        <div>
          <p className="font-semibold">{many ? `${result.tickets.length} issues created on Triage` : 'Issue created on Triage'}</p>
          <p className="text-muted-foreground">
            The idea is now In work → {result.tickets.map((t) => `#${t.number}`).join(', ')}{result.umbrella != null ? ` under umbrella #${result.umbrella}` : ''}.
          </p>
        </div>
      </div>
      <ul className="flex flex-col gap-2">
        {result.tickets.map((t) => (
          <li key={t.number} className="flex items-center gap-2 rounded-xl border p-3 text-sm">
            {slug ? <a className="font-semibold underline underline-offset-2" href={t.url || `https://github.com/${slug}/issues/${t.number}`} target="_blank" rel="noreferrer noopener">#{t.number}</a> : <span className="font-semibold">#{t.number}</span>}
            <span className="min-w-0 flex-1 break-words">{t.title}</span>
            <span className="shrink-0 rounded-full bg-muted px-2 py-0.5 text-xs">Triage</span>
          </li>
        ))}
      </ul>
      {result.warnings.length > 0 && (
        <ul role="status" className="list-disc rounded-xl border border-amber-300 bg-amber-50 p-3 pl-7 text-sm dark:border-amber-800/60 dark:bg-amber-950/30">
          {result.warnings.map((w) => <li key={w}>{w}</li>)}
        </ul>
      )}
    </div>
  )
}
