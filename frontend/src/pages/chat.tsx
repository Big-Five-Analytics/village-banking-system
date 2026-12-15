import { useCallback, useEffect, useLayoutEffect, useRef, useState } from 'react'

import { ApiError, api, newKey } from '../api/client'
import type { ChatHistory, ChatMessage } from '../api/types'
import { Icon, Icons } from '../components/icons'
import { ErrorNote, TopBar, formatDate, formatTime } from '../components/ui'
import { useLiveSocket } from '../lib/socket'
import { useGroup, useGroupId } from './group'
import { AppTopBarActions } from './shell'

const HIDDEN_TEXT = 'This message was hidden by a group moderator.'
const MAX_LENGTH = 2000

const REPORT_REASONS = [
  ['abuse', 'Abusive or offensive'], ['harassment', 'Harassment'], ['spam', 'Spam'],
  ['fraud', 'Scam or fraud'], ['privacy', "Shares someone's private information"], ['other', 'Something else'],
] as const

function sortMessages(list: ChatMessage[]): ChatMessage[] {
  return [...list].sort((a, b) => a.created_at.localeCompare(b.created_at) || a.id.localeCompare(b.id))
}

/** Adds or replaces messages by id, and swaps a pending message for the stored copy with the same client_id. */
function merge(current: ChatMessage[], incoming: ChatMessage[]): ChatMessage[] {
  const byId = new Map(current.map((m) => [m.id, m]))
  for (const m of incoming) {
    if (m.client_id) {
      for (const [id, existing] of byId) {
        if (existing.pending && existing.client_id === m.client_id) byId.delete(id)
      }
    }
    byId.set(m.id, { ...m, pending: false, failed: undefined })
  }
  return sortMessages([...byId.values()])
}

