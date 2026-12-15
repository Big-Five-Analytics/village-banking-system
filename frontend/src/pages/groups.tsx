import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { useState, type FormEvent } from 'react'
import { Link, useNavigate } from 'react-router-dom'

import { api } from '../api/client'
import type { Group, InvitationPreview, MembershipRequest } from '../api/types'
import { useUser } from '../auth/AuthContext'
import { Icon, Icons } from '../components/icons'
import { ErrorNote, Field, Loading, StatusPill, TextField, TopBar, fieldError, formatDate } from '../components/ui'
import { AppTopBarActions } from './shell'

export function useGroups() {
  return useQuery({ queryKey: ['groups'], queryFn: () => api<Group[]>('/groups/') })
}

const ROLE_LABEL: Record<string, string> = {
  administrator: 'Administrator', chairperson: 'Chairperson', treasurer: 'Treasurer', secretary: 'Secretary', member: 'Member',
}

export function rolesLabel(roles: string[]): string {
  const named = roles.filter((r) => r !== 'member').map((r) => ROLE_LABEL[r] ?? r)
  return named.length ? named.join(', ') : 'Member'
}

function VerifyPhoneBanner() {
  const user = useUser()
  if (user.phone_verified) return null
  return (
    <div className="notice">
      Verify your phone number to create or join a group. <Link to="/verify-phone">Verify now</Link>
    </div>
  )
}

export function GroupsPage() {
  const user = useUser()
  const groups = useGroups()
  const requests = useQuery({ queryKey: ['membership-requests', 'mine'], queryFn: () => api<MembershipRequest[]>('/membership-requests/mine/') })
  const pending = (requests.data ?? []).filter((r) => r.status === 'pending' || r.status === 'rejected').slice(0, 5)

  return (
    <div className="app">
      <TopBar title="My groups" right={<AppTopBarActions />} />
      <main className="page narrow">
        <p className="muted">Muli bwanji, {user.full_name.split(' ')[0]}.</p>
        <VerifyPhoneBanner />
        <ErrorNote error={groups.error} />
        {groups.isLoading && <Loading />}
        {groups.data && groups.data.length > 0 && (
          <div className="card flush">
            <ul className="list">
              {groups.data.map((g) => (
                <li key={g.id}>
                  <Link className="row-link" to={`/groups/${g.id}`}>
                    <div className="row-main">
                      <div className="row-title">{g.name}</div>
                      <div className="muted small">{rolesLabel(g.my_roles)}</div>
                    </div>
                    {g.status !== 'active' && <StatusPill status={g.status} />}
                    <Icon icon={Icons.chevron} size={20} className="muted" />
                  </Link>
                </li>
              ))}
            </ul>
          </div>
        )}
        {groups.data && groups.data.length === 0 && (
          <div className="card empty">
            <p>You are not in a group yet.</p>
            <p className="small">Ask your group's secretary or chairperson for an invitation code, or start a new group.</p>
          </div>
        )}

        {pending.length > 0 && (
          <div className="card">
            <h2>Requests to join</h2>
            <ul className="list">
              {pending.map((r) => (
                <li key={r.id} className="split" style={{ padding: '0.6rem 0' }}>
                  <div>
                    <div className="row-title">{r.group_name}</div>
                    <div className="muted small">
                      Sent {formatDate(r.created_at)}
                      {r.decision_reason && ` · ${r.decision_reason}`}
                    </div>
                  </div>
                  <StatusPill status={r.status} />
                </li>
              ))}
            </ul>
          </div>
        )}

        <div className="grid-2">
          <Link to="/join" className="btn"><Icon icon={Icons.join} size={20} />Join with a code</Link>
          <Link to="/groups/new" className="btn secondary"><Icon icon={Icons.add} size={20} />Start a group</Link>
        </div>
      </main>
    </div>
  )
}

