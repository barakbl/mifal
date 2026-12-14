import { useEffect, useState } from 'react'
import { Switch } from '@/components/ui/switch'
import { readPermission, setNotifyPref, useNotifyPref } from '@/features/attention/notifications'
import { describedBy, SettingRow, useFieldIds } from './fields'
import { SectionCard } from './layout'

const DENIED = 'Blocked by the browser. Click the lock icon in the address bar, set Notifications to Allow, then turn this on again.'
const UNSUPPORTED = "This browser or address doesn't support notifications (it needs localhost or https)."
const ON = 'Raised only while a mifal tab is open (there is no service worker). One per new item that needs you.'
const OFF = 'Off. Turning it on asks the browser for permission. Stored in this browser only.'

/** The switch for browser notifications. It applies at once and is not part of the settings form (no Save). */
export function NotificationsSection() {
  const f = useFieldIds()
  const pref = useNotifyPref()
  const [, rerender] = useState(0)
  const perm = readPermission()
  // the owner may allow notifications in the browser while this page is open: re-read on focus and on the permission change
  useEffect(() => {
    const again = () => rerender((n) => n + 1)
    window.addEventListener('focus', again)
    let status: PermissionStatus | null = null
    let gone = false
    try {
      void navigator.permissions?.query({ name: 'notifications' }).then((s) => {
        if (gone) return
        status = s
        s.addEventListener('change', again)
      }, () => undefined)
    } catch { /* the Permissions API may be missing */ }
    return () => {
      gone = true
      window.removeEventListener('focus', again)
      status?.removeEventListener('change', again)
    }
  }, [])
  const checked = pref && perm === 'granted'

  const change = async (on: boolean) => {
    if (!on) { setNotifyPref(false); return }
    let p = readPermission()
    if (p === 'default') {
      try { p = await Notification.requestPermission() } catch { p = readPermission() }
    }
    if (p === 'granted') setNotifyPref(true)
    rerender((n) => n + 1) // the permission may have changed: show what the browser said
  }

  const note = perm === 'denied' ? DENIED : perm === 'unsupported' ? UNSUPPORTED : checked ? ON : OFF
  return (
    <SectionCard id="notifications" title="Notifications" description="Browser notifications for things that need you.">
      <SettingRow label="Browser notifications" htmlFor={f.id} descId={f.descId} testId="row-notifications">
        <div className="flex min-h-10 items-center gap-2.5 md:min-h-9">
          <Switch
            id={f.id}
            data-testid="settings-notifications"
            aria-label="Browser notifications"
            aria-describedby={describedBy(f.descId, true, false)}
            checked={checked}
            disabled={perm === 'unsupported'}
            onCheckedChange={(on) => { void change(on) }}
          />
          <span className="text-sm text-muted-foreground">{checked ? 'On' : 'Off'}</span>
        </div>
        <p id={`${f.descId}-help`} data-testid="notifications-note" data-permission={perm} role={perm === 'denied' ? 'alert' : undefined} className="mt-1.5 text-xs leading-relaxed text-muted-foreground">{note}</p>
      </SettingRow>
    </SectionCard>
  )
}
