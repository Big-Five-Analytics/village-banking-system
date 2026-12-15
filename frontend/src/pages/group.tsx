import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { useState } from 'react'
import { Link, useParams } from 'react-router-dom'

import { api, newKey } from '../api/client'
import type { Cycle, Group, MemberPosition, MembershipRequest, Obligation, Payment } from '../api/types'
import { Icon, Icons } from '../components/icons'
import { ErrorNote, Field, Loading, StatusPill, TextField, TopBar, fieldError, formatDate } from '../components/ui'
import { formatMoney, parseAmount } from '../lib/money'
import { DeclarePrompt } from './declarations'
import { AppTopBarActions, GroupTabs } from './shell'
import { rolesLabel } from './groups'

/** Permissions that make someone part of the committee, who gets the Manage tab. */
const OFFICER_PERMS = ['manage_rules', 'manage_cycles', 'verify_payments', 'approve_loans', 'record_disbursements',
  'assess_interest', 'prepare_shareout', 'approve_shareout', 'record_shareout_payments']

export function isOfficer(group: Group | undefined): boolean {
  return Boolean(group?.my_permissions.some((p) => OFFICER_PERMS.includes(p)))
}

export function useGroupId(): string {
  return useParams<{ groupId: string }>().groupId!
}

export function useGroup(groupId: string) {
  return useQuery({ queryKey: ['groups', groupId], queryFn: () => api<Group>(`/groups/${groupId}/`) })
}

/** The cycle members care about now: the active (or closing) one, else the newest. */
export function useCurrentCycle(groupId: string) {
  return useQuery({
    queryKey: ['cycles', groupId, 'current'],
    queryFn: async () => {
      const cycles = await api<Cycle[]>(`/groups/${groupId}/cycles/`)
      const current = cycles.find((c) => c.status === 'active' || c.status === 'closing') ?? cycles[0]
      return current ? api<Cycle>(`/groups/${groupId}/cycles/${current.id}/`) : null
    },
  })
}

export function GroupFrame({ groupId, title, back = '/', children }: { groupId: string; title?: string; back?: string; children: React.ReactNode }) {
  const group = useGroup(groupId)
  return (
    <div className="app">
      <TopBar title={title ?? group.data?.name ?? 'Group'} back={back} right={<AppTopBarActions />} />
      <main className="page">
        <ErrorNote error={group.error} />
        {group.data?.status && group.data.status !== 'active' && (
          <div className="notice">This group is {group.data.status}. Records can be viewed but not changed.</div>
        )}
        {children}
      </main>
      <GroupTabs groupId={groupId} showManage={isOfficer(group.data)} />
    </div>
  )
}

const SAVINGS_POLICY: Record<string, string> = {
  fixed: 'Fixed amount each period', minimum: 'At least a minimum each period', variable: 'Amount declared each period',
}

function JoinCycle({ groupId, cycle }: { groupId: string; cycle: Cycle }) {
  const queryClient = useQueryClient()
  const [accepted, setAccepted] = useState(false)
  const join = useMutation({
    mutationFn: () => api(`/groups/${groupId}/cycles/${cycle.id}/accept-rules/`, { body: { accept: true } }),
    onSuccess: () => queryClient.invalidateQueries({ queryKey: ['cycles', groupId] }),
  })
  const c = cycle.configuration as Record<string, string | number>
  return (
    <div className="card">
      <h2>Join {cycle.name}</h2>
      <p>Read the rules for this cycle (version {cycle.rule_version_number}) and accept them to take part.</p>
      <ul>
        <li>{cycle.periods.length} periods, {formatDate(cycle.start_date)} to {formatDate(cycle.end_date)}</li>
        <li>{SAVINGS_POLICY[String(c.savings_policy)] ?? String(c.savings_policy)}
          {c.savings_amount && c.savings_policy !== 'variable' ? `: ${formatMoney(String(c.savings_amount))}` : ''}</li>
        {c.model_type === 'pooled_lending' && <li>Loans charge {String(c.interest_rate_percent)}% interest per period</li>}
      </ul>
      <ErrorNote error={join.error} />
      <label className="check">
        <input type="checkbox" checked={accepted} onChange={(e) => setAccepted(e.target.checked)} />
        <span>I accept the rules of this cycle.</span>
      </label>
      <button className="btn block" disabled={!accepted || join.isPending} onClick={() => join.mutate()}>Join the cycle</button>
    </div>
  )
}

const OBLIGATION_LABEL: Record<string, string> = { pending: 'to pay', partially_paid: 'part paid', overdue: 'overdue' }

