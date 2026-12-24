import { VERDICT_GUIDE } from './lib'

/** What the reading pane shows while no experiment is open: the five verdicts, each in one sentence. */
export function VerdictGuide() {
  return (
    <div className="mx-auto max-w-[50rem] px-4 py-8 sm:px-6" data-testid="verdict-guide">
      <h2 className="text-xl font-semibold tracking-tight">How to read a verdict</h2>
      <p className="mt-4 text-muted-foreground">Each Trial ends with one of five answers. Choose an experiment in the list to read it from question to verdict.</p>
      <dl className="mt-4 grid gap-4">
        {VERDICT_GUIDE.map((v) => (
          <div key={v.name}>
            <dt className="font-semibold">{v.name}</dt>
            <dd className="text-muted-foreground">{v.text}</dd>
          </div>
        ))}
      </dl>
      <p className="mt-4 text-sm text-muted-foreground">The range is where the real difference most likely is, after allowing for chance.</p>
    </div>
  )
}
