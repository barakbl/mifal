import { useQuery } from '@tanstack/react-query'
import { CircleHelpIcon } from 'lucide-react'
import type { RefObject } from 'react'
import { Button } from '@/components/ui/button'
import { Popover, PopoverContent, PopoverTrigger } from '@/components/ui/popover'
import { api } from '@/lib/api/client'
import { BUTTON_HELP, BUTTONS, usd, type ButtonKey } from '../lib'

/**
 * The "?" at the end of the action row (#1281): one line for each button this card shows, saying what happens, what it costs and
 * whether it can be undone. It opens by click or keyboard, above the buttons so it never covers them; Esc and a click outside close it.
 */
export function ButtonHelp({ buttons, anchor }: { buttons: ButtonKey[]; /** the row of buttons: the popover opens above all of it, so on a phone it never covers a button */ anchor?: RefObject<HTMLElement | null> }) {
  const settings = useQuery({ queryKey: ['global-settings'], queryFn: () => api.getGlobalSettings(), staleTime: 60_000 })
  const lookMax = settings.data?.challenger?.look_max_usd
  if (buttons.length === 0) return null
  const text = (k: ButtonKey) => BUTTON_HELP[k].replace('{max}', lookMax != null ? usd(lookMax) : 'your look limit (look_max_usd)')
  return (
    <Popover>
      <PopoverTrigger
        render={<Button type="button" variant="ghost" size="icon" aria-label="What do these buttons do?" data-testid="button-help" className="shrink-0 max-md:size-11" />}
      >
        <CircleHelpIcon aria-hidden />
      </PopoverTrigger>
      <PopoverContent side="top" align="end" anchor={anchor} className="w-[min(22rem,calc(100vw-2rem))]" data-testid="button-help-popover" aria-label="What the buttons do">
        <ul className="grid gap-2 text-sm">
          {buttons.map((k) => (
            <li key={k} data-testid={`help-${k}`}><span className="font-semibold">{BUTTONS[k].replace('…', '')}:</span> {text(k)}</li>
          ))}
        </ul>
      </PopoverContent>
    </Popover>
  )
}
