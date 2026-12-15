import { useQueryClient } from '@tanstack/react-query'
import { createContext, useCallback, useContext, useMemo, useState, type ReactNode } from 'react'
import { Link, NavLink } from 'react-router-dom'

import type { AppNotification } from '../api/types'
import { useAuth } from '../auth/AuthContext'
import { useLiveSocket, type SocketStatus } from '../lib/socket'

interface LiveNotifications {
  unread: number
  status: SocketStatus
  setUnread: (n: number) => void
}

const NotificationsContext = createContext<LiveNotifications>({ unread: 0, status: 'closed', setUnread: () => {} })

/** Categories whose notifications mean money or membership changed, so cached screens should reload. */
const REFRESH_ON: Record<string, string[][]> = {
  payment: [['summary'], ['payments'], ['obligations']],
  loan: [['summary']],
  contribution: [['obligations']],
  membership: [['groups'], ['membership-requests']],
  shareout: [['summary']],
}

/** One connection per signed-in user: unread count and new notifications arrive live. */
export function NotificationsLive({ children }: { children: ReactNode }) {
  const queryClient = useQueryClient()
  const { refresh } = useAuth()
  const [unread, setUnread] = useState(0)

  const onMessage = useCallback(
    (data: Record<string, unknown>) => {
      if (typeof data.unread_count === 'number') setUnread(data.unread_count)
      if (data.type === 'notification') {
        const n = data.notification as AppNotification
        queryClient.invalidateQueries({ queryKey: ['notifications'] })
        for (const key of REFRESH_ON[n.category] ?? []) queryClient.invalidateQueries({ queryKey: key })
      }
    },
    [queryClient],
  )
  const { status } = useLiveSocket('/ws/notifications/', {
    onMessage,
    // Signed out elsewhere ("log out everywhere", password reset): go back to sign-in.
    onEnded: () => void refresh(),
  })

  const value = useMemo(() => ({ unread, status, setUnread }), [unread, status])
  return <NotificationsContext.Provider value={value}>{children}</NotificationsContext.Provider>
}

export function useLiveNotifications() {
  return useContext(NotificationsContext)
}

export function AppTopBarActions() {
  const { unread } = useLiveNotifications()
  return (
    <>
      <Link to="/notifications" className="icon-btn" aria-label={unread ? `Notifications, ${unread} unread` : 'Notifications'}>
        <span aria-hidden>🔔</span>
        {unread > 0 && <span className="badge">{unread > 99 ? '99+' : unread}</span>}
      </Link>
      <Link to="/settings" className="icon-btn" aria-label="Settings">
        <span aria-hidden>⚙</span>
      </Link>
    </>
  )
}

export function GroupTabs({ groupId }: { groupId: string }) {
  const base = `/groups/${groupId}`
  return (
    <div className="tabs">
      <nav aria-label="Group">
        <NavLink to={base} end><span className="icon" aria-hidden>🏠</span>Home</NavLink>
        <NavLink to={`${base}/pay`}><span className="icon" aria-hidden>💳</span>Pay</NavLink>
        <NavLink to={`${base}/chat`}><span className="icon" aria-hidden>💬</span>Chat</NavLink>
        <NavLink to={`${base}/members`}><span className="icon" aria-hidden>👥</span>Members</NavLink>
      </nav>
    </div>
  )
}
