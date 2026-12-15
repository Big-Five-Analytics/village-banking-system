import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { useEffect } from 'react'
import { useNavigate } from 'react-router-dom'

import { api } from '../api/client'
import type { AppNotification, NotificationPreference } from '../api/types'
import { useAuth, useUser } from '../auth/AuthContext'
import { CATEGORY_ICONS, Icon, Icons } from '../components/icons'
import { ErrorNote, Loading, TopBar, formatDate, formatTime } from '../components/ui'
import { setThemeChoice, useThemeChoice, type ThemeChoice } from '../lib/theme'
import { useLiveNotifications } from './shell'

const THEME_OPTIONS: [ThemeChoice, string, typeof Icons.phone][] = [
  ['system', 'Match my phone', Icons.phone],
  ['light', 'Light', Icons.light],
  ['dark', 'Dark', Icons.dark],
]

function AppearanceCard() {
  const choice = useThemeChoice()
  return (
    <fieldset className="card" style={{ margin: '0 0 1rem' }}>
      <legend className="visually-hidden">Appearance</legend>
      <h2 aria-hidden="true">Appearance</h2>
      <div className="segmented" role="radiogroup" aria-label="Appearance">
        {THEME_OPTIONS.map(([value, label, icon]) => (
          <label key={value} className={choice === value ? 'selected' : ''}>
            <input type="radio" name="theme" value={value} checked={choice === value} onChange={() => setThemeChoice(value)} className="visually-hidden" />
            <Icon icon={icon} size={20} />
            <span>{label}</span>
          </label>
        ))}
      </div>
      <p className="muted small" style={{ margin: '0.6rem 0 0' }}>Dark is easier on the eyes at night and uses less battery on many phones. Saved on this device only.</p>
    </fieldset>
  )
}

interface NotificationList {
  unread_count: number
  notifications: AppNotification[]
}

function destination(n: AppNotification): string | null {
  if (!n.group_id) return null
  const base = `/groups/${n.group_id}`
  if (n.category === 'chat' || n.category === 'announcement' || n.category === 'moderation') return `${base}/chat`
  if (n.category === 'payment' || n.category === 'contribution') return `${base}/pay`
  if (n.category === 'membership' && n.event_type === 'membership_request.submitted') return `${base}/members`
  return base
}

function when(iso: string): string {
  const d = new Date(iso)
  return d.toDateString() === new Date().toDateString() ? formatTime(iso) : formatDate(iso)
}

export function NotificationsPage() {
  const navigate = useNavigate()
  const queryClient = useQueryClient()
  const { setUnread } = useLiveNotifications()
  const list = useQuery({ queryKey: ['notifications'], queryFn: () => api<NotificationList>('/notifications/?limit=100') })
  const markRead = useMutation({
    mutationFn: (body: { ids: string[] } | { all: true }) => api<{ unread_count: number }>('/notifications/read/', { body }),
    onSuccess: (result) => {
      setUnread(result.unread_count)
      queryClient.invalidateQueries({ queryKey: ['notifications'] })
    },
  })

  useEffect(() => {
    if (list.data) setUnread(list.data.unread_count)
  }, [list.data, setUnread])

  const open = (n: AppNotification) => {
    if (!n.read) markRead.mutate({ ids: [n.id] })
    const to = destination(n)
    if (to) navigate(to)
  }

  return (
    <div className="app">
      <TopBar title="Notifications" back="/" />
      <main className="page narrow">
        {(list.data?.unread_count ?? 0) > 0 && (
          <div className="actions" style={{ marginTop: 0, marginBottom: '0.75rem', justifyContent: 'flex-end' }}>
            <button className="btn link" onClick={() => markRead.mutate({ all: true })}>Mark all as read</button>
          </div>
        )}
        <ErrorNote error={list.error ?? markRead.error} />
        {list.isLoading && <Loading />}
        {list.data?.notifications.length === 0 && <div className="card empty">Nothing here yet.</div>}
        {list.data && list.data.notifications.length > 0 && (
          <div className="card flush">
            <ul className="list">
              {list.data.notifications.map((n) => (
                <li key={n.id}>
                  <button className="row-link" style={{ width: '100%', border: 0, background: n.read ? 'transparent' : 'var(--green-soft)', textAlign: 'left', cursor: 'pointer' }}
                    onClick={() => open(n)}>
                    <span className="icon-tile"><Icon icon={CATEGORY_ICONS[n.category] ?? Icons.bell} /></span>
                    <span className="row-main">
                      <span className="row-title" style={{ display: 'block', fontWeight: n.read ? 500 : 700 }}>{n.title}</span>
                      {n.body && <span className="small" style={{ display: 'block' }}>{n.body}</span>}
                      <span className="muted small">{when(n.updated_at)}</span>
                    </span>
                    {!n.read && <span className="visually-hidden">Unread</span>}
                  </button>
                </li>
              ))}
            </ul>
          </div>
        )}
      </main>
    </div>
  )
}

