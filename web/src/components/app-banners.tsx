import { useCallback } from 'react'
import { UpdateBanner } from '@/components/update-banner'
import { OwnerOffBanner } from '@/features/owner/OwnerOffBanner'

/** Publishes the height of all app banners as `--banner-h`, for pages that fill the window (the board). 0 when none shows. */
function useBannerHeight() {
  return useCallback((el: HTMLDivElement | null) => {
    if (!el) return
    const root = document.documentElement
    const set = () => root.style.setProperty('--banner-h', `${el.offsetHeight}px`)
    set()
    const ro = typeof ResizeObserver === 'undefined' ? null : new ResizeObserver(set)
    ro?.observe(el)
    return () => {
      ro?.disconnect()
      root.style.removeProperty('--banner-h')
    }
  }, [])
}

/** Every bar above the pages. A new one goes in here, so `--banner-h` stays the sum of them. */
export function AppBanners() {
  const ref = useBannerHeight()
  return (
    <div ref={ref} data-testid="app-banners">
      <UpdateBanner />
      <OwnerOffBanner />
    </div>
  )
}
