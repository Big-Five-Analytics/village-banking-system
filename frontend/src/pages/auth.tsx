import { useMutation, useQuery } from '@tanstack/react-query'
import { useState, type FormEvent } from 'react'
import { Link, Navigate, useNavigate } from 'react-router-dom'

import { api } from '../api/client'
import type { LegalDocument, User } from '../api/types'
import { useAuth } from '../auth/AuthContext'
import { ErrorNote, Loading, TextField, TopBar, fieldError } from '../components/ui'

const PHONE_HINT = 'Your mobile number, e.g. 0971234567'

function Hero() {
  return (
    <div className="welcome-hero">
      <img src="/icon.svg" alt="" />
      <h1>VillageCycle</h1>
      <p>Your savings group's records, loans, share-out and chat, in one place.</p>
    </div>
  )
}

export function SignInPage() {
  const { signIn } = useAuth()
  const navigate = useNavigate()
  const [phone, setPhone] = useState('')
  const [password, setPassword] = useState('')
  const login = useMutation({ mutationFn: () => signIn(phone, password), onSuccess: () => navigate('/') })

  const submit = (e: FormEvent) => {
    e.preventDefault()
    login.mutate()
  }

  return (
    <div className="app">
      <Hero />
      <main className="page narrow">
        <form onSubmit={submit} className="card" noValidate>
          <h2>Sign in</h2>
          <ErrorNote error={login.error} />
          <TextField label="Phone number" type="tel" inputMode="tel" autoComplete="tel" required hint={PHONE_HINT}
            value={phone} onChange={(e) => setPhone(e.target.value)} error={fieldError(login.error, 'phone')} />
          <TextField label="Password" type="password" autoComplete="current-password" required
            value={password} onChange={(e) => setPassword(e.target.value)} error={fieldError(login.error, 'password')} />
          <button className="btn block" disabled={login.isPending}>{login.isPending ? 'Signing in…' : 'Sign in'}</button>
          <div className="actions">
            <Link to="/reset-password">Forgot password?</Link>
          </div>
        </form>
        <p className="muted" style={{ textAlign: 'center' }}>
          New to VillageCycle? <Link to="/register">Create an account</Link>
        </p>
      </main>
    </div>
  )
}

function LegalDocuments({ docs }: { docs: LegalDocument[] }) {
  return (
    <div className="stack">
      {docs.map((doc) => (
        <details key={doc.id}>
          <summary>
            <strong>{doc.title}</strong> <span className="muted small">version {doc.version}</span>
          </summary>
          <div className="legal-body">{doc.body}</div>
        </details>
      ))}
    </div>
  )
}

export function RegisterPage() {
  const { setUser, refresh } = useAuth()
  const navigate = useNavigate()
  const docs = useQuery({ queryKey: ['legal'], queryFn: () => api<LegalDocument[]>('/legal/current/') })
  const [form, setForm] = useState({ full_name: '', phone: '', email: '', password: '' })
  const [accepted, setAccepted] = useState(false)
  const register = useMutation({
    mutationFn: () => api<User>('/auth/register/', {
      body: { ...form, accepted_document_ids: (docs.data ?? []).map((d) => d.id) },
    }),
    onSuccess: async (user) => {
      setUser(user)
      await refresh()
      navigate('/verify-phone')
    },
  })
  const set = (name: keyof typeof form) => (e: { target: { value: string } }) => setForm({ ...form, [name]: e.target.value })

  const submit = (e: FormEvent) => {
    e.preventDefault()
    if (accepted) register.mutate()
  }

  return (
    <div className="app">
      <TopBar title="Create an account" back="/signin" />
      <main className="page narrow">
        <form onSubmit={submit} className="card" noValidate>
          <ErrorNote error={register.error && !fieldError(register.error, 'phone') ? register.error : null} />
          <TextField label="Full name" autoComplete="name" required value={form.full_name} onChange={set('full_name')}
            error={fieldError(register.error, 'full_name')} />
          <TextField label="Phone number" type="tel" inputMode="tel" autoComplete="tel" required hint={`${PHONE_HINT}. We will send you a code by SMS.`}
            value={form.phone} onChange={set('phone')} error={fieldError(register.error, 'phone')} />
          <TextField label="Email (optional)" type="email" autoComplete="email" value={form.email} onChange={set('email')}
            error={fieldError(register.error, 'email')} />
          <TextField label="Password" type="password" autoComplete="new-password" required
            hint="At least 8 characters. Avoid common words and your name."
            value={form.password} onChange={set('password')} error={fieldError(register.error, 'password') ?? fieldError(register.error, 'non_field_errors')} />

          <h3>Terms and privacy</h3>
          {docs.isLoading && <Loading />}
          <ErrorNote error={docs.error} />
          {docs.data && <LegalDocuments docs={docs.data} />}
          <label className="check" style={{ marginTop: '1rem' }}>
            <input type="checkbox" checked={accepted} onChange={(e) => setAccepted(e.target.checked)} />
            <span>I have read and accept the Terms of Use and the Privacy Notice.</span>
          </label>
          <button className="btn block" disabled={!accepted || !docs.data || register.isPending}>
            {register.isPending ? 'Creating account…' : 'Create account'}
          </button>
        </form>
      </main>
    </div>
  )
}

