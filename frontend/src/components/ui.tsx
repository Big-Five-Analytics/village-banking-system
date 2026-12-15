import type { InputHTMLAttributes, ReactNode } from 'react'
import { Link } from 'react-router-dom'

import { ApiError } from '../api/client'
import { Icon, Icons } from './icons'

export function Field({
  label, hint, error, children,
}: { label: string; hint?: ReactNode; error?: string; children: ReactNode }) {
  return (
    <label className={`field${error ? ' invalid' : ''}`}>
      <span className="label">{label}</span>
      {children}
      {hint && !error && <span className="hint">{hint}</span>}
      {error && <span className="error" role="alert">{error}</span>}
    </label>
  )
}

export function TextField({
  label, hint, error, ...input
}: { label: string; hint?: ReactNode; error?: string } & InputHTMLAttributes<HTMLInputElement>) {
  return (
    <Field label={label} hint={hint} error={error}>
      <input aria-invalid={error ? true : undefined} {...input} />
    </Field>
  )
}

/** Shows the API's own message; field-level problems are shown next to their fields instead. */
export function ErrorNote({ error }: { error: unknown }) {
  if (!error) return null
  let message = 'Something went wrong. Please try again.'
  let reference: string | null = null
  if (error instanceof ApiError) {
    message = error.message
    reference = error.requestId
    const fields = error.fieldErrors
    if (error.code === 'VALIDATION_ERROR' && fields.non_field_errors) message = fields.non_field_errors
  } else if (error instanceof Error) {
    message = error.message
  } else if (typeof error === 'string') {
    message = error
  }
  return (
    <div className="notice error" role="alert">
      {message}
      {reference && <div className="small">Reference: {reference.slice(0, 8)}</div>}
    </div>
  )
}

export function fieldError(error: unknown, name: string): string | undefined {
  return error instanceof ApiError ? error.fieldErrors[name] : undefined
}

export function TopBar({ title, back, right }: { title: string; back?: string; right?: ReactNode }) {
  return (
    <header className="topbar">
      {back && (
        <Link to={back} className="icon-btn" aria-label="Back">
          <Icon icon={Icons.back} />
        </Link>
      )}
      <h1>{title}</h1>
      {right}
    </header>
  )
}

export function Loading({ label = 'Loading…' }: { label?: string }) {
  return <div className="spinner" role="status">{label}</div>
}

const STATUS_TONE: Record<string, string> = {
  verified: 'ok', paid: 'ok', active: 'ok', approved: 'ok', completed: 'ok', disbursed: 'ok',
  submitted: 'warn', pending: 'warn', due: 'warn', partial: 'warn', draft: 'warn', closing: 'warn',
  rejected: 'bad', overdue: 'bad', reversed: 'bad', withdrawn: '',
}

export function StatusPill({ status, label }: { status: string; label?: string }) {
  return <span className={`pill ${STATUS_TONE[status] ?? ''}`}>{label ?? status.replace(/_/g, ' ')}</span>
}

export function formatDate(value: string | null | undefined): string {
  if (!value) return '—'
  const date = new Date(value.length === 10 ? `${value}T00:00:00` : value)
  return date.toLocaleDateString(undefined, { day: 'numeric', month: 'short', year: 'numeric' })
}

export function formatTime(value: string): string {
  return new Date(value).toLocaleTimeString(undefined, { hour: '2-digit', minute: '2-digit' })
}
