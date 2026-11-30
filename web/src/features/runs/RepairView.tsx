// A synthetic Repair step: what the repairer found, what it changed, and what it learned.
import { BookOpenIcon, CircleCheckIcon, WrenchIcon } from 'lucide-react'
import { MarkdownPreview } from '@/features/editor/inspector/MarkdownPreview'
import type { RepairOutput, StepRecord } from '@/lib/api/types'
import { SectionLabel, CodeBlock } from './common'
import { DiffView } from './DiffView'

const CAUSE_LABEL: Record<RepairOutput['cause'], string> = {
  environment: 'Environment', check_script: 'Check script', setup: 'Setup', code: 'Code', unknown: 'Unknown',
}
const FIX_LABEL: Record<RepairOutput['fix'], string> = {
  check_command: 'New check command', install_command: 'New install command', env_vars: 'Environment variables', code: 'Code change', none: 'No fix',
}

export function RepairView({ ticket, seq, step, diffStats }: { ticket: string; seq: number; step: StepRecord; diffStats: React.ComponentProps<typeof DiffView>['stats'] }) {
  const repair = step.repair
  const out = repair?.output ?? null
  if (!repair) return null
  return (
    <div className="space-y-3" data-testid="repair-view">
      {out ? (
        <>
          <div className="flex flex-wrap items-center gap-x-4 gap-y-1.5 text-xs text-muted-foreground">
            <span>Cause: <span className="font-medium text-foreground/90" data-testid="repair-cause">{CAUSE_LABEL[out.cause]}</span></span>
            <span>Fix: <span className="font-medium text-foreground/90" data-testid="repair-fix">{FIX_LABEL[out.fix]}</span></span>
            {out.fix !== 'none' && <span>{out.verified ? 'verified' : 'not verified'}</span>}
          </div>
          {out.diagnosis_md.trim() && (
            <section className="space-y-1.5" aria-label="Diagnosis">
              <SectionLabel>Diagnosis</SectionLabel>
              <div className="rounded-lg border bg-card px-3 py-2.5" data-testid="repair-diagnosis"><MarkdownPreview source={out.diagnosis_md} /></div>
            </section>
          )}
          {out.command && (
            <section className="space-y-1.5" aria-label="Command">
              <SectionLabel>Command</SectionLabel>
              <CodeBlock maxHeight="max-h-32" className="whitespace-pre-wrap">{out.command}</CodeBlock>
            </section>
          )}
        </>
      ) : (
        <p className="text-sm text-muted-foreground">The repairer did not produce a diagnosis.</p>
      )}
      {repair.applied ? (
        <p data-testid="repair-applied" className="flex items-start gap-2 rounded-lg border border-status-ok/30 bg-status-ok/5 px-3 py-2 text-sm">
          <CircleCheckIcon className="mt-0.5 size-4 shrink-0 text-status-ok-text" aria-hidden />
          <span className="min-w-0 break-words"><span className="font-medium">Fix applied.</span> {repair.applied_summary}</span>
        </p>
      ) : (
        <p data-testid="repair-applied" className="flex items-start gap-2 rounded-lg border bg-muted/40 px-3 py-2 text-sm text-muted-foreground">
          <WrenchIcon className="mt-0.5 size-4 shrink-0" aria-hidden />
          <span className="min-w-0 break-words">Nothing was changed.{repair.applied_summary ? ` ${repair.applied_summary}` : ''}</span>
        </p>
      )}
      {out && out.env_needed.length > 0 && (
        <section className="space-y-1.5" aria-label="Environment variables needed" data-testid="repair-env">
          <SectionLabel>Needs environment variables</SectionLabel>
          <ul className="flex flex-wrap gap-1.5">
            {out.env_needed.map((n) => <li key={n}><code className="rounded bg-muted px-1.5 py-0.5 font-mono text-xs">{n}</code></li>)}
          </ul>
        </section>
      )}
      {step.files.diff && (
        <section className="space-y-1.5" aria-label="Script change" data-testid="repair-diff">
          <SectionLabel>Script change{repair.check_path ? <span className="ml-1.5 font-mono normal-case">{repair.check_path}</span> : null}</SectionLabel>
          <DiffView ticket={ticket} seq={seq} step={step.id} stats={diffStats} />
        </section>
      )}
      {out && out.learnings.length > 0 && (
        <section className="space-y-1.5" aria-label="Learnings" data-testid="repair-learnings">
          <SectionLabel>Learnings proposed</SectionLabel>
          <ul className="space-y-1">
            {out.learnings.map((l, i) => (
              <li key={i} className="flex items-start gap-2 text-sm"><BookOpenIcon className="mt-0.5 size-3.5 shrink-0 text-muted-foreground" aria-hidden /><span className="min-w-0 break-words">{l.title}</span></li>
            ))}
          </ul>
        </section>
      )}
    </div>
  )
}
