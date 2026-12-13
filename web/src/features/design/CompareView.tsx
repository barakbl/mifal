// Two versions of an option side by side. Desktop only: on a phone two frames would be too small to judge.
import { GitCompareIcon } from 'lucide-react'
import type { DesignVersion } from '@/lib/api/types'
import { sortVersions, versionLabel, VERSION_SELECT_CLASS } from './versions'
import { DemoFrame } from './DemoFrame'

function Side({ number, option, versions, metas, value, label, onChange }: {
  number: number; option: string; versions: string[]; metas: DesignVersion[]; value: string; label: string; onChange: (v: string) => void
}) {
  return (
    <div className="min-w-0 space-y-1.5">
      <select
        aria-label={label} data-testid={`compare-${label.toLowerCase()}`} value={value} onChange={(e) => onChange(e.target.value)}
        className={VERSION_SELECT_CLASS}
      >
        {versions.map((v) => {
          const m = metas.find((x) => x.id === v)
          return <option key={v} value={v}>{m ? versionLabel(m) : v}</option>
        })}
      </select>
      <div className="overflow-hidden rounded-xl border">
        <DemoFrame number={number} option={option} version={value} className="h-[60dvh]" />
      </div>
    </div>
  )
}

export function CompareView({ number, option, versions, metas = [], left, right, onChange }: {
  number: number; option: string; versions: string[]; metas?: DesignVersion[]; left: string; right: string; onChange: (left: string, right: string) => void
}) {
  const sorted = sortVersions(versions)
  return (
    <div data-testid="compare-view" className="hidden space-y-2 md:block">
      <p className="flex items-center gap-1.5 text-sm font-medium"><GitCompareIcon className="size-4 text-muted-foreground" aria-hidden /> Compare versions</p>
      <div className="grid grid-cols-2 gap-3">
        <Side number={number} option={option} versions={sorted} metas={metas} value={left} label="Left" onChange={(v) => onChange(v, right)} />
        <Side number={number} option={option} versions={sorted} metas={metas} value={right} label="Right" onChange={(v) => onChange(left, v)} />
      </div>
    </div>
  )
}
