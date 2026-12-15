/** The treasurer's queue: check each submitted payment, say what it pays for, then verify or reject it. */
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { useMemo, useState } from 'react'

import { api, newKey } from '../api/client'
import type { FullObligation, MemberLoan, PaymentForReview } from '../api/types'
import { Icon, Icons } from '../components/icons'
import { ErrorNote, Loading, ReasonAction, formatDate } from '../components/ui'
import { formatMoney, fromCents, toCents } from '../lib/money'
import { GroupFrame, PROVIDERS, useCurrentCycle, useGroupId } from './group'
import { Section } from './manage'

interface Line {
  key: string
  label: string
  detail: string
  type: 'savings' | 'loan_interest' | 'loan_principal'
  obligation_id?: string
  loan_id?: string
  owed: number // cents
  dueNow?: boolean // savings: overdue, or the earliest unpaid period
}

/**
 * Suggests how a payment is applied, in the usual order: savings that are due now, then loan
 * interest, then loan principal, then later savings periods (paying ahead). Anything still left
 * goes to the next savings period. The treasurer can change every figure before verifying.
 */
export function suggestAllocation(amountCents: number, lines: Line[]): Record<string, number> {
  const result: Record<string, number> = {}
  let left = amountCents
  const savings = lines.filter((l) => l.type === 'savings')
  const order = [
    ...savings.filter((l) => l.dueNow),
    ...lines.filter((l) => l.type === 'loan_interest'),
    ...lines.filter((l) => l.type === 'loan_principal'),
    ...savings.filter((l) => !l.dueNow),
  ]
  for (const line of order) {
    const take = Math.min(left, Math.max(0, line.owed))
    if (take > 0) result[line.key] = take
    left -= take
  }
  if (left > 0) {
    const target = savings.find((l) => !result[l.key]) ?? savings[savings.length - 1]
    if (target) result[target.key] = (result[target.key] ?? 0) + left
  }
  return result
}

/** Today as YYYY-MM-DD in local time, to compare with due dates. */
function todayIso(): string {
  const d = new Date()
  return `${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, '0')}-${String(d.getDate()).padStart(2, '0')}`
}

function PaymentCheck({ groupId, payment, obligations, loans }: {
  groupId: string; payment: PaymentForReview; obligations: FullObligation[]; loans: MemberLoan[]
}) {
  const queryClient = useQueryClient()
  const lines: Line[] = useMemo(() => {
    const savings: Line[] = obligations
      // Unpaid periods only. With declared savings a period may show nothing owed yet; it can still take a payment.
      .filter((o) => o.membership_id === payment.membership_id && o.status !== 'paid')
      .sort((a, b) => a.period_number - b.period_number)
      .map((o, i) => ({
        dueNow: i === 0 || o.due_date <= todayIso(),
        key: `o-${o.id}`, label: `Period ${o.period_number} savings`, type: 'savings' as const, obligation_id: o.id,
        owed: toCents(o.balance), detail: toCents(o.balance) > 0 ? `${formatMoney(o.balance)} owed, due ${formatDate(o.due_date)}` : `Due ${formatDate(o.due_date)}`,
      }))
    const loanLines: Line[] = loans
      .filter((l) => l.membership_id === payment.membership_id && l.status === 'active')
      .flatMap((l) => [
        { key: `i-${l.id}`, label: 'Loan interest', type: 'loan_interest' as const, loan_id: l.id, owed: toCents(l.outstanding_interest), detail: `${formatMoney(l.outstanding_interest)} owed on a ${formatMoney(l.principal)} loan` },
        { key: `p-${l.id}`, label: 'Loan repayment', type: 'loan_principal' as const, loan_id: l.id, owed: toCents(l.outstanding_principal), detail: `${formatMoney(l.outstanding_principal)} still owed` },
      ])
      .filter((l) => l.owed > 0)
    return [...savings, ...loanLines]
  }, [obligations, loans, payment.membership_id])

  const [open, setOpen] = useState(false)
  const [values, setValues] = useState<Record<string, string>>({})
  const [key] = useState(newKey)
  const amount = toCents(payment.amount)

  const start = () => {
    const suggestion = suggestAllocation(amount, lines)
    setValues(Object.fromEntries(lines.map((l) => [l.key, suggestion[l.key] ? fromCents(suggestion[l.key]) : ''])))
    setOpen(true)
  }
  const allocated = lines.reduce((sum, l) => sum + toCents(values[l.key]), 0)
  const difference = amount - allocated
  const done = () => {
    queryClient.invalidateQueries({ queryKey: ['payments'] })
    queryClient.invalidateQueries({ queryKey: ['obligations'] })
    queryClient.invalidateQueries({ queryKey: ['loans'] })
  }
  const verify = useMutation({
    mutationFn: () => api(`/groups/${groupId}/payments/${payment.id}/verify/`, {
      idempotencyKey: key,
      body: {
        allocations: lines
          .filter((l) => toCents(values[l.key]) > 0)
          .map((l) => ({ type: l.type, amount: fromCents(toCents(values[l.key])), obligation_id: l.obligation_id, loan_id: l.loan_id })),
      },
    }),
    onSuccess: done,
  })
  const reject = useMutation({
    mutationFn: (reason: string) => api(`/groups/${groupId}/payments/${payment.id}/reject/`, { body: { reason } }),
    onSuccess: done,
  })
  const provider = PROVIDERS.find(([v]) => v === payment.provider)?.[1] ?? payment.provider

  return (
    <li style={{ padding: '0.9rem 1rem' }}>
      <div className="split">
        <div>
          <div className="row-title">{payment.member_name}</div>
          <div className="muted small">{provider} · paid {formatDate(payment.payment_date)}</div>
          {payment.provider_reference && <div className="small">Reference <strong>{payment.provider_reference}</strong></div>}
          {payment.note && <div className="small">“{payment.note}”</div>}
        </div>
        <div className="amount" style={{ fontSize: '1.2rem', fontWeight: 700 }}>{formatMoney(payment.amount)}</div>
      </div>
      {payment.has_evidence && (
        <a className="with-icon small" style={{ marginTop: '0.4rem' }} href={`/api/v1/groups/${groupId}/payments/${payment.id}/evidence/`} target="_blank" rel="noopener">
          <Icon icon={Icons.receipt} size={16} />Open receipt
        </a>
      )}
      <ErrorNote error={verify.error ?? reject.error} />

      {!open && (
        <div className="actions">
          <button className="btn" onClick={start}><Icon icon={Icons.verify} size={20} />Check and verify</button>
          <ReasonAction label="Reject" confirmLabel="Reject payment" placeholder="Why is this payment rejected? The member will see this."
            disabled={reject.isPending} onConfirm={(r) => reject.mutate(r)} />
        </div>
      )}

      {open && (
        <div style={{ marginTop: '0.75rem' }}>
          <p className="small muted">Find this payment on the statement, then say what it pays for. The parts must add up to the payment.</p>
          {lines.length === 0 && <div className="notice">This member has no savings periods or loans to apply a payment to.</div>}
          {lines.map((l) => (
            <label key={l.key} className="alloc-row">
              <span>
                <span style={{ display: 'block', fontWeight: 600 }}>{l.label}</span>
                <span className="muted small">{l.detail}</span>
              </span>
              <input inputMode="decimal" aria-label={`${l.label} amount`} value={values[l.key] ?? ''} placeholder="0.00"
                onChange={(e) => setValues({ ...values, [l.key]: e.target.value.replace(/[^\d.]/g, '') })} />
            </label>
          ))}
          <div className="total-line">
            <span>{difference === 0 ? 'Allocated' : difference > 0 ? 'Still to allocate' : 'Allocated too much'}</span>
            <span className="amount" style={{ color: difference === 0 ? 'var(--green)' : 'var(--danger)' }}>
              {difference === 0 ? formatMoney(payment.amount) : formatMoney(fromCents(Math.abs(difference)))}
            </span>
          </div>
          <div className="actions">
            <button className="btn" disabled={difference !== 0 || allocated === 0 || verify.isPending} onClick={() => verify.mutate()}>
              <Icon icon={Icons.verify} size={20} />Verify {formatMoney(payment.amount)}
            </button>
            <button className="btn link" onClick={() => setOpen(false)}>Cancel</button>
          </div>
        </div>
      )}
    </li>
  )
}