export function ChatPage() {
  const groupId = useGroupId()
  const group = useGroup(groupId)
  const myMembership = group.data?.membership_id
  const perms = new Set(group.data?.my_permissions ?? [])
  const canModerate = perms.has('moderate_chat')
  const canAnnounce = perms.has('post_announcements')
  const base = `/groups/${groupId}/chat`

  const [messages, setMessages] = useState<ChatMessage[]>([])
  const [hasMore, setHasMore] = useState(false)
  const [loadError, setLoadError] = useState<unknown>(null)
  const [revoked, setRevoked] = useState(false)
  const [draft, setDraft] = useState('')
  const [asAnnouncement, setAsAnnouncement] = useState(false)
  const [selected, setSelected] = useState<string | null>(null)
  const [actionError, setActionError] = useState<unknown>(null)
  const [flash, setFlash] = useState<string | null>(null)
  const scrollRef = useRef<HTMLDivElement>(null)
  const stickToBottom = useRef(true)
  const messagesRef = useRef(messages)
  useLayoutEffect(() => {
    messagesRef.current = messages
  }, [messages])

  /** First load, and catch-up after every reconnect: only what this device has not seen. */
  const catchUp = useCallback(async () => {
    try {
      const last = [...messagesRef.current].reverse().find((m) => !m.pending)
      const page = await api<ChatHistory>(last ? `${base}/messages/?after=${last.id}&limit=200` : `${base}/messages/?limit=50`)
      if (!last) setHasMore(page.has_more)
      setMessages((current) => merge(current, page.messages))
      setLoadError(null)
    } catch (err) {
      if (err instanceof ApiError && err.status === 404) setRevoked(true)
      else setLoadError(err)
    }
  }, [base])

  const onMessage = useCallback((data: Record<string, unknown>) => {
    switch (data.type) {
      case 'message.created':
      case 'message.restored':
        setMessages((current) => merge(current, [data.message as ChatMessage]))
        break
      case 'message.ack':
        setMessages((current) => merge(current, [data.message as ChatMessage]))
        break
      case 'message.hidden':
        setMessages((current) => current.map((m) => (m.id === data.message_id ? { ...m, hidden: true, content: canModerate ? m.content : HIDDEN_TEXT } : m)))
        break
      case 'error':
        if (data.client_id) {
          setMessages((current) => current.map((m) => (m.pending && m.client_id === data.client_id ? { ...m, failed: String(data.message) } : m)))
        } else {
          setActionError(new ApiError(400, String(data.code), String(data.message)))
        }
        break
      case 'access.revoked':
        setRevoked(true)
        break
    }
  }, [canModerate])

  const { status, send } = useLiveSocket(`/ws/groups/${groupId}/chat/`, {
    enabled: !revoked,
    onMessage,
    onOpen: catchUp,
    onEnded: (code) => code === 4403 && setRevoked(true),
  })

  // Load history even when sockets are blocked (some networks do), so the REST fallback works.
  useEffect(() => {
    void catchUp()
  }, [catchUp])

  // Keep the newest message in view unless the member has scrolled up to read older ones.
  useLayoutEffect(() => {
    const el = scrollRef.current
    if (el && stickToBottom.current) el.scrollTop = el.scrollHeight
  }, [messages])

  // Tell the server what has been read, so unread counts and chat notifications clear.
  const lastRead = useRef<string | null>(null)
  useEffect(() => {
    const last = [...messages].reverse().find((m) => !m.pending)
    if (!last || last.id === lastRead.current || document.visibilityState !== 'visible') return
    lastRead.current = last.id
    if (!send({ type: 'read', message_id: last.id })) {
      void api(`${base}/read/`, { body: { message_id: last.id } }).catch(() => {})
    }
  }, [messages, send, base])

  const deliver = async (message: ChatMessage, announcement: boolean) => {
    const payload = { content: message.content, client_id: message.client_id }
    if (send({ type: announcement ? 'announcement.send' : 'message.send', ...payload })) return
    try {
      const stored = await api<ChatMessage>(`${base}/${announcement ? 'announcements' : 'messages'}/`, { body: payload })
      setMessages((current) => merge(current, [stored]))
    } catch (err) {
      const reason = err instanceof ApiError ? err.message : 'Not sent'
      setMessages((current) => current.map((m) => (m.id === message.id ? { ...m, failed: reason } : m)))
    }
  }

  const submit = () => {
    const content = draft.trim()
    if (!content || !myMembership) return
    const clientId = newKey()
    const pending: ChatMessage = {
      id: `local-${clientId}`, kind: asAnnouncement ? 'announcement' : 'message', sender_membership_id: myMembership,
      sender_name: 'You', content, hidden: false, reply_to: null, client_id: clientId,
      created_at: new Date().toISOString(), pending: true,
    }
    stickToBottom.current = true
    setMessages((current) => [...current, pending])
    setDraft('')
    void deliver(pending, asAnnouncement)
    setAsAnnouncement(false)
  }

  const retry = (m: ChatMessage) => {
    setMessages((current) => current.map((x) => (x.id === m.id ? { ...x, failed: undefined } : x)))
    void deliver(m, m.kind === 'announcement')
  }

  const loadOlder = async () => {
    const first = messages.find((m) => !m.pending)
    if (!first) return
    const el = scrollRef.current
    const fromBottom = el ? el.scrollHeight - el.scrollTop : 0
    try {
      const page = await api<ChatHistory>(`${base}/messages/?before=${first.id}&limit=50`)
      stickToBottom.current = false
      setHasMore(page.has_more)
      setMessages((current) => merge(current, page.messages))
      requestAnimationFrame(() => {
        if (el) el.scrollTop = el.scrollHeight - fromBottom
      })
    } catch (err) {
      setLoadError(err)
    }
  }

  const act = async (fn: () => Promise<unknown>, done: string) => {
    setActionError(null)
    try {
      await fn()
      setSelected(null)
      setFlash(done)
      window.setTimeout(() => setFlash(null), 4000)
    } catch (err) {
      setActionError(err)
    }
  }
  const report = (id: string, reason: string) => act(() => api(`${base}/messages/${id}/report/`, { body: { reason } }), 'Thank you. The group moderators have been told.')
  const moderate = (id: string, action: 'hide' | 'restore') => {
    const reason = window.prompt(action === 'hide' ? 'Why are you hiding this message? (kept in the group record)' : 'Why are you restoring this message?')
    if (!reason?.trim()) return
    return act(() => api(`${base}/messages/${id}/${action}/`, { body: { reason } }), action === 'hide' ? 'Message hidden.' : 'Message restored.')
  }

  const onScroll = () => {
    const el = scrollRef.current
    if (el) stickToBottom.current = el.scrollHeight - el.scrollTop - el.clientHeight < 80
  }

  return (
    <div className="app">
      <TopBar title={group.data ? `${group.data.name} chat` : 'Chat'} back={`/groups/${groupId}`} right={<AppTopBarActions />} />
      <div className="chat">
        {status !== 'open' && !revoked && (
          <div className="chat-status with-icon" role="status">
            {status === 'reconnecting' && <Icon icon={Icons.offline} size={16} />}
            {status === 'reconnecting' ? 'Reconnecting… messages will still be sent.' : 'Connecting…'}
          </div>
        )}
        <div className="chat-scroll" ref={scrollRef} onScroll={onScroll}>
          {revoked && <div className="notice error">You are no longer a member of this group, so its chat is closed to you.</div>}
          <ErrorNote error={loadError} />
          {hasMore && (
            <div style={{ textAlign: 'center' }}>
              <button className="btn link" onClick={loadOlder}>Show earlier messages</button>
            </div>
          )}
          {!revoked && messages.length === 0 && !loadError && <div className="empty">No messages yet. Say hello to your group.</div>}
          {messages.map((m, i) => {
            const mine = m.sender_membership_id === myMembership
            const day = formatDate(m.created_at)
            const divider = i === 0 || formatDate(messages[i - 1].created_at) !== day ? <div className="day-divider">{day}</div> : null
            const classes = ['bubble', m.kind === 'announcement' && 'announcement', m.hidden && 'hidden-msg', m.failed && 'failed'].filter(Boolean).join(' ')
            return (
              <div key={m.id}>
                {divider}
                <div className={`bubble-row${mine ? ' mine' : ''}`}>
                  <div className={classes} onClick={() => !m.pending && setSelected(selected === m.id ? null : m.id)}>
                    {m.kind === 'announcement' && (
                      <div className="who with-icon"><Icon icon={Icons.announcement} size={16} />Announcement · {m.sender_name}</div>
                    )}
                    {m.kind !== 'announcement' && !mine && <div className="who">{m.sender_name}</div>}
                    {m.hidden && canModerate && <div className="small muted">Hidden from members:</div>}
                    <div>{m.content}</div>
                    <div className="meta">
                      {m.failed ? (
                        <span style={{ color: 'var(--danger)' }}>{m.failed} · <button className="btn link small" onClick={() => retry(m)}>Try again</button></span>
                      ) : m.pending ? 'Sending…' : formatTime(m.created_at)}
                    </div>
                  </div>
                </div>
                {selected === m.id && (
                  <div className="card" style={{ margin: '0.25rem 0 0.75rem' }}>
                    <ErrorNote error={actionError} />
                    {!mine && !m.hidden && (
                      <>
                        <div className="small with-icon" style={{ fontWeight: 600, marginBottom: '0.4rem' }}>
                          <Icon icon={Icons.report} size={16} />Report this message
                        </div>
                        <div className="actions" style={{ marginTop: 0 }}>
                          {REPORT_REASONS.map(([value, label]) => (
                            <button key={value} className="btn secondary small" onClick={() => report(m.id, value)}>{label}</button>
                          ))}
                        </div>
                      </>
                    )}
                    {canModerate && (
                      <div className="actions">
                        {m.hidden
                          ? <button className="btn secondary" onClick={() => moderate(m.id, 'restore')}><Icon icon={Icons.restore} size={20} />Restore message</button>
                          : <button className="btn danger" onClick={() => moderate(m.id, 'hide')}><Icon icon={Icons.hide} size={20} />Hide message</button>}
                      </div>
                    )}
                    {mine && !canModerate && <p className="muted small" style={{ margin: 0 }}>Sent {formatTime(m.created_at)}.</p>}
                  </div>
                )}
              </div>
            )
          })}
          {flash && <div className="notice info" role="status">{flash}</div>}
        </div>

        {!revoked && (
          <form className="composer" onSubmit={(e) => { e.preventDefault(); submit() }}>
            <div style={{ flex: 1 }}>
              {canAnnounce && (
                <label className="small" style={{ display: 'flex', gap: '0.4rem', alignItems: 'center', marginBottom: '0.3rem' }}>
                  <input type="checkbox" checked={asAnnouncement} onChange={(e) => setAsAnnouncement(e.target.checked)} />
                  Send as an announcement (notifies every member)
                </label>
              )}
              <textarea
                aria-label="Message" placeholder="Write a message" rows={1} maxLength={MAX_LENGTH} value={draft}
                onChange={(e) => setDraft(e.target.value)}
                onKeyDown={(e) => {
                  if (e.key === 'Enter' && !e.shiftKey && window.matchMedia('(pointer: fine)').matches) {
                    e.preventDefault()
                    submit()
                  }
                }}
              />
            </div>
            <button className="btn send-btn" disabled={!draft.trim() || !myMembership} aria-label="Send">
              <Icon icon={Icons.send} />
            </button>
          </form>
        )}
      </div>
    </div>
  )
}