function MySummary({ groupId, cycle }: { groupId: string; cycle: Cycle }) {
  const base = `/groups/${groupId}/cycles/${cycle.id}`
  const summary = useQuery({ queryKey: ['summary', cycle.id], queryFn: () => api<MemberPosition>(`${base}/my-summary/`) })
  const obligations = useQuery({ queryKey: ['obligations', cycle.id, 'mine'], queryFn: () => api<Obligation[]>(`${base}/obligations/?mine=true`) })
  const open = (obligations.data ?? []).filter((o) => o.status !== 'paid' && o.status !== 'nothing_due')
  const owed = summary.data && (Number(summary.data.outstanding_principal) > 0 || Number(summary.data.outstanding_interest) > 0)

  return (
    <>
      <ErrorNote error={summary.error ?? obligations.error} />
      {summary.isLoading && <Loading />}
      {summary.data && (
        <div className="stack" style={{ marginBottom: '1rem' }}>
          <div className="stat hero">
            <div className="label">My verified savings</div>
            <div className="value">{formatMoney(summary.data.verified_savings)}</div>
          </div>
          {owed && (
            <div className="grid-2">
              <div className="stat">
                <div className="label">Loan still owed</div>
                <div className="value">{formatMoney(summary.data.outstanding_principal)}</div>
              </div>
              <div className="stat">
                <div className="label">Interest owed</div>
                <div className="value">{formatMoney(summary.data.outstanding_interest)}</div>
              </div>
            </div>
          )}
          {summary.data.pending_payments > 0 && (
            <div className="notice info">
              {summary.data.pending_payments === 1 ? '1 payment is' : `${summary.data.pending_payments} payments are`} waiting for the treasurer to verify.
            </div>
          )}
        </div>
      )}

      <DeclarePrompt groupId={groupId} cycle={cycle} />

      <div className="card">
        <div className="split">
          <h2>What I owe</h2>
          <Link to={`/groups/${groupId}/pay`} className="small">Record a payment</Link>
        </div>
        {obligations.data && open.length === 0 && <p className="muted">Nothing due right now.</p>}
        <ul className="list">
          {open.map((o) => (
            <li key={o.id} className="split" style={{ padding: '0.6rem 0' }}>
              <div>
                <div>Period {o.period_number} savings</div>
                <div className="muted small">Due {formatDate(o.due_date)}</div>
              </div>
              <div style={{ textAlign: 'right' }}>
                <div className="amount">{formatMoney(o.balance)}</div>
                <StatusPill status={o.status} label={OBLIGATION_LABEL[o.status]} />
              </div>
            </li>
          ))}
        </ul>
      </div>

      <div className="card flush">
        <ul className="list">
          {cycle.configuration.model_type === 'pooled_lending' && (
            <li>
              <Link to={`/groups/${groupId}/loans`} className="task-link">
                <span className="icon-tile"><Icon icon={Icons.loan} /></span>
                <span className="row-main"><span className="row-title">My loans</span></span>
                <Icon icon={Icons.chevron} size={20} className="muted" />
              </Link>
            </li>
          )}
          {(cycle.status === 'closing' || cycle.status === 'completed') && (
            <li>
              <Link to={`/groups/${groupId}/shareout`} className="task-link">
                <span className="icon-tile"><Icon icon={Icons.shareout} /></span>
                <span className="row-main"><span className="row-title">My share-out</span></span>
                <Icon icon={Icons.chevron} size={20} className="muted" />
              </Link>
            </li>
          )}
        </ul>
      </div>
    </>
  )
}

export function GroupHomePage() {
  const groupId = useGroupId()
  const group = useGroup(groupId)
  const cycle = useCurrentCycle(groupId)
  const c = cycle.data

  return (
    <GroupFrame groupId={groupId}>
      {group.data && <p className="muted small">You are: {rolesLabel(group.data.my_roles)}</p>}
      {cycle.isLoading && <Loading />}
      <ErrorNote error={cycle.error} />
      {cycle.isSuccess && !c && (
        <div className="card empty">
          <p>This group has no savings cycle yet.</p>
          <p className="small">The committee publishes the group's rules and starts a cycle. You will be notified when it opens.</p>
        </div>
      )}
      {c && (
        <div className="split" style={{ marginBottom: '0.75rem' }}>
          <div>
            <h2 style={{ margin: 0 }}>{c.name}</h2>
            <div className="muted small">{formatDate(c.start_date)} – {formatDate(c.end_date)}</div>
          </div>
          <StatusPill status={c.status} />
        </div>
      )}
      {c && c.joined === false && (c.status === 'active' || c.status === 'draft') && <JoinCycle groupId={groupId} cycle={c} />}
      {c && c.joined && <MySummary groupId={groupId} cycle={c} />}
    </GroupFrame>
  )
}

// --- Payments -------------------------------------------------------------------------------------