export function ReviewPaymentsPage() {
  const groupId = useGroupId()
  const cycle = useCurrentCycle(groupId).data
  const base = cycle ? `/groups/${groupId}/cycles/${cycle.id}` : ''
  const enabled = Boolean(cycle)
  const payments = useQuery({ queryKey: ['payments', cycle?.id, 'submitted'], queryFn: () => api<PaymentForReview[]>(`${base}/payments/?status=submitted`), enabled })
  const recent = useQuery({ queryKey: ['payments', cycle?.id, 'all'], queryFn: () => api<PaymentForReview[]>(`${base}/payments/`), enabled })
  const obligations = useQuery({ queryKey: ['obligations', cycle?.id, 'all'], queryFn: () => api<FullObligation[]>(`${base}/obligations/`), enabled })
  const loans = useQuery({ queryKey: ['loans', cycle?.id], queryFn: () => api<MemberLoan[]>(`${base}/loans/`), enabled })
  const decided = (recent.data ?? []).filter((p) => p.status !== 'submitted').slice(0, 15)
  const ready = obligations.data && loans.data

  return (
    <GroupFrame groupId={groupId} title="Check payments" back={`/groups/${groupId}/manage`}>
      <ErrorNote error={payments.error ?? obligations.error ?? loans.error} />
      {(payments.isLoading || !ready) && enabled && <Loading />}
      {!cycle && <div className="card empty">There is no running cycle.</div>}
      {payments.data && ready && (
        <div className="card flush">
          <h2 style={{ padding: '1rem 1rem 0' }}>Waiting to be checked</h2>
          {payments.data.length === 0 && <p className="muted" style={{ padding: '0 1rem 1rem' }}>Nothing to check. Well done.</p>}
          <ul className="list">
            {payments.data.map((p) => (
              <PaymentCheck key={p.id} groupId={groupId} payment={p} obligations={obligations.data} loans={loans.data} />
            ))}
          </ul>
        </div>
      )}
      <Section title="Recently checked" empty={recent.data && decided.length === 0 ? 'No payments checked yet.' : false}>
        <ul className="list">
          {decided.map((p) => (
            <li key={p.id} className="split" style={{ padding: '0.5rem 0' }}>
              <div>
                <div>{p.member_name}</div>
                <div className="muted small">{formatDate(p.payment_date)}{p.rejection_reason && ` · ${p.rejection_reason}`}</div>
              </div>
              <div style={{ textAlign: 'right' }}>
                <div className="amount">{formatMoney(p.amount)}</div>
                <span className={`pill ${p.status === 'verified' ? 'ok' : 'bad'}`}>{p.status}</span>
              </div>
            </li>
          ))}
        </ul>
      </Section>
    </GroupFrame>
  )
}
