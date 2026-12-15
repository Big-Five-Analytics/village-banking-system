/**
 * The committee's screens. Each section appears only for roles whose permissions allow it; the
 * backend enforces the same rules, so hiding a button is a convenience, not the protection.
 */
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { useState, type ReactNode } from 'react'
import { Link } from 'react-router-dom'

import { api, newKey } from '../api/client'
import type { Cycle, LoanApplication, MemberLoan, PaymentForReview, RuleConfig, RuleVersion } from '../api/types'
import { Icon, Icons } from '../components/icons'
import { ErrorNote, Field, Loading, StatusPill, TextField, fieldError, formatDate } from '../components/ui'
import type { LucideIcon } from 'lucide-react'
import { formatMoney } from '../lib/money'
import { GroupFrame, today, useCurrentCycle, useGroup, useGroupId } from './group'

export function usePerms(groupId: string): Set<string> {
  const group = useGroup(groupId)
  return new Set(group.data?.my_permissions ?? [])
}

function Task({ to, icon, title, detail, count }: { to: string; icon: LucideIcon; title: string; detail: string; count?: number }) {
  return (
    <li>
      <Link to={to} className="task-link">
        <span className="icon-tile"><Icon icon={icon} /></span>
        <span className="row-main">
          <span className="row-title" style={{ display: 'block' }}>{title}</span>
          <span className="muted small">{detail}</span>
        </span>
        {count ? <span className="count" aria-label={`${count} waiting`}>{count}</span> : null}
        <Icon icon={Icons.chevron} size={20} className="muted" />
      </Link>
    </li>
  )
}

export function ManageHomePage() {
  const groupId = useGroupId()
  const perms = usePerms(groupId)
  const cycle = useCurrentCycle(groupId).data
  const base = cycle ? `/groups/${groupId}/cycles/${cycle.id}` : ''
  const running = cycle && (cycle.status === 'active' || cycle.status === 'closing')
  const payments = useQuery({
    queryKey: ['payments', cycle?.id, 'submitted'],
    queryFn: () => api<PaymentForReview[]>(`${base}/payments/?status=submitted`),
    enabled: Boolean(running && perms.has('verify_payments')),
  })
  const applications = useQuery({
    queryKey: ['loan-applications', cycle?.id, 'submitted'],
    queryFn: () => api<LoanApplication[]>(`${base}/loan-applications/?status=submitted`),
    enabled: Boolean(running && perms.has('approve_loans')),
  })
  const loans = useQuery({
    queryKey: ['loans', cycle?.id],
    queryFn: () => api<MemberLoan[]>(`${base}/loans/`),
    enabled: Boolean(running && perms.has('record_disbursements')),
  })
  const toPayOut = (loans.data ?? []).filter((l) => l.status === 'approved_undisbursed').length
  const m = `/groups/${groupId}/manage`
  const openPeriod = cycle?.periods.find((p) => p.status === 'open')

  return (
    <GroupFrame groupId={groupId} title="Manage">
      <p className="muted small">Committee tasks for this group. You see the ones your role allows.</p>
      <div className="card flush">
        <ul className="list">
          {perms.has('verify_payments') && (
            <Task to={`${m}/payments`} icon={Icons.verify} title="Check payments" count={payments.data?.length}
              detail="Confirm members' payments against the mobile money or bank statement" />
          )}
          {perms.has('view_member_finances') && (
            <Task to={`${m}/declarations`} icon={Icons.declare} title="Declarations"
              detail="What each member plans to save, borrow and repay each period" />
          )}
          {(perms.has('approve_loans') || perms.has('record_disbursements')) && (
            <Task to={`${m}/loans`} icon={Icons.loan} title="Loans" count={(applications.data?.length ?? 0) + toPayOut}
              detail="Decide loan requests, record payouts, see what is owed" />
          )}
          {(perms.has('manage_cycles') || perms.has('assess_interest') || perms.has('manage_rules')) && (
            <Task to={`${m}/cycle`} icon={Icons.cycle} title="Rules, cycle and periods"
              detail={openPeriod ? `Period ${openPeriod.number} is open until ${formatDate(openPeriod.end_date)}` : cycle ? `Cycle is ${cycle.status}` : 'Set the rules and start a cycle'} />
          )}
          {(perms.has('prepare_shareout') || perms.has('approve_shareout') || perms.has('record_shareout_payments')) && (
            <Task to={`/groups/${groupId}/shareout`} icon={Icons.shareout} title="Share-out"
              detail={cycle?.status === 'closing' ? 'The cycle is closing: prepare, approve and pay out' : 'Available when the cycle starts closing'} />
          )}
        </ul>
      </div>
    </GroupFrame>
  )
}