export function CreateGroupPage() {
  const navigate = useNavigate()
  const queryClient = useQueryClient()
  const [name, setName] = useState('')
  const [description, setDescription] = useState('')
  const create = useMutation({
    mutationFn: () => api<Group>('/groups/', { body: { name, description } }),
    onSuccess: (group) => {
      queryClient.invalidateQueries({ queryKey: ['groups'] })
      navigate(`/groups/${group.id}`)
    },
  })

  return (
    <div className="app">
      <TopBar title="Start a group" back="/" />
      <main className="page narrow">
        <VerifyPhoneBanner />
        <form className="card" onSubmit={(e) => { e.preventDefault(); create.mutate() }} noValidate>
          <p className="muted">You will be the group's administrator and chairperson. You can hand roles to other members later.</p>
          <ErrorNote error={create.error && !fieldError(create.error, 'name') ? create.error : null} />
          <TextField label="Group name" required value={name} onChange={(e) => setName(e.target.value)} error={fieldError(create.error, 'name')} />
          <Field label="Description (optional)" hint="Where and when you meet, who the group is for.">
            <textarea value={description} onChange={(e) => setDescription(e.target.value)} />
          </Field>
          <button className="btn block" disabled={create.isPending || name.trim().length < 2}>Create group</button>
        </form>
      </main>
    </div>
  )
}

export function JoinGroupPage() {
  const queryClient = useQueryClient()
  const [code, setCode] = useState('')
  const [preview, setPreview] = useState<InvitationPreview | null>(null)
  const [accepted, setAccepted] = useState(false)
  const [message, setMessage] = useState('')
  const validate = useMutation({
    mutationFn: () => api<InvitationPreview>('/invitations/validate/', { body: { code: code.trim() } }),
    onSuccess: setPreview,
  })
  const submit = useMutation({
    mutationFn: () => api<MembershipRequest>(`/groups/${preview!.group_id}/membership-requests/submit/`, {
      body: { code: code.trim(), accept_conditions: accepted, message },
    }),
    onSuccess: () => queryClient.invalidateQueries({ queryKey: ['membership-requests', 'mine'] }),
  })

  const check = (e: FormEvent) => {
    e.preventDefault()
    validate.mutate()
  }

  return (
    <div className="app">
      <TopBar title="Join a group" back="/" />
      <main className="page narrow">
        <VerifyPhoneBanner />
        {!preview && (
          <form className="card" onSubmit={check} noValidate>
            <p>Enter the invitation code your group gave you.</p>
            <ErrorNote error={validate.error} />
            <TextField label="Invitation code" autoCapitalize="characters" autoComplete="off" required
              value={code} onChange={(e) => setCode(e.target.value)} error={fieldError(validate.error, 'code')} />
            <button className="btn block" disabled={!code.trim() || validate.isPending}>Continue</button>
          </form>
        )}

        {preview && !submit.isSuccess && (
          <div className="card">
            <h2>{preview.name}</h2>
            {preview.description && <p>{preview.description}</p>}
            {preview.joining_conditions ? (
              <>
                <h3>The group's rules</h3>
                <ul>
                  {preview.joining_conditions.summary.map((line) => <li key={line}>{line}</li>)}
                </ul>
                {preview.joining_conditions.agreement_text && <div className="legal-body">{preview.joining_conditions.agreement_text}</div>}
              </>
            ) : (
              <p className="muted">This group has not published its rules yet.</p>
            )}
            <ErrorNote error={submit.error} />
            <Field label="Message to the group (optional)">
              <textarea value={message} onChange={(e) => setMessage(e.target.value)} maxLength={500} />
            </Field>
            <label className="check">
              <input type="checkbox" checked={accepted} onChange={(e) => setAccepted(e.target.checked)} />
              <span>I have read the group's rules and agree to follow them.</span>
            </label>
            <button className="btn block" disabled={!accepted || submit.isPending} onClick={() => submit.mutate()}>Ask to join</button>
            <div className="actions">
              <button className="btn link" onClick={() => { setPreview(null); setAccepted(false) }}>Use a different code</button>
            </div>
          </div>
        )}

        {submit.isSuccess && (
          <div className="card">
            <h2>Request sent</h2>
            <p>The group's committee will review your request. You will get a notification when they decide.</p>
            <Link to="/" className="btn block">Back to my groups</Link>
          </div>
        )}
      </main>
    </div>
  )
}