export function VerifyPhonePage() {
  const { state, setUser } = useAuth()
  const navigate = useNavigate()
  const [code, setCode] = useState('')
  const [resent, setResent] = useState(false)
  const verify = useMutation({
    mutationFn: () => api<User>('/auth/phone/verify/', { body: { code } }),
    onSuccess: (user) => {
      setUser(user)
      navigate('/')
    },
  })
  const resend = useMutation({ mutationFn: () => api('/auth/phone/send-code/', { method: 'POST' }), onSuccess: () => setResent(true) })

  if (state.status !== 'signed_in') return <Navigate to="/signin" replace />
  if (state.user.phone_verified) return <Navigate to="/" replace />

  return (
    <div className="app">
      <TopBar title="Verify your phone" back="/" />
      <main className="page narrow">
        <form className="card" onSubmit={(e) => { e.preventDefault(); verify.mutate() }} noValidate>
          <p>We sent a 6-digit code by SMS to <strong>{state.user.phone}</strong>. You need a verified number to create or join a group.</p>
          <ErrorNote error={verify.error ?? resend.error} />
          {resent && <div className="notice info">A new code is on its way.</div>}
          <TextField label="Code" inputMode="numeric" autoComplete="one-time-code" maxLength={6} pattern="\d{6}" required
            value={code} onChange={(e) => setCode(e.target.value.replace(/\D/g, ''))} error={fieldError(verify.error, 'code')} />
          <button className="btn block" disabled={code.length !== 6 || verify.isPending}>Verify</button>
          <div className="actions">
            <button type="button" className="btn link" onClick={() => resend.mutate()} disabled={resend.isPending}>Send a new code</button>
            <Link to="/" className="btn link">Later</Link>
          </div>
        </form>
      </main>
    </div>
  )
}

export function ResetPasswordPage() {
  const navigate = useNavigate()
  const [step, setStep] = useState<'request' | 'confirm' | 'done'>('request')
  const [phone, setPhone] = useState('')
  const [code, setCode] = useState('')
  const [password, setPassword] = useState('')
  const request = useMutation({ mutationFn: () => api('/auth/password-reset/request/', { body: { phone } }), onSuccess: () => setStep('confirm') })
  const confirm = useMutation({
    mutationFn: () => api('/auth/password-reset/confirm/', { body: { phone, code, new_password: password } }),
    onSuccess: () => setStep('done'),
  })

  return (
    <div className="app">
      <TopBar title="Reset password" back="/signin" />
      <main className="page narrow">
        {step === 'request' && (
          <form className="card" onSubmit={(e) => { e.preventDefault(); request.mutate() }} noValidate>
            <p>Enter the phone number of your account. If it is registered, we will send a code by SMS.</p>
            <ErrorNote error={request.error} />
            <TextField label="Phone number" type="tel" inputMode="tel" autoComplete="tel" required hint={PHONE_HINT}
              value={phone} onChange={(e) => setPhone(e.target.value)} error={fieldError(request.error, 'phone')} />
            <button className="btn block" disabled={request.isPending}>Send code</button>
          </form>
        )}
        {step === 'confirm' && (
          <form className="card" onSubmit={(e) => { e.preventDefault(); confirm.mutate() }} noValidate>
            <p>If <strong>{phone}</strong> has an account, a code is on its way.</p>
            <ErrorNote error={confirm.error && !fieldError(confirm.error, 'new_password') ? confirm.error : null} />
            <TextField label="Code" inputMode="numeric" autoComplete="one-time-code" maxLength={6} required
              value={code} onChange={(e) => setCode(e.target.value.replace(/\D/g, ''))} />
            <TextField label="New password" type="password" autoComplete="new-password" required
              value={password} onChange={(e) => setPassword(e.target.value)} error={fieldError(confirm.error, 'new_password')} />
            <button className="btn block" disabled={confirm.isPending}>Set new password</button>
          </form>
        )}
        {step === 'done' && (
          <div className="card">
            <p>Your password has been changed and you have been signed out on every device.</p>
            <button className="btn block" onClick={() => navigate('/signin')}>Sign in</button>
          </div>
        )}
      </main>
    </div>
  )
}

/** Shown when the platform's Terms or Privacy Notice changed since the user last accepted them. */
export function LegalUpdatePage() {
  const { refresh, signOut } = useAuth()
  const docs = useQuery({ queryKey: ['legal', 'pending'], queryFn: () => api<LegalDocument[]>('/legal/current/') })
  const pending = (docs.data ?? []).filter((d) => d.accepted === false)
  const [accepted, setAccepted] = useState(false)
  const accept = useMutation({
    mutationFn: () => api('/legal/accept/', { body: { document_ids: pending.map((d) => d.id) } }),
    onSuccess: refresh,
  })

  return (
    <div className="app">
      <TopBar title="Updated terms" />
      <main className="page narrow">
        <div className="card">
          <p>We have updated the documents below. Please read and accept them to keep using VillageCycle.</p>
          {docs.isLoading && <Loading />}
          <ErrorNote error={docs.error ?? accept.error} />
          <LegalDocuments docs={pending} />
          <label className="check" style={{ marginTop: '1rem' }}>
            <input type="checkbox" checked={accepted} onChange={(e) => setAccepted(e.target.checked)} />
            <span>I have read and accept these documents.</span>
          </label>
          <button className="btn block" disabled={!accepted || pending.length === 0 || accept.isPending} onClick={() => accept.mutate()}>
            Accept and continue
          </button>
          <div className="actions">
            <button className="btn link" onClick={() => signOut()}>Sign out instead</button>
          </div>
        </div>
      </main>
    </div>
  )
}