// --- Rules ------------------------------------------------------------------------------------------

type FieldSpec =
  | { key: string; label: string; kind: 'select'; options: [string, string][]; hint?: string }
  | { key: string; label: string; kind: 'number' | 'money' | 'percent'; hint?: string }
  | { key: string; label: string; kind: 'bool'; hint?: string }

const RULE_SECTIONS: { title: string; lending?: boolean; fields: FieldSpec[] }[] = [
  {
    title: 'Saving',
    fields: [
      { key: 'model_type', label: 'Type of group', kind: 'select', options: [['pooled_lending', 'Savings and loans'], ['pooled_savings', 'Savings only']] },
      { key: 'contribution_frequency', label: 'How often members save', kind: 'select', options: [['monthly', 'Monthly'], ['biweekly', 'Every two weeks'], ['weekly', 'Weekly']] },
      { key: 'period_count', label: 'Periods in a cycle', kind: 'number' },
      { key: 'savings_policy', label: 'Savings amount', kind: 'select', options: [['variable', 'Each member declares an amount'], ['fixed', 'Fixed amount'], ['minimum', 'At least a minimum']] },
      { key: 'savings_amount', label: 'Fixed or minimum amount (K)', kind: 'money', hint: 'Used for fixed and minimum savings' },
      { key: 'declaration_deadline_days', label: 'Days to declare after a period starts', kind: 'number' },
      { key: 'payment_due_days', label: 'Days to pay after a period starts', kind: 'number' },
      { key: 'allow_declaration_amendments', label: 'Members may change a declaration before the deadline', kind: 'bool' },
    ],
  },
  {
    title: 'Loans',
    lending: true,
    fields: [
      { key: 'interest_method', label: 'Interest method', kind: 'select', options: [['flat', 'Flat: on the amount borrowed'], ['reducing_balance', 'Reducing: on what is still owed']] },
      { key: 'interest_rate_percent', label: 'Interest per period (%)', kind: 'percent' },
      { key: 'max_loan_term_periods', label: 'Longest loan (periods)', kind: 'number' },
      { key: 'lending_ceiling_percent', label: 'Lend at most this % of savings', kind: 'percent' },
      { key: 'protected_reserve_amount', label: 'Cash always kept back (K)', kind: 'money' },
      { key: 'loan_approvals_required', label: 'Approvals needed per loan', kind: 'number' },
      { key: 'relending_enabled', label: 'Repaid money can be lent again in the same cycle', kind: 'bool' },
      { key: 'pending_applications_reserve_capacity', label: 'Loan requests hold money while waiting for a decision', kind: 'bool' },
    ],
  },
  {
    title: 'Share-out',
    fields: [
      { key: 'interest_distribution', label: 'Interest earned', kind: 'select', options: [['distribute', 'Shared out by savings'], ['retain', 'Kept by the group']] },
      { key: 'shareout_offset_principal', label: 'Unpaid loans are taken from the share-out', kind: 'bool' },
      { key: 'shareout_offset_interest', label: 'Unpaid interest is taken from the share-out', kind: 'bool' },
      { key: 'shareout_approvals_required', label: 'Approvals needed for the share-out', kind: 'number' },
      { key: 'allow_self_verification', label: 'An officer may verify their own payment', kind: 'bool', hint: 'Normally off: another officer checks it' },
    ],
  },
]

