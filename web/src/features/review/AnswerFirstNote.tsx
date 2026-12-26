import { EyeOffIcon } from 'lucide-react'

/** #1473: above the questions while "answer first" is on: nothing says which answer mifal would pick. The mark has words,
 *  not only an icon. */
export function AnswerFirstNote() {
  return (
    <p className="flex items-start gap-2 rounded-lg bg-muted/60 px-3 py-2 text-sm text-muted-foreground" data-testid="answer-first-note">
      <EyeOffIcon className="mt-0.5 size-4 shrink-0" aria-hidden />
      <span>Your pick first. mifal’s pick comes after.</span>
    </p>
  )
}
