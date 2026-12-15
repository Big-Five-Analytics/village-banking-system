/**
 * Savings declarations: before each period's deadline a member says what they plan to save, borrow
 * and repay. A declaration never moves money. Under "variable" savings it sets what the member owes
 * for the period; under "minimum" it can raise it above the minimum; under "fixed" it is a plan only.
 */
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { useState } from 'react'
import { Link } from 'react-router-dom'

import { ApiError, api } from '../api/client'
import type { Cycle, Declaration, FullObligation, MemberPosition, Period, PeriodDeclarations } from '../api/types'
import { Icon, Icons } from '../components/icons'
import { ErrorNote, Figures, Loading, TextField, fieldError, formatDate } from '../components/ui'
import { formatMoney, sumMoney, toCents } from '../lib/money'
import { GroupFrame, today, useCurrentCycle, useGroupId } from './group'
import { usePerms } from './manage'

const FIELDS = ['declared_savings', 'requested_borrowing', 'planned_principal', 'planned_interest'] as const
type Form = Record<(typeof FIELDS)[number], string>

function config(cycle: Cycle) {
  const c = cycle.configuration
  return {
    policy: String(c.savings_policy),
    amount: String(c.savings_amount ?? '0'),
    lending: c.model_type === 'pooled_lending',
    amendable: c.allow_declaration_amendments !== false,
  }
}

/** The period members should be declaring for now: the first open one whose deadline has not passed. */
export function declarablePeriod(cycle: Cycle | null | undefined, on = today()): Period | undefined {
  if (!cycle || cycle.status !== 'active') return undefined
  return cycle.periods.find((p) => p.status === 'open' && on <= p.declaration_deadline)
}

function useMyDeclaration(groupId: string, cycle: Cycle, period: Period | undefined) {
  return useQuery({
    queryKey: ['declaration', cycle.id, period?.id],
    queryFn: async () => {
      try {
        return await api<Declaration>(`/groups/${groupId}/cycles/${cycle.id}/periods/${period!.id}/declaration/`)
      } catch (e) {
        if (e instanceof ApiError && e.status === 404) return null
        throw e
      }
    },
    enabled: Boolean(period),
  })
}

function policyNote(policy: string, amount: string): string {
  if (policy === 'variable') return 'The savings you declare are what you owe for this period.'
  if (policy === 'minimum') return `You owe at least ${formatMoney(amount)}. Declaring more raises what you owe for this period.`
  return `Savings are fixed at ${formatMoney(amount)} a period. Declaring tells the committee your plans, such as a loan.`
}

/** A prompt on the member's home page while a declaration is due. */
export function DeclarePrompt({ groupId, cycle }: { groupId: string; cycle: Cycle }) {
  const period = declarablePeriod(cycle)
  const { policy, lending } = config(cycle)
  const mine = useMyDeclaration(groupId, cycle, period)
  // Under fixed savings without loans there is nothing to plan.
  if (!period || (policy === 'fixed' && !lending)) return null
  const done = mine.data
  return (
    <Link to={`/groups/${groupId}/declare`} className={`notice ${done ? 'info' : ''} with-icon`} style={{ textDecoration: 'none', color: 'inherit' }}>
      <Icon icon={Icons.declare} />
      <span style={{ flex: 1 }}>
        {done
          ? <>Period {period.number}: you declared {formatMoney(done.declared_savings)} savings. You can change it until {formatDate(period.declaration_deadline)}.</>
          : <><strong>Declare for period {period.number}</strong> by {formatDate(period.declaration_deadline)}: what you will save{lending ? ', borrow and repay' : ''}.</>}
      </span>
      <Icon icon={Icons.chevron} size={20} />
    </Link>
  )
}

