import { useQuery } from '@tanstack/react-query'
import { Select, SelectContent, SelectItem, SelectTrigger, SelectValue } from '@/components/ui/select'
import { api, qk } from '@/lib/api/client'
import { cn } from '@/lib/utils'
import { controlCls, describedBy, SettingRow, useFieldIds } from './fields'
import type { FormErrors, FormValues } from './forms'
import { SectionCard } from './layout'
import { TextRow } from './rows'

const MODES = [
  { value: 'site', label: 'Site: publish to the folder' },
  { value: 'download', label: 'Download only' },
]

/** The publish workflow's settings (docs/publish.md): where the static files go, and whether the repo serves them. */
export function PublishSection({ repo, values, set, errors }: {
  repo: string
  values: FormValues
  set: (k: string, v: string) => void
  errors: FormErrors
}) {
  const f = useFieldIds()
  const view = useQuery({ queryKey: qk.publishSettings(repo), queryFn: () => api.getPublishSettings(repo) })
  return (
    <SectionCard id="publish" title="Publish" description="Where mifal puts static files (demos, reports) for the repo to serve, with no AI reviews.">
      <SettingRow
        label="Mode" htmlFor={f.id} descId={f.descId} testId="row-publish-mode"
        help="Site puts the files into the publish folder through a PR that merges by itself. Download only offers a ZIP and changes nothing in the repo."
      >
        <Select value={values.publish_mode ?? 'site'} items={MODES} onValueChange={(v) => set('publish_mode', v as string)}>
          <SelectTrigger id={f.id} data-testid="settings-publish-mode" aria-describedby={describedBy(f.descId, true, false)} className={cn('w-full', controlCls)}>
            <SelectValue />
          </SelectTrigger>
          <SelectContent alignItemWithTrigger={false}>
            {MODES.map((m) => <SelectItem key={m.value} value={m.value} className="min-h-11 md:min-h-0">{m.label}</SelectItem>)}
          </SelectContent>
        </Select>
      </SettingRow>
      <TextRow
        name="publish_dir" label="Publish folder" testId="settings-publish-dir" values={values} set={set} errors={errors} placeholder="public"
        help="The folder on the base branch that is served, for example public for GitHub Pages. It must exist there for Site mode."
      />
      <TextRow
        name="publish_base_url" label="Site address" testId="settings-publish-base-url" values={values} set={set} errors={errors}
        placeholder={view.data?.settings.base_url ?? 'https://owner.github.io/repo/'}
        help="Where the folder is served. Empty uses the GitHub Pages address when the repo has one."
      />
      {view.data && (
        <p data-testid="publish-effective" className="px-4 py-3 text-sm text-muted-foreground">
          {view.data.effective_mode === 'site'
            ? 'Right now publishing goes to the folder.'
            : `Right now callers offer a download only. ${view.data.reason ?? ''}`}
        </p>
      )}
    </SectionCard>
  )
}
