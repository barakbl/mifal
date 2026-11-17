import { Dialog, DialogContent, DialogDescription, DialogHeader, DialogTitle } from '@/components/ui/dialog'
import { Kbd, KbdGroup } from '@/components/ui/kbd'
import { MOD_LABEL } from '../lib/hooks'
import { useEditorUi } from '../lib/ui-store'

const M = MOD_LABEL
const GROUPS: { title: string; rows: [string, string[]][] }[] = [
  {
    title: 'General',
    rows: [
      ['Command palette', [M, 'K']],
      ['Save', [M, 'S']],
      ['Undo', [M, 'Z']],
      ['Redo', [M, '⇧', 'Z']],
      ['Keyboard shortcuts', ['?']],
    ],
  },
  {
    title: 'Editing',
    rows: [
      ['Select all', [M, 'A']],
      ['Copy / paste', [M, 'C', '/', M, 'V']],
      ['Duplicate', [M, 'D']],
      ['Delete selection', ['⌫']],
      ['Deselect', ['Esc']],
    ],
  },
  {
    title: 'Canvas',
    rows: [
      ['Fit view', ['⇧', '1']],
      ['Auto-layout', [M, '⇧', 'L']],
      ['Box select', ['⇧', 'drag']],
      ['Add to selection', [M, 'click']],
      ['Pan', ['drag', '/', 'Space', 'drag']],
    ],
  },
]

export function ShortcutsDialog() {
  const open = useEditorUi((s) => s.shortcutsOpen)
  const set = useEditorUi((s) => s.set)
  return (
    <Dialog open={open} onOpenChange={(o) => set({ shortcutsOpen: o })}>
      <DialogContent className="sm:max-w-xl" data-testid="shortcuts-dialog">
        <DialogHeader>
          <DialogTitle>Keyboard shortcuts</DialogTitle>
          <DialogDescription>Everything is also available from the command palette.</DialogDescription>
        </DialogHeader>
        <div className="grid gap-5 sm:grid-cols-2">
          {GROUPS.map((g) => (
            <section key={g.title} className={g.title === 'Canvas' ? 'sm:col-span-2' : undefined}>
              <h3 className="mb-1.5 text-xs font-medium text-muted-foreground">{g.title}</h3>
              <dl className={g.title === 'Canvas' ? 'grid gap-x-8 sm:grid-cols-2' : undefined}>
                {g.rows.map(([label, keys]) => (
                  <div key={label} className="flex items-center justify-between gap-3 border-b border-border/60 py-1.5 last:border-0">
                    <dt className="text-sm">{label}</dt>
                    <dd>
                      <KbdGroup>
                        {keys.map((k, i) => (k === '/' ? <span key={i} className="text-muted-foreground">/</span> : <Kbd key={i}>{k}</Kbd>))}
                      </KbdGroup>
                    </dd>
                  </div>
                ))}
              </dl>
            </section>
          ))}
        </div>
      </DialogContent>
    </Dialog>
  )
}
