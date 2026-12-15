import { XIcon } from 'lucide-react'
import { Button } from '@/components/ui/button'
import { Breadcrumb, BreadcrumbItem, BreadcrumbList, BreadcrumbPage, BreadcrumbSeparator } from '@/components/ui/breadcrumb'
import type { BrainMapNote } from '@/lib/api/types'
import { Segmented } from '../Segmented'
import type { Hops } from './focus'
import { CLUSTER_LABEL, clusterOf, repoOf } from './style'

const HOP_OPTIONS = [{ value: '1', label: '1 hop' }, { value: '2', label: '2 hops' }] as const

export function HopsControl({ hops, onHops, className }: { hops: Hops; onHops: (h: Hops) => void; className?: string }) {
  return (
    <Segmented value={String(hops)} onChange={(v) => onHops(v === '2' ? 2 : 1)} options={[...HOP_OPTIONS]} label="Hops" testId="focus-hops" className={className} />
  )
}

/** Focus mode on desktop: where you are (Map › repo › type › note), how far to look and the way back. */
export function FocusBar({ note, whole, shown, hops, onHops, onExit, onOpen }: {
  note: BrainMapNote; whole: boolean; shown: number; hops: Hops; onHops: (h: Hops) => void; onExit: () => void; onOpen?: () => void
}) {
  return (
    <div
      data-testid="focus-bar"
      className="absolute left-3 top-3 z-10 flex max-w-[calc(100%-1.5rem)] flex-wrap items-center gap-x-3 gap-y-2 rounded-xl border bg-card/95 px-3 py-2 shadow-md backdrop-blur max-md:hidden"
    >
      <Breadcrumb aria-label="Focus">
        <BreadcrumbList className="flex-nowrap text-[13px]">
          <BreadcrumbItem>
            <button type="button" data-testid="focus-back" onClick={onExit} className="rounded-sm underline-offset-2 hover:text-foreground hover:underline focus-visible:outline-2 focus-visible:outline-ring">Map</button>
          </BreadcrumbItem>
          {whole && (<><BreadcrumbSeparator /><BreadcrumbItem>{repoOf(note)}</BreadcrumbItem></>)}
          <BreadcrumbSeparator />
          <BreadcrumbItem>{CLUSTER_LABEL[clusterOf(note)]}</BreadcrumbItem>
          <BreadcrumbSeparator />
          <BreadcrumbItem className="min-w-0"><BreadcrumbPage className="max-w-[16rem] truncate font-medium">{note.title}</BreadcrumbPage></BreadcrumbItem>
        </BreadcrumbList>
      </Breadcrumb>
      <HopsControl hops={hops} onHops={onHops} className="w-fit" />
      <span className="text-xs text-muted-foreground" data-testid="focus-count">{shown} note{shown === 1 ? '' : 's'} in reach</span>
      {onOpen && <Button variant="outline" size="sm" className="h-8" onClick={onOpen} data-testid="focus-open">Open note</Button>}
      <Button variant="ghost" size="sm" className="h-8 gap-1" onClick={onExit} data-testid="focus-exit"><XIcon /> Exit focus</Button>
    </div>
  )
}
