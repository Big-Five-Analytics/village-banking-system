/** Loans: members ask and follow their loans; the committee decides, pays out and keeps track. */
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { useState } from 'react'

import { api, newKey } from '../api/client'
import type { Cycle, LendingCapacity, LoanApplication, MemberLoan } from '../api/types'
import { useUser } from '../auth/AuthContext'
import { Icon, Icons } from '../components/icons'
import { ErrorNote, Field, Figures, Loading, ReasonAction, StatusPill, TextField, fieldError, formatDate } from '../components/ui'
import { formatMoney, parseAmount, toCents } from '../lib/money'
import { GroupFrame, PROVIDERS, today, useCurrentCycle, useGroupId } from './group'
import { Section, usePerms } from './manage'

const LOAN_STATUS: Record<string, string> = {
  approved_undisbursed: 'to be paid out', active: 'active', settled: 'repaid', cancelled: 'cancelled',
}
const APPLICATION_STATUS: Record<string, string> = { submitted: 'waiting', approved: 'approved', rejected: 'declined', withdrawn: 'withdrawn' }

function lendingOn(cycle: Cycle | null | undefined): boolean {
  return cycle?.configuration.model_type === 'pooled_lending'
}

function useLoanData(groupId: string, cycle: Cycle | null | undefined, mine: boolean) {
  const base = cycle ? `/groups/${groupId}/cycles/${cycle.id}` : ''
  const enabled = Boolean(cycle && lendingOn(cycle) && cycle.status !== 'draft')
  const suffix = mine ? '?mine=true' : ''
  return {
    base,
    capacity: useQuery({ queryKey: ['capacity', cycle?.id], queryFn: () => api<LendingCapacity>(`${base}/lending-capacity/`), enabled }),
    applications: useQuery({
      queryKey: ['loan-applications', cycle?.id, mine ? 'mine' : 'all'],
      queryFn: () => api<LoanApplication[]>(`${base}/loan-applications/${suffix}`), enabled,
    }),
    loans: useQuery({ queryKey: ['loans', cycle?.id, mine ? 'mine' : 'all'], queryFn: () => api<MemberLoan[]>(`${base}/loans/${suffix}`), enabled }),
  }
}

function useRefreshLoans() {
  const queryClient = useQueryClient()
  return () => {
    for (const key of ['capacity', 'loan-applications', 'loans', 'summary']) queryClient.invalidateQueries({ queryKey: [key] })
  }
}

function LoanCard({ loan, showName = false, children }: { loan: MemberLoan; showName?: boolean; children?: React.ReactNode }) {
  const owed = toCents(loan.outstanding_principal) + toCents(loan.outstanding_interest)
  return (
    <li style={{ padding: '0.75rem 0' }}>
      <div className="split">
        <div>
          <div className="row-title">{showName ? loan.member_name : `Loan of ${formatMoney(loan.principal)}`}</div>
          <div className="muted small">
            {showName && `${formatMoney(loan.principal)} · `}{loan.term_periods} periods at {loan.interest_rate_percent}% {loan.interest_method === 'flat' ? 'flat' : 'reducing'}
            {loan.due_date && ` · due ${formatDate(loan.due_date)}`}
          </div>
        </div>
        <StatusPill status={loan.status} label={LOAN_STATUS[loan.status]} />
      </div>
      {loan.status === 'active' && (
        <Figures rows={[
          ['Still owed', formatMoney(loan.outstanding_principal)],
          ['Interest owed', formatMoney(loan.outstanding_interest)],
          ['Interest charged so far', formatMoney(loan.interest_charged)],
        ]} />
      )}
      {loan.status === 'active' && owed === 0 && <div className="muted small">Fully repaid; it closes when the last payment is verified.</div>}
      {children}
    </li>
  )
}

// --- Member -----------------------------------------------------------------------------------------

