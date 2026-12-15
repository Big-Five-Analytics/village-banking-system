/**
 * Share-out at the end of a cycle. The treasurer prepares the figures, other officers approve them,
 * payouts are recorded and confirmed, then the cycle is completed. Members see their own statement.
 */
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { useState } from 'react'

import { ApiError, api, newKey } from '../api/client'
import type { ShareOutBatch, ShareOutStatement } from '../api/types'
import { useUser } from '../auth/AuthContext'
import { Icon, Icons } from '../components/icons'
import { ErrorNote, Field, Figures, Loading, StatusPill, TextField, fieldError, formatDate } from '../components/ui'
import { formatMoney, sumMoney, toCents } from '../lib/money'
import { GroupFrame, PROVIDERS, today, useCurrentCycle, useGroup, useGroupId } from './group'
import { Section, usePerms } from './manage'

function statementRows(s: ShareOutStatement): [string, string][] {
  const rows: [string, string][] = [
    ['Savings', formatMoney(s.savings)],
    ['Share of the group’s earnings', formatMoney(s.surplus_share)],
  ]
  if (toCents(s.interest_offset) > 0) rows.push(['Less unpaid interest', `− ${formatMoney(s.interest_offset)}`])
  if (toCents(s.principal_offset) > 0) rows.push(['Less unpaid loan', `− ${formatMoney(s.principal_offset)}`])
  rows.push(['To be paid', formatMoney(s.net_payable)])
  if (toCents(s.residual_principal) + toCents(s.residual_interest) > 0) {
    rows.push(['Still owed after share-out', formatMoney(sumMoney([s.residual_principal, s.residual_interest]))])
  }
  return rows
}

function PayoutStatus({ s }: { s: ShareOutStatement }) {
  if (s.payout) return <StatusPill status={s.payout.confirmed ? 'verified' : 'submitted'} label={s.payout.confirmed ? 'received' : 'paid'} />
  if (toCents(s.net_payable) <= 0) return <span className="muted small">nothing to pay</span>
  return <StatusPill status="pending" label="to pay" />
}

function RecordPayout({ groupId, s, onDone }: { groupId: string; s: ShareOutStatement; onDone: () => void }) {
  const [open, setOpen] = useState(false)
  const [form, setForm] = useState({ provider: 'mtn_momo', reference: '', paid_on: today() })
  const [key] = useState(newKey)
  const record = useMutation({
    mutationFn: () => api(`/groups/${groupId}/shareout-statements/${s.id}/payout/`, { idempotencyKey: key, body: form }),
    onSuccess: onDone,
  })
  if (!open) return <button className="btn secondary" onClick={() => setOpen(true)}>Record payout</button>
  return (
    <div style={{ marginTop: '0.5rem' }}>
      <ErrorNote error={record.error} />
      <div className="form-grid">
        <Field label="Paid by">
          <select value={form.provider} onChange={(e) => setForm({ ...form, provider: e.target.value })}>
            {PROVIDERS.map(([v, l]) => <option key={v} value={v}>{l}</option>)}
          </select>
        </Field>
        <TextField label="Date paid" type="date" max={today()} value={form.paid_on} onChange={(e) => setForm({ ...form, paid_on: e.target.value })}
          error={fieldError(record.error, 'paid_on')} />
      </div>
      {form.provider !== 'cash' && <TextField label="Transaction reference" value={form.reference} onChange={(e) => setForm({ ...form, reference: e.target.value })} />}
      <div className="actions">
        <button className="btn" disabled={record.isPending} onClick={() => record.mutate()}>Record {formatMoney(s.net_payable)} paid</button>
        <button className="btn link" onClick={() => setOpen(false)}>Cancel</button>
      </div>
    </div>
  )
}

