import { CheckCircle2Icon, FlaskConicalIcon } from 'lucide-react'
import type { RunRecord } from '@/lib/api/types'

/** The proof of a flaky-test fix (docs/flaky-tests.md, "Fix not proven"): one line on the run page, with what was tried
 * folded away. Nothing for a run that is not a flaky-test fix. */
export function FixProofNote({ record }: { record: Pick<RunRecord, 'fix_proof'> }) {
  const p = record.fix_proof
  if (!p) return null
  const proven = p.state === 'proven'
  const how = p.how === 'seed' ? `seed ${p.seed}` : p.how === 'chaos' ? `chaos seed ${p.seed}` : 'a changed test'
  const Icon = proven ? CheckCircle2Icon : FlaskConicalIcon
  return (
    <section data-testid="fix-proof" data-state={p.state} aria-label={proven ? 'Fix proven' : 'Fix not proven'}
      className={proven ? 'rounded-xl border border-emerald-500/30 bg-emerald-500/5 px-4 py-3 text-sm' : 'rounded-xl border border-amber-500/40 bg-amber-500/10 px-4 py-3 text-sm'}>
      <p className="flex items-start gap-2 font-medium">
        <Icon className="mt-0.5 size-4 shrink-0" aria-hidden />
        <span className="min-w-0 break-words">
          {proven
            ? <>Fix proven: <span className="font-mono text-xs break-all">{p.proof_test}</span> fails on the merge base and passes here ({how})</>
            : <>Fix not proven{p.reason ? `: ${p.reason}` : ''}. The test turns fixed after 14 quiet days.</>}
        </span>
      </p>
      {p.tried.length > 0 && (
        <details className="mt-1.5 text-muted-foreground">
          <summary className="cursor-pointer rounded-sm text-xs outline-none focus-visible:ring-2 focus-visible:ring-ring">What was tried</summary>
          <ul className="mt-1 list-disc space-y-0.5 pl-5 text-xs break-words">{p.tried.map((t) => <li key={t}>{t}</li>)}</ul>
        </details>
      )}
    </section>
  )
}