function describe(spec: FieldSpec, value: RuleConfig[string]): string {
  if (spec.kind === 'select') return spec.options.find(([v]) => v === value)?.[1] ?? String(value)
  if (spec.kind === 'bool') return value ? 'Yes' : 'No'
  if (spec.kind === 'money') return formatMoney(String(value))
  if (spec.kind === 'percent') return `${value}%`
  return String(value)
}

function RulesSummary({ config }: { config: RuleConfig }) {
  const lending = config.model_type === 'pooled_lending'
  return (
    <>
      {RULE_SECTIONS.filter((s) => lending || !s.lending).map((section) => (
        <div key={section.title} style={{ marginBottom: '0.75rem' }}>
          <h3>{section.title}</h3>
          <dl className="figures">
            {section.fields.map((f) => (
              <div key={f.key}><dt>{f.label}</dt><dd>{describe(f, config[f.key])}</dd></div>
            ))}
          </dl>
        </div>
      ))}
    </>
  )
}

function RulesEditor({ groupId, draft, onDone }: { groupId: string; draft: RuleVersion; onDone: () => void }) {
  const queryClient = useQueryClient()
  const [config, setConfig] = useState<RuleConfig>(draft.configuration)
  const save = useMutation({
    mutationFn: () => api<RuleVersion>(`/groups/${groupId}/rules/${draft.id}/`, { method: 'PATCH', body: config }),
    onSuccess: () => queryClient.invalidateQueries({ queryKey: ['rules', groupId] }),
  })
  const publish = useMutation({
    mutationFn: async () => {
      await api(`/groups/${groupId}/rules/${draft.id}/`, { method: 'PATCH', body: config })
      return api<RuleVersion>(`/groups/${groupId}/rules/${draft.id}/publish/`, { method: 'POST' })
    },
    onSuccess: () => {
      queryClient.invalidateQueries({ queryKey: ['rules', groupId] })
      onDone()
    },
  })
  const set = (key: string, value: RuleConfig[string]) => {
    save.reset()
    setConfig({ ...config, [key]: value })
  }
  const lending = config.model_type === 'pooled_lending'
  const error = save.error ?? publish.error

  return (
    <div className="card">
      <h2>Draft rules, version {draft.version_number}</h2>
      <p className="muted small">Published rules never change. A cycle keeps the version it started with; new rules apply to the next cycle.</p>
      <ErrorNote error={error} />
      {RULE_SECTIONS.filter((s) => lending || !s.lending).map((section) => (
        <fieldset key={section.title} style={{ border: 0, padding: 0, margin: '0 0 1rem' }}>
          <h3>{section.title}</h3>
          <div className="form-grid">
            {section.fields.map((f) => {
              const value = config[f.key]
              const err = fieldError(error, f.key)
              if (f.kind === 'bool') {
                return (
                  <label key={f.key} className="check" style={{ gridColumn: '1 / -1' }}>
                    <input type="checkbox" checked={Boolean(value)} onChange={(e) => set(f.key, e.target.checked)} />
                    <span>{f.label}{f.hint && <span className="muted small"> · {f.hint}</span>}</span>
                  </label>
                )
              }
              if (f.kind === 'select') {
                return (
                  <Field key={f.key} label={f.label} hint={f.hint} error={err}>
                    <select value={String(value)} onChange={(e) => set(f.key, e.target.value)}>
                      {f.options.map(([v, l]) => <option key={v} value={v}>{l}</option>)}
                    </select>
                  </Field>
                )
              }
              return (
                <TextField key={f.key} label={f.label} hint={f.hint} error={err} inputMode={f.kind === 'number' ? 'numeric' : 'decimal'}
                  value={String(value ?? '')} onChange={(e) => set(f.key, f.kind === 'number' ? (e.target.value === '' ? '' : Number(e.target.value)) : e.target.value)} />
              )
            })}
          </div>
        </fieldset>
      ))}
      <Field label="Group agreement (optional)" hint="Shown to people before they ask to join">
        <textarea value={String(config.agreement_text ?? '')} onChange={(e) => set('agreement_text', e.target.value)} maxLength={20000} />
      </Field>
      <div className="actions">
        <button className="btn secondary" disabled={save.isPending} onClick={() => save.mutate()}>{save.isSuccess ? 'Saved' : 'Save draft'}</button>
        <button className="btn" disabled={publish.isPending} onClick={() => publish.mutate()}>Publish these rules</button>
      </div>
    </div>
  )
}