export function ShareOutPage() {
  const groupId = useGroupId()
  const user = useUser()
  const group = useGroup(groupId)
  const perms = usePerms(groupId)
  const queryClient = useQueryClient()
  const cycle = useCurrentCycle(groupId).data
  const base = cycle ? `/groups/${groupId}/cycles/${cycle.id}` : ''
  const ready = cycle && (cycle.status === 'closing' || cycle.status === 'completed')
  const batch = useQuery({
    queryKey: ['shareout', cycle?.id],
    queryFn: async () => {
      try {
        return await api<ShareOutBatch>(`${base}/shareout/`)
      } catch (e) {
        if (e instanceof ApiError && e.status === 404) return null
        throw e
      }
    },
    enabled: Boolean(ready),
  })
  const refresh = () => {
    queryClient.invalidateQueries({ queryKey: ['shareout'] })
    queryClient.invalidateQueries({ queryKey: ['cycles', groupId] })
  }
  const [prepareKey, setPrepareKey] = useState(newKey)
  const prepare = useMutation({
    mutationFn: () => api<ShareOutBatch>(`${base}/shareout/prepare/`, { method: 'POST', idempotencyKey: prepareKey }),
    onSuccess: () => { setPrepareKey(newKey()); refresh() },
  })
  const [approveKey] = useState(newKey)
  const approve = useMutation({
    mutationFn: (id: string) => api(`/groups/${groupId}/shareouts/${id}/approve/`, { method: 'POST', idempotencyKey: approveKey }),
    onSuccess: refresh,
  })
  const confirm = useMutation({
    mutationFn: (id: string) => api(`/groups/${groupId}/shareout-statements/${id}/confirm/`, { method: 'POST' }),
    onSuccess: refresh,
  })
  const complete = useMutation({
    mutationFn: () => api(`${base}/complete/`, { method: 'POST' }),
    onSuccess: refresh,
  })

  const b = batch.data
  const required = Number(cycle?.configuration.shareout_approvals_required ?? 2)
  const iApproved = b?.approvals.some((a) => a.approver === user?.full_name)
  const myStatement = b?.statements.find((s) => s.membership_id === group.data?.membership_id)
  const fullView = perms.has('view_member_finances')
  const unpaid = (b?.statements ?? []).filter((s) => toCents(s.net_payable) > 0 && !s.payout).length
  const problems = prepare.error instanceof ApiError ? (prepare.error.details?.problems as string[] | undefined) : undefined

  return (
    <GroupFrame groupId={groupId} title="Share-out" back={perms.size ? `/groups/${groupId}/manage` : `/groups/${groupId}`}>
      {cycle && !ready && (
        <div className="card empty">
          <p>The share-out happens at the end of the cycle.</p>
          <p className="small">When every period is closed, the committee starts closing the cycle and prepares the figures here.</p>
        </div>
      )}
      {batch.isLoading && <Loading />}
      <ErrorNote error={batch.error ?? approve.error ?? confirm.error ?? complete.error} />
      {problems ? (
        <div className="notice error">
          <strong>Not ready to share out yet:</strong>
          <ul style={{ margin: '0.25rem 0 0' }}>{problems.map((p) => <li key={p}>{p}</li>)}</ul>
        </div>
      ) : <ErrorNote error={prepare.error} />}

      {ready && batch.isSuccess && !b && (
        <div className="card">
          <h2>No share-out yet</h2>
          {perms.has('prepare_shareout') ? (
            <>
              <p>Work out each member’s share from verified savings, interest earned, expenses and unpaid loans. Nothing is paid until the committee approves it.</p>
              <button className="btn" disabled={prepare.isPending} onClick={() => prepare.mutate()}>Prepare the share-out</button>
            </>
          ) : <p className="muted">The treasurer will prepare it. You will be notified.</p>}
        </div>
      )}

      {b && (
        <>
          <div className="card">
            <div className="split">
              <h2>Share-out, version {b.version}</h2>
              <StatusPill status={b.status === 'approved' ? 'verified' : 'pending'} label={b.status === 'approved' ? 'approved' : 'waiting for approval'} />
            </div>
            {fullView && (
              <Figures rows={[
                ['Members’ savings', formatMoney(b.total_savings)],
                ['Interest earned', formatMoney(b.interest_income)],
                ['Group expenses', formatMoney(b.expenses)],
                ['Earnings to share', formatMoney(b.surplus_distributed)],
                ...(toCents(b.surplus_retained) ? [['Kept by the group', formatMoney(b.surplus_retained)] as [string, string]] : []),
                ['Total to pay out', formatMoney(b.total_net_payable)],
                ...(toCents(b.total_residual_debt) ? [['Loans still owed after', formatMoney(b.total_residual_debt)] as [string, string]] : []),
              ]} />
            )}
            {b.status === 'draft' && (
              <>
                <p className="small" style={{ marginTop: '0.75rem' }}>
                  Approvals: {b.approvals.length} of {required}
                  {b.approvals.length > 0 && ` (${b.approvals.map((a) => a.approver).join(', ')})`}.
                  The person who prepared it cannot approve it.
                </p>
                <div className="actions">
                  {perms.has('approve_shareout') && !iApproved && (
                    <button className="btn" disabled={approve.isPending} onClick={() => approve.mutate(b.id)}>
                      <Icon icon={Icons.verify} size={20} />Approve these figures
                    </button>
                  )}
                  {iApproved && <span className="muted small">You have approved this version.</span>}
                  {perms.has('prepare_shareout') && (
                    <button className="btn secondary" disabled={prepare.isPending} onClick={() => prepare.mutate()}>Recalculate</button>
                  )}
                </div>
              </>
            )}
            {b.status === 'approved' && <p className="muted small">Approved {formatDate(b.approved_at)} by {b.approvals.map((a) => a.approver).join(', ')}.</p>}
          </div>

          {myStatement && (
            <div className="card">
              <div className="split"><h2>My share-out</h2><PayoutStatus s={myStatement} /></div>
              <Figures rows={statementRows(myStatement)} />
              {myStatement.payout && (
                <p className="small">Paid {formatMoney(myStatement.payout.amount)} on {formatDate(myStatement.payout.paid_on)} by {PROVIDERS.find(([v]) => v === myStatement.payout!.provider)?.[1]}{myStatement.payout.reference && `, ref ${myStatement.payout.reference}`}.</p>
              )}
              {myStatement.payout && !myStatement.payout.confirmed && (
                <button className="btn" disabled={confirm.isPending} onClick={() => confirm.mutate(myStatement.id)}>I received it</button>
              )}
            </div>
          )}

          {fullView && (
            <Section title="Every member">
              <ul className="list">
                {b.statements.map((s) => (
                  <li key={s.id} style={{ padding: '0.75rem 0' }}>
                    <div className="split">
                      <div className="row-title">{s.member_name}</div>
                      <div style={{ textAlign: 'right' }}>
                        <div className="amount" style={{ fontWeight: 700 }}>{formatMoney(s.net_payable)}</div>
                        <PayoutStatus s={s} />
                      </div>
                    </div>
                    <details>
                      <summary className="small">Breakdown</summary>
                      <Figures rows={statementRows(s)} />
                    </details>
                    {b.status === 'approved' && !s.payout && toCents(s.net_payable) > 0 && perms.has('record_shareout_payments') && cycle?.status === 'closing' && (
                      <RecordPayout groupId={groupId} s={s} onDone={refresh} />
                    )}
                  </li>
                ))}
              </ul>
            </Section>
          )}

          {b.status === 'approved' && cycle?.status === 'closing' && perms.has('manage_cycles') && (
            <div className="card">
              <h2>Finish the cycle</h2>
              {unpaid > 0
                ? <p className="muted">{unpaid} member payout{unpaid > 1 ? 's are' : ' is'} still to be recorded.</p>
                : <p>Every payout is recorded. Completing the cycle locks its records; the group can then start a new cycle.</p>}
              <button className="btn" disabled={unpaid > 0 || complete.isPending} onClick={() => complete.mutate()}>Complete the cycle</button>
            </div>
          )}
          {cycle?.status === 'completed' && <div className="notice info">This cycle is complete.</div>}
        </>
      )}
    </GroupFrame>
  )
}
