import { keepPreviousData, useQuery } from '@tanstack/react-query'
import { Button } from '@/components/ui/button'
import { api, qk } from '@/lib/api/client'
import type { QuestionCount, QuestionRow } from '@/lib/api/types'
import { PanelEmpty, PanelShell } from './PanelShell'

interface Props { from: number; to: number; repos: string[]; tz?: string }

const pct = (n: number | null | undefined) => (n == null ? '–' : `${Math.round(n * 100)} %`)

/** One number that opens its list: the question as shown, its answers, the reason, and what the owner chose in the end. */
function Figure({ label, c, testid, of }: { label: string; c: QuestionCount; testid: string; of?: number }) {
  return (
    <details className="rounded-lg border px-3 py-2" data-testid={testid}>
      <summary className="flex min-h-9 cursor-pointer flex-wrap items-baseline gap-x-2">
        <span className="text-lg font-semibold tabular-nums">{c.count}{of != null ? <span className="text-sm font-normal text-muted-foreground"> of {of}</span> : null}</span>
        <span className="text-sm text-muted-foreground">{label}</span>
      </summary>
      {c.items.length === 0 ? <p className="py-1 text-xs text-muted-foreground">None.</p> : (
        <ul className="space-y-2 pt-2" aria-label={label}>
          {c.items.map((x: QuestionRow, i) => (
            <li key={`${x.repo}-${x.ticket}-${x.seq}-${x.question_id}-${i}`} className="text-xs">
              <p className="font-medium">{x.question}</p>
              <p className="text-muted-foreground">Answers: {x.answers.join(' · ')}</p>
              {x.reason && <p className="text-muted-foreground">Reason: {x.reason}</p>}
              <p className="text-muted-foreground">First pick: {x.first || '–'} · Final: {x.final || '–'} <span>(#{x.ticket}, run {x.seq})</span></p>
            </li>
          ))}
        </ul>
      )}
    </details>
  )
}

/** The two blocks of #1473 (docs/dashboard.md "Questions"): are the recommendations good, are the questions clear. */
export function QuestionsSection({ from, to, repos, tz }: Props) {
  const params = { from: new Date(from).toISOString(), to: new Date(to).toISOString(), repo: repos.length ? repos : undefined, tz }
  const q = useQuery({ queryKey: qk.dashboardQuestions(params), queryFn: () => api.getDashboardQuestions(params), staleTime: 30_000, placeholderData: keepPreviousData })
  const d = q.data
  if (q.isError && !d) {
    return (
      <PanelEmpty testid="questions-error">
        <span role="alert">Could not load the question numbers. </span>
        <Button type="button" size="sm" variant="outline" className="ml-2" onClick={() => void q.refetch()}>Retry</Button>
      </PanelEmpty>
    )
  }
  if (!d) return <div className="h-40 animate-pulse rounded-lg bg-muted/50" aria-busy="true" aria-label="Loading" data-testid="questions-loading" />
  const r = d.recommendations
  const c = d.clarity
  return (
    <div className="grid min-w-0 gap-4 lg:grid-cols-2" data-testid="questions-section">
      <PanelShell title="Are the recommendations good?" hint="Your first pick against mifal’s, counted before you saw it" testid="recommendations-block">
        {r.too_early && <p className="mb-3 rounded-lg border border-dashed p-3 text-sm text-muted-foreground" data-testid="recommendations-early">Too early to say: {r.measured} of 20 questions so far.</p>}
        <div className="flex flex-col gap-2">
          <Figure c={r.same_as_mifal} of={r.measured} label="your first pick was the same as mifal’s" testid="rec-same" />
          <p className="text-xs text-muted-foreground" data-testid="rec-random">Picking at random would give {pct(r.random_share)}. Before this change (marked, you saw mifal’s pick first): {r.before.count} of {r.before.total}.</p>
          <Figure c={r.mifal_changed_mind} label="mifal changed your mind" testid="rec-mifal-changed" />
          <Figure c={r.assistant_changed_mind} label="your assistant changed your mind" testid="rec-assistant-changed" />
          <Figure c={r.kept_different} label="you kept a different pick" testid="rec-kept" />
          <Figure c={r.who_differed.only_owner} label="only you differed" testid="rec-only-owner" />
          <Figure c={r.who_differed.only_mifal} label="only mifal differed" testid="rec-only-mifal" />
          <Figure c={r.who_differed.only_assistant} label="only your assistant differed" testid="rec-only-assistant" />
          <Figure c={r.who_differed.all} label="all three differed" testid="rec-all" />
          <Figure c={r.not_counted} label="rounds not counted (a fact was missing, or “This wasn’t in the question”)" testid="rec-not-counted" />
        </div>
      </PanelShell>
      <PanelShell title="Are the questions clear?" hint="“I’m not sure, show me”, and answers in your own words" testid="clarity-block">
        <p className="mb-3 text-sm" data-testid="clarity-sentence">{c.sentence}</p>
        <div className="flex flex-col gap-2">
          <Figure c={c.not_sure} of={c.asked} label={`questions got “not sure” (${pct(c.not_sure.share)})`} testid="clarity-not-sure" />
          {c.not_sure.per_week.length > 0 && (
            <div className="flex flex-col gap-2" data-testid="clarity-weeks" role="group" aria-label="Not sure, per week">
              {c.not_sure.per_week.map((w) => <Figure key={w.week} c={w} label={`not sure in ${w.week}`} testid={`clarity-week-${w.week}`} />)}
            </div>
          )}
          <Figure c={c.reasons.unclear} label="I don’t understand the question" testid="clarity-unclear" />
          <Figure c={c.reasons.cant_choose} label="I understand it, but can’t choose" testid="clarity-cant-choose" />
          <Figure c={c.reasons.dont_care} label="It doesn’t matter to me" testid="clarity-dont-care" />
          <Figure c={c.reasons.not_given} label="Not given" testid="clarity-not-given" />
          <Figure c={c.own_words} label="answered in own words (the offered answers may not have fit)" testid="clarity-own-words" />
          {(['old', 'new'] as const).map((shape) => (
            <div key={shape} className="flex flex-col gap-2" data-testid={`clarity-shape-${shape}`} role="group" aria-label={shape === 'old' ? 'Old format' : 'New format (#1474)'}>
              <p className="text-xs font-medium text-muted-foreground">{shape === 'old' ? 'Old format' : 'New format (#1474)'}</p>
              <Figure c={c.by_shape[shape].questions} label="questions" testid={`clarity-shape-${shape}-questions`} />
              <Figure c={c.by_shape[shape].not_sure} label="not sure" testid={`clarity-shape-${shape}-not-sure`} />
              <Figure c={c.by_shape[shape].own_words} label="own words" testid={`clarity-shape-${shape}-own-words`} />
            </div>
          ))}
        </div>
      </PanelShell>
    </div>
  )
}
