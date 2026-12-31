// The result for the owner, from the most to the least important (#1535): the summary; what is not met and what was tried;
// what only you can check; changes of the contract; what was decided without you; what was set aside. An empty part is not shown.
import { useId, useState, type ReactNode } from 'react'
import { Link } from 'react-router'
import { CircleAlertIcon, CircleCheckIcon, OctagonXIcon } from 'lucide-react'
import { Button } from '@/components/ui/button'
import { ConfirmSheet } from '@/components/confirm-sheet'
import type { UmbrellaResult } from '@/lib/api/types'
import { repoPath, useRepoId } from '@/lib/repo'
import { useUmbrellaActions } from './hooks'
import { fixCost, headline, plural, summaryLine } from './lib'

/** A row the owner can choose: a native checkbox with a visible label, so the keyboard and a screen reader work as they should. */
function Choice({ id, label, chosen, onToggle }: { id: string; label: string; chosen: boolean; onToggle: (id: string) => void }) {
  const dom = useId()
  return (
    <label htmlFor={dom} className="inline-flex min-h-11 cursor-pointer items-center gap-2 rounded-md px-1 text-sm font-medium md:min-h-8">
      <input id={dom} type="checkbox" className="size-4 accent-[var(--primary)]" checked={chosen} onChange={() => onToggle(id)} data-testid="row-choice" data-row={id} />
      {label}
    </label>
  )
}

function Row({ id, children, actions, chosen }: { id: string; children: ReactNode; actions: ReactNode; chosen?: boolean }) {
  return (
    <li data-testid="result-row" data-row={id} data-chosen={chosen ? 'true' : 'false'} className={`space-y-1.5 px-3 py-2.5 text-sm ${chosen ? 'bg-primary/5' : ''}`}>
      <div className="min-w-0 space-y-1 break-words">{children}</div>
      <div className="flex flex-wrap items-center gap-x-3 gap-y-1">{actions}</div>
    </li>
  )
}

function Part({ title, count, rows, hint, children, after, testId }: { title: string; count: number; rows?: number; hint?: string; children?: ReactNode; after?: ReactNode; testId: string }) {
  const h = useId()
  if (count === 0 && !after) return null
  return (
    <section aria-labelledby={h} className="space-y-1.5" data-testid={testId}>
      <h2 id={h} className="text-sm font-semibold">{title} <span className="font-normal text-muted-foreground">{count}</span></h2>
      {hint && <p className="text-xs text-muted-foreground">{hint}</p>}
      {(rows ?? count) > 0 && <ul className="divide-y rounded-lg border bg-card">{children}</ul>}
      {after}
    </section>
  )
}