export const PROVIDERS = [
  ['mtn_momo', 'MTN Mobile Money'], ['airtel_money', 'Airtel Money'], ['zamtel_kwacha', 'Zamtel Kwacha'],
  ['bank_transfer', 'Bank transfer'], ['cash', 'Cash'], ['other', 'Other'],
] as const

const PAYMENT_FIELDS = ['amount', 'payment_date', 'provider_reference', 'evidence']
const EVIDENCE_TYPES ='image/jpeg,image/png,application/pdf'
const MAX_EVIDENCE_BYTES = 5 * 1024 * 1024

export function today(): string {
  const d = new Date()
  return `${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, '0')}-${String(d.getDate()).padStart(2, '0')}`
}

export function PayPage() {
  const groupId = useGroupId()
  const cycle = useCurrentCycle(groupId)
  const queryClient = useQueryClient()
  const c = cycle.data
  const base = c ? `/groups/${groupId}/cycles/${c.id}` : ''
  const payments = useQuery({
    queryKey: ['payments', c?.id, 'mine'],
    queryFn: () => api<Payment[]>(`${base}/payments/?mine=true`),
    enabled: Boolean(c?.joined),
  })

  const [form, setForm] = useState({ provider: 'mtn_momo', amount: '', payment_date: today(), provider_reference: '', note: '' })
  const [evidence, setEvidence] = useState<File | null>(null)
  const [localError, setLocalError] = useState<string | null>(null)
  // One key per payment the member is entering: a retry after a dropped connection cannot record it twice.
  const [key, setKey] = useState(newKey)
  const submit = useMutation({
    mutationFn: (amount: string) => {
      const body = new FormData()
      Object.entries({ ...form, amount }).forEach(([k, v]) => body.append(k, v))
      if (evidence) body.append('evidence', evidence)
      return api<Payment>(`${base}/payments/`, { body, idempotencyKey: key })
    },
    onSuccess: () => {
      setForm({ ...form, amount: '', provider_reference: '', note: '' })
      setEvidence(null)
      setKey(newKey())
      queryClient.invalidateQueries({ queryKey: ['payments'] })
      queryClient.invalidateQueries({ queryKey: ['summary'] })
    },
  })
  const set = (name: keyof typeof form) => (e: { target: { value: string } }) => {
    submit.reset()
    setForm({ ...form, [name]: e.target.value })
  }

  const send = () => {
    const amount = parseAmount(form.amount)
    if (!amount) return setLocalError('Enter an amount like 150 or 150.50')
    if (evidence && evidence.size > MAX_EVIDENCE_BYTES) return setLocalError('The receipt must be 5 MB or smaller')
    setLocalError(null)
    submit.mutate(amount)
  }

  return (
    <GroupFrame groupId={groupId} title="Record a payment">
      {cycle.isLoading && <Loading />}
      {cycle.isSuccess && (!c || !c.joined) && <div className="card empty">Join the group's current cycle to record payments.</div>}
      {c?.joined && (
        <>
          <form className="card" onSubmit={(e) => { e.preventDefault(); send() }} noValidate>
            <p className="muted small">
              VillageCycle records payments you made by mobile money, bank or cash. It does not move money. The treasurer checks each payment before it counts.
            </p>
            {submit.isSuccess && <div className="notice info">Payment sent for verification. You will be notified when the treasurer checks it.</div>}
            <ErrorNote error={localError ?? (PAYMENT_FIELDS.some((f) => fieldError(submit.error, f)) ? null : submit.error)} />
            <Field label="How did you pay?">
              <select value={form.provider} onChange={set('provider')}>
                {PROVIDERS.map(([value, label]) => <option key={value} value={value}>{label}</option>)}
              </select>
            </Field>
            <TextField label="Amount (K)" inputMode="decimal" required value={form.amount} onChange={set('amount')} error={fieldError(submit.error, 'amount')} />
            <TextField label="Date paid" type="date" max={today()} required value={form.payment_date} onChange={set('payment_date')}
              error={fieldError(submit.error, 'payment_date')} />
            {form.provider !== 'cash' && (
              <TextField label="Transaction reference" required hint="From the confirmation SMS or receipt, e.g. MP240615.1234.A12345"
                value={form.provider_reference} onChange={set('provider_reference')} error={fieldError(submit.error, 'provider_reference')} />
            )}
            <Field label="Receipt or screenshot (optional)" hint="JPEG, PNG or PDF, up to 5 MB" error={fieldError(submit.error, 'evidence')}>
              <input type="file" accept={EVIDENCE_TYPES} onChange={(e) => setEvidence(e.target.files?.[0] ?? null)} />
            </Field>
            <Field label="Note (optional)">
              <textarea value={form.note} onChange={set('note')} maxLength={500} />
            </Field>
            <button className="btn block" disabled={submit.isPending}>{submit.isPending ? 'Sending…' : 'Send for verification'}</button>
          </form>

          <div className="card">
            <h2>My payments</h2>
            {payments.isLoading && <Loading />}
            {payments.data?.length === 0 && <p className="muted">No payments recorded in this cycle yet.</p>}
            <ul className="list">
              {(payments.data ?? []).map((p) => (
                <li key={p.id} className="split" style={{ padding: '0.6rem 0' }}>
                  <div>
                    <div className="amount">{formatMoney(p.amount)}</div>
                    <div className="muted small">
                      {formatDate(p.payment_date)}{p.provider_reference && ` · ${p.provider_reference}`}
                    </div>
                    {p.rejection_reason && <div className="small" style={{ color: 'var(--danger)' }}>{p.rejection_reason}</div>}
                  </div>
                  <StatusPill status={p.status} />
                </li>
              ))}
            </ul>
          </div>
        </>
      )}
    </GroupFrame>
  )
}

// --- Members --------------------------------------------------------------------------------------

interface Member {
  membership_id: string
  full_name: string
  phone: string | null
  roles: string[]
}

interface Invitation {
  id: string
  code?: string
  hint: string
  expires_at: string | null
}

export function MembersPage() {
  const groupId = useGroupId()
  const group = useGroup(groupId)
  const queryClient = useQueryClient()
  const perms = new Set(group.data?.my_permissions ?? [])
  const members = useQuery({ queryKey: ['members', groupId], queryFn: () => api<Member[]>(`/groups/${groupId}/members/`) })
  const requests = useQuery({
    queryKey: ['membership-requests', groupId],
    queryFn: () => api<MembershipRequest[]>(`/groups/${groupId}/membership-requests/`),
    enabled: perms.has('review_membership'),
  })
  const [invitation, setInvitation] = useState<Invitation | null>(null)
  const invite = useMutation({
    mutationFn: () => api<Invitation>(`/groups/${groupId}/invitations/`, { body: {} }),
    onSuccess: setInvitation,
  })
  const decide = useMutation({
    mutationFn: ({ id, approve }: { id: string; approve: boolean }) =>
      api(`/groups/${groupId}/membership-requests/${id}/${approve ? 'approve' : 'reject'}/`, { body: { reason: '' } }),
    onSuccess: () => {
      queryClient.invalidateQueries({ queryKey: ['membership-requests', groupId] })
      queryClient.invalidateQueries({ queryKey: ['members', groupId] })
    },
  })

  return (
    <GroupFrame groupId={groupId} title="Members">
      {perms.has('manage_invitations') && (
        <div className="card">
          <h2>Invite someone</h2>
          <p className="muted small">Each code is shown once. Share it only with the person you are inviting.</p>
          <ErrorNote error={invite.error} />
          {invitation?.code && (
            <div className="notice info">
              Invitation code: <strong style={{ fontSize: '1.2rem', letterSpacing: '0.08em' }}>{invitation.code}</strong>
            </div>
          )}
          <button className="btn secondary" disabled={invite.isPending} onClick={() => invite.mutate()}>
            <Icon icon={Icons.invite} size={20} />Create an invitation code
          </button>
        </div>
      )}

      {perms.has('review_membership') && (requests.data?.length ?? 0) > 0 && (
        <div className="card">
          <h2>Waiting to join</h2>
          <ErrorNote error={decide.error} />
          <ul className="list">
            {requests.data!.map((r) => (
              <li key={r.id} style={{ padding: '0.6rem 0' }}>
                <div className="row-title">{r.applicant_name}</div>
                <div className="muted small">Asked {formatDate(r.created_at)}</div>
                <div className="actions" style={{ marginTop: '0.5rem' }}>
                  <button className="btn" disabled={decide.isPending} onClick={() => decide.mutate({ id: r.id, approve: true })}>Approve</button>
                  <button className="btn danger" disabled={decide.isPending} onClick={() => decide.mutate({ id: r.id, approve: false })}>Decline</button>
                </div>
              </li>
            ))}
          </ul>
        </div>
      )}

      <div className="card flush">
        {members.isLoading && <Loading />}
        <ErrorNote error={members.error} />
        <ul className="list">
          {(members.data ?? []).map((m) => (
            <li key={m.membership_id} className="row-link">
              <div className="row-main">
                <div className="row-title">{m.full_name}</div>
                <div className="muted small">{rolesLabel(m.roles)}{m.phone && ` · ${m.phone}`}</div>
              </div>
            </li>
          ))}
        </ul>
      </div>
    </GroupFrame>
  )
}