export function MyLoansPage() {
  const groupId = useGroupId()
  const cycle = useCurrentCycle(groupId).data
  const { base, capacity, applications, loans } = useLoanData(groupId, cycle, true)
  const refresh = useRefreshLoans()
  const [amount, setAmount] = useState('')
  const [term, setTerm] = useState('3')
  const [purpose, setPurpose] = useState('')
  const [localError, setLocalError] = useState<string | null>(null)
  const [key, setKey] = useState(newKey)
  const maxTerm = Number(cycle?.configuration.max_loan_term_periods ?? 6)

  const apply = useMutation({
    mutationFn: (value: string) => api<LoanApplication>(`${base}/loan-applications/`, {
      idempotencyKey: key, body: { amount: value, term_periods: Number(term), purpose },
    }),
    onSuccess: () => { setAmount(''); setPurpose(''); setKey(newKey()); refresh() },
  })
  const withdraw = useMutation({
    mutationFn: (id: string) => api(`/groups/${groupId}/loan-applications/${id}/withdraw/`, { method: 'POST' }),
    onSuccess: refresh,
  })
  const waiting = (applications.data ?? []).some((a) => a.status === 'submitted')
  const send = () => {
    const value = parseAmount(amount)
    if (!value) return setLocalError('Enter an amount like 500')
    setLocalError(null)
    apply.mutate(value)
  }

  return (
    <GroupFrame groupId={groupId} title="My loans">
      {cycle && !lendingOn(cycle) && <div className="card empty">This group saves only; it does not give loans.</div>}
      {cycle && lendingOn(cycle) && !cycle.joined && <div className="card empty">Join the group's current cycle to ask for a loan.</div>}
      {cycle?.joined && lendingOn(cycle) && (
        <>
          <ErrorNote error={capacity.error ?? loans.error ?? withdraw.error} />
          {capacity.data && (
            <div className="stat hero" style={{ marginBottom: '1rem' }}>
              <div className="label">The group can lend up to</div>
              <div className="value">{formatMoney(capacity.data.available)}</div>
            </div>
          )}
          {cycle.status === 'active' && !waiting && (
            <form className="card" onSubmit={(e) => { e.preventDefault(); send() }} noValidate>
              <h2>Ask for a loan</h2>
              <p className="muted small">
                The committee decides. Interest is {String(cycle.configuration.interest_rate_percent)}% per period
                ({cycle.configuration.interest_method === 'flat' ? 'on the amount borrowed' : 'on what is still owed'}).
              </p>
              {apply.isSuccess && <div className="notice info">Request sent. You will be notified of the decision.</div>}
              <ErrorNote error={localError ?? (fieldError(apply.error, 'amount') || fieldError(apply.error, 'term_periods') ? null : apply.error)} />
              <div className="form-grid">
                <TextField label="Amount (K)" inputMode="decimal" value={amount} onChange={(e) => { apply.reset(); setAmount(e.target.value) }}
                  error={fieldError(apply.error, 'amount')} />
                <Field label="Repay over" error={fieldError(apply.error, 'term_periods')}>
                  <select value={term} onChange={(e) => setTerm(e.target.value)}>
                    {Array.from({ length: maxTerm }, (_, i) => i + 1).map((n) => <option key={n} value={n}>{n} period{n > 1 ? 's' : ''}</option>)}
                  </select>
                </Field>
              </div>
              <TextField label="What is it for? (optional)" value={purpose} maxLength={255} onChange={(e) => setPurpose(e.target.value)} />
              <button className="btn block" disabled={apply.isPending}>Send request</button>
            </form>
          )}

          <Section title="My requests" empty={applications.data?.length === 0 && 'You have not asked for a loan in this cycle.'}>
            <ul className="list">
              {(applications.data ?? []).map((a) => (
                <li key={a.id} style={{ padding: '0.6rem 0' }}>
                  <div className="split">
                    <div>
                      <div className="amount">{formatMoney(a.requested_amount)} over {a.term_periods} period{a.term_periods > 1 ? 's' : ''}</div>
                      <div className="muted small">Asked {formatDate(a.created_at)}{a.purpose && ` · ${a.purpose}`}</div>
                    </div>
                    <StatusPill status={a.status} label={APPLICATION_STATUS[a.status]} />
                  </div>
                  {a.decisions.filter((d) => d.decision === 'reject' && d.reason).map((d) => (
                    <div key={d.at} className="small" style={{ color: 'var(--danger)' }}>{d.reason}</div>
                  ))}
                  {a.status === 'submitted' && (
                    <button className="btn link" disabled={withdraw.isPending} onClick={() => withdraw.mutate(a.id)}>Withdraw request</button>
                  )}
                </li>
              ))}
            </ul>
          </Section>

          {(loans.data?.length ?? 0) > 0 && (
            <Section title="My loans">
              <ul className="list">{loans.data!.map((l) => <LoanCard key={l.id} loan={l} />)}</ul>
              <p className="muted small">Repay by recording a payment; the treasurer applies it to your loan.</p>
            </Section>
          )}
        </>
      )}
      {!cycle && <Loading />}
    </GroupFrame>
  )
}

// --- Committee --------------------------------------------------------------------------------------

function Decide({ groupId, application, onDone }: { groupId: string; application: LoanApplication; onDone: () => void }) {
  const user = useUser()
  const [amount, setAmount] = useState(application.requested_amount)
  const [key] = useState(newKey)
  const decide = useMutation({
    mutationFn: ({ approve, reason }: { approve: boolean; reason?: string }) =>
      api(`/groups/${groupId}/loan-applications/${application.id}/${approve ? 'approve' : 'reject'}/`, {
        idempotencyKey: approve ? key : undefined,
        body: approve ? { amount: parseAmount(amount) ?? amount } : { reason },
      }),
    onSuccess: onDone,
  })
  const mine = application.decisions.find((d) => d.approver === user?.full_name)
  const approvals = application.decisions.filter((d) => d.decision === 'approve').length

  return (
    <li style={{ padding: '0.9rem 0' }}>
      <div className="split">
        <div>
          <div className="row-title">{application.member_name}</div>
          <div className="muted small">Asked {formatDate(application.created_at)} · {application.term_periods} period{application.term_periods > 1 ? 's' : ''}</div>
          {application.purpose && <div className="small">“{application.purpose}”</div>}
        </div>
        <div className="amount" style={{ fontSize: '1.2rem', fontWeight: 700 }}>{formatMoney(application.requested_amount)}</div>
      </div>
      {approvals > 0 && <div className="muted small">Approved so far by {application.decisions.filter((d) => d.decision === 'approve').map((d) => d.approver).join(', ')}</div>}
      <ErrorNote error={decide.error} />
      {mine ? (
        <p className="muted small">You have approved this request. It needs more approvals before it becomes a loan.</p>
      ) : (
        <div className="actions" style={{ alignItems: 'flex-end' }}>
          <div style={{ width: 140 }}>
            <TextField label="Amount to lend (K)" inputMode="decimal" value={amount} onChange={(e) => setAmount(e.target.value)} error={fieldError(decide.error, 'amount')} />
          </div>
          <button className="btn" style={{ marginBottom: '1rem' }} disabled={decide.isPending || !parseAmount(amount)} onClick={() => decide.mutate({ approve: true })}>
            <Icon icon={Icons.verify} size={20} />Approve
          </button>
          <div style={{ marginBottom: '1rem', flexBasis: '100%' }}>
            <ReasonAction label="Decline" confirmLabel="Decline request" placeholder="Why is the request declined? The member will see this."
              disabled={decide.isPending} onConfirm={(reason) => decide.mutate({ approve: false, reason })} />
          </div>
        </div>
      )}
    </li>
  )
}

function Disburse({ groupId, loan, onDone }: { groupId: string; loan: MemberLoan; onDone: () => void }) {
  const [form, setForm] = useState({ provider: 'mtn_momo', reference: '', disbursed_on: today() })
  const [key] = useState(newKey)
  const disburse = useMutation({
    mutationFn: () => api(`/groups/${groupId}/loans/${loan.id}/disburse/`, { idempotencyKey: key, body: form }),
    onSuccess: onDone,
  })
  const cancel = useMutation({
    mutationFn: (reason: string) => api(`/groups/${groupId}/loans/${loan.id}/cancel/`, { body: { reason } }),
    onSuccess: onDone,
  })
  return (
    <LoanCard loan={loan} showName>
      <p className="small" style={{ margin: '0.5rem 0' }}>Send {formatMoney(loan.principal)} to {loan.member_name}, then record it here. Interest starts from the period it is paid in.</p>
      <ErrorNote error={disburse.error ?? cancel.error} />
      <div className="form-grid">
        <Field label="Paid by">
          <select value={form.provider} onChange={(e) => setForm({ ...form, provider: e.target.value })}>
            {PROVIDERS.map(([v, l]) => <option key={v} value={v}>{l}</option>)}
          </select>
        </Field>
        <TextField label="Date paid" type="date" max={today()} value={form.disbursed_on} onChange={(e) => setForm({ ...form, disbursed_on: e.target.value })}
          error={fieldError(disburse.error, 'disbursed_on')} />
      </div>
      {form.provider !== 'cash' && (
        <TextField label="Transaction reference" value={form.reference} onChange={(e) => setForm({ ...form, reference: e.target.value })} />
      )}
      <div className="actions">
        <button className="btn" disabled={disburse.isPending} onClick={() => disburse.mutate()}>Record payout</button>
        <ReasonAction label="Cancel loan" confirmLabel="Cancel this loan" placeholder="Why is the loan cancelled?"
          disabled={cancel.isPending} onConfirm={(r) => cancel.mutate(r)} />
      </div>
    </LoanCard>
  )
}

export function ManageLoansPage() {
  const groupId = useGroupId()
  const perms = usePerms(groupId)
  const cycle = useCurrentCycle(groupId).data
  const { capacity, applications, loans } = useLoanData(groupId, cycle, false)
  const refresh = useRefreshLoans()
  const waiting = (applications.data ?? []).filter((a) => a.status === 'submitted')
  const toPay = (loans.data ?? []).filter((l) => l.status === 'approved_undisbursed')
  const others = (loans.data ?? []).filter((l) => l.status !== 'approved_undisbursed')
  const c = capacity.data

  return (
    <GroupFrame groupId={groupId} title="Loans" back={`/groups/${groupId}/manage`}>
      {cycle && !lendingOn(cycle) && <div className="card empty">This group saves only; it does not give loans.</div>}
      <ErrorNote error={capacity.error ?? applications.error ?? loans.error} />
      {c && (
        <div className="card">
          <div className="split"><h2>Money available to lend</h2><strong className="amount" style={{ fontSize: '1.3rem' }}>{formatMoney(c.available)}</strong></div>
          {c.verified_savings !== undefined && (
            <details>
              <summary className="small">How this is worked out</summary>
              <Figures rows={[
                ['Verified savings', formatMoney(c.verified_savings)],
                [`Lending limit (${c.ceiling_percent}% of savings)`, formatMoney(c.ceiling!)],
                ['Already lent and not repaid', formatMoney(c.outstanding_principal!)],
                ['Approved, not yet paid out', formatMoney(c.approved_undisbursed!)],
                ['Requests waiting', formatMoney(c.pending_applications!)],
                ['Cash recorded', formatMoney(c.recorded_cash!)],
                ['Cash kept back', formatMoney(c.protected_reserve!)],
              ]} />
            </details>
          )}
        </div>
      )}

      {perms.has('approve_loans') && (
        <Section title="Requests to decide" empty={applications.data && waiting.length === 0 && 'No loan requests are waiting.'}>
          <ul className="list">{waiting.map((a) => <Decide key={a.id} groupId={groupId} application={a} onDone={refresh} />)}</ul>
        </Section>
      )}

      {perms.has('record_disbursements') && toPay.length > 0 && (
        <Section title="Approved: pay these out">
          <ul className="list">{toPay.map((l) => <Disburse key={l.id} groupId={groupId} loan={l} onDone={refresh} />)}</ul>
        </Section>
      )}
      {!perms.has('record_disbursements') && toPay.length > 0 && (
        <Section title="Approved, waiting for the treasurer to pay out">
          <ul className="list">{toPay.map((l) => <LoanCard key={l.id} loan={l} showName />)}</ul>
        </Section>
      )}

      {loans.isLoading && <Loading />}
      <Section title="All loans this cycle" empty={loans.data && others.length === 0 && 'No loans have been paid out yet.'}>
        <ul className="list">{others.map((l) => <LoanCard key={l.id} loan={l} showName />)}</ul>
      </Section>
    </GroupFrame>
  )
}
