import { useAttentionCount } from '@/features/inbox/useAttention'
import { useAttentionFavicon, useAttentionNotifications, useAttentionTitle } from './useAttentionSignals'

/** What the app says when the owner is not looking at the right page: tab title, favicon dot, browser notifications. */
export function AttentionSignals() {
  const count = useAttentionCount()
  useAttentionTitle(count)
  useAttentionFavicon(count)
  useAttentionNotifications()
  return null
}
