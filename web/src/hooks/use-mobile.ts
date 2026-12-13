import { useMediaQuery } from '@/lib/media'

/** True below the 768px breakpoint. Read from matchMedia on the first render, so a phone never paints the desktop variant first. */
export function useIsMobile(): boolean {
  return useMediaQuery('(max-width: 767px)')
}
