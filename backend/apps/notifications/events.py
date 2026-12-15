"""Who hears about what (FR-NOT-001, FR-NOT-002). Domain services call these inside their transaction.

Wording is plain and short, for small phone screens. Chat notifications never include message text.
"""

from apps.common.money import format_amount
from apps.groups.models import GroupMembership
from apps.groups.permissions import Perm, members_with

from .models import Category, Notification
from .services import notify, push


def _amount(group, value) -> str:
    return format_amount(value, group.currency)


def _officers(group, perm, *, exclude_user_id=None):
    return [m.user for m in members_with(group, perm) if m.user_id != exclude_user_id]


def _active_members(group, *, exclude_user_id=None):
    return [
        m.user for m in GroupMembership.objects.filter(group=group, status=GroupMembership.Status.ACTIVE).select_related("user")
        if m.user_id != exclude_user_id
    ]


# --- Membership -----------------------------------------------------------------------------------

def membership_request_submitted(req):
    notify(_officers(req.group, Perm.REVIEW_MEMBERSHIP), category=Category.MEMBERSHIP,
           event_type="membership_request.submitted", group=req.group, entity=req,
           title=f"{req.user.full_name} asked to join {req.group.name}", body="Review the request.")


def membership_request_decided(req):
    approved = req.status == "approved"
    notify([req.user], category=Category.MEMBERSHIP, event_type=f"membership_request.{req.status}",
           group=req.group, entity=req,
           title=f"Welcome to {req.group.name}" if approved else f"Your request to join {req.group.name} was not accepted",
           body="" if approved else req.decision_reason)


def membership_ended(membership, reason: str):
    if membership.status == GroupMembership.Status.REMOVED:
        notify([membership.user], category=Category.MEMBERSHIP, event_type="membership.removed",
               group=membership.group, entity=membership,
               title=f"You were removed from {membership.group.name}", body=reason)


# --- Payments -------------------------------------------------------------------------------------

def payment_submitted(payment):
    group = payment.group
    payer = payment.cycle_member.membership.user
    notify(_officers(group, Perm.VERIFY_PAYMENTS, exclude_user_id=payer.pk), category=Category.PAYMENT,
           event_type="payment.submitted", group=group, entity=payment,
           title=f"Payment to verify: {_amount(group, payment.amount)} from {payer.full_name}")


def payment_decided(payment, reason: str = ""):
    group = payment.group
    titles = {
        "verified": f"Your payment of {_amount(group, payment.amount)} was verified",
        "rejected": f"Your payment of {_amount(group, payment.amount)} was not accepted",
        "reversed": f"Your payment of {_amount(group, payment.amount)} was reversed",
    }
    notify([payment.cycle_member.membership.user], category=Category.PAYMENT,
           event_type=f"payment.{payment.status}", group=group, entity=payment,
           title=titles[payment.status], body=reason)


# --- Loans ----------------------------------------------------------------------------------------

def loan_applied(application):
    group = application.group
    borrower = application.cycle_member.membership.user
    notify(_officers(group, Perm.APPROVE_LOANS, exclude_user_id=borrower.pk), category=Category.LOAN,
           event_type="loan.applied", group=group, entity=application,
           title=f"Loan request: {_amount(group, application.requested_amount)} from {borrower.full_name}")


def loan_decided(application, loan, reason: str = ""):
    group = application.group
    borrower = application.cycle_member.membership.user
    if loan is not None:
        notify([borrower], category=Category.LOAN, event_type="loan.approved", group=group, entity=loan,
               title=f"Your loan of {_amount(group, loan.principal)} was approved",
               body="The treasurer will record the payout when the money is sent.")
        notify(_officers(group, Perm.RECORD_DISBURSEMENTS, exclude_user_id=borrower.pk), category=Category.LOAN,
               event_type="loan.awaiting_payout", group=group, entity=loan,
               title=f"Loan to pay out: {_amount(group, loan.principal)} to {borrower.full_name}")
    elif application.status == "rejected":
        notify([borrower], category=Category.LOAN, event_type="loan.rejected", group=group, entity=application,
               title=f"Your loan request of {_amount(group, application.requested_amount)} was not approved", body=reason)


def loan_disbursed(loan):
    group = loan.group
    notify([loan.cycle_member.membership.user], category=Category.LOAN, event_type="loan.disbursed",
           group=group, entity=loan, title=f"Loan of {_amount(group, loan.principal)} paid out",
           body=f"Repay by {loan.due_date:%d %b %Y}." if loan.due_date else "")


