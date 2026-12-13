import { useMediaQuery } from '@/lib/media'

/** True below the 768px breakpoint. Read from matchMedia on the first render, so a phone never paints the desktop variant first. */
export function useIsMobile(): boolean {
  return useMediaQuery('(max-width: 767px)')
}

/**
 * `autoFocus` for a field that opens the keyboard on a phone: true on desktop only. On a phone, focus moves in
 * only when the person opened the sheet to type in it (see `ConfirmSheet`'s `initialFocus`).
 */
export function useAutoFocus(): boolean {
  return !useIsMobile()
}
