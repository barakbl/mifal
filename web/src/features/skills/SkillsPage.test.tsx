import { screen, waitFor, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { beforeEach, describe, expect, it, vi } from 'vitest'
import { renderApp, stubMatchMedia } from '@/features/repos/testUtils'
import { api } from '@/lib/api/client'
import type { Skill, SkillDetail, SkillImportPreview } from '@/lib/api/types'
import SkillsPage from './SkillsPage'
import { featuresOn } from '@/test/features'
vi.mock('sonner', () => ({ toast: { success: vi.fn(), error: vi.fn() } }))
vi.mock('@/components/site-header', () => ({ SiteHeader: () => null }))
vi.mock('@/lib/api/client', async (orig) => {
  const mod = await orig<typeof import('@/lib/api/client')>()
  return {
    ...mod,
    api: {
      listRepos: vi.fn(), listSkills: vi.fn(), getSkill: vi.fn(), previewSkillImport: vi.fn(), importSkills: vi.fn(), searchHubSkills: vi.fn(),
      updateSkill: vi.fn(), deleteSkill: vi.fn(), getFeatures: vi.fn(), checkSkillUpdates: vi.fn(), previewSkillUpdate: vi.fn(),
      applySkillUpdate: vi.fn(), rollbackSkill: vi.fn(), approveSkill: vi.fn(), skillUsage: vi.fn(),
    },
  }
})
const m = api as unknown as Record<string, ReturnType<typeof vi.fn>>

const GRILL: Skill = {
  id: 'grill-me', name: 'grill-me', source_kind: 'builtin', source: {}, label: 'Grill me', icon: 'flame',
  purpose: 'Interviews you with probing questions.', when_to_use: 'When an idea is vague.', does: ['asks questions'], risks: [],
  model: null, effort: null, budget_usd: 0.5, allowed_tools: [], priority: 0, builtin: true, current_version: 0, pin: null,
  active: false, approved_at: '2026-01-01T00:00:00Z', approved_version: 0, created_at: '2026-01-01T00:00:00Z', updated_at: '2026-01-01T00:00:00Z',
}
const TIDY: Skill = {
  ...GRILL, id: 'tidy-notes', name: 'Tidy Notes', source_kind: 'github', source: { repo: 'acme/skills', path: 'skills/tidy', ref: 'main' },
  label: 'Tidy notes', icon: 'file-text', purpose: 'Tidies your notes.', when_to_use: 'After a meeting.', does: ['edits files'],
  risks: ['runs run.sh', 'fetches URLs'], builtin: false, current_version: 2, pin: 'abcdef0123456789',
}
const TIDY_DETAIL: SkillDetail = {
  ...TIDY,
  files: [{ path: 'SKILL.md', size: 120 }, { path: 'notes/ref.md', size: 2048 }, { path: 'run.sh', size: 30 }],
  skill_md: '---\nname: Tidy Notes\ndescription: Tidies your notes\n---\n\n# Tidy heading\n\nTidy the notes.\n',
  versions: [{ version: 1, pin: 'a'.repeat(40), imported_at: '2026-01-01T00:00:00Z' }, { version: 2, pin: 'abcdef0123456789', imported_at: '2026-01-02T00:00:00Z' }],
}
const PREVIEW: SkillImportPreview = {
  candidates: [
    { path: 'skills/tidy', name: 'Tidy Notes', description: 'Tidies your notes', already_imported: null, origin: '' },
    { path: 'skills/pdf', name: 'pdf-filler', description: 'Fills in PDF forms', already_imported: 'pdf-filler', origin: '' },
  ],
  ref: 'main', sha: '1'.repeat(40), notes: [],
}

function renderPage() {
  return renderApp(<SkillsPage />, { path: '/skills', route: '/skills' })
}

describe('SkillsPage', () => {
  beforeEach(() => {
    vi.clearAllMocks()
    stubMatchMedia()
    m.listRepos.mockResolvedValue({ repos: [], last_repo: null })
    m.listSkills.mockResolvedValue([GRILL, TIDY])
    m.getSkill.mockResolvedValue(TIDY_DETAIL)
    m.getFeatures.mockResolvedValue(featuresOn())
  })

  it('lists the library: label, source, version, risk badges and Inactive', async () => {
    renderPage()
    const rows = await screen.findAllByTestId('skill-row')
    expect(rows).toHaveLength(2)
    expect(within(rows[0]).getByText('Grill me')).toBeInTheDocument()
    expect(within(rows[0]).getByText('Built in', { selector: '[data-testid="skill-version"]' })).toBeInTheDocument()
    const tidy = rows[1]
    expect(within(tidy).getByText('Tidy notes')).toBeInTheDocument()
    expect(within(tidy).getByText('acme/skills/skills/tidy')).toBeInTheDocument()
    expect(within(tidy).getByTestId('skill-version')).toHaveTextContent('v2')
    expect(within(tidy).getAllByTestId('skill-risk').map((b) => b.textContent)).toEqual(['runs run.sh', 'fetches URLs'])
    expect(screen.getAllByTestId('skill-inactive')).toHaveLength(2)
    expect(screen.getByRole('tab', { name: 'Library' })).toBeInTheDocument()
    expect(screen.queryByTestId('skills-empty')).not.toBeInTheDocument()
  })

  it('shows the empty state next to the built-in when nothing is imported', async () => {
    m.listSkills.mockResolvedValue([GRILL])
    renderPage()
    expect(await screen.findByTestId('skills-empty')).toHaveTextContent('No imported skills yet')
    expect(screen.getAllByTestId('skill-row')).toHaveLength(1)
  })

  it('shows a load error with a retry', async () => {
    m.listSkills.mockRejectedValueOnce(new Error('boom'))
    renderPage()
    expect(await screen.findByRole('alert')).toHaveTextContent('boom')
    await userEvent.click(screen.getByRole('button', { name: /retry/i }))
    expect(await screen.findAllByTestId('skill-row')).toHaveLength(2)
  })

  it('opens the detail: summary, file tree and the SKILL.md as markdown', async () => {
    renderPage()
    await userEvent.click((await screen.findAllByTestId('skill-row'))[1])
    const detail = await screen.findByTestId('skill-detail')
    expect(m.getSkill).toHaveBeenCalledWith('tidy-notes')
    expect(within(detail).getByLabelText('Label')).toHaveValue('Tidy notes')
    expect(within(detail).getByLabelText('What it is for')).toHaveValue('Tidies your notes.')
    expect(within(detail).getByLabelText('Risk flags')).toHaveValue('runs run.sh\nfetches URLs')
    expect(within(detail).getByTestId('skill-source')).toHaveTextContent('acme/skills/skills/tidy @ main')
    const files = within(detail).getByTestId('skill-files')
    expect(within(files).getByText('notes')).toBeInTheDocument()
    expect(within(files).getByText('ref.md')).toBeInTheDocument()
    expect(within(files).getByText('2.0 KB')).toBeInTheDocument()
    expect(within(detail).getByTestId('skill-md')).toHaveTextContent('Tidy heading')
    expect(within(detail).getByTestId('skill-md')).not.toHaveTextContent('description: Tidies')
  })

  it('edits and saves the summary fields', async () => {
    m.updateSkill.mockResolvedValue({ ...TIDY, label: 'Notes' })
    renderPage()
    await userEvent.click((await screen.findAllByTestId('skill-row'))[1])
    const detail = await screen.findByTestId('skill-detail')
    const save = within(detail).getByRole('button', { name: 'Save' })
    expect(save).toBeDisabled()
    const label = within(detail).getByLabelText('Label')
    await userEvent.clear(label)
    await userEvent.type(label, 'Notes')
    await userEvent.click(within(detail).getByRole('button', { name: 'asks questions' }))
    const risks = within(detail).getByLabelText('Risk flags')
    await userEvent.clear(risks)
    await userEvent.type(risks, 'only one')
    expect(save).toBeEnabled()
    await userEvent.click(save)
    await waitFor(() => expect(m.updateSkill).toHaveBeenCalledWith('tidy-notes', {
      label: 'Notes', icon: 'file-text', purpose: 'Tidies your notes.', when_to_use: 'After a meeting.',
      does: ['edits files', 'asks questions'], risks: ['only one'],
    }))
  })

  it('blocks an empty label and an invalid icon name', async () => {
    renderPage()
    await userEvent.click((await screen.findAllByTestId('skill-row'))[1])
    const detail = await screen.findByTestId('skill-detail')
    await userEvent.clear(within(detail).getByLabelText('Label'))
    expect(within(detail).getByRole('button', { name: 'Save' })).toBeDisabled()
    await userEvent.type(within(detail).getByLabelText('Label'), 'Ok')
    await userEvent.clear(within(detail).getByLabelText('Icon'))
    await userEvent.type(within(detail).getByLabelText('Icon'), 'not valid!')
    expect(within(detail).getByRole('button', { name: 'Save' })).toBeDisabled()
  })

  it('deletes after a confirmation, and offers no delete for the built-in', async () => {
    m.deleteSkill.mockResolvedValue(undefined)
    renderPage()
    const rows = await screen.findAllByTestId('skill-row')
    m.getSkill.mockImplementation(async (id: string) => (id === 'grill-me' ? { ...GRILL, files: [], skill_md: '', versions: [] } : TIDY_DETAIL))
    await userEvent.click(rows[0])
    const grill = await screen.findByTestId('skill-detail')
    expect(within(grill).queryByRole('button', { name: /delete/i })).not.toBeInTheDocument()
    await userEvent.keyboard('{Escape}')
    await waitFor(() => expect(screen.queryByTestId('skill-detail')).not.toBeInTheDocument())

    await userEvent.click(screen.getAllByTestId('skill-row')[1])
    const detail = await screen.findByTestId('skill-detail')
    await userEvent.click(within(detail).getByRole('button', { name: 'Delete' }))
    expect(m.deleteSkill).not.toHaveBeenCalled()
    await userEvent.click(within(detail).getByRole('button', { name: 'Delete for good' }))
    await waitFor(() => expect(m.deleteSkill.mock.calls[0][0]).toBe('tidy-notes'))
    await waitFor(() => expect(screen.queryByTestId('skill-detail')).not.toBeInTheDocument())
  })

  describe('import dialog', () => {
    async function openDialog() {
      renderPage()
      await screen.findAllByTestId('skill-row')
      await userEvent.click(screen.getByTestId('skills-import'))
      return screen.findByTestId('import-dialog')
    }

    it('lists a GitHub source, picks, shows progress and then the result', async () => {
      m.previewSkillImport.mockResolvedValue(PREVIEW)
      let finish: (v: unknown) => void = () => {}
      m.importSkills.mockReturnValue(new Promise((r) => { finish = r }))
      const dialog = await openDialog()
      expect(within(dialog).getByTestId('import-tab-github')).toBeInTheDocument()
      expect(within(dialog).getByTestId('import-tab-local')).toHaveTextContent('From this machine')
      expect(within(dialog).getByTestId('import-submit')).toBeDisabled()
      await userEvent.type(within(dialog).getByLabelText('GitHub URL'), 'https://github.com/acme/skills')
      await userEvent.click(within(dialog).getByRole('button', { name: /list skills/i }))
      expect(m.previewSkillImport).toHaveBeenCalledWith({ kind: 'github', url: 'https://github.com/acme/skills' })
      const list = await within(dialog).findByTestId('import-candidates')
      expect(within(list).getByText('Fills in PDF forms')).toBeInTheDocument()
      expect(within(list).getByText('already imported')).toBeInTheDocument()
      await userEvent.click(within(list).getByLabelText('Tidy Notes'))
      expect(within(dialog).getByText('1 of 2 selected')).toBeInTheDocument()
      await userEvent.click(within(dialog).getByTestId('import-submit'))
      expect(m.importSkills).toHaveBeenCalledWith({ source: { kind: 'github', url: 'https://github.com/acme/skills' }, picks: ['skills/tidy'] })
      expect(await within(dialog).findByTestId('import-progress')).toHaveTextContent('writing the summaries')
      expect(within(dialog).getByRole('button', { name: 'Cancel' })).toBeDisabled()
      finish({ imported: [TIDY], unchanged: [], failed: [{ path: 'skills/pdf', error: 'too many files' }] })
      const result = await within(dialog).findByTestId('import-result')
      expect(result).toHaveTextContent('Imported Tidy notes')
      expect(within(result).getByTestId('import-failed')).toHaveTextContent('pdf-filler: too many files')
      expect(within(dialog).queryByTestId('import-progress')).not.toBeInTheDocument()
    })

    it('lets the user retry after a failed import without reopening', async () => {
      m.previewSkillImport.mockResolvedValue(PREVIEW)
      m.importSkills.mockResolvedValueOnce({ imported: [], unchanged: [], failed: [{ path: 'skills/tidy', error: 'boom' }] })
      m.importSkills.mockResolvedValueOnce({ imported: [TIDY], unchanged: [], failed: [] })
      const dialog = await openDialog()
      await userEvent.type(within(dialog).getByLabelText('GitHub URL'), 'https://github.com/acme/skills')
      await userEvent.click(within(dialog).getByRole('button', { name: /list skills/i }))
      await userEvent.click(await within(dialog).findByLabelText('Tidy Notes'))
      await userEvent.click(within(dialog).getByTestId('import-submit'))
      expect(await within(dialog).findByTestId('import-result')).toHaveTextContent('Tidy Notes: boom')
      expect(within(dialog).queryByTestId('import-candidates')).not.toBeInTheDocument()
      await userEvent.click(within(dialog).getByTestId('import-retry'))
      expect(within(dialog).queryByTestId('import-result')).not.toBeInTheDocument()
      expect(within(dialog).getByTestId('import-candidates')).toBeInTheDocument()
      expect(within(dialog).getByText('1 of 2 selected')).toBeInTheDocument()
      await userEvent.click(within(dialog).getByTestId('import-submit'))
      expect(await within(dialog).findByTestId('import-result')).toHaveTextContent('Imported Tidy notes')
      expect(m.importSkills).toHaveBeenCalledTimes(2)
      expect(within(dialog).queryByTestId('import-retry')).not.toBeInTheDocument()
    })

    describe('skills-hub.ai tab', () => {
      const HUB = { slug: 'pdf', name: 'pdf', description: 'Fills PDFs', version: '1.0.4', author: 'bob', source_name: 'Sci', installs: 3 }
      async function openHub() {
        const dialog = await openDialog()
        await userEvent.click(within(dialog).getByTestId('import-tab-hub'))
        return dialog
      }

      it('searches once after the debounce, shows loading and results, and imports the pick', async () => {
        let resolve: (v: unknown) => void = () => {}
        m.searchHubSkills.mockReturnValue(new Promise((r) => { resolve = r }))
        m.importSkills.mockResolvedValue({ imported: [{ ...TIDY, label: 'Hub PDF' }], unchanged: [], failed: [] })
        const dialog = await openHub()
        expect(within(dialog).getByTestId('hub-hint')).toBeInTheDocument()
        await userEvent.type(within(dialog).getByLabelText('Search skills-hub.ai'), 'pdf')
        expect(await within(dialog).findByTestId('hub-loading')).toBeInTheDocument()
        await waitFor(() => expect(m.searchHubSkills).toHaveBeenCalledTimes(1))
        expect(m.searchHubSkills).toHaveBeenCalledWith('pdf')
        resolve({ results: [HUB], has_more: false })
        const list = await within(dialog).findByTestId('hub-results')
        expect(list).toHaveTextContent('Fills PDFs')
        expect(list).toHaveTextContent('by bob')
        await userEvent.click(within(dialog).getByRole('button', { name: 'Import pdf' }))
        expect(m.importSkills).toHaveBeenCalledWith({ source: { kind: 'hub' }, picks: ['pdf'] })
        expect(await within(dialog).findByTestId('import-result')).toHaveTextContent('Imported Hub PDF')
      })

      it('makes no request for one character and shows an empty state when nothing matches', async () => {
        m.searchHubSkills.mockResolvedValue({ results: [], has_more: false })
        const dialog = await openHub()
        const box = within(dialog).getByLabelText('Search skills-hub.ai')
        await userEvent.type(box, 'p')
        await new Promise((r) => setTimeout(r, 400))
        expect(m.searchHubSkills).not.toHaveBeenCalled()
        await userEvent.type(box, 'qzx')
        expect(await within(dialog).findByTestId('hub-empty')).toHaveTextContent('No skills match “pqzx”')
      })

      it('shows a search error', async () => {
        m.searchHubSkills.mockRejectedValue(new Error('skills-hub.ai could not be reached. Nothing was changed.'))
        const dialog = await openHub()
        await userEvent.type(within(dialog).getByLabelText('Search skills-hub.ai'), 'pdf')
        expect(await within(dialog).findByTestId('hub-error')).toHaveTextContent('could not be reached')
      })

      it('shows an import failure and keeps the results', async () => {
        m.searchHubSkills.mockResolvedValue({ results: [HUB], has_more: false })
        m.importSkills.mockRejectedValue(new Error('skills-hub.ai returned an unexpected response.'))
        const dialog = await openHub()
        await userEvent.type(within(dialog).getByLabelText('Search skills-hub.ai'), 'pdf')
        await userEvent.click(await within(dialog).findByRole('button', { name: 'Import pdf' }))
        expect(await within(dialog).findByTestId('import-error')).toHaveTextContent('unexpected response')
        expect(within(dialog).getByTestId('hub-results')).toBeInTheDocument()
      })
    })

    it('after a partial failure Try again keeps only the failed pick selected and focuses Import', async () => {
      m.previewSkillImport.mockResolvedValue(PREVIEW)
      m.importSkills.mockResolvedValueOnce({ imported: [TIDY], unchanged: [], failed: [{ path: 'skills/pdf', error: 'too many files' }] })
      const dialog = await openDialog()
      await userEvent.type(within(dialog).getByLabelText('GitHub URL'), 'acme/skills{Enter}')
      await within(dialog).findByTestId('import-candidates')
      await userEvent.click(within(dialog).getByRole('button', { name: 'Select all' }))
      await userEvent.click(within(dialog).getByTestId('import-submit'))
      await within(dialog).findByTestId('import-result')
      await userEvent.click(within(dialog).getByTestId('import-retry'))
      expect(within(dialog).getByText('1 of 2 selected')).toBeInTheDocument()
      expect(within(dialog).getByLabelText('Tidy Notes')).not.toBeChecked()
      expect(within(dialog).getByLabelText('pdf-filler')).toBeChecked()
      expect(within(dialog).getByTestId('import-submit')).toHaveFocus()
    })

    it('marks a hub skill imported once it is in, and the ones already installed', async () => {
      m.listSkills.mockResolvedValue([GRILL, { ...TIDY, source_kind: 'hub', source: { slug: 'old' } }])
      const OLD = { slug: 'old', name: 'Old one', description: '', version: '1', author: '', source_name: '', installs: 1 }
      const NEW = { slug: 'new', name: 'New one', description: '', version: '1', author: '', source_name: '', installs: 1 }
      m.searchHubSkills.mockResolvedValue({ results: [OLD, NEW], has_more: true })
      m.importSkills.mockResolvedValue({ imported: [TIDY], unchanged: [], failed: [] })
      const dialog = await openDialog()
      await userEvent.click(within(dialog).getByTestId('import-tab-hub'))
      await userEvent.type(within(dialog).getByLabelText('Search skills-hub.ai'), 'one')
      const rows = await within(dialog).findAllByTestId('hub-result')
      await waitFor(() => expect(within(rows[0]).getByTestId('hub-result-installed')).toHaveTextContent('already imported'))
      expect(within(rows[1]).queryByTestId('hub-result-installed')).not.toBeInTheDocument()
      expect(within(dialog).getByTestId('hub-more')).toHaveTextContent('Showing the first 2')
      await userEvent.click(within(rows[1]).getByRole('button', { name: 'Import New one' }))
      await within(dialog).findByTestId('import-result')
      expect(within(rows[1]).getByTestId('hub-result-done')).toHaveTextContent('Imported')
      expect(within(rows[1]).getByRole('button', { name: 'Import New one' })).toBeDisabled()
      expect(within(rows[0]).getByRole('button', { name: 'Import Old one' })).toBeEnabled()
    })

    it('names a failed hub import by its display name, not the slug, and focuses the search box on Try again', async () => {
      const HUBX = { slug: 'pdf', name: 'PDF filler', description: '', version: '1', author: '', source_name: '', installs: 1 }
      m.searchHubSkills.mockResolvedValue({ results: [HUBX], has_more: false })
      m.importSkills.mockResolvedValue({ imported: [], unchanged: [], failed: [{ path: 'pdf', error: 'skills-hub.ai could not be reached' }] })
      const dialog = await openDialog()
      await userEvent.click(within(dialog).getByTestId('import-tab-hub'))
      await userEvent.type(within(dialog).getByLabelText('Search skills-hub.ai'), 'pdf')
      await userEvent.click(await within(dialog).findByRole('button', { name: 'Import PDF filler' }))
      const failed = await within(dialog).findByTestId('import-failed')
      expect(failed).toHaveTextContent('PDF filler: skills-hub.ai could not be reached')
      expect(failed.querySelector('.font-mono')).toBeNull()
      await userEvent.click(within(dialog).getByTestId('import-retry'))
      expect(within(dialog).getByLabelText('Search skills-hub.ai')).toHaveFocus()
    })

    it('select all picks every candidate', async () => {
      m.previewSkillImport.mockResolvedValue(PREVIEW)
      const dialog = await openDialog()
      await userEvent.type(within(dialog).getByLabelText('GitHub URL'), 'acme/skills{Enter}')
      await within(dialog).findByTestId('import-candidates')
      await userEvent.click(within(dialog).getByRole('button', { name: 'Select all' }))
      expect(within(dialog).getByText('2 of 2 selected')).toBeInTheDocument()
      expect(within(dialog).getByTestId('import-submit')).toHaveTextContent('Import 2')
    })

    it('"From this machine" scans on its own and imports the picked ones', async () => {
      m.previewSkillImport.mockResolvedValue({
        candidates: [{ path: 'skills/mine', name: 'mine', description: 'my own', already_imported: null, origin: 'user' },
          { path: 'plugins/x/skills/deploy', name: 'deploy', description: 'ships it', already_imported: null, origin: 'toolkit' }],
        ref: null, sha: null, notes: [],
      })
      m.importSkills.mockResolvedValue({ imported: [TIDY], unchanged: [], failed: [] })
      const dialog = await openDialog()
      await userEvent.click(within(dialog).getByTestId('import-tab-local'))
      expect(m.previewSkillImport).toHaveBeenCalledWith({ kind: 'local' })
      const list = await within(dialog).findByTestId('import-candidates')
      expect(within(list).getByText('plugin toolkit')).toBeInTheDocument()
      await userEvent.click(within(list).getByLabelText('deploy'))
      await userEvent.click(within(dialog).getByTestId('import-submit'))
      expect(m.importSkills).toHaveBeenCalledWith({ source: { kind: 'local' }, picks: ['plugins/x/skills/deploy'] })
      expect(await within(dialog).findByTestId('import-result')).toBeInTheDocument()
    })

    it('shows a source error and an empty source', async () => {
      m.previewSkillImport.mockRejectedValueOnce(new Error('Only github.com URLs are supported'))
      const dialog = await openDialog()
      await userEvent.type(within(dialog).getByLabelText('GitHub URL'), 'https://example.com/a/b{Enter}')
      expect(await within(dialog).findByTestId('import-error')).toHaveTextContent('Only github.com URLs')
      m.previewSkillImport.mockResolvedValueOnce({ candidates: [], ref: 'main', sha: 'x', notes: [] })
      await userEvent.click(within(dialog).getByRole('button', { name: /list skills/i }))
      expect(await within(dialog).findByTestId('import-empty')).toBeInTheDocument()
      expect(within(dialog).getByTestId('import-submit')).toBeDisabled()
    })

    it('shows an import error', async () => {
      m.previewSkillImport.mockResolvedValue(PREVIEW)
      m.importSkills.mockRejectedValue(new Error('server down'))
      const dialog = await openDialog()
      await userEvent.type(within(dialog).getByLabelText('GitHub URL'), 'acme/skills{Enter}')
      await userEvent.click(await within(dialog).findByLabelText('Tidy Notes'))
      await userEvent.click(within(dialog).getByTestId('import-submit'))
      expect(await within(dialog).findByTestId('import-error')).toHaveTextContent('server down')
    })
  })
})


describe('SkillsPage updates (toggle mifal-141-skill-updates)', () => {
  const AHEAD: Skill = { ...TIDY, approved_version: 1, current_version: 2 }
  const AHEAD_DETAIL: SkillDetail = {
    ...TIDY_DETAIL, approved_version: 1, current_version: 2, allowed_tools: ['WebSearch'],
    versions: [
      { version: 1, pin: 'a'.repeat(40), imported_at: '2026-01-01T00:00:00Z', approved: true, current: false },
      { version: 2, pin: 'abcdef0123456789', imported_at: '2026-01-02T00:00:00Z', approved: false, current: true },
    ],
  }
  const openTidy = async () => {
    await userEvent.click((await screen.findAllByTestId('skill-row'))[1])
    return screen.findByTestId('skill-detail')
  }

  beforeEach(() => {
    vi.clearAllMocks()
    stubMatchMedia()
    m.listRepos.mockResolvedValue({ repos: [], last_repo: null })
    m.listSkills.mockResolvedValue([GRILL, AHEAD])
    m.getSkill.mockResolvedValue(AHEAD_DETAIL)
    m.getFeatures.mockResolvedValue(featuresOn('mifal-141-skill-updates'))
  })

  it('hides every new control while the setting is off', async () => {
    m.getFeatures.mockResolvedValue(featuresOn())
    renderPage()
    const detail = await openTidy()
    expect(screen.queryByTestId('skills-check-updates')).not.toBeInTheDocument()
    expect(screen.queryByTestId('tab-usage')).not.toBeInTheDocument()
    expect(screen.queryByTestId('skill-needs-approval')).not.toBeInTheDocument()
    for (const id of ['skill-update-section', 'skill-versions']) expect(within(detail).queryByTestId(id)).not.toBeInTheDocument()
    expect(within(detail).queryByLabelText('Budget per turn (USD)')).not.toBeInTheDocument()
  })

  it('checks all skills on request and marks the ones with an update', async () => {
    m.checkSkillUpdates.mockResolvedValue([
      { skill_id: 'grill-me', status: 'unsupported', latest_pin: null, error: null },
      { skill_id: 'tidy-notes', status: 'available', latest_pin: 'f'.repeat(40), error: null },
    ])
    renderPage()
    await screen.findAllByTestId('skill-row')
    expect(m.checkSkillUpdates).not.toHaveBeenCalled()  // nothing checks by itself
    expect(screen.queryByTestId('skill-update-available')).not.toBeInTheDocument()
    await userEvent.click(await screen.findByTestId('skills-check-updates'))
    await waitFor(() => expect(m.checkSkillUpdates).toHaveBeenCalledWith(undefined))
    const rows = screen.getAllByTestId('skill-row')
    expect(await within(rows[1]).findByTestId('skill-update-available')).toHaveTextContent('Update available')
    expect(within(rows[0]).queryByTestId('skill-update-available')).not.toBeInTheDocument()
    expect(within(rows[1]).getByTestId('skill-needs-approval')).toBeInTheDocument()
  })

  it('checks one skill, reviews the update and saves it', async () => {
    m.checkSkillUpdates.mockResolvedValue([{ skill_id: 'tidy-notes', status: 'available', latest_pin: 'f'.repeat(40), error: null }])
    m.previewSkillUpdate.mockResolvedValue({
      skill_id: 'tidy-notes', from_version: 2, pin: 'f'.repeat(40), purpose: 'New', when_to_use: '', does: [], risks: ['runs x.sh'], new_risks: ['runs x.sh'],
      files: [{ path: 'x.sh', status: 'added', binary: false, old: null, new: 'echo', truncated: false }],
    })
    m.applySkillUpdate.mockResolvedValue(AHEAD)
    renderPage()
    const detail = await openTidy()
    await userEvent.click(within(detail).getByTestId('skill-check-update'))
    await waitFor(() => expect(m.checkSkillUpdates).toHaveBeenCalledWith(['tidy-notes']))
    await userEvent.click(await within(detail).findByTestId('skill-review-update'))
    expect(await screen.findByTestId('update-review')).toBeInTheDocument()
    expect(screen.getByTestId('update-risk-new')).toHaveTextContent('runs x.sh')
    await userEvent.click(screen.getByTestId('update-apply'))
    await waitFor(() => expect(m.applySkillUpdate).toHaveBeenCalledWith('tidy-notes', 'f'.repeat(40)))
    expect(await screen.findByTestId('skill-detail')).toBeInTheDocument()  // back to the detail
  })

  it('shows a failed check', async () => {
    m.checkSkillUpdates.mockResolvedValue([{ skill_id: 'tidy-notes', status: 'error', latest_pin: null, error: 'Cannot find main' }])
    renderPage()
    const detail = await openTidy()
    await userEvent.click(within(detail).getByTestId('skill-check-update'))
    expect(await within(detail).findByTestId('skill-update-failed')).toHaveTextContent('Cannot find main')
  })

  it('lists the versions, says which one chats use, and rolls back after a confirm', async () => {
    m.rollbackSkill.mockResolvedValue(AHEAD)
    renderPage()
    const detail = await openTidy()
    expect(within(detail).getByTestId('skill-needs-approval-note')).toHaveTextContent('Chats keep using v1 until you approve v2.')
    const rows = within(detail).getAllByTestId('skill-version-row')
    expect(rows[0]).toHaveTextContent('Version 2')
    expect(rows[0]).toHaveTextContent('Current')
    expect(rows[1]).toHaveTextContent('Chats use this')
    expect(within(rows[0]).queryByTestId('skill-rollback')).not.toBeInTheDocument()
    await userEvent.click(within(rows[1]).getByTestId('skill-rollback'))
    expect(m.rollbackSkill).not.toHaveBeenCalled()
    await userEvent.click(within(rows[1]).getByTestId('skill-rollback-confirm'))
    await waitFor(() => expect(m.rollbackSkill).toHaveBeenCalledWith('tidy-notes', 1))
  })

  it('approves the update for the current version, with the tools already allowed', async () => {
    m.approveSkill.mockResolvedValue(AHEAD)
    renderPage()
    const detail = await openTidy()
    await userEvent.click(within(detail).getByTestId('skill-approve-update'))
    const review = await screen.findByTestId('enable-review')
    expect(within(review).getByTestId('tool-WebSearch')).toBeChecked()
    await userEvent.click(within(review).getByTestId('review-approve'))
    await waitFor(() => expect(m.approveSkill).toHaveBeenCalledWith('tidy-notes', { allowed_tools: ['WebSearch'], version: 2 }))
  })

  it('keeps unsaved edits when approving the update changes updated_at', async () => {
    m.approveSkill.mockResolvedValue(AHEAD)
    renderPage()
    const detail = await openTidy()
    const label = within(detail).getByLabelText('Label')
    await userEvent.clear(label)
    await userEvent.type(label, 'Unsaved name')
    m.getSkill.mockResolvedValue({ ...AHEAD_DETAIL, approved_version: 2, updated_at: '2026-02-02T00:00:00Z' })  // the refetch after approving
    await userEvent.click(within(detail).getByTestId('skill-approve-update'))
    const review = await screen.findByTestId('enable-review')
    await userEvent.click(within(review).getByTestId('review-approve'))
    await waitFor(() => expect(m.approveSkill).toHaveBeenCalled())
    await waitFor(() => expect(m.getSkill.mock.calls.length).toBeGreaterThan(1))
    await waitFor(() => expect(screen.queryByTestId('enable-review')).toBeNull())
    expect((within(await screen.findByTestId('skill-detail')).getByLabelText('Label') as HTMLInputElement).value).toBe('Unsaved name')
  })

  it('edits the per-turn budget and keeps it within the cap', async () => {
    m.updateSkill.mockResolvedValue(AHEAD)
    renderPage()
    const detail = await openTidy()
    const budget = within(detail).getByLabelText('Budget per turn (USD)')
    expect(budget).toHaveValue('0.5')
    const save = within(detail).getByRole('button', { name: 'Save' })
    expect(save).toBeDisabled()
    await userEvent.clear(budget)
    await userEvent.type(budget, '9')
    expect(save).toBeDisabled()  // over the $5 cap
    await userEvent.clear(budget)
    await userEvent.type(budget, '1.5')
    await userEvent.click(save)
    await waitFor(() => expect(m.updateSkill).toHaveBeenCalledWith('tidy-notes', expect.objectContaining({ budget_usd: 1.5 })))
  })

  it('has a Usage tab with the usage panel', async () => {
    m.skillUsage.mockResolvedValue({ days: 30, since: '', uses: 0, cost_usd: 0, skills: [] })
    renderPage()
    await userEvent.click(await screen.findByTestId('tab-usage'))
    expect(await screen.findByTestId('usage-panel')).toBeInTheDocument()
    expect(m.skillUsage).toHaveBeenCalledWith(30)
  })
})

describe('SkillsPage update review from the list', () => {
  const AHEAD: Skill = { ...TIDY, approved_version: 1, current_version: 2 }
  const PREVIEW_UPDATE = {
    skill_id: 'tidy-notes', from_version: 2, pin: 'f'.repeat(40), purpose: 'New', when_to_use: '', does: [], risks: [], new_risks: [],
    files: [],
  }
  beforeEach(() => {
    vi.clearAllMocks()
    stubMatchMedia()
    m.listRepos.mockResolvedValue({ repos: [], last_repo: null })
    m.listSkills.mockResolvedValue([GRILL, AHEAD])
    m.getSkill.mockResolvedValue({ ...TIDY_DETAIL, approved_version: 1, current_version: 2, versions: [] })
    m.getFeatures.mockResolvedValue(featuresOn('mifal-141-skill-updates'))
    m.checkSkillUpdates.mockResolvedValue([{ skill_id: 'tidy-notes', status: 'available', latest_pin: 'f'.repeat(40), error: null }])
    m.previewSkillUpdate.mockResolvedValue(PREVIEW_UPDATE)
  })

  it('opens the update review straight from the list, focuses its heading and keeps focus in the detail on Cancel', async () => {
    renderApp(<SkillsPage />, { path: '/skills', route: '/skills' })
    await userEvent.click(await screen.findByTestId('skills-check-updates'))
    await userEvent.click(await screen.findByRole('button', { name: 'Review update for Tidy notes' }))
    expect(await screen.findByTestId('update-review')).toBeInTheDocument()
    await waitFor(() => expect(screen.getByRole('heading', { name: 'Update Tidy notes' })).toHaveFocus())
    await userEvent.click(screen.getByRole('button', { name: 'Cancel' }))
    const detail = await screen.findByTestId('skill-detail')
    await waitFor(() => expect(detail.contains(document.activeElement)).toBe(true))
  })

  it('moves focus into the review and back to the button that opened it', async () => {
    renderApp(<SkillsPage />, { path: '/skills', route: '/skills' })
    await userEvent.click(await screen.findByTestId('skills-check-updates'))
    await userEvent.click((await screen.findAllByTestId('skill-row'))[1])
    const detail = await screen.findByTestId('skill-detail')
    await userEvent.click(within(detail).getByTestId('skill-check-update'))
    const open = await within(detail).findByTestId('skill-review-update')
    await userEvent.click(open)
    await waitFor(() => expect(screen.getByRole('heading', { name: 'Update Tidy notes' })).toHaveFocus())
    await userEvent.click(screen.getByRole('button', { name: 'Cancel' }))
    await waitFor(() => expect(screen.getByTestId('skill-review-update')).toHaveFocus())
  })

  it('uses status tokens, not amber or emerald classes', async () => {
    renderApp(<SkillsPage />, { path: '/skills', route: '/skills' })
    await screen.findAllByTestId('skill-row')
    expect(document.body.innerHTML).not.toMatch(/amber-|emerald-/)
  })
})
