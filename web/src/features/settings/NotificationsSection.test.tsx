import { act, screen } from '@testing-library/react'
import { afterEach, describe, expect, it, vi } from 'vitest'
import { renderApp } from '@/features/repos/testUtils'
import { NotificationsSection } from './NotificationsSection'

afterEach(() => { vi.unstubAllGlobals() })

describe('NotificationsSection', () => {
  it('reads the permission again when the window gets focus', async () => {
    const fake = { permission: 'denied' as NotificationPermission, requestPermission: vi.fn() }
    vi.stubGlobal('Notification', fake)
    renderApp(<NotificationsSection />)
    expect(await screen.findByTestId('notifications-note')).toHaveAttribute('data-permission', 'denied')
    fake.permission = 'default' // the owner allowed it in the browser settings
    act(() => { window.dispatchEvent(new Event('focus')) })
    expect(screen.getByTestId('notifications-note')).toHaveAttribute('data-permission', 'default')
  })
})