function DeclarationForm({ groupId, cycle, period }: { groupId: string; cycle: Cycle; period: Period }) {
  const queryClient = useQueryClient()
  const { policy, amount, lending, amendable } = config(cycle)
  const mine = useMyDeclaration(groupId, cycle, period)
  const summary = useQuery({
    queryKey: ['summary', cycle.id],
    queryFn: () => api<MemberPosition>(`/groups/${groupId}/cycles/${cycle.id}/my-summary/`),
  })
  const [form, setForm] = useState<Form | null>(null)
  const save = useMutation({
    mutationFn: (body: Form) => api<Declaration>(`/groups/${groupId}/cycles/${cycle.id}/periods/${period.id}/declaration/`, { method: 'PUT', body }),
    onSuccess: (saved) => {
      queryClient.setQueryData(['declaration', cycle.id, period.id], saved)
      queryClient.invalidateQueries({ queryKey: ['obligations'] })
      queryClient.invalidateQueries({ queryKey: ['declarations', cycle.id, period.id] })
      setForm(null)
    },
  })

  if (mine.isLoading || summary.isLoading) return <Loading />
  const existing = mine.data
  const deadlinePassed = today() > period.declaration_deadline
  const owesLoan = summary.data && toCents(summary.data.outstanding_principal) + toCents(summary.data.outstanding_interest) > 0
  const locked = deadlinePassed || (existing && !amendable)
  const editing = form ?? (existing
    ? { declared_savings: existing.declared_savings, requested_borrowing: existing.requested_borrowing, planned_principal: existing.planned_principal, planned_interest: existing.planned_interest }
    : { declared_savings: policy === 'variable' ? '' : amount, requested_borrowing: '0', planned_principal: '0', planned_interest: '0' })
  const set = (k: keyof Form) => (e: { target: { value: string } }) => {
    save.reset()
    setForm({ ...editing, [k]: e.target.value.replace(/[^\d.]/g, '') })
  }
  const send = () => save.mutate(Object.fromEntries(FIELDS.map((k) => [k, editing[k] || '0'])) as Form)
  const belowMinimum = policy === 'minimum' && editing.declared_savings !== '' && toCents(editing.declared_savings) < toCents(amount)

  return (
    <div className="card">
      <div className="split">
        <h2>Period {period.number}</h2>
        <span className="muted small">{formatDate(period.start_date)} – {formatDate(period.end_date)}</span>
      </div>
      <p className="small" style={{ marginBottom: '0.75rem' }}>
        {deadlinePassed
          ? <>Declarations closed on {formatDate(period.declaration_deadline)}.</>
          : <>Declare by <strong>{formatDate(period.declaration_deadline)}</strong>. Payment is due {formatDate(period.due_date)}.</>}
      </p>
      <ErrorNote error={FIELDS.some((f) => fieldError(save.error, f)) ? null : save.error} />
      {save.isSuccess && <div className="notice info">Declaration saved{save.data.revision > 1 ? ` (change ${save.data.revision - 1})` : ''}. The committee can see it.</div>}

      {locked ? (
        existing ? (
          <>
            <Figures rows={[
              ['Savings', formatMoney(existing.declared_savings)],
              ...(lending ? [
                ['Asking to borrow', formatMoney(existing.requested_borrowing)] as [string, string],
                ['Planning to repay', formatMoney(sumMoney([existing.planned_principal, existing.planned_interest]))] as [string, string],
              ] : []),
            ]} />
            {!deadlinePassed && <p className="muted small" style={{ marginTop: '0.75rem' }}>This group does not allow declarations to be changed.</p>}
          </>
        ) : <p className="muted">You did not declare for this period.</p>
      ) : (
        <form onSubmit={(e) => { e.preventDefault(); send() }} noValidate>
          <p className="muted small">{policyNote(policy, amount)}</p>
          <TextField label="Savings this period (K)" inputMode="decimal" value={editing.declared_savings} onChange={set('declared_savings')}
            readOnly={policy === 'fixed'} error={fieldError(save.error, 'declared_savings')}
            hint={belowMinimum ? `Below the minimum: you will still owe ${formatMoney(amount)}.` : undefined} />
          {lending && (
            <>
              <TextField label="Loan you plan to ask for (K)" inputMode="decimal" value={editing.requested_borrowing} onChange={set('requested_borrowing')}
                hint="Helps the committee plan. Ask for the loan itself on My loans." error={fieldError(save.error, 'requested_borrowing')} />
              {owesLoan && (
                <div className="form-grid">
                  <TextField label="Loan repayment you plan (K)" inputMode="decimal" value={editing.planned_principal} onChange={set('planned_principal')}
                    error={fieldError(save.error, 'planned_principal')} />
                  <TextField label="Interest you plan to pay (K)" inputMode="decimal" value={editing.planned_interest} onChange={set('planned_interest')}
                    error={fieldError(save.error, 'planned_interest')} />
                </div>
              )}
            </>
          )}
          <button className="btn block" disabled={save.isPending || editing.declared_savings === ''}>
            {existing ? 'Save changes' : 'Send declaration'}
          </button>
          {existing && !amendable && <p className="muted small">Once sent, this group's declarations cannot be changed.</p>}
          {!existing && !amendable && <p className="muted small" style={{ marginTop: '0.5rem' }}>Check the figures: this group does not allow changes after sending.</p>}
        </form>
      )}
    </div>
  )
}

export function DeclarePage() {
  const groupId = useGroupId()
  const cycle = useCurrentCycle(groupId)
  const c = cycle.data
  const open = (c?.periods ?? []).filter((p) => p.status === 'open')
  const [chosen, setChosen] = useState<string | null>(null)
  const period = open.find((p) => p.id === chosen) ?? declarablePeriod(c) ?? open[0]

  return (
    <GroupFrame groupId={groupId} title="Declare savings" back={`/groups/${groupId}`}>
      {cycle.isLoading && <Loading />}
      {cycle.isSuccess && (!c || c.status !== 'active') && <div className="card empty">Declarations open when the cycle is running.</div>}
      {c && c.status === 'active' && !c.joined && <div className="card empty">Join the group's current cycle to declare.</div>}
      {c?.joined && c.status === 'active' && period && (
        <>
          {open.length > 1 && (
            <div className="period-picker" role="tablist" aria-label="Period">
              {open.map((p) => (
                <button key={p.id} role="tab" aria-selected={p.id === period.id} className={p.id === period.id ? 'selected' : ''} onClick={() => setChosen(p.id)}>
                  {p.number}
                </button>
              ))}
            </div>
          )}
          <DeclarationForm key={period.id} groupId={groupId} cycle={c} period={period} />
        </>
      )}
    </GroupFrame>
  )
}

// --- Committee --------------------------------------------------------------------------------------

export function ManageDeclarationsPage() {
  const groupId = useGroupId()
  const perms = usePerms(groupId)
  const c = useCurrentCycle(groupId).data
  const periods = c?.periods ?? []
  const [chosen, setChosen] = useState<string | null>(null)
  const period = periods.find((p) => p.id === chosen) ?? declarablePeriod(c) ?? periods.find((p) => p.status === 'open') ?? periods[0]
  const base = c ? `/groups/${groupId}/cycles/${c.id}` : ''
  const allowed = perms.has('view_member_finances')
  const data = useQuery({
    queryKey: ['declarations', c?.id, period?.id],
    queryFn: () => api<PeriodDeclarations>(`${base}/periods/${period!.id}/declarations/`),
    enabled: Boolean(c && period && allowed),
  })
  const obligations = useQuery({
    queryKey: ['obligations', c?.id, 'all'],
    queryFn: () => api<FullObligation[]>(`${base}/obligations/`),
    enabled: Boolean(c && allowed),
  })
  const declared = new Set((data.data?.declarations ?? []).map((d) => d.membership_id))
  const missing = (obligations.data ?? []).filter((o) => o.period_id === period?.id && !declared.has(o.membership_id))
  const lending = c?.configuration.model_type === 'pooled_lending'
  const rows = [...(data.data?.declarations ?? [])].sort((a, b) => a.member_name.localeCompare(b.member_name))
  const totalRepay = sumMoney(rows.flatMap((d) => [d.planned_principal, d.planned_interest]))

  return (
    <GroupFrame groupId={groupId} title="Declarations" back={`/groups/${groupId}/manage`}>
      {!allowed && <div className="card empty">Only officers who can see members' finances can view declarations.</div>}
      {allowed && !c && <Loading />}
      {allowed && c && period && (
        <>
          <div className="period-picker" role="tablist" aria-label="Period">
            {periods.map((p) => (
              <button key={p.id} role="tab" aria-selected={p.id === period.id} className={p.id === period.id ? 'selected' : ''} onClick={() => setChosen(p.id)}>
                {p.number}
              </button>
            ))}
          </div>
          <ErrorNote error={data.error ?? obligations.error} />
          <div className="card">
            <div className="split">
              <h2>Period {period.number}</h2>
              <span className="muted small">declare by {formatDate(period.declaration_deadline)}</span>
            </div>
            {data.isLoading && <Loading />}
            {data.data && (
              <>
                <div className={`grid-2`} style={{ margin: '0.5rem 0 1rem' }}>
                  <div className="stat"><div className="label">Savings declared</div><div className="value">{formatMoney(data.data.totals.declared_savings)}</div></div>
                  {lending && <div className="stat"><div className="label">Loans planned</div><div className="value">{formatMoney(data.data.totals.requested_borrowing)}</div></div>}
                </div>
                {rows.length === 0 ? <p className="muted">No one has declared for this period yet.</p> : (
                  <div className="table-scroll">
                    <table className="data">
                      <thead>
                        <tr>
                          <th>Member</th>
                          <th className="num">Savings</th>
                          {lending && <th className="num">Borrow</th>}
                          {lending && <th className="num">Repay</th>}
                        </tr>
                      </thead>
                      <tbody>
                        {rows.map((d) => (
                          <tr key={d.id}>
                            <td>
                              {d.member_name}
                              {d.revision > 1 && <div className="muted small">changed {d.revision - 1}×</div>}
                            </td>
                            <td className="num">{formatMoney(d.declared_savings)}</td>
                            {lending && <td className="num">{formatMoney(d.requested_borrowing)}</td>}
                            {lending && <td className="num">{formatMoney(sumMoney([d.planned_principal, d.planned_interest]))}</td>}
                          </tr>
                        ))}
                      </tbody>
                      <tfoot>
                        <tr>
                          <th>Total</th>
                          <th className="num">{formatMoney(data.data.totals.declared_savings)}</th>
                          {lending && <th className="num">{formatMoney(data.data.totals.requested_borrowing)}</th>}
                          {lending && <th className="num">{formatMoney(totalRepay)}</th>}
                        </tr>
                      </tfoot>
                    </table>
                  </div>
                )}
              </>
            )}
            {missing.length > 0 && (
              <p className="small" style={{ marginTop: '1rem', marginBottom: 0 }}>
                <strong>Not declared yet ({missing.length}):</strong> {missing.map((o) => o.member_name).join(', ')}
              </p>
            )}
          </div>
        </>
      )}
    </GroupFrame>
  )
}
