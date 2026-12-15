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

// --- Officer workflows ------------------------------------------------------------------------------

export type RuleConfig = Record<string, string | number | boolean>

export interface RuleVersion {
  id: string
  version_number: number
  status: 'draft' | 'published' | string
  configuration: RuleConfig
  published_at: string | null
}

export interface PaymentForReview extends Payment {
  membership_id: string
  member_name: string
  has_evidence: boolean
  note: string
  receiving_account: string
}

export interface FullObligation extends Obligation {
  membership_id: string
  period_id: string
}

export interface MemberLoan extends Loan {
  application_id: string
  membership_id: string
  member_name: string
  interest_method: string
  interest_rate_percent: string
  term_periods: number
  approved_at: string | null
  disbursed_at: string | null
  carried_forward: boolean
  interest_charged: string
}

export interface LoanApplication {
  id: string
  membership_id: string
  member_name: string
  requested_amount: string
  term_periods: number
  purpose: string
  status: 'submitted' | 'approved' | 'rejected' | 'withdrawn' | string
  decisions: { approver: string; decision: string; approved_amount: string | null; reason: string; at: string }[]
  loan_id: string | null
  created_at: string
}

export interface LendingCapacity {
  available: string
  lending_enabled: boolean
  verified_savings?: string
  ceiling_percent?: string
  ceiling?: string
  outstanding_principal?: string
  approved_undisbursed?: string
  pending_applications?: string
  exposure?: string
  recorded_cash?: string
  protected_reserve?: string
  cash_available?: string
}

export interface ShareOutStatement {
  id: string
  membership_id: string
  member_name: string
  savings: string
  surplus_share: string
  gross: string
  principal_owed: string
  interest_owed: string
  interest_offset: string
  principal_offset: string
  net_payable: string
  residual_principal: string
  residual_interest: string
  payout: { amount: string; provider: string; reference: string; paid_on: string; confirmed: boolean } | null
}

export interface ShareOutBatch {
  id: string
  version: number
  status: 'draft' | 'approved' | 'superseded' | string
  interest_income: string
  expenses: string
  surplus: string
  surplus_distributed: string
  surplus_retained: string
  total_savings: string
  total_net_payable: string
  total_residual_debt: string
  approvals: { approver: string; at: string }[]
  approved_at: string | null
  statements: ShareOutStatement[]
}

/** A member's plan for one period. It never moves money; under variable or minimum savings it sets what is due. */
export interface Declaration {
  id: string
  period: string
  declared_savings: string
  requested_borrowing: string
  planned_principal: string
  planned_interest: string
  revision: number
  updated_at: string
}

export interface MemberDeclaration extends Declaration {
  member_name: string
  membership_id: string
}

export interface PeriodDeclarations {
  period: Period
  declarations: MemberDeclaration[]
  totals: { declared_savings: string; requested_borrowing: string }
}
