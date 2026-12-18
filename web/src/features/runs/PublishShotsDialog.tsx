import { PublishDialog, PUBLIC_WARNING } from '@/features/publish/PublishDialog'
import { api } from '@/lib/api/client'
import { useRepoId } from '@/lib/repo'

export { PUBLIC_WARNING }

/** "Publish shots": the built-shot page goes to the site through the publish workflow, or downloads as a ZIP (docs/publish.md). */
export function PublishShotsDialog({ number, open, onOpenChange }: { number: number; open: boolean; onOpenChange: (open: boolean) => void }) {
  const repo = useRepoId()
  return (
    <PublishDialog
      open={open} onOpenChange={onOpenChange} testId="publish-shots"
      title={`Publish shots of #${number}`}
      description="A page with the built shots next to the design's, and the ticket's compare.md."
      onPublish={() => api.publishShots(repo, number)}
      onZip={() => api.shotsZip(repo, number)}
    />
  )
}
