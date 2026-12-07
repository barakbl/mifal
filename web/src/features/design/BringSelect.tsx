// "Bring an idea over from": pick another built option whose files the change request may borrow from (read only).
export function BringSelect({ value, choices, onChange }: {
  value: string; choices: { id: string; label: string }[]; onChange: (id: string) => void
}) {
  return (
    <label className="flex flex-wrap items-center gap-2 text-xs text-muted-foreground">
      Bring an idea over from
      <select
        aria-label="Bring an idea over from" data-testid="bring-select" value={value} onChange={(e) => onChange(e.target.value)}
        className="h-8 rounded-lg border bg-background px-2 text-sm text-foreground max-md:h-11"
      >
        <option value="">None</option>
        {choices.map((c) => <option key={c.id} value={c.id}>{c.label}</option>)}
      </select>
    </label>
  )
}
