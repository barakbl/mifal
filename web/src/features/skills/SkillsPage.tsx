import { DownloadIcon, RefreshCwIcon, SparklesIcon } from 'lucide-react'
import { useState } from 'react'
import { useSearchParams } from 'react-router'
import { ResponsiveModal } from '@/components/responsive-modal'
import { SiteHeader } from '@/components/site-header'
import { Button } from '@/components/ui/button'
import { Skeleton } from '@/components/ui/skeleton'
import { Tabs, TabsContent, TabsList, TabsTrigger } from '@/components/ui/tabs'
import { LoadError, PageHeader } from '@/features/settings/layout'
import { useCheckSkillUpdates, useSkills, useSkillUpdateStatus, useSkillUpdatesOn } from './hooks'
import { ImportDialog } from './ImportDialog'
import { SkillDetail } from './SkillDetail'
import { SkillList } from './SkillList'
import { UsagePanel } from './UsagePanel'
import { WhereActiveTab } from './WhereActiveTab'
import { usePageTitle } from '@/hooks/use-page-title'

export default function SkillsPage() {
  usePageTitle(['Skills'])
  const query = useSkills()
  const [params] = useSearchParams()
  const repoParam = params.get('repo')
  const [tab, setTab] = useState(repoParam ? 'where' : 'library')
  const [openId, setOpenId] = useState<string | null>(null)
  const [openView, setOpenView] = useState<'detail' | 'update'>('detail')
  const openSkill = (id: string) => { setOpenView('detail'); setOpenId(id) }
  const reviewSkill = (id: string) => { setOpenView('update'); setOpenId(id) }
  const [importing, setImporting] = useState(false)
  const skills = query.data ?? []
  const updatesOn = useSkillUpdatesOn()  // toggle mifal-141-skill-updates: checks, versions, usage and budget
  const check = useCheckSkillUpdates()
  const updates = useSkillUpdateStatus()
  const open = openId ? skills.find((s) => s.id === openId) : undefined
  const importButton = (
    <Button type="button" className="max-md:h-11" data-testid="skills-import" onClick={() => setImporting(true)}>
      <DownloadIcon /> Import skills
    </Button>
  )
  const checkButton = updatesOn && (
    <Button type="button" variant="outline" className="max-md:h-11" data-testid="skills-check-updates" disabled={check.isPending} onClick={() => check.mutate(undefined)}>
      <RefreshCwIcon className={check.isPending ? 'animate-spin' : undefined} /> {check.isPending ? 'Checking…' : 'Check for updates'}
    </Button>
  )
  return (
    <div className="min-h-dvh max-md:pb-[calc(3.5rem+env(safe-area-inset-bottom))]">
      <SiteHeader />
      <main className="mx-auto max-w-6xl px-4 py-8 sm:px-6 sm:py-10">
        <PageHeader title="Skills" description="Claude skills kept as pinned snapshots, each with a short summary and its risk flags.">
          <div className="flex flex-wrap gap-2">{checkButton}{importButton}</div>
        </PageHeader>
        <Tabs value={tab} onValueChange={(v) => setTab(v as string)}>
          <TabsList>
            <TabsTrigger value="library">Library</TabsTrigger>
            <TabsTrigger value="where" data-testid="tab-where">Where active</TabsTrigger>
            {updatesOn && <TabsTrigger value="usage" data-testid="tab-usage">Usage</TabsTrigger>}
          </TabsList>
          <TabsContent value="library" className="mt-4">
            {query.isError ? (
              <LoadError title="Could not load the skills" error={query.error} onRetry={() => void query.refetch()} retrying={query.isFetching} />
            ) : query.isPending ? (
              <div className="space-y-2" aria-busy="true" aria-label="Loading skills">
                {[0, 1, 2].map((i) => <Skeleton key={i} className="h-24 w-full rounded-xl" />)}
              </div>
            ) : skills.every((s) => s.builtin) ? (
              <div className="space-y-4">
                <SkillList skills={skills} onOpen={openSkill} onReview={reviewSkill} updates={updatesOn ? updates : {}} updatesOn={updatesOn} />
                <div data-testid="skills-empty" className="flex flex-col items-center rounded-2xl border border-dashed px-6 py-12 text-center">
                  <div className="mb-4 grid size-11 place-items-center rounded-full bg-muted text-muted-foreground"><SparklesIcon className="size-5" /></div>
                  <h2 className="text-base font-semibold">No imported skills yet</h2>
                  <p className="mt-1 max-w-sm text-sm text-muted-foreground">Import skills from a GitHub repository or from this machine.</p>
                  <div className="mt-5">{importButton}</div>
                </div>
              </div>
            ) : (
              <SkillList skills={skills} onOpen={openSkill} onReview={reviewSkill} updates={updatesOn ? updates : {}} updatesOn={updatesOn} />
            )}
          </TabsContent>
          <TabsContent value="where" className="mt-4"><WhereActiveTab initialRepo={repoParam} /></TabsContent>
          {updatesOn && <TabsContent value="usage" className="mt-4"><UsagePanel /></TabsContent>}
        </Tabs>
      </main>
      <ResponsiveModal open={open != null} onOpenChange={(o) => { if (!o) setOpenId(null) }} title={open?.label ?? 'Skill'} description={open?.purpose || undefined} wide>
        {openId && <SkillDetail key={`${openId}-${openView}`} id={openId} initialView={openView} onDeleted={() => setOpenId(null)} onOpenWhereActive={() => { setOpenId(null); setTab('where') }} />}
      </ResponsiveModal>
      <ImportDialog open={importing} onOpenChange={setImporting} />
    </div>
  )
}
