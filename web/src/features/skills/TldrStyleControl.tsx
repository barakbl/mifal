import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { toast } from 'sonner'
import { Select, SelectContent, SelectItem, SelectTrigger, SelectValue } from '@/components/ui/select'
import { api, qk } from '@/lib/api/client'
import type { TldrStyle } from '@/lib/api/types'

const STYLES: { value: TldrStyle; label: string }[] = [
  { value: 'technical', label: 'Short technical' },
  { value: 'human', label: 'Plain language' },
]

/** The summary style of the built-in TL;DR skill. It is a global setting; on/off lives in "Where active". */
export function TldrStyleControl() {
  const qc = useQueryClient()
  const settings = useQuery({ queryKey: qk.globalSettings, queryFn: api.getGlobalSettings, staleTime: 30_000 })
  const save = useMutation({
    mutationFn: (style: TldrStyle) => api.saveGlobalSettings({ ...settings.data!, tldr_style: style }),
    onSuccess: (res) => {
      qc.setQueryData(qk.globalSettings, res)
      toast.success('Summary style saved')
    },
    onError: (err) => toast.error(err instanceof Error ? err.message : 'Could not save the summary style'),
  })
  const current: TldrStyle = settings.data?.tldr_style ?? 'technical'
  return (
    <div className="space-y-1.5" data-testid="tldr-style">
      <label id="tldr-style-label" className="text-sm font-medium">Summary style</label>
      <Select value={current} items={STYLES} disabled={!settings.data || save.isPending} onValueChange={(v) => save.mutate(v as TldrStyle)}>
        <SelectTrigger aria-labelledby="tldr-style-label" data-testid="tldr-style-select" className="w-full max-md:h-11 sm:w-64">
          <SelectValue />
        </SelectTrigger>
        <SelectContent alignItemWithTrigger={false}>
          {STYLES.map((s) => <SelectItem key={s.value} value={s.value} className="min-h-11 md:min-h-0">{s.label}</SelectItem>)}
        </SelectContent>
      </Select>
      <p className="text-xs text-muted-foreground">How the TL;DR at the end of each reply reads. Switch the skill on or off under Where active.</p>
    </div>
  )
}