function RulesSection({ groupId }: { groupId: string }) {
  const queryClient = useQueryClient()
  const rules = useQuery({ queryKey: ['rules', groupId], queryFn: () => api<RuleVersion[]>(`/groups/${groupId}/rules/`) })
  const [editing, setEditing] = useState(false)
  const draft = rules.data?.find((r) => r.status === 'draft')
  const published = rules.data?.find((r) => r.status === 'published')
  const create = useMutation({
    mutationFn: () => api<RuleVersion>(`/groups/${groupId}/rules/`, { body: {} }),
    onSuccess: () => {
      queryClient.invalidateQueries({ queryKey: ['rules', groupId] })
      setEditing(true)
    },
  })

  if (rules.isLoading) return <Loading />
  if (draft && (editing || !published)) return <RulesEditor groupId={groupId} draft={draft} onDone={() => setEditing(false)} />

  return (
    <div className="card">
      <div className="split">
        <h2>Group rules</h2>
        {published && <span className="muted small">Version {published.version_number}, published {formatDate(published.published_at)}</span>}
      </div>
      <ErrorNote error={rules.error ?? create.error} />
      {published ? <RulesSummary config={published.configuration} /> : <p>The group has no rules yet. Start from the standard settings and adjust them.</p>}
      <div className="actions">
        {draft
          ? <button className="btn secondary" onClick={() => setEditing(true)}>Continue editing draft version {draft.version_number}</button>
          : <button className="btn secondary" disabled={create.isPending} onClick={() => create.mutate()}>{published ? 'Change the rules' : 'Set up rules'}</button>}
      </div>
    </div>
  )
}

// --- Cycle and periods ------------------------------------------------------------------------------

