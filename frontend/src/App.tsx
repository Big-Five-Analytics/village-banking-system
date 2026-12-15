import { useEffect } from 'react'
import { Navigate, Outlet, Route, Routes, useLocation } from 'react-router-dom'

import { useAuth } from './auth/AuthContext'
import { ErrorNote, Loading } from './components/ui'
import { LegalUpdatePage, RegisterPage, ResetPasswordPage, SignInPage, VerifyPhonePage } from './pages/auth'
import { ChatPage } from './pages/chat'
import { DeclarePage, ManageDeclarationsPage } from './pages/declarations'
import { GroupHomePage, MembersPage, PayPage } from './pages/group'
import { ManageLoansPage, MyLoansPage } from './pages/loans'
import { ManageCyclePage, ManageHomePage } from './pages/manage'
import { ReviewPaymentsPage } from './pages/review'
import { ShareOutPage } from './pages/shareout'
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

/** A new page starts at the top, as on any website; the browser restores position on Back. */
function ScrollToTop() {
  const { pathname } = useLocation()
  // Braces matter: newer browsers return a Promise from scrollTo, and an effect may only return a clean-up function.
  useEffect(() => {
    window.scrollTo(0, 0)
  }, [pathname])
  return null
}

export default function App() {
  return (
    <>
    <ScrollToTop />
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
        <Route path="/groups/:groupId/loans" element={<MyLoansPage />} />
        <Route path="/groups/:groupId/declare" element={<DeclarePage />} />
        <Route path="/groups/:groupId/manage/declarations" element={<ManageDeclarationsPage />} />
        <Route path="/groups/:groupId/shareout" element={<ShareOutPage />} />
        <Route path="/groups/:groupId/manage" element={<ManageHomePage />} />
        <Route path="/groups/:groupId/manage/payments" element={<ReviewPaymentsPage />} />
        <Route path="/groups/:groupId/manage/loans" element={<ManageLoansPage />} />
        <Route path="/groups/:groupId/manage/cycle" element={<ManageCyclePage />} />
        <Route path="/notifications" element={<NotificationsPage />} />
        <Route path="/settings" element={<SettingsPage />} />
      </Route>
      <Route path="*" element={<Navigate to="/" replace />} />
    </Routes>
    </>
  )
}
