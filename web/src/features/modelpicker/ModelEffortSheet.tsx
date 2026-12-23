import { SparklesIcon } from 'lucide-react'
import { useState } from 'react'
import { Button } from '@/components/ui/button'
import { ResponsiveModal } from '@/components/responsive-modal'
import type { CoderTip, IssueModel, ModelEstimate } from '@/lib/api/types'
import { friendlyModel } from '@/lib/models'
import { useIssueModel, useModelEstimate, useSetIssueModel } from './hooks'
import { APPLIES_NEXT, effortStops, modelStops, settingText, toEffort, toModel } from './lib'
import { ModelSlider } from './ModelSlider'

const usd = (v: number) => `$${v.toFixed(2)}`

/** The price line of the confirm dialog: "Coder ≈ $0.90 → ≈ $4.50 per round (average of the last 30 Coder steps on … vs …)". */
export function estimateLines(e: ModelEstimate, from: string, to: string): string[] {
  if (e.from_usd == null || e.to_usd == null) {
    return ['No Coder cost history in this repo yet, so there is no estimate.']
  }
  const lines = [`Coder ≈ ${usd(e.from_usd)} → ≈ ${usd(e.to_usd)} per round`]
  lines[0] += e.basis === 'history'
    ? ` (average of the last 30 Coder steps on ${from} vs ${to})`
    : ` (estimated: fewer than 5 Coder steps in this repo on ${from} or ${to}, so this uses the published price ratio between the models)`
  if (e.from_model && e.to_model) {
    const a = `${friendlyModel(e.from_model)} (${e.from_samples} steps)`
    const b = `${friendlyModel(e.to_model)} (${e.to_samples} steps)`
    lines.push(`Based on ${a} and ${b}: each model is averaged on its own.`)
  }
  if (e.cheaper) lines.push('This is a cheaper setting.')
  return lines
}

function SheetBody({ number, data, tip, onClose }: { number: number; data: IssueModel; tip: CoderTip | null; onClose: () => void }) {
  const models = modelStops(data.default_model)
  const efforts = effortStops(data.default_effort)
  const [mIdx, setMIdx] = useState(Math.max(0, models.findIndex((s) => s.value === (data.model ?? 'default'))))
  const [eIdx, setEIdx] = useState(Math.max(0, efforts.findIndex((s) => s.value === (data.effort ?? 'default'))))
  const [confirming, setConfirming] = useState(false)
  const set = useSetIssueModel(number)

  const model = toModel(models[mIdx].value)
  const effort = toEffort(efforts[eIdx].value)
  const changed = model !== data.model || effort !== data.effort
  const est = useModelEstimate(number, model, effort, confirming)

  const tipModel = tip ? models.findIndex((s) => s.value === tip.model) : -1
  const tipEffort = tip ? efforts.findIndex((s) => s.value === tip.effort) : -1
  const from = settingText(data.effective_model, data.effective_effort)
  const to = settingText(model ?? data.default_model, effort ?? data.default_effort)

  if (confirming) {
    return (
      <div className="flex flex-col gap-4" data-testid="model-confirm">
        <p className="text-sm" data-testid="model-confirm-change">
          Change the Coder of #{number} from <strong className="font-semibold">{from}</strong> to <strong className="font-semibold">{to}</strong>?
        </p>
        <div className="flex flex-col gap-1 rounded-lg bg-muted/60 p-3 text-sm" data-testid="model-confirm-estimate" aria-live="polite">
          {est.isPending && <span className="text-muted-foreground">Estimating the price…</span>}
          {est.isError && (
            <span className="text-muted-foreground">
              The price estimate is not available.{' '}
              <button type="button" className="underline underline-offset-2" data-testid="model-estimate-retry" onClick={() => { void est.refetch() }}>Retry</button>
            </span>
          )}
          {est.data && estimateLines(est.data, from, to).map((l) => <span key={l}>{l}</span>)}
        </div>
        <p className="text-xs text-muted-foreground">{APPLIES_NEXT} It covers the Coder and all its fix rounds; the Planner and the reviewers keep their models.</p>
        <div className="flex flex-col-reverse gap-2 sm:flex-row sm:justify-end">
          <Button variant="outline" className="max-md:h-11" data-testid="model-confirm-back" onClick={() => setConfirming(false)}>Back</Button>
          <Button
            className="max-md:h-11"
            disabled={set.isPending || est.isPending}
            data-testid="model-confirm-ok"
            onClick={() => set.mutate({ model, effort }, { onSuccess: onClose })}
          >
            Confirm
          </Button>
        </div>
      </div>
    )
  }

  return (
    <div className="flex flex-col gap-3" data-testid="model-sheet">
      <ModelSlider
        label="Model"
        testId="model-slider"
        stops={models}
        value={mIdx}
        onChange={setMIdx}
        tip={tip && tipModel >= 0 ? { index: tipModel, why: tip.why } : null}
      />
      <ModelSlider
        label="Effort"
        testId="effort-slider"
        stops={efforts}
        value={eIdx}
        onChange={setEIdx}
        tip={tip && tipEffort >= 0 ? { index: tipEffort, why: tip.why } : null}
      />
      {tip && (
        <div className="flex flex-wrap items-center gap-2">
          <Button
            variant="outline"
            size="sm"
            className="max-md:h-11"
            data-testid="model-use-tip"
            onClick={() => { if (tipModel >= 0) setMIdx(tipModel); if (tipEffort >= 0) setEIdx(tipEffort) }}
          >
            <SparklesIcon aria-hidden /> Use tip
          </Button>
          <span className="text-xs text-muted-foreground" data-testid="model-tip-text">Planner's tip: {settingText(tip.model, tip.effort)}</span>
        </div>
      )}
      <p className="text-xs text-muted-foreground">
        Default is the workflow step's setting, then the agent file's, then the repo's. {APPLIES_NEXT}
      </p>
      <div className="flex flex-col-reverse gap-2 sm:flex-row sm:justify-end">
        <Button variant="outline" className="max-md:h-11" data-testid="model-cancel" onClick={onClose}>Cancel</Button>
        <Button className="max-md:h-11" disabled={!changed} data-testid="model-save" onClick={() => setConfirming(true)}>Save…</Button>
      </div>
    </div>
  )
}

/** "Model & effort" of a ticket (#832): two sliders for the Coder, then a confirm step with the price. Nothing changes until Confirm. */
export function ModelEffortSheet({ number, open, onOpenChange, tip = null }: {
  number: number
  open: boolean
  onOpenChange: (open: boolean) => void
  tip?: CoderTip | null
}) {
  const q = useIssueModel(open ? number : null)
  return (
    <ResponsiveModal
      open={open}
      onOpenChange={onOpenChange}
      title="Model & effort"
      description={`The Coder of #${number} and all its fix rounds. The Planner and the reviewers keep their models.`}
    >
      {q.data ? (
        <SheetBody number={number} data={q.data} tip={tip} onClose={() => onOpenChange(false)} />
      ) : (
        <p className="text-sm text-muted-foreground">{q.isError ? 'Could not load the model and effort.' : 'Loading…'}</p>
      )}
    </ResponsiveModal>
  )
}