const CATEGORY_LABEL: Record<string, string> = {
  account: 'My account', membership: 'Membership', contribution: 'Savings reminders', payment: 'Payments',
  loan: 'Loans', shareout: 'Share-out', announcement: 'Announcements', moderation: 'Chat reports', chat: 'Chat messages',
}

export function SettingsPage() {
  const user = useUser()
  const { signOut } = useAuth()
  const navigate = useNavigate()
  const queryClient = useQueryClient()
  const prefs = useQuery({ queryKey: ['preferences'], queryFn: () => api<NotificationPreference[]>('/notifications/preferences/') })
  const save = useMutation({
    mutationFn: (change: Partial<NotificationPreference> & { category: string }) =>
      api<NotificationPreference[]>('/notifications/preferences/', { method: 'PUT', body: [change] }),
    onSuccess: (data) => queryClient.setQueryData(['preferences'], data),
  })
  const leave = async (everywhere: boolean) => {
    if (everywhere && !window.confirm('Sign out on every phone and computer, including this one?')) return
    await signOut(everywhere)
    navigate('/signin')
  }

  return (
    <div className="app">
      <TopBar title="Settings" back="/" />
      <main className="page narrow">
        <div className="card">
          <h2>{user.full_name}</h2>
          <p className="muted" style={{ margin: 0 }}>{user.phone} · {user.phone_verified ? 'verified' : 'not verified'}</p>
        </div>

        <AppearanceCard />

        <div className="card">
          <h2>Notifications</h2>
          <p className="muted small">Notices about your money and membership always appear in the app. You can also get them by SMS. Chat is never sent by SMS.</p>
          <ErrorNote error={prefs.error ?? save.error} />
          {prefs.isLoading && <Loading />}
          <table style={{ width: '100%', borderCollapse: 'collapse' }}>
            <thead>
              <tr className="small muted">
                <th style={{ textAlign: 'left', fontWeight: 500 }}></th>
                <th style={{ fontWeight: 500 }}>In app</th>
                <th style={{ fontWeight: 500 }}>SMS</th>
              </tr>
            </thead>
            <tbody>
              {(prefs.data ?? []).map((p) => (
                <tr key={p.category} style={{ borderTop: '1px solid var(--line)' }}>
                  <td style={{ padding: '0.6rem 0' }}>{CATEGORY_LABEL[p.category] ?? p.category}</td>
                  <td style={{ textAlign: 'center' }}>
                    <input type="checkbox" aria-label={`${CATEGORY_LABEL[p.category]} in app`} checked={p.in_app} disabled={p.mandatory || save.isPending}
                      onChange={(e) => save.mutate({ category: p.category, in_app: e.target.checked })} style={{ width: 22, height: 22 }} />
                  </td>
                  <td style={{ textAlign: 'center' }}>
                    {p.sms_available ? (
                      <input type="checkbox" aria-label={`${CATEGORY_LABEL[p.category]} by SMS`} checked={p.sms} disabled={save.isPending}
                        onChange={(e) => save.mutate({ category: p.category, sms: e.target.checked })} style={{ width: 22, height: 22 }} />
                    ) : <span className="muted small">—</span>}
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>

        <div className="card stack">
          <button className="btn secondary block" onClick={() => leave(false)}><Icon icon={Icons.signOut} size={20} />Sign out</button>
          <button className="btn danger block" onClick={() => leave(true)}>Sign out on every device</button>
          <p className="muted small" style={{ margin: 0 }}>Use this if you lost a phone or think someone else knows your password.</p>
        </div>
      </main>
    </div>
  )
}