function Tried({ numbers, runs }: { numbers: number[]; runs: Map<number, number | null> }) {
  const repo = useRepoId()
  if (numbers.length === 0) return <p className="text-xs text-muted-foreground">Nothing was tried yet.</p>
  return (
    <p className="text-xs text-muted-foreground" data-testid="tried">
      Tried in{' '}
      {numbers.map((t, i) => {
        const seq = runs.get(t)
        return (
          <span key={t}>
            {i > 0 && ', '}
            {seq != null ? <Link className="font-medium underline underline-offset-2" to={repoPath(repo, `/runs/${t}/${seq}`)}>#{t}</Link> : `#${t}`}
          </span>
        )
      })}
      .
    </p>
  )
}

function Detail({ text }: { text: string }) {
  if (!text.trim()) return null
  const long = text.length > 160 || text.includes('\n')
  if (!long) return <p className="text-xs text-muted-foreground">{text}</p>
  return (
    <details className="text-xs text-muted-foreground">
      <summary className="min-h-6 cursor-pointer">What the check said</summary>
      <pre className="mt-1 max-h-60 overflow-auto rounded bg-muted p-2 font-mono text-[11px] whitespace-pre-wrap break-words">{text}</pre>
    </details>
  )
}

export function Summary({ result }: { result: UmbrellaResult }) {
  const stuck = result.phase === 'stuck'
  const verdict = stuck ? result.failure.trim() || result.now : headline(result)
  const ready = !stuck && verdict.startsWith('Ready to merge')
  const green = ready || (result.reason === 'green' && result.not_met.length === 0)
  const Icon = stuck ? OctagonXIcon : green ? CircleCheckIcon : CircleAlertIcon
  const tone = stuck ? 'text-status-fail-text' : green ? 'text-status-ok-text' : 'text-status-warn-text'
  return (
    <section aria-label="Summary" className="space-y-1 rounded-lg border bg-card px-3 py-2.5" data-testid="result-summary">
      <p className={`flex items-start gap-2 text-sm font-semibold ${tone}`}>
        <Icon className="mt-0.5 size-4 shrink-0" aria-hidden />
        {verdict
          ? <span className="min-w-0 break-words text-foreground" data-testid="summary-why">{verdict}</span>
          : <span className="min-w-0 break-words text-foreground" data-testid="summary-line">{summaryLine(result)}</span>}
      </p>
      {verdict && <p className="pl-6 text-xs text-muted-foreground break-words" data-testid="summary-line">{summaryLine(result)}</p>}
      {result.base_red.length > 0 && (
        <p className="pl-6 text-xs text-muted-foreground">{plural(result.base_red.length, 'check was', 'checks were')} red before this began and {result.base_red.length === 1 ? 'is' : 'are'} not counted.</p>
      )}
    </section>
  )
}

function RemarkDetails({ detail, fix }: { detail: string; fix: string }) {
  if (!detail.trim() && !fix.trim()) return null
  return (
    <details className="text-xs text-muted-foreground" data-testid="remark-details">
      <summary className="flex min-h-11 cursor-pointer items-center md:min-h-6">Details</summary>
      <div className="mt-1 space-y-2 rounded bg-muted p-2 break-words whitespace-pre-wrap">
        {detail.trim() && <p>{detail}</p>}
        {fix.trim() && <p><span className="font-medium">Suggested fix: </span>{fix}</p>}
      </div>
    </details>
  )
}

export function Result({ n, result, chosen, onToggle }: { n: number; result: UmbrellaResult; chosen: Set<string>; onToggle: (id: string) => void }) {
  const { drop } = useUmbrellaActions(n)
  const repo = useRepoId()
  const [dropping, setDropping] = useState<string | null>(null)
  const [dropError, setDropError] = useState<{ id: string; text: string } | null>(null)
  const runs = new Map(result.tickets.map((t) => [t.number, t.run_seq] as const))
  const redProblems = result.problems.filter((p) => p.state === 'not_met')
  const unchecked = result.problems.filter((p) => p.state !== 'not_met')
  const dropText = result.not_met.find((p) => p.id === dropping)
  const yoursRows = result.decided.filter((d) => d.yours)
  const ownRows = result.decided.filter((d) => !d.yours)
  const yours = yoursRows.length
  const nice = result.remarks_nice
  return (
    <div className="space-y-4" data-testid="umbrella-result">
      <Summary result={result} />

      <Part title="Not met" count={result.not_met.length} hint="Fix sends it back to the work. Drop removes the promise and its test." testId="part-not-met">
        {result.not_met.map((p) => (
          <Row key={p.id} id={p.id} chosen={chosen.has(p.id)}
            actions={<>
              <Choice id={p.id} label="Fix" chosen={chosen.has(p.id)} onToggle={onToggle} />
              <Button variant="ghost" size="sm" className="max-md:h-11" data-testid="drop-promise" onClick={() => { setDropError(null); setDropping(p.id) }}>Drop</Button>
            </>}>
            <p className="font-medium">{p.text}</p>
            <Detail text={p.why} />
            <Tried numbers={p.tried} runs={runs} />
            {dropError?.id === p.id && <p role="alert" className="text-xs font-medium text-status-fail-text break-words" data-testid="drop-error">{dropError.text}</p>}
          </Row>
        ))}
      </Part>

      <Part title="Other problems" count={result.problems.length} hint={unchecked.length > 0 ? 'A check that could not run has no button: it is not a failure of the work.' : undefined} testId="part-problems">
        {[...redProblems, ...unchecked].map((p) => (
          <Row key={p.id} id={p.id} chosen={chosen.has(p.id)}
            actions={p.state === 'not_met' ? <Choice id={p.id} label="Fix" chosen={chosen.has(p.id)} onToggle={onToggle} /> : <span className="text-xs text-muted-foreground">Could not be checked</span>}>
            <p className="font-medium">{p.title}</p>
            <Detail text={p.detail} />
          </Row>
        ))}
      </Part>

      <Part title="Open remarks" count={result.remarks.length} hint={result.remarks.length > 0 ? fixCost(result.last_check) : undefined} testId="part-remarks"
        after={nice > 0 && (
          <p className="text-xs text-muted-foreground" data-testid="remarks-nice">
            {plural(nice, 'nice-to-have remark is', 'nice-to-have remarks are')} in{' '}
            {result.review_seq != null
              ? <Link className="font-medium underline underline-offset-2" to={repoPath(repo, `/runs/${n}/${result.review_seq}`)}>the review run</Link>
              : 'the review run'}
          </p>
        )}>
        {result.remarks.map((m) => (
          <Row key={m.id} id={m.id} chosen={chosen.has(m.id)}
            actions={<Choice id={m.id} label="Fix" chosen={chosen.has(m.id)} onToggle={onToggle} />}>
            <p className="font-medium">{m.text}</p>
            {m.places.length > 0 && <p className="font-mono text-[11px] text-muted-foreground break-all" data-testid="remark-places">{m.places.join(', ')}</p>}
            {m.reviewers.length > 0 && <p className="text-xs text-muted-foreground">Said by {m.reviewers.join(', ')}</p>}
            <RemarkDetails detail={m.detail} fix={m.fix} />
          </Row>
        ))}
      </Part>

      <Part title="Only you can check" count={result.person.length} hint="mifal never counts these as met." testId="part-person">
        {result.person.map((p) => (
          <Row key={p.id} id={`person:${p.id}`} chosen={chosen.has(`person:${p.id}`)}
            actions={<Choice id={`person:${p.id}`} label="Not right" chosen={chosen.has(`person:${p.id}`)} onToggle={onToggle} />}>
            <p className="font-medium">{p.text}</p>
            <p className="text-xs text-muted-foreground"><span className="font-medium">Steps:</span> {p.check}</p>
          </Row>
        ))}
      </Part>

      <Part title="Changes in the contract" count={result.contract_changes.length} testId="part-changes">
        {result.contract_changes.map((c) => (
          <Row key={c.id} id={c.id} chosen={chosen.has(c.id)}
            actions={c.dropped ? <span className="text-xs text-muted-foreground">Dropped by you</span> : <Choice id={c.id} label="Bring the old one back" chosen={chosen.has(c.id)} onToggle={onToggle} />}>
            <p className="text-xs font-medium text-muted-foreground">{c.promise}</p>
            <p><span className="text-xs text-muted-foreground">Old: </span><span className="line-through decoration-muted-foreground/60">{c.old_text}</span></p>
            <p><span className="text-xs text-muted-foreground">New: </span>{c.new_text}</p>
            {c.why && <p className="text-xs text-muted-foreground">Why: {c.why}</p>}
          </Row>
        ))}
      </Part>

      <Part title="Decided without you" count={result.decided.length} rows={yours} hint={yours > 0 ? `${yours} of them ${yours === 1 ? 'is' : 'are'} yours to decide.` : undefined} testId="part-decided"
        after={ownRows.length > 0 && (
          <details className="rounded-lg border bg-card text-sm" data-testid="decided-own">
            <summary className="flex min-h-11 cursor-pointer items-center px-3 font-medium md:min-h-9">What mifal did on its own ({ownRows.length})</summary>
            <ul className="divide-y border-t">
              {ownRows.map((d) => (
                <li key={d.id} data-testid="own-row" data-row={d.id} className="px-3 py-2.5 break-words">
                  {d.ticket != null && <span className="font-medium">#{d.ticket} </span>}{d.text}
                </li>
              ))}
            </ul>
          </details>
        )}>
        {yoursRows.map((d) => (
          <Row key={d.id} id={d.id} chosen={chosen.has(d.id)}
            actions={<Choice id={d.id} label="Decide differently" chosen={chosen.has(d.id)} onToggle={onToggle} />}>
            <p>
              <span className="mr-1.5 rounded-full bg-status-warn/15 px-2 py-0.5 text-xs font-medium text-status-warn-text">Yours to decide</span>
              {d.ticket != null && <span className="font-medium">#{d.ticket} </span>}{d.text}
            </p>
          </Row>
        ))}
      </Part>

      <Part
        title="Set aside" count={result.set_aside.length} testId="part-aside"
        hint={result.not_built.length > 0 ? 'These failed twice. Tickets that wait for them were not built.' : 'These failed twice. Nothing waits for them.'}>
        {result.set_aside.map((a) => (
          <Row key={a.ticket} id={`aside:${a.ticket}`} chosen={chosen.has(`aside:${a.ticket}`)}
            actions={<Choice id={`aside:${a.ticket}`} label="Try again" chosen={chosen.has(`aside:${a.ticket}`)} onToggle={onToggle} />}>
            <p><span className="font-medium">#{a.ticket}</span> {result.tickets.find((t) => t.number === a.ticket)?.title}</p>
            {a.reason && <p className="text-xs text-muted-foreground">{a.reason}</p>}
          </Row>
        ))}
      </Part>

      <Part title="Not built" count={result.not_built.length} hint="These wait for a lane that was set aside, so they did not start. Trying that lane again releases them." testId="part-not-built">
        {result.not_built.map((n) => (
          <Row key={n.ticket} id={`not-built:${n.ticket}`} actions={null}>
            <p><span className="font-medium">#{n.ticket}</span> {result.tickets.find((t) => t.number === n.ticket)?.title}</p>
            <p className="text-xs text-muted-foreground">{n.reason}</p>
          </Row>
        ))}
      </Part>

      <ConfirmSheet
        open={dropping != null} title={`Drop ${dropping ?? ''}?`} tone="destructive" confirmLabel="Drop the promise" pendingLabel="Dropping…" pending={drop.isPending}
        description={dropText ? `“${dropText.text}” is removed from the contract, and its test is deleted. Nothing checks it any more.` : ''}
        testId="drop-sheet" confirmTestId="drop-confirm" onCancel={() => setDropping(null)}
        onConfirm={() => {
          const id = dropping
          if (!id) return
          drop.mutate(id.replace(/^promise:/, ''), {
            onError: (e) => setDropError({ id, text: (e as Error).message }),
            onSettled: () => setDropping(null),
          })
        }}
      />
    </div>
  )
}
