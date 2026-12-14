import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { toast } from 'sonner'
import { Button } from '@/components/ui/button'
import { Select, SelectContent, SelectItem, SelectTrigger, SelectValue } from '@/components/ui/select'
import { api, qk } from '@/lib/api/client'
import type { TldrStyle } from '@/lib/api/types'
import { useSkillRules } from './hooks'
import { resolveState } from './resolve'

const STYLES: { value: TldrStyle; label: string }[] = [
  { value: 'technical', label: 'Short technical' },
  { value: 'human', label: 'Plain language' },
]

/** The summary style of the built-in TL;DR skill. It is a global setting; on/off lives in "Where active".
 * `onOpenWhereActive`: leaves the skill's detail for that tab (the link is left out without it). */
export function TldrStyleControl({ onOpenWhereActive }: { onOpenWhereActive?: () => void }) {
  const qc = useQueryClient()
  const settings = useQuery({ queryKey: qk.globalSettings, queryFn: api.getGlobalSettings, staleTime: 30_000 })
  const rules = useSkillRules()
  const save = useMutation({
    // refetch first: the cached settings may be 30 s old and the save sends the whole object
    mutationFn: async (style: TldrStyle) => {
      const fresh = await qc.fetchQuery({ queryKey: qk.globalSettings, queryFn: api.getGlobalSettings, staleTime: 0 })
      return api.saveGlobalSettings({ ...fresh, tldr_style: style })
    },
    onSuccess: (res) => {
      qc.setQueryData(qk.globalSettings, res)
      toast.success('Summary style saved')
    },
    onError: (err) => toast.error(err instanceof Error ? err.message : 'Could not save the summary style'),
  })
  const failed = settings.isError && !settings.data
  const on = rules.data ? resolveState(rules.data, 'tldr', { repo: null, chat: null }).state === 'on' : null
  return (
    <div className="space-y-1.5" data-testid="tldr-style">
      <label id="tldr-style-label" className="text-sm font-medium">Summary style</label>
      {failed ? (
        <div role="alert" data-testid="tldr-style-error" className="flex flex-wrap items-center gap-2 text-sm text-destructive">
          <span className="min-w-0 flex-1 break-words">Could not load the settings: {settings.error.message}</span>
          <Button type="button" variant="outline" size="sm" className="max-md:h-11" disabled={settings.isFetching} onClick={() => void settings.refetch()}>Retry</Button>
        </div>
      ) : (
        <Select value={settings.data?.tldr_style ?? null} items={STYLES} disabled={!settings.data || save.isPending} onValueChange={(v) => save.mutate(v as TldrStyle)}>
          <SelectTrigger aria-labelledby="tldr-style-label" data-testid="tldr-style-select" className="w-full max-md:h-11 sm:w-64">
            <SelectValue placeholder="Loading…" />
          </SelectTrigger>
          <SelectContent alignItemWithTrigger={false}>
            {STYLES.map((s) => <SelectItem key={s.value} value={s.value} className="min-h-11 md:min-h-0">{s.label}</SelectItem>)}
          </SelectContent>
        </Select>
      )}
      <p className="text-xs text-muted-foreground">How the TL;DR at the end of each reply reads.</p>
      {on !== null && (
        <p className="flex flex-wrap items-center gap-x-2 text-sm" data-testid="tldr-status">
          <span>TL;DR is <strong className={on ? 'text-status-ok-text' : 'text-muted-foreground'}>{on ? 'On' : 'Off'}</strong> globally.</span>
          {onOpenWhereActive && (
            <Button type="button" variant="link" size="sm" className="px-0 max-md:h-11" data-testid="tldr-where-active" onClick={onOpenWhereActive}>Where active</Button>
          )}
        </p>
      )}
    </div>
  )
}