def interest_charged(loan, period_number: int, amount):
    group = loan.group
    notify([loan.cycle_member.membership.user], category=Category.LOAN, event_type="loan.interest_charged",
           group=group, entity=loan, title=f"Interest of {_amount(group, amount)} added to your loan",
           body=f"Period {period_number}. See your loan for the balance due.")


# --- Share-out ------------------------------------------------------------------------------------

def shareout_prepared(batch):
    group = batch.cycle.group
    notify(_officers(group, Perm.APPROVE_SHAREOUT, exclude_user_id=batch.prepared_by_id), category=Category.SHAREOUT,
           event_type="shareout.prepared", group=group, entity=batch,
           title=f"Share-out ready for approval ({_amount(group, batch.total_net_payable)} to pay out)")


def shareout_approved(batch):
    group = batch.cycle.group
    for s in batch.statements.select_related("membership__user"):
        notify([s.membership.user], category=Category.SHAREOUT, event_type="shareout.approved", group=group,
               entity=s, title="Your share-out statement is ready",
               body=f"You will receive {_amount(group, s.net_payable)}.")


def payout_recorded(payout):
    group = payout.statement.batch.cycle.group
    notify([payout.statement.membership.user], category=Category.SHAREOUT, event_type="shareout.paid", group=group,
           entity=payout.statement, title=f"Share-out of {_amount(group, payout.amount)} sent to you",
           body="Please confirm when you receive it.")


# --- Contributions (scheduled reminders) ----------------------------------------------------------

def contribution_reminder(obligation, *, balance, stage: str):
    cycle_member = obligation.cycle_member
    group = cycle_member.cycle.group
    title = (
        f"Savings of {_amount(group, balance)} due {obligation.due_date:%d %b}"
        if stage == "due_soon"
        else f"Savings of {_amount(group, balance)} is overdue"
    )
    notify([cycle_member.membership.user], category=Category.CONTRIBUTION, event_type=f"contribution.{stage}",
           group=group, entity=obligation, title=title, dedupe_key=f"contribution:{obligation.pk}:{stage}")


def declaration_reminder(period, cycle_member):
    group = cycle_member.cycle.group
    notify([cycle_member.membership.user], category=Category.CONTRIBUTION, event_type="declaration.due_soon",
           group=group, entity=period,
           title=f"Declare your savings for period {period.number} by {period.declaration_deadline:%d %b}",
           dedupe_key=f"declaration:{period.pk}:{cycle_member.pk}")


def loan_repayment_reminder(loan, *, balance):
    group = loan.group
    notify([loan.cycle_member.membership.user], category=Category.LOAN, event_type="loan.due_soon", group=group,
           entity=loan, title=f"Loan balance of {_amount(group, balance)} due {loan.due_date:%d %b}",
           dedupe_key=f"loan_due:{loan.pk}")


# --- Chat -----------------------------------------------------------------------------------------

def announcement_posted(message):
    group = message.group
    notify(_active_members(group, exclude_user_id=message.sender_membership.user_id), category=Category.ANNOUNCEMENT,
           event_type="chat.announcement", group=group, entity=message,
           title=f"Announcement in {group.name}", body=message.content[:200])


def chat_message_posted(message):
    """One unread chat notification per group per person, updated as messages arrive (no message text)."""
    group = message.group
    for user in _active_members(group, exclude_user_id=message.sender_membership.user_id):
        existing = Notification.objects.filter(
            user=user, group=group, category=Category.CHAT, read_at__isnull=True
        ).first()
        if existing:
            count = existing.data.get("count", 1) + 1
            existing.data = {"count": count}
            existing.title = f"{count} new messages in {group.name}"
            existing.save(update_fields=["data", "title", "updated_at"])
            push(existing)
        else:
            notify([user], category=Category.CHAT, event_type="chat.messages", group=group,
                   title=f"New message in {group.name}", data={"count": 1})


def message_reported(report):
    message = report.message
    group = message.group
    notify(_officers(group, Perm.MODERATE_CHAT, exclude_user_id=report.reporter.user_id), category=Category.MODERATION,
           event_type="chat.reported", group=group, entity=report,
           title=f"A chat message in {group.name} was reported", body=report.get_reason_display())
