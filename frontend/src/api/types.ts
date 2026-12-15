// Shapes returned by the backend. Money fields are strings on purpose.

export interface User {
  id: string
  full_name: string
  phone: string
  email: string
  phone_verified: boolean
  status: string
  date_joined: string
}

export interface LegalDocument {
  id: string
  doc_type: string
  version: string
  title: string
  body: string
  effective_at: string
  accepted?: boolean
}

export interface Group {
  id: string
  name: string
  description: string
  currency: string
  status: string
  accepting_requests: boolean
  membership_id: string
  my_roles: string[]
  my_permissions: string[]
}

export interface InvitationPreview {
  group_id: string
  name: string
  description: string
  currency: string
  joining_conditions: { rule_version: number; summary: string[]; agreement_text: string } | null
  rule_version_id: string | null
}

export interface MembershipRequest {
  id: string
  group: string
  group_name: string
  applicant_name: string
  status: 'pending' | 'approved' | 'rejected' | 'withdrawn' | string
  decision_reason: string
  created_at: string
}

export interface Period {
  id: string
  number: number
  start_date: string
  end_date: string
  declaration_deadline: string
  due_date: string
  status: string
}

export interface Cycle {
  id: string
  name: string
  start_date: string
  end_date: string
  status: 'draft' | 'active' | 'closing' | 'completed' | string
  rule_version_number: number
  configuration: Record<string, unknown>
  periods: Period[]
  joined?: boolean
  member_count?: number
}

export interface Loan {
  id: string
  status: string
  principal: string
  outstanding_principal: string
  outstanding_interest: string
  due_date: string | null
}

export interface MemberPosition {
  cycle_id: string
  membership_id: string
  verified_savings: string
  outstanding_principal: string
  outstanding_interest: string
  loans: Loan[]
  pending_payments: number
}

export interface Obligation {
  id: string
  period_number: number
  member_name: string
  amount_due: string
  amount_paid: string
  balance: string
  due_date: string
  status: string
}

export interface Payment {
  id: string
  provider: string
  provider_reference: string
  amount: string
  payment_date: string
  status: 'submitted' | 'verified' | 'rejected' | 'reversed' | string
  rejection_reason: string | null
  created_at: string
}

export interface ChatMessage {
  id: string
  kind: 'message' | 'announcement'
  sender_membership_id: string
  sender_name: string
  content: string
  hidden: boolean
  reply_to: string | null
  client_id: string | null
  created_at: string
  /** Set only on this device while a message is still on its way. */
  pending?: boolean
  failed?: string
}

export interface ChatHistory {
  messages: ChatMessage[]
  has_more: boolean
  last_read_at: string | null
  unread_count: number
}

export interface AppNotification {
  id: string
  group_id: string | null
  category: string
  event_type: string
  title: string
  body: string
  read: boolean
  created_at: string
  updated_at: string
}

export interface NotificationPreference {
  category: string
  mandatory: boolean
  in_app: boolean
  sms: boolean
  sms_available: boolean
}
