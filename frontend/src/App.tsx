import { Navigate, Outlet, Route, Routes } from 'react-router-dom'

import { useAuth } from './auth/AuthContext'
import { ErrorNote, Loading } from './components/ui'
import { LegalUpdatePage, RegisterPage, ResetPasswordPage, SignInPage, VerifyPhonePage } from './pages/auth'
import { ChatPage } from './pages/chat'
import { GroupHomePage, MembersPage, PayPage } from './pages/group'
import { CreateGroupPage, GroupsPage, JoinGroupPage } from './pages/groups'
import { NotificationsPage, SettingsPage } from './pages/notifications'
import { NotificationsLive } from './pages/shell'

/** Pages for people who are not signed in. A signed-in visitor goes to their groups. */
function PublicOnly() {
  const { state } = useAuth()
  if (state.status === 'loading') return <Loading />
  if (state.status === 'signed_in') return <Navigate to="/" replace />
  return <Outlet />
}

/** Everything else needs a session, and the current Terms and Privacy Notice accepted (FR-PRIV-002). */
function SignedIn() {
  const { state, refresh } = useAuth()
  if (state.status === 'loading') return <Loading label="Opening VillageCycle…" />
  if (state.status === 'offline') {
    return (
      <main className="page narrow">
        <ErrorNote error={state.error} />
        <button className="btn block" onClick={() => void refresh()}>Try again</button>
      </main>
    )
  }
  if (state.status === 'signed_out') return <Navigate to="/signin" replace />
  if (state.termsRequired) return <LegalUpdatePage />
  return (
    <NotificationsLive>
      <Outlet />
    </NotificationsLive>
  )
}

export default function App() {
  return (
    <Routes>
      <Route element={<PublicOnly />}>
        <Route path="/signin" element={<SignInPage />} />
        <Route path="/register" element={<RegisterPage />} />
        <Route path="/reset-password" element={<ResetPasswordPage />} />
      </Route>
      <Route element={<SignedIn />}>
        <Route path="/" element={<GroupsPage />} />
        <Route path="/verify-phone" element={<VerifyPhonePage />} />
        <Route path="/groups/new" element={<CreateGroupPage />} />
        <Route path="/join" element={<JoinGroupPage />} />
        <Route path="/groups/:groupId" element={<GroupHomePage />} />
        <Route path="/groups/:groupId/pay" element={<PayPage />} />
        <Route path="/groups/:groupId/chat" element={<ChatPage />} />
        <Route path="/groups/:groupId/members" element={<MembersPage />} />
        <Route path="/notifications" element={<NotificationsPage />} />
        <Route path="/settings" element={<SettingsPage />} />
      </Route>
      <Route path="*" element={<Navigate to="/" replace />} />
    </Routes>
  )
}