function CycleSection({ groupId, perms }: { groupId: string; perms: Set<string> }) {
  const queryClient = useQueryClient()
  const cycles = useQuery({ queryKey: ['cycles', groupId, 'all'], queryFn: () => api<Cycle[]>(`/groups/${groupId}/cycles/`) })
  const current = useCurrentCycle(groupId)
  const cycle = current.data
  const [name, setName] = useState('')
  const [start, setStart] = useState(today())
  const [closeKey, setCloseKey] = useState(newKey)
  const refresh = () => queryClient.invalidateQueries({ queryKey: ['cycles', groupId] })

  const create = useMutation({
    mutationFn: () => api<Cycle>(`/groups/${groupId}/cycles/`, { body: { name, start_date: start } }),
    onSuccess: () => { setName(''); refresh() },
  })
  const action = useMutation({
    mutationFn: (path: string) => api(`/groups/${groupId}/cycles/${cycle!.id}/${path}`, { method: 'POST' }),
    onSuccess: refresh,
  })
  const closePeriod = useMutation({
    mutationFn: (periodId: string) =>
      api<{ interest_assessed?: unknown[] }>(`/groups/${groupId}/cycles/${cycle!.id}/periods/${periodId}/close/`, { method: 'POST', idempotencyKey: closeKey }),
    onSuccess: () => {
      setCloseKey(newKey())
      refresh()
      queryClient.invalidateQueries({ queryKey: ['loans'] })
      queryClient.invalidateQueries({ queryKey: ['summary'] })
    },
  })
  const error = create.error ?? action.error ?? closePeriod.error
  const canManage = perms.has('manage_cycles')
  const nextOpen = cycle?.periods.find((p) => p.status === 'open')
  const startNew = canManage && (!cycle || cycle.status === 'completed')

  return (
    <>
      <ErrorNote error={error ?? cycles.error} />
      {cycle && (
        <div className="card">
          <div className="split">
            <h2>{cycle.name}</h2>
            <StatusPill status={cycle.status} />
          </div>
          <p className="muted small">
            {formatDate(cycle.start_date)} – {formatDate(cycle.end_date)} · rules version {cycle.rule_version_number}
            {cycle.member_count !== undefined && ` · ${cycle.member_count} members joined`}
          </p>

          {cycle.status === 'draft' && canManage && (
            <>
              <p>Members join by accepting the cycle's rules on their group home. Start the cycle when everyone who is taking part has joined. Members can still join after it starts.</p>
              <button className="btn" disabled={action.isPending} onClick={() => action.mutate('activate/')}>Start the cycle</button>
            </>
          )}

          {cycle.status === 'active' && (
            <>
              <h3 style={{ marginTop: '1rem' }}>Periods</h3>
              <div className="table-scroll">
                <table className="data">
                  <thead><tr><th>#</th><th>Dates</th><th>Pay by</th><th>Status</th></tr></thead>
                  <tbody>
                    {cycle.periods.map((p) => (
                      <tr key={p.id}>
                        <td>{p.number}</td>
                        <td>{formatDate(p.start_date)} – {formatDate(p.end_date)}</td>
                        <td>{formatDate(p.due_date)}</td>
                        <td><StatusPill status={p.status} /></td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
              {perms.has('assess_interest') && nextOpen && (
                <div className="notice info" style={{ marginTop: '1rem' }}>
                  <p style={{ margin: 0 }}>
                    Closing period {nextOpen.number} charges this period's interest on every active loan and locks the period. It cannot be undone.
                  </p>
                  <div className="actions">
                    <button className="btn" disabled={closePeriod.isPending} onClick={() => closePeriod.mutate(nextOpen.id)}>Close period {nextOpen.number}</button>
                  </div>
                </div>
              )}
              {closePeriod.isSuccess && <div className="notice info">Period closed and interest charged.</div>}
              {canManage && !nextOpen && (
                <div className="actions">
                  <button className="btn" disabled={action.isPending} onClick={() => action.mutate('start-closing/')}>Start closing the cycle</button>
                </div>
              )}
              {canManage && nextOpen && <p className="muted small">When every period is closed, you can start closing the cycle for the share-out.</p>}
            </>
          )}

          {(cycle.status === 'closing' || cycle.status === 'completed') && (
            <Link to={`/groups/${groupId}/shareout`} className="btn secondary">Go to the share-out</Link>
          )}
        </div>
      )}

      {startNew && (
        <form className="card" onSubmit={(e) => { e.preventDefault(); create.mutate() }} noValidate>
          <h2>Start a new cycle</h2>
          <p className="muted small">The cycle uses the group's published rules. Periods and due dates are worked out from the start date.</p>
          <TextField label="Name" placeholder="e.g. 2027 first half" required value={name} onChange={(e) => setName(e.target.value)} error={fieldError(create.error, 'name')} />
          <TextField label="Start date" type="date" required value={start} onChange={(e) => setStart(e.target.value)} error={fieldError(create.error, 'start_date')} />
          <button className="btn" disabled={!name.trim() || create.isPending}>Create cycle</button>
        </form>
      )}
    </>
  )
}

export function ManageCyclePage() {
  const groupId = useGroupId()
  const perms = usePerms(groupId)
  return (
    <GroupFrame groupId={groupId} title="Rules, cycle and periods" back={`/groups/${groupId}/manage`}>
      {(perms.has('manage_cycles') || perms.has('assess_interest')) && <CycleSection groupId={groupId} perms={perms} />}
      {perms.has('manage_rules') && <RulesSection groupId={groupId} />}
    </GroupFrame>
  )
}

export function Section({ title, children, empty }: { title: string; children: ReactNode; empty?: string | false }) {
  return (
    <div className="card">
      <h2>{title}</h2>
      {empty ? <p className="muted" style={{ margin: 0 }}>{empty}</p> : children}
    </div>
  )
}
